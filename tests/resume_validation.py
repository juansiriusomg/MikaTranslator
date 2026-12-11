"""Continue a local validation store without touching the normal Studio library."""
from __future__ import annotations

import argparse
from pathlib import Path

from app.resources import lower_priority
from app.store import DATA, Store
from app.worker import Work


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--backend', choices=('cpu', 'vulkan'))
    parser.add_argument('--gpu-layers', type=int)
    parser.add_argument('--recompose', action='store_true')
    args = parser.parse_args()
    directory = args.directory.resolve()
    if (directory == DATA or not (directory / 'studio.db').is_file()
            or not directory.is_relative_to(DATA)):
        parser.error('Indica el directorio existente de una validación dentro de los datos locales.')
    lower_priority()
    store = Store(directory)
    jobs = store.projects()
    if len(jobs) != 1 or not Path(jobs[0]['source']).is_relative_to(directory):
        parser.error('La validación debe tener una sola obra con una copia del original en el mismo directorio.')
    job = jobs[0]
    identifier = job['id']
    if job['status'] in ('running', 'queued', 'pausing', 'stopping'):
        parser.error(f"La validación ya está en {job['status']}.")
    if args.backend:
        changes = {'backend': args.backend}
        if args.gpu_layers is not None:
            changes['gpu_layers'] = args.gpu_layers
            changes['vram_floor_mib'] = 1152
        store.options(identifier, changes)
    worker = Work(store, identifier)
    if args.recompose:
        worker.validate_source()
        count = 0
        for page in store.pages(identifier):
            if store.request_render(identifier, page['number'], page['revision']):
                worker.render(store.page(identifier, page['number']))
                count += 1
        print(f'{count} páginas recompuestas con las traducciones anteriores.', flush=True)
    if job['status'] == 'error':
        store.retry_errors(identifier)
    if store.next_page(identifier) is not None and store.status(identifier, 'queued', ('paused', 'stopped', 'ready', 'error', 'review', 'done')):
        print('Validación reanudada desde el punto de control.', flush=True)
        worker.run()
    result = store.projects()[0]
    print(f"{result['completed']}/{result['total']} páginas · {result['warnings']} para revisión · "
          f"{result['errors']} con error · {result['status']} · {result['message']}", flush=True)


if __name__ == '__main__':
    main()
