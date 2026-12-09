from __future__ import annotations

import csv
import io
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from PIL import Image


def jpeg(path, quality):
    with Image.open(path) as image, io.BytesIO() as buffer:
        rgb = image.convert('RGB')
        rgb.save(buffer, 'JPEG', quality=quality, optimize=True)
        return rgb.size, buffer.getvalue()


def write_pdf(stream, pages, quality):
    # Keep at most one page in memory. Every raster is embedded as a JPEG XObject.
    count = len(pages)
    offsets = [0] * (3 + 3 * count)

    def object_write(n, data):
        offsets[n] = stream.tell()
        stream.write(f'{n} 0 obj\n'.encode('ascii'))
        stream.write(data)
        stream.write(b'\nendobj\n')

    stream.write(b'%PDF-1.4\n%\xf1\xe2\xd3\xc4\n')
    object_write(1, b'<< /Type /Catalog /Pages 2 0 R >>')
    children = ' '.join(f'{3 + index * 3} 0 R' for index in range(count))
    object_write(2, f'<< /Type /Pages /Count {count} /Kids [{children}] >>'.encode('ascii'))
    for index, (_, path) in enumerate(pages):
        (width, height), image = jpeg(path, quality)
        page = 3 + index * 3
        w, h = width / 2, height / 2
        object_write(page, (f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w:g} {h:g}] '
                            f'/Resources << /XObject << /Im0 {page+1} 0 R >> >> /Contents {page+2} 0 R >>').encode('ascii'))
        image_header = (f'<< /Type /XObject /Subtype /Image /Width {width} /Height {height} '
                        f'/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(image)} >>\nstream\n')
        object_write(page + 1, image_header.encode('ascii') + image + b'\nendstream')
        content = f'q {w:g} 0 0 {h:g} 0 0 cm /Im0 Do Q\n'.encode('ascii')
        object_write(page + 2, f'<< /Length {len(content)} >>\nstream\n'.encode('ascii') + content + b'endstream')
    xref = stream.tell()
    stream.write(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode('ascii'))
    for offset in offsets[1:]:
        stream.write(f'{offset:010d} 00000 n \n'.encode('ascii'))
    stream.write(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode('ascii'))


def write_metadata(store, project_id, output, format, numbers):
    def safe_cell(value):
        return "'" + value if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')) else value

    if format == 'glossary':
        with output.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(('Término', 'Traducción'))
            for original, translation in store.glossary(project_id).items():
                writer.writerow((safe_cell(original), safe_cell(translation)))
    elif format == 'review':
        with output.open('w', encoding='utf-8', newline='\n') as stream:
            for number in numbers:
                page = store.page(project_id, number)
                for warning in page['warnings']:
                    stream.write(f'Página {number} · {warning}\n')
    elif format == 'csv':
        with output.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(('Página', 'Región', 'Idioma', 'OCR', 'Traducción', 'Motor'))
            for number in numbers:
                for region in store.page(project_id, number)['regions']:
                    fields = (number, region['id'], region.get('language'), region.get('original'), region.get('translation'), region.get('translation_engine'))
                    writer.writerow(tuple(safe_cell(value) for value in fields))
    elif format == 'json':
        with output.open('w', encoding='utf-8', newline='\n') as stream:
            stream.write('{"version": 1, "pages": [\n')
            for index, number in enumerate(numbers):
                page = store.page(project_id, number)
                keys = ('number', 'phase', 'warnings', 'regions')
                if index:
                    stream.write(',\n')
                json.dump({key: page[key] for key in keys}, stream, ensure_ascii=False)
            stream.write('\n]}\n')


def export(store, project_id, destination, format, quality=94, include_review=True):
    destination = Path(destination).resolve()
    if destination.is_relative_to(store.directory):
        raise ValueError('Elige una ubicación fuera de la carpeta de datos de Mika.')
    for registered in store.source_paths():
        source = Path(registered).resolve()
        if destination == source or (source.is_dir() and destination.is_relative_to(source)):
            raise ValueError('Elige una ubicación fuera de las obras originales.')
    allowed = ('done', 'review') if include_review else ('done',)
    pages = [(page['number'], Path(page['translated_image'])) for page in store.pages(project_id)
             if page['phase'] in allowed and page['translated_image']]
    if not pages:
        raise ValueError('Todavía no hay páginas listas para exportar.')
    image_formats = ('pdf', 'png', 'jpg', 'zip', 'cbz')
    size = sum(path.stat().st_size for _, path in pages) if format in image_formats else 0
    if shutil.disk_usage(destination.parent).free < size + 16 * 1024**2:
        raise ValueError('La ubicación elegida no tiene espacio suficiente para exportar estas páginas.')
    if format in ('png', 'jpg'):
        if destination.exists():
            raise ValueError('Ya existe una carpeta de exportación con ese nombre.')
        with tempfile.TemporaryDirectory(prefix='.mika-export-', dir=destination.parent) as temporary:
            staging = Path(temporary) / 'pages'
            staging.mkdir()
            for number, path in pages:
                page_file = staging / f'{number:05d}.{format}'
                if format == 'png':
                    with path.open('rb') as original, page_file.open('wb') as output:
                        shutil.copyfileobj(original, output)
                else:
                    page_file.write_bytes(jpeg(path, quality)[1])
            staging.rename(destination)
        return len(pages)
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.part', delete=False) as buffer:
        temporary = Path(buffer.name)
    try:
        if format == 'pdf':
            with temporary.open('wb') as output:
                write_pdf(output, pages, quality)
        elif format in ('zip', 'cbz'):
            with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_STORED) as archive:
                for number, path in pages:
                    archive.write(path, f'{number:05d}.png')
        elif format in ('csv', 'json', 'glossary', 'review'):
            write_metadata(store, project_id, temporary, format, [number for number, _ in pages])
        else:
            raise ValueError('Formato de exportación desconocido.')
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return len(pages)
