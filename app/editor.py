from __future__ import annotations

from collections import Counter
import copy
import uuid
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QSpinBox,
                               QTextEdit, QVBoxLayout, QWidget)

from .region_fragments import fragment_boxes, join_fragments, split_fragments
from .sfx import SFX_STYLES
from .editorial_style import CATEGORIES, PRIORITIES
from .review_summary import ISSUES, describe_turn

STYLE_NAMES = CATEGORIES | SFX_STYLES | {
    'tremble': 'Temblor', 'surprise': 'Sorpresa', 'fatigue': 'Cansancio',
    'exclamation': 'Exclamación', 'ambient': 'Ambiente', 'expressive': 'Expresivo',
}


class Editor(QWidget):
    selected = Signal(str)
    changed = Signal(object, str)
    history = Signal(bool)
    term = Signal(str, str)
    retranslate_page = Signal()
    recompose_page = Signal()
    approve = Signal()

    def __init__(self):
        super().__init__()
        self.regions = []
        self.size = None
        self.page_key = None
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.approve_button = self.button('Confirmar revisión', self.approve)
        self.approve_button.hide()
        self.page_warnings = []
        self.warning_button = self.button('Ver advertencias', self.show_warnings)
        self.warning_button.hide()
        self.crop = QLabel()
        self.crop.setMaximumHeight(88)
        self.crop.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.crop.setAccessibleName('Recorte original de la región')
        self.crop.hide()
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setMaximumHeight(132)
        self.list.currentRowChanged.connect(self.load_region)
        self.source = QTextEdit()
        self.source.setPlaceholderText('Texto detectado por OCR')
        self.source.setMaximumHeight(75)
        self.target = QTextEdit()
        self.target.setPlaceholderText('Texto que aparecerá en la página')
        self.target.setMaximumHeight(85)
        self.box = QLineEdit()
        self.box.setPlaceholderText('izquierda, arriba, derecha, abajo')
        self.size_input = QSpinBox()
        self.size_input.setRange(0, 200)
        self.size_input.setSpecialValueText('Automático')
        self.x_offset, self.y_offset = QSpinBox(), QSpinBox()
        offsets = QHBoxLayout()
        for label, control in (('X', self.x_offset), ('Y', self.y_offset)):
            control.setRange(-4096, 4096)
            offsets.addWidget(QLabel(label))
            offsets.addWidget(control)
        self.style_checks = {}
        styles = QHBoxLayout()
        for key, label in (('bold', 'Negrita'), ('italic', 'Cursiva'), ('outline', 'Contorno')):
            check = QCheckBox(label)
            self.style_checks[key] = check
            styles.addWidget(check)
        self.font_path = ''
        self.font_name = QLabel('Automática')
        self.font_name.setTextFormat(Qt.TextFormat.PlainText)
        font = QHBoxLayout()
        font.addWidget(self.font_name, 1)
        font.addWidget(self.button('Elegir…', self.select_font))
        font.addWidget(self.button('Restaurar', lambda: self.update_font('')))
        self.kind = QComboBox()
        for label, value in (('Sin clasificar', ''), ('Diálogo', 'dialogue'), ('Narración', 'narration'), ('Pensamiento', 'thought'),
                             ('Texto sobre ilustración', 'art_text'), ('Onomatopeya', 'sfx'), ('Cartel', 'sign'), ('Nota', 'note'),
                             ('Decorativo', 'decorative')):
            self.kind.addItem(label, value)
        self.speech_roles = {key: QComboBox() for key in ('speaker_id', 'recipient_id')}
        self.sfx_style = QComboBox()
        for code, label in SFX_STYLES.items():
            self.sfx_style.addItem(label, code)
        self.sfx_rotation, self.sfx_curve = QSpinBox(), QSpinBox()
        self.sfx_rotation.setRange(-61, 60)
        self.sfx_curve.setRange(-101, 100)
        self.sfx_rotation.setSuffix('°')
        self.sfx_curve.setSuffix(' %')
        for control in (self.sfx_rotation, self.sfx_curve):
            control.setSpecialValueText('Automática')
        self.language = QComboBox()
        for name, code in (('Automático', 'auto'), ('Japonés', 'ja'), ('Inglés', 'en'), ('Español', 'es'),
                           ('Coreano', 'ko'), ('Chino simplificado', 'zh'), ('Chino tradicional', 'zh-TR'),
                           ('Francés', 'fr'), ('Portugués', 'pt'), ('Alemán', 'de'), ('Italiano', 'it'), ('Ruso', 'ru')):
            self.language.addItem(name, code)
        self.skip = QCheckBox('Conservar la región original')
        self.repair_complex = QCheckBox('Reconstruir fondo complejo (MI-GAN)')
        self.repair_complex.setToolTip('Se usa solo si la máscara del texto se puede aislar con confianza.')
        self.mask_margin = QSpinBox()
        self.mask_margin.setRange(-3, 4)
        self.mask_margin.setSuffix(' px')
        self.mask_margin.setToolTip('Ajusta el contorno de limpieza dentro del área permitida.')
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow('Región', self.box)
        form.addRow('Idioma', self.language)
        form.addRow('Tipo', self.kind)
        for key, label in (('speaker_id', 'Habla'), ('recipient_id', 'Destinatario')):
            form.addRow(label, self.speech_roles[key])
            form.setRowVisible(self.speech_roles[key], False)
        self.region_form = form
        form.addRow('Ajuste de máscara', self.mask_margin)
        form.addRow('Estilo de efecto', self.sfx_style)
        form.addRow('Rotación', self.sfx_rotation)
        form.addRow('Curvatura', self.sfx_curve)
        def art_controls():
            visible = self.kind.currentData() in ('sfx', 'art_text')
            for control in (self.sfx_style, self.sfx_rotation, self.sfx_curve):
                form.setRowVisible(control, visible)
        self.kind.currentIndexChanged.connect(art_controls)
        art_controls()
        form.addRow('Tamaño', self.size_input)
        form.addRow('Desplazamiento', offsets)
        form.addRow('Fuente', font)
        form.addRow(styles)
        buttons = QHBoxLayout()
        self.save_button = self.button('Guardar', self.save)
        self.save_button.setProperty('primary', True)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.button('Añadir', self.add))
        buttons.addWidget(self.button('Quitar', self.remove))
        fragments = QHBoxLayout()
        self.join_button = self.button('Unir fragmentos', self.join_selected)
        self.join_button.setToolTip('Mantén Ctrl y selecciona las regiones que quieres unir.')
        self.split_button = self.button('Separar fragmentos', self.split_selected)
        fragments.addWidget(self.join_button)
        fragments.addWidget(self.split_button)
        self.list.itemSelectionChanged.connect(self.update_fragment_controls)
        self.update_fragment_controls()
        work = QHBoxLayout()
        work.addWidget(self.button('Retraducir', lambda: self.request(False)))
        work.addWidget(self.button('Alternativa', lambda: self.request(True)))
        history = QHBoxLayout()
        history.addWidget(self.button('Deshacer', lambda: self.history.emit(False)))
        history.addWidget(self.button('Rehacer', lambda: self.history.emit(True)))
        self.warnings = QLabel()
        self.warnings.setWordWrap(True)
        self.warnings.setTextFormat(Qt.TextFormat.PlainText)
        self.warnings.setObjectName('warningText')
        layout = QVBoxLayout(self)
        layout.addWidget(self.note)
        layout.addWidget(self.warning_button)
        layout.addWidget(self.approve_button)
        layout.addWidget(self.list)
        layout.addLayout(fragments)
        layout.addWidget(self.crop)
        layout.addWidget(QLabel('OCR'))
        layout.addWidget(self.source)
        layout.addWidget(QLabel('Traducción'))
        layout.addWidget(self.target)
        layout.addLayout(form)
        layout.addWidget(self.skip)
        layout.addWidget(self.repair_complex)
        layout.addLayout(buttons)
        layout.addLayout(work)
        layout.addLayout(history)
        layout.addWidget(self.button('Guardar par en el glosario', self.remember))
        layout.addWidget(self.button('Retraducir página', self.retranslate_page))
        self.recompose_button = self.button('Recomponer página', self.recompose_page)
        self.recompose_button.setToolTip('Aplica el diseño actual a las traducciones ya guardadas.')
        layout.addWidget(self.recompose_button)
        layout.addWidget(self.details)
        layout.addWidget(self.warnings)
        layout.addStretch()

    @staticmethod
    def button(text, callback):
        button = QPushButton(text)
        button.clicked.connect(callback)
        return button

    def show_warnings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Advertencias de la página')
        dialog.resize(520, 320)
        layout = QVBoxLayout(dialog)
        details = QPlainTextEdit('\n\n'.join(self.page_warnings), dialog)
        details.setReadOnly(True)
        layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def set_page(self, page_key, regions, warnings, size):
        same = self.page_key == page_key
        current = self.list.currentItem()
        selection = current.data(256) if same and current else None
        self.page_key = page_key
        self.size = size
        self.regions = copy.deepcopy(regions)
        self.list.blockSignals(True)
        self.list.clear()
        selected_row = 0
        for index, region in enumerate(regions):
            original = region.get('original') or 'Región manual'
            text = f'{index+1}. {original.replace(chr(10), " ")[:46]}'
            item = QListWidgetItem(text)
            item.setData(256, region['id'])
            self.list.addItem(item)
            if region['id'] == selection:
                selected_row = index
        self.list.setCurrentRow(selected_row)
        self.list.blockSignals(False)
        self.load_region(self.list.currentRow())
        self.update_fragment_controls()
        locations = {region['id']: index for index, region in enumerate(regions, 1)}
        self.page_warnings = []
        for warning, count in Counter(warnings).items():
            region_id, _, reason = warning.partition(': ')
            label = f"Región {locations[region_id]} · {reason}" if region_id in locations else warning
            self.page_warnings.append(f'{label} · {count} avisos' if count > 1 else label)
        self.warning_button.setText(f'Ver advertencias ({len(warnings)})')
        self.warning_button.setVisible(bool(self.page_warnings))
        self.warnings.clear()
        label = '1 región' if len(regions) == 1 else f'{len(regions)} regiones'
        self.note.setText(label if page_key else 'Selecciona una página')
        self.list.setMaximumHeight(max(45, min(132, 32 * len(regions) + 10)))

    def set_characters(self, characters):
        confirmed = [record for record in characters if record.get('id')]
        for control in self.speech_roles.values():
            control.clear()
            control.addItem('Sin identificar', None)
            for record in confirmed:
                control.addItem(record['name'], record['id'])
            self.region_form.setRowVisible(control, bool(confirmed))
        self.load_region(self.list.currentRow())

    def load_region(self, index):
        region = self.regions[index] if 0 <= index < len(self.regions) else {}
        self.source.setPlainText(region.get('original', ''))
        self.target.setPlainText(region.get('translation', ''))
        self.box.setText(', '.join(str(n) for n in region.get('box', [])))
        self.size_input.setValue(region.get('font_size') or 0)
        self.x_offset.setValue(region.get('offset_x') or 0)
        self.y_offset.setValue(region.get('offset_y') or 0)
        self.update_font(region.get('font_path') or '')
        self.kind.setCurrentIndex(max(0, self.kind.findData(region.get('kind', ''))))
        for key, control in self.speech_roles.items():
            control.setCurrentIndex(max(0, control.findData(region.get(key))))
        self.sfx_style.setCurrentIndex(max(0, self.sfx_style.findData(region.get('sfx_style', ''))))
        for name, control in (('sfx_rotation', self.sfx_rotation), ('sfx_curve', self.sfx_curve)):
            value = region.get(name)
            control.setValue(control.minimum() if value is None else value)
        for key, control in self.style_checks.items():
            control.setChecked(bool(region.get(key)))
        self.language.setCurrentIndex(max(0, self.language.findData(region.get('language', 'auto'))))
        self.skip.setChecked(bool(region.get('skip')))
        self.repair_complex.setChecked(bool(region.get('repair_complex')))
        self.mask_margin.setValue(region.get('mask_margin') or 0)
        details = []
        confidence = region.get('confidence')
        if confidence is not None:
            details.append(f'Confianza del OCR {confidence:.0%}')
        if region.get('raw_ocr') and region['raw_ocr'] != region.get('original'):
            details.append(f"OCR inicial · {region['raw_ocr']}")
        if region.get('original') == region.get('raw_ocr', region.get('original')):
            details.extend(f"Furigana · {item['base']}（{item['reading']}）" for item in region.get('furigana', ()))
        if region.get('initial_translation') and region['initial_translation'] != region.get('translation'):
            details.append(f"Inicial · {region['initial_translation']}")
        if region.get('model_draft') and region['model_draft'] != region.get('translation'):
            details.append(f"Borrador del motor · {region['model_draft']}")
        if region.get('alternative'):
            details.append(f"Alternativa · {region['alternative']}")
        if region.get('translation_engine'):
            details.append(f"Motor · {region['translation_engine']}")
        if choice := region.get('editorial'):
            kind = CATEGORIES.get(choice.get('category'), 'Sin clasificar')
            priority = PRIORITIES.get(choice.get('priority'), 'Sin prioridad')
            style = STYLE_NAMES.get(choice.get('style'), 'Automático')
            details.append(f"Edición · {kind} · {priority} · {choice.get('reason', '')}\nEstilo · {style}")
        if line := region.get('scene_line'):
            details.append(f"Escena · {line['scene']}\nHipótesis · {describe_turn(line)}")
        if report := region.get('semantic_review'):
            state = 'verificada' if report['verified'] else 'pendiente'
            issue = ISSUES.get(report.get('category'), ISSUES['unknown'])
            details.append(f"Revisión {state} · {issue} · {report['model']} · {report['evidence']}")
        sfx = region.get('sfx_review') or {}
        if sfx.get('evidence'):
            details.append(f"Efecto · {sfx['evidence']}")
        details.extend(f'Posible lectura · {value}' for value in sfx.get('alternatives', ()))
        for item in region.get('name_evidence', ()):
            if item.get('evidence'):
                details.append(f"Nombre · {item.get('source', '')} → {item.get('display', '')}\n{item['evidence']}")
        if region.get('ocr_candidate'):
            details.append(f"OCR alternativo · {region['ocr_candidate']}")
        verdict = region.get('reviewer') or {}
        if verdict.get('verified'):
            details.append(f"Revisión · {verdict['justification']}\nEvidencia · {verdict['evidence']}")
        details.extend(region.get('flags', ()))
        self.details.setText('\n'.join(details))
        if region:
            self.selected.emit(region['id'])

    def show_crop(self, image):
        if image is None or image.isNull():
            self.crop.hide()
        else:
            thumb = image.scaled(260, 88, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self.crop.setPixmap(QPixmap.fromImage(thumb))
            self.crop.show()

    def select_font(self):
        file, _ = QFileDialog.getOpenFileName(self, 'Elegir fuente local', '', 'Fuentes (*.ttf *.otf *.ttc)')
        if file:
            self.update_font(file)

    def update_font(self, path):
        self.font_path = path
        self.font_name.setText(Path(path).name if path else 'Automática')
        self.font_name.setToolTip(path)

    def select(self, identifier):
        for row, region in enumerate(self.regions):
            if region['id'] == identifier:
                self.list.setCurrentRow(row)
                return

    def save(self):
        index = self.list.currentRow()
        if self.size is None or not 0 <= index < len(self.regions):
            return
        try:
            coordinates = [int(value.strip()) for value in self.box.text().split(',')]
            x0, y0, x1, y1 = coordinates
            if not (0 <= x0 < x1 <= self.size[0] and 0 <= y0 < y1 <= self.size[1]):
                raise ValueError()
        except ValueError:
            self.warnings.setText('Indica cuatro coordenadas de una región dentro de la página.')
            return
        updated = copy.deepcopy(self.regions)
        region = updated[index]
        original, translation = self.source.toPlainText().strip(), self.target.toPlainText().strip()
        for key, control in self.speech_roles.items():
            selected = control.currentData()
            if selected == region.get(key):
                continue
            if selected:
                region[key] = selected
            else:
                region.pop(key, None)
            if region.get('translated_from') and not region.get('manual_translation'):
                region['refresh_translation'] = True
        if (original != region.get('original') or translation != region.get('translation', '')
                or self.skip.isChecked() != bool(region.get('skip')) or self.kind.currentData() != region.get('kind')):
            for field in ('semantic_review', 'continuity', 'join_next', 'concise_translation', 'concise_review',
                          'editorial', 'editorial_preserve', 'scene_hints', 'scene_line', 'visual_directive','reference_option'):
                region.pop(field, None)
        if original != region.get('original'):
            if region.pop('sfx_hold', None):
                region.pop('sfx_review', None)
                region.pop('translated_from', None)
            region.setdefault('raw_ocr', region.get('original', ''))
            region['original'] = original
            if translation and translation == region.get('translation') and not region.get('manual_translation'):
                region['review'] = ['El OCR se corrigió después de generar la traducción.']
        if translation != region.get('translation') and translation:
            region['manual_translation'] = True
            region['review'] = []
            region.pop('sfx_hold', None)
            region.pop('refresh_translation', None)
        if not translation:
            region.pop('manual_translation', None)
            if not region.get('sfx_hold'):
                region.pop('translated_from', None)
        if self.skip.isChecked() and (not region.get('skip') or coordinates != region['box']):
            region['preserve_bounds'] = True
        elif not self.skip.isChecked():
            region.pop('preserve_bounds', None)
        if coordinates != region['box']:
            region['box'] = coordinates
            panel = region.get('panel_box')
            if panel and not (panel[0] <= x0 and panel[1] <= y0 and x1 <= panel[2] and y1 <= panel[3]):
                region.pop('panel_box', None)
                region['panel_id'] = None
        region.update(translation=translation, language=self.language.currentData(),
                      font_size=self.size_input.value() or None, skip=self.skip.isChecked(),
                      offset_x=self.x_offset.value(), offset_y=self.y_offset.value(), kind=self.kind.currentData(),
                      font_path=self.font_path, repair_complex=self.repair_complex.isChecked(),
                      mask_margin=self.mask_margin.value(),
                      **{k: check.isChecked() for k, check in self.style_checks.items()})
        if region['kind'] in ('sfx', 'art_text'):
            region['sfx_style'] = self.sfx_style.currentData()
            for name, control in (('sfx_rotation', self.sfx_rotation), ('sfx_curve', self.sfx_curve)):
                region[name] = None if control.value() == control.minimum() else control.value()
        if region['kind'] not in ('sfx', 'art_text') and region.pop('sfx_hold', None):
            region.pop('sfx_review', None)
            region.pop('translated_from', None)
        self.changed.emit(updated, self.region_phase(updated))

    def add(self):
        if self.size is None or not self.page_key:
            return
        w, h = self.size
        updated = copy.deepcopy(self.regions)
        identifier = uuid.uuid4().hex[:10]
        updated.append({'id': identifier, 'box': [w // 3, h // 3, 2 * w // 3, 2 * h // 3], 'original': '',
                        'language': 'auto', 'confidence': None, 'skip': True, 'manual': True})
        self.changed.emit(updated, 'translated')
        self.select(identifier)

    def remove(self):
        index = self.list.currentRow()
        if 0 <= index < len(self.regions):
            updated = self.regions[:index] + self.regions[index + 1:]
            self.changed.emit(updated, self.region_phase(updated))

    @staticmethod
    def region_phase(regions):
        return 'ocr' if any(region.get('refresh_translation') or (
            region.get('original') and not (region.get('translation') or region.get('skip') or region.get('sfx_hold')
                                            or region.get('editorial_preserve'))
        ) for region in regions) else 'translated'

    def selected_fragment_rows(self):
        return sorted(self.list.row(item) for item in self.list.selectedItems())

    def update_fragment_controls(self):
        rows = self.selected_fragment_rows()
        self.join_button.setEnabled(self.size is not None and len(rows) >= 2)
        can_split = False
        if self.size is not None and len(rows) == 1:
            region = self.regions[rows[0]]
            can_split = bool(region.get('joined_regions') or len(fragment_boxes(region, self.size)) > 1)
        self.split_button.setEnabled(can_split)

    def join_selected(self):
        selected = self.selected_fragment_rows()
        if self.size is None or len(selected) < 2:
            return
        joined = join_fragments([self.regions[row] for row in selected], self.size)
        if joined is None:
            self.warnings.setText('Corrige las coordenadas de los fragmentos antes de unirlos.')
            return
        primary, *consumed = selected
        unselected = [(row, region['id']) for row, region in enumerate(self.regions) if row not in selected]
        joined['joined_anchors'] = [next((identifier for row, identifier in unselected if row > index), None)
                                     for index in selected]
        updated = [joined if row == primary else region for row, region in enumerate(self.regions) if row not in consumed]
        self.list.setCurrentRow(primary)
        self.changed.emit(updated, self.region_phase(updated))

    def split_selected(self):
        selected = self.selected_fragment_rows()
        if self.size is None or len(selected) != 1:
            return
        row = selected[0]
        region = self.regions[row]
        pieces = split_fragments(region, self.size)
        if not pieces:
            return
        updated = self.regions[:row] + self.regions[row + 1:]
        anchors = region.get('joined_anchors')
        if not anchors or len(anchors) != len(pieces):
            updated[row:row] = pieces
        else:
            insertion = row
            for piece, anchor in zip(pieces, anchors, strict=True):
                fallback = len(updated) if anchor is None else insertion
                index = next((i for i, other in enumerate(updated) if other['id'] == anchor), fallback)
                insertion = max(insertion, index)
                updated.insert(insertion, piece)
                insertion += 1
        self.changed.emit(updated, self.region_phase(updated))

    def request(self, alternate):
        index = self.list.currentRow()
        if 0 <= index < len(self.regions):
            updated = copy.deepcopy(self.regions)
            region = updated[index]
            region.pop('translated_from', None)
            region.pop('manual_translation', None)
            region.pop('sfx_hold', None)
            region.update(request_alternative=alternate, skip=False)
            self.changed.emit(updated, 'ocr')

    def remember(self):
        if self.source.toPlainText().strip() and self.target.toPlainText().strip():
            self.term.emit(self.source.toPlainText().strip(), self.target.toPlainText().strip())
