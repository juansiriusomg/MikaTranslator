from __future__ import annotations

import io
import os
import platform
import shutil
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

from PySide6.QtCore import QLockFile, QPoint, QProcess, QProcessEnvironment, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSpinBox,
                               QSplitter, QSystemTrayIcon, QTabWidget, QTextEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .auto_resume import ResourceWait, limits_for_pause
from .editor import Editor
from .editorial_style import EDITORIAL_PROFILES
from .narrative import KINDS
from .resources import Monitor, OwnedJob, terminate_owned_tree, worker_python
from .review_summary import describe_turn, read_review_summary
from .sfx import SFX_PREFERENCES
from .store import ACTIVE, DATA, DEFAULTS, ROOT, Store
from .viewer import Viewer


STATUS = {'ready': 'Lista', 'queued': 'En cola', 'running': 'Procesando', 'pausing': 'Pausando y liberando recursos',
          'paused': 'En pausa', 'stopping': 'Deteniendo', 'stopped': 'Detenida', 'done': 'Completada',
          'review': 'Requiere revisión', 'error': 'Error', 'pending': 'Pendiente', 'detecting': 'Detección y OCR',
          'ocr': 'OCR guardado', 'translating': 'Traduciendo', 'translated': 'Traducción preliminar',
          'revising': 'Revisando traducción', 'rendering': 'Reconstruyendo y componiendo', 'approved': 'Revisión confirmada'}
MODES = {'light': 'Ligero', 'balanced': 'Equilibrado', 'quality': 'Máxima calidad editorial automática', 'night': 'Nocturno'}
LANGUAGES = {'auto': 'Automático por región', 'ja': 'Japonés', 'en': 'Inglés', 'es': 'Español',
             'ko': 'Coreano', 'zh': 'Chino simplificado', 'zh-TR': 'Chino tradicional', 'fr': 'Francés',
             'pt': 'Portugués', 'it': 'Italiano', 'de': 'Alemán', 'ru': 'Ruso'}
IDENTIFIER = Qt.ItemDataRole.UserRole


def stylesheet(light=False):
    palette = dict(bg='#eef2f4', panel='#ffffff', input='#f3f6f8', text='#172032', quiet='#52617a', line='#d9e1e6',
                   accent='#096451', hover='#e1efeb', active='#e0f4ed', on_accent='#ffffff', warn='#905000') if light else dict(
                       bg='#0c1119', panel='#141b27', input='#192232', text='#e8eef8', quiet='#99a9bf', line='#273348',
                       accent='#72e6bf', hover='#1f3040', active='#1b373b', on_accent='#10332c', warn='#ffb86c')
    raw = '''
    QMainWindow, QDialog, QWidget { background: @bg; color: @text; font-family: "Segoe UI"; font-size: 13px; }
    QFrame#header, QWidget#rail, QWidget#inspector, QTabWidget::pane { background: @panel; }
    QFrame#header { border-bottom: 1px solid @line; }
    QWidget#rail QLabel, QWidget#inspector QLabel, QFrame#header QLabel { background: transparent; }
    QLabel#brand { font-weight: 700; font-size: 18px; }
    QLabel#title { font-weight: 650; font-size: 23px; }
    QLabel#section, QLabel#viewerLegend { font-weight: 650; color: @quiet; font-size: 11px; }
    QLabel#viewerLegend { background: @panel; padding: 8px 12px; }
    QLabel#muted { color: @quiet; }
    QLabel#warningText { color: @warn; }
    QPushButton, QToolButton { background: @input; border: 1px solid @line; border-radius: 5px; padding: 6px 10px; }
    QPushButton:hover, QToolButton:hover { background: @hover; }
    QPushButton[primary="true"] { background: @accent; color: @on_accent; font-weight: 700; border: 1px solid @accent; }
    QPushButton:disabled { color: @quiet; border-color: @line; background: @panel; }
    QComboBox, QSpinBox, QLineEdit, QTextEdit, QPlainTextEdit, QListWidget, QTreeWidget { background: @input; border: 1px solid @line; border-radius: 5px; padding: 4px; selection-background-color: @active; selection-color: @text; }
    QListWidget::item { padding: 6px 5px; border-radius: 3px; }
    QListWidget::item:selected { background: @active; color: @text; }
    QProgressBar { border: none; border-radius: 3px; background: @line; min-height: 5px; max-height: 5px; }
    QProgressBar::chunk { background: @accent; border-radius: 3px; }
    QSplitter::handle { background: @line; }
    QTabBar::tab { background: @panel; color: @quiet; padding: 8px 11px; border-bottom: 2px solid @line; }
    QTabBar::tab:selected { color: @text; border-bottom: 2px solid @accent; }
    QStatusBar { background: @panel; color: @quiet; }
    QScrollArea { border: 0px; }
    QToolTip { color: @text; background: @panel; border: 1px solid @line; }
    '''
    for name, value in palette.items():
        raw = raw.replace('@' + name, value)
    return raw


def configure_fonts(app):
    fonts = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    families = set(QFontDatabase.families())
    if 'Segoe UI' not in families:
        loaded = QFontDatabase.addApplicationFont(str(fonts / 'segoeui.ttf'))
        families.update(QFontDatabase.applicationFontFamilies(loaded))
    # Some Qt platforms enumerate only the primary Latin font. Use an installed
    # Japanese family for the OCR, evidence and memory panels in that case.
    if not families.intersection({'Yu Gothic', 'Yu Gothic UI', 'MS Gothic', 'Meiryo', 'Noto Sans CJK JP'}):
        for face in ('YuGothM.ttc', 'msgothic.ttc', 'meiryo.ttc'):
            if (fonts / face).is_file() and QFontDatabase.addApplicationFont(str(fonts / face)) >= 0:
                break
    if 'Segoe UI' in families:
        app.setFont(QFont('Segoe UI', 10))


def text_label(value='', name='muted'):
    item = QLabel(value)
    item.setObjectName(name)
    item.setTextFormat(Qt.TextFormat.PlainText)
    return item


def button(label, callback, primary=False):
    result = QPushButton(label)
    result.clicked.connect(callback)
    result.setProperty('primary', primary)
    return result


def combo(options):
    result = QComboBox()
    for code, name in options.items():
        result.addItem(name, code)
    return result


def set_combo(control, value):
    control.setCurrentIndex(max(0, control.findData(value)))


def elapsed_text(seconds):
    if not seconds:
        return '—'
    minutes, seconds = divmod(round(seconds), 60)
    if minutes >= 60:
        return f'{minutes // 60} h {minutes % 60:02d} min'
    return f'{minutes} min {seconds:02d} s' if minutes else f'{seconds} s'


def preview_image(image):
    image.thumbnail((3200, 3200))
    with io.BytesIO() as buffer:
        image.save(buffer, 'PNG', compress_level=1)
        return QImage.fromData(buffer.getvalue())


class Graph(QWidget):
    def __init__(self):
        super().__init__()
        self.samples = deque(maxlen=60)
        self.setMinimumHeight(120)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor('#101722'))
        for tick in range(1, 5):
            painter.setPen(QColor('#253246'))
            y = round(self.height() * tick / 5)
            painter.drawLine(0, y, self.width(), y)
        count = self.samples.maxlen - 1
        for key, color in (('cpu', '#73e4bf'), ('ram_percent', '#ecad72'), ('gpu', '#8eb1ff')):
            painter.setPen(QPen(QColor(color), 2))
            previous = None
            for index, sample in enumerate(self.samples, count + 1 - len(self.samples)):
                value = sample.get(key)
                if value is None:
                    previous = None
                    continue
                point = (round(self.width() * index / count), round((self.height() - 2) * (1 - min(100, value) / 100)))
                if previous is not None:
                    painter.drawLine(*previous, *point)
                previous = point


class Studio(QMainWindow):
    completed = Signal(object, object, object)

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.store.recover()
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert('MIKA_DATA_DIR', str(self.store.directory))
        self.worker_program, overrides = worker_python(windowed=True)
        for key, value in overrides.items():
            environment.insert(key, value)
        self.process.setProcessEnvironment(environment)
        self.process.setStandardOutputFile(QProcess.nullDevice())
        self.process.setStandardErrorFile(QProcess.nullDevice())
        self.process.finished.connect(self.process_finished)
        self.process.started.connect(self.process_started)
        self.process.errorOccurred.connect(self.process_error)
        self.owned_job = None
        self.worker_id = None
        self.worker_started = 0
        self.worker_interrupt = 0
        self.quit_after_worker = False
        self.closing = False
        settings = self.store.settings()
        self.queue_hold = settings.get('queue_hold', False)
        self.resume_after_hold = settings.get('queue_resume')
        self.auto_resume_enabled = bool(settings.get('auto_resume_resources', False))
        self.resource_wait = None
        self.manual_interrupt = None
        self.last_resource_retry = None
        self.resource_retries = 0
        self.composition_refresh = (None, 0)
        self.pressure_ticks = 0
        self.monitor = Monitor()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='mika')
        self.completed.connect(self.result)
        self.project_id = None
        self.page_number = None
        self.page_view = None
        self.page_signature = None
        self.preview_key = None
        self.loading_key = None
        self.original = self.translated = self.original_size = None
        self.preliminary = self.preliminary_key = None
        self.adjacent = self.adjacent_key = self.adjacent_loading = None
        self.panels = []
        self.editor_region = None
        self.thumbnail_cache = {}
        self.thumbnails_loading = False
        self.projects_signature = self.pages_signature = None
        self.chapter_signature = None
        self.setWindowTitle('Mika Translator · Manga Translation Studio')
        self.resize(1430, 900)
        self.setMinimumSize(900, 650)
        self.setAcceptDrops(True)
        self.build()
        app = QApplication.instance()
        configure_fonts(app)
        app.setStyleSheet(stylesheet(self.store.settings().get('light_theme', False)))
        self.tray = self.setup_tray()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(500)
        self.resources_timer = QTimer(self)
        self.resources_timer.timeout.connect(self.update_resources)
        self.resources_timer.start(self.store.settings().get('metrics_interval', 2000))
        self.tick()
        self.update_resources()

    def build(self):
        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        header = QFrame(objectName='header')
        head = QHBoxLayout(header)
        head.setContentsMargins(18, 10, 18, 10)
        head.addWidget(text_label('MIKA TRANSLATOR', 'brand'))
        head.addStretch()
        self.activity = text_label('Local · En espera')
        head.addWidget(self.activity)
        head.addSpacing(12)
        head.addWidget(button('Importar', self.import_dialog, True))
        head.addWidget(button('Carpeta', self.import_folder))
        self.export_button = button('Exportar', self.export_dialog)
        head.addWidget(self.export_button)
        self.tray_button = button('A la bandeja', lambda: self.hide() if self.tray else None)
        head.addWidget(self.tray_button)
        root.addWidget(header)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        rail = QWidget(objectName='rail')
        sidebar = QVBoxLayout(rail)
        sidebar.setContentsMargins(12, 13, 12, 12)
        sidebar.addWidget(text_label('BIBLIOTECA Y COLA', 'section'))
        self.library = QListWidget()
        self.library.setWordWrap(True)
        self.library.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.library.setMinimumWidth(140)
        self.library.currentItemChanged.connect(self.select_project)
        self.library.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.library.customContextMenuRequested.connect(self.queue_menu)
        sidebar.addWidget(self.library, 2)
        self.queue_button = button('Reanudar cola' if self.queue_hold else 'Pausar cola', self.toggle_queue)
        sidebar.addWidget(self.queue_button)
        self.clear_library_button = button('Vaciar biblioteca…', lambda: self.archive_action())
        sidebar.addWidget(self.clear_library_button)
        sidebar.addWidget(button('Obras archivadas…', self.archive_dialog))
        sidebar.addSpacing(8)
        self.pages_heading = text_label('PÁGINAS', 'section')
        sidebar.addWidget(self.pages_heading)
        self.chapter_picker = QComboBox()
        self.chapter_picker.setAccessibleName('Navegación por capítulos')
        self.chapter_picker.activated.connect(self.jump_chapter)
        self.chapter_picker.hide()
        sidebar.addWidget(self.chapter_picker)
        self.pages = QListWidget()
        self.pages.setIconSize(QSize(31, 42))
        self.pages.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.pages.currentItemChanged.connect(self.select_page)
        sidebar.addWidget(self.pages, 5)
        split.addWidget(rail)

        center = QWidget()
        middle = QVBoxLayout(center)
        middle.setContentsMargins(12, 11, 12, 11)
        self.title = text_label('Tu biblioteca', 'title')
        middle.addWidget(self.title)
        self.subline = text_label('Importa un PDF, imágenes o un archivo CBZ para empezar.')
        self.subline.setWordWrap(True)
        middle.addWidget(self.subline)
        self.composition_label = text_label()
        self.composition_label.setWordWrap(True)
        self.composition_label.hide()
        middle.addWidget(self.composition_label)
        controls = QHBoxLayout()
        self.start_button = button('Iniciar', self.start_job, True)
        self.pause_button = button('Pausar', lambda: self.request_interrupt('pausing'))
        self.stop_button = button('Detener', lambda: self.request_interrupt('stopping'))
        self.emergency_button = button('Liberar recursos', self.emergency)
        self.emergency_button.setToolTip('Interrumpe la unidad en curso y conserva los puntos de control guardados.')
        self.review_summary_button = button('Resumen de revisión', lambda: self.review_summary())
        self.review_summary_button.hide()
        for action in (self.start_button, self.pause_button, self.stop_button, self.emergency_button,
                       self.review_summary_button):
            controls.addWidget(action)
        controls.addStretch()
        middle.addLayout(controls)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        middle.addWidget(self.progress)
        navigation = QHBoxLayout()
        self.page_prev = button('‹', lambda: self.step(-1))
        self.page_next = button('›', lambda: self.step(1))
        self.page_text = button('Página —', self.jump)
        self.follow = QCheckBox('Seguir progreso')
        self.preliminary_button = button('Preliminar', self.build_preliminary)
        self.display_mode = combo({'comparison': 'Comparar', 'slider': 'Deslizador', 'original': 'Original',
                                   'translated': 'Traducción', 'regions': 'Regiones OCR', 'panels': 'Viñetas',
                                   'detections': 'Detecciones', 'masks': 'Máscaras y rotulación', 'background': 'Fondo reconstruido',
                                   'audit': 'Auditoría de página', 'spread': 'Doble página'})
        self.display_mode.currentIndexChanged.connect(self.show_page)
        for item in (self.page_prev, self.page_text, self.page_next, self.display_mode):
            navigation.addWidget(item)
        navigation.addStretch()
        self.profile = combo(MODES)
        self.profile.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.profile.setMinimumContentsLength(24)
        self.profile.currentTextChanged.connect(self.profile.setToolTip)
        self.profile.currentIndexChanged.connect(self.profile_changed)
        navigation.addWidget(self.profile)
        middle.addLayout(navigation)
        navigation = QHBoxLayout()
        navigation.addWidget(self.follow)
        navigation.addStretch()
        navigation.addWidget(self.preliminary_button)
        navigation.addWidget(button('−', lambda: self.viewer.zoom(1 / 1.2)))
        navigation.addWidget(button('+', lambda: self.viewer.zoom(1.2)))
        navigation.addWidget(button('Ajustar', lambda: self.viewer.fit()))
        navigation.addWidget(button('Ancho', lambda: self.viewer.fit(True)))
        middle.addLayout(navigation)
        self.viewer = Viewer()
        middle.addWidget(self.viewer, 1)
        split.addWidget(center)

        inspector = QWidget(objectName='inspector')
        inspect_layout = QVBoxLayout(inspector)
        inspect_layout.setContentsMargins(5, 8, 5, 5)
        self.tabs = QTabWidget()
        self.editor = Editor()
        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.editor)
        self.tabs.addTab(scroll, 'Edición')
        self.editor.selected.connect(self.region_changed)
        self.viewer.region_selected.connect(self.editor.select)
        self.editor.changed.connect(self.edit)
        self.editor.history.connect(self.edit_history)
        self.editor.term.connect(self.add_term)
        self.editor.retranslate_page.connect(self.retranslate_page)
        self.editor.recompose_page.connect(self.recompose_current)
        self.editor.approve.connect(self.approve_current)
        self.tabs.addTab(self.resource_panel(), 'Recursos')
        self.tabs.addTab(self.settings_panel(), 'Ajustes')
        inspect_layout.addWidget(self.tabs)
        split.addWidget(inspector)
        split.setSizes([220, 835, 355])
        split.setStretchFactor(1, 1)
        root.addWidget(split, 1)
        self.setCentralWidget(body)
        self.statusBar().showMessage('Procesamiento local')
        for key, callback in (('Ctrl+O', self.import_dialog), ('Ctrl+E', self.export_dialog),
                              ('PageUp', lambda: self.step(-1)), ('PageDown', lambda: self.step(1)),
                              ('F11', self.toggle_fullscreen), ('Ctrl+0', lambda: self.viewer.fit())):
            QShortcut(QKeySequence(key), self, activated=callback)

    def resource_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addWidget(text_label('USO DEL EQUIPO', 'section'))
        self.metrics_label = text_label()
        self.metrics_label.setWordWrap(True)
        layout.addWidget(self.metrics_label)
        self.graph = Graph()
        layout.addWidget(self.graph)
        self.graph_label = text_label('CPU / RAM / GPU')
        layout.addWidget(self.graph_label)
        self.graph_toggle = QCheckBox('Gráfica de los últimos dos minutos')
        self.graph_toggle.setChecked(self.store.settings().get('graphs', True))
        self.graph_toggle.toggled.connect(self.graphs_changed)
        layout.addWidget(self.graph_toggle)
        self.graphs_changed(self.graph_toggle.isChecked(), save=False)
        layout.addSpacing(12)
        layout.addWidget(text_label('HISTORIAL DE LA COLA', 'section'))
        self.history = QListWidget()
        layout.addWidget(self.history, 1)
        layout.addWidget(button('Diagnóstico del entorno', self.diagnostic_dialog))
        layout.addWidget(button('Limpiar temporales de render', self.clean_temporary))
        return panel

    def diagnostic_dialog(self):
        from PySide6.QtWidgets import QPlainTextEdit
        sample = self.monitor.sample()
        free_disk = shutil.disk_usage(self.store.directory).free / 1024**3
        gpu = 'No disponible'
        if self.monitor.gpu is not None:
            try:
                gpu = str(self.monitor.nvml.nvmlDeviceGetName(self.monitor.gpu))
            except self.monitor.nvml.NVMLError:
                pass
        lines = [f'Windows · {platform.release()} {platform.version()} · {platform.machine()}',
                 f'Python · {platform.python_version()}', f'GPU · {gpu}',
                 f"Memoria · {sample['ram_free']} / {sample['ram_total']} MiB disponibles", f'Disco · {free_disk:.1f} GiB libres',
                 f"GGUF principal · {'presente' if (ROOT / 'models' / 'Hy-MT3-1.8B-Q4_K_M.gguf').is_file() else 'pendiente'}",
                 f"Motor Vulkan · {'presente' if (ROOT / '.runtime' / 'llama-vulkan' / 'llama-server.exe').is_file() else 'pendiente'}",
                 f"PLaMo 3 Translate 2B · {'presente' if (ROOT / 'models' / 'plamo-3-translate-2b-Q4_K_M.gguf').is_file() else 'pendiente'}",
                 f"Qwen3.5 2B · {'presente' if (ROOT / 'models' / 'Qwen3.5-2B-Q4_K_M.gguf').is_file() else 'pendiente'}",
                 f"Qwen3.5 4B · {'presente' if (ROOT / 'models' / 'Qwen3.5-4B-Q4_K_M.gguf').is_file() else 'pendiente'}",
                 f"Proyector 2B · {'presente' if (ROOT / 'models' / 'Qwen3.5-2B-mmproj-F16.gguf').is_file() else 'pendiente'}",
                 f"Proyector 4B · {'presente' if (ROOT / 'models' / 'Qwen3.5-4B-mmproj-F16.gguf').is_file() else 'pendiente'}",
                 'Ejecuta DIAGNOSTICO.bat -VerifyModel para verificar los archivos instalados.']
        dialog = QDialog(self)
        dialog.setWindowTitle('Diagnóstico local')
        dialog.resize(540, 290)
        layout = QVBoxLayout(dialog)
        report = QPlainTextEdit('\n'.join(lines))
        report.setReadOnly(True)
        layout.addWidget(report)
        layout.addWidget(button('Cerrar', dialog.accept))
        dialog.exec()

    def clean_temporary(self):
        if self.worker_id:
            self.toast('Pausa el trabajo antes de limpiar los temporales.')
            return
        yes = QMessageBox.StandardButton.Yes
        choice = QMessageBox.question(self, 'Limpiar temporales', '¿Quitar archivos temporales de render de más de cinco minutos?',
                                      yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if choice == yes:
            self.toast(f'Temporales retirados · {self.store.cleanup_temporaries()}')

    def settings_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.source_language = combo(LANGUAGES)
        self.target_language = combo({'es': 'Español latinoamericano'} |
                                     {code: f'{label} (experimental)' for code, label in LANGUAGES.items() if code not in ('es', 'auto')})
        self.direction = combo({'rtl': 'Derecha a izquierda', 'ltr': 'Izquierda a derecha'})
        self.sfx_preference = combo(SFX_PREFERENCES)
        self.backend = combo({'auto': 'Automático', 'cpu': 'GGUF en CPU', 'vulkan': 'GGUF en Vulkan', 'marian': 'OPUS-MT ligero'})
        self.model = QLineEdit()
        self.ja_model = QLineEdit()
        self.model.setReadOnly(True)
        self.ja_model.setReadOnly(True)
        self.model.setPlaceholderText('Hy-MT3 1.8B Q4_K_M')
        self.ja_model.setPlaceholderText('Automático · PLaMo 3 o general')
        pick = QHBoxLayout()
        pick.addWidget(self.model, 1)
        pick.addWidget(button('…', self.choose_model))
        pick.addWidget(button('Restaurar', self.model.clear))
        pick_ja = QHBoxLayout()
        pick_ja.addWidget(self.ja_model, 1)
        pick_ja.addWidget(button('…', lambda: self.choose_model(self.ja_model)))
        pick_ja.addWidget(button('Restaurar', self.ja_model.clear))
        self.ram_reserve, self.vram_reserve, self.threads, self.context, self.interval = (QSpinBox() for _ in range(5))
        self.gpu_layers = QSpinBox()
        self.gpu_layers.setRange(-1, 200)
        self.gpu_layers.setSpecialValueText('Automático')
        self.gpu_layers.setToolTip('Limita las capas que el traductor carga en la GPU. Cero carga los pesos en CPU.')
        self.context_window = QSpinBox()
        self.context_window.setRange(0, 5)
        self.context_window.setSpecialValueText('Según el perfil')
        for item, minimum, maximum, suffix in ((self.ram_reserve, 0, 15000, ' MiB'), (self.vram_reserve, 0, 3900, ' MiB'),
                                               (self.threads, 0, 8, ''), (self.context, 0, 8192, ' tokens')):
            item.setRange(minimum, maximum)
            item.setSuffix(suffix)
            item.setSpecialValueText('Según el perfil')
        self.interval.setRange(1, 20)
        self.interval.setSuffix(' s')
        for name, item in (('Origen', self.source_language), ('Destino', self.target_language), ('Lectura', self.direction),
                           ('Motor', self.backend), ('Modelo GGUF', pick), ('Modelo japonés–español', pick_ja), ('Reserva RAM', self.ram_reserve),
                           ('Reserva VRAM', self.vram_reserve), ('Capas en GPU', self.gpu_layers),
                           ('Hilos', self.threads), ('Contexto', self.context),
                           ('Páginas vecinas', self.context_window), ('Efectos sonoros', self.sfx_preference), ('Muestreo', self.interval)):
            form.addRow(name, item)
        self.editorial_profile = combo(EDITORIAL_PROFILES)
        self.editorial_model = combo({'auto': 'Automático', '2B': 'Qwen3.5 2B', '4B': 'Qwen3.5 4B'})
        self.editorial_model.setToolTip('En automático se prioriza 2B para escenas y 4B para revisión. '
                                       'La visión requiere el proyector correspondiente y suficiente memoria libre.')
        form.addRow('Edición', self.editorial_profile)
        form.addRow('Modelo editorial', self.editorial_model)
        self.editorial_limits = {}
        for key, label, low, high in (
                ('scene_batch', 'Diálogos por grupo', 2, 8),
                ('editorial_retries', 'Segunda lectura semántica', 0, 1),
                ('recovery_budget', 'Recortes de recuperación', 0, 12),
                ('visual_budget', 'Consultas visuales por página', 0, 2),
                ('post_ocr_budget', 'Recortes de OCR final', 0, 12),
                ('supervision_retries', 'Recomposiciones locales', 0, 12)):
            self.editorial_limits[key] = control = QSpinBox()
            control.setRange(low, high)
            form.addRow(label, control)
        layout.addLayout(form)
        self.theme = QCheckBox('Tema claro')
        self.notifications = QCheckBox('Notificaciones locales')
        self.secondary_ocr = QCheckBox('Consultar OCR de Windows en recortes dudosos')
        self.editorial_enabled = QCheckBox('Análisis y revisión con IA local')
        self.editorial_enabled.setToolTip('Máxima calidad y nocturno, con traducción GGUF al español.')
        self.auto_resume_setting = QCheckBox('Reanudar automáticamente tras una pausa por recursos')
        self.auto_resume_setting.setToolTip('Reanuda en esta sesión cuando la memoria y la temperatura tienen margen estable.')
        layout.addWidget(self.theme)
        layout.addWidget(self.notifications)
        layout.addWidget(self.secondary_ocr)
        layout.addWidget(self.editorial_enabled)
        layout.addWidget(self.auto_resume_setting)
        self.category_checks = {}
        for key, name in (('translate_sfx', 'Traducir onomatopeyas'), ('translate_signs', 'Traducir carteles'),
                          ('translate_notes', 'Traducir notas'), ('translate_decorative', 'Traducir texto decorativo')):
            control = QCheckBox(name)
            control.setToolTip('Se aplica a regiones etiquetadas con este tipo.')
            self.category_checks[key] = control
            layout.addWidget(control)
        layout.addWidget(button('Aplicar ajustes', self.apply_settings, True))
        layout.addWidget(button('Modelos instalados…', self.model_dialog))
        layout.addWidget(button('Editar glosario de la obra', self.glossary_dialog))
        layout.addWidget(button('Personajes…', self.cast_dialog))
        layout.addWidget(button('Equivalencias de efectos…', self.sfx_dialog))
        layout.addWidget(button('Editar memoria narrativa', self.memory_dialog))
        help_text = text_label('Los cambios de motor y perfil se aplican antes de la siguiente traducción. El idioma y la lectura se usan para OCR pendiente.')
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        layout.addStretch()
        self.load_settings(self.store.settings())
        scroller = QScrollArea(widgetResizable=True)
        scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroller.setWidget(panel)
        return scroller

    def load_settings(self, options):
        for widget, name in ((self.source_language, 'source'), (self.target_language, 'target'),
                             (self.direction, 'direction'), (self.backend, 'backend')):
            set_combo(widget, options[name])
        set_combo(self.sfx_preference, options.get('sfx_preference', 'natural'))
        for widget, name in ((self.ram_reserve, 'memory_floor_mib'), (self.vram_reserve, 'vram_floor_mib'),
                             (self.threads, 'threads'), (self.context, 'context_tokens'), (self.context_window, 'window')):
            widget.setValue(options.get(name) or 0)
        self.model.setText(options.get('model_path') or '')
        self.ja_model.setText(options.get('ja_model_path') or '')
        layers = options.get('gpu_layers')
        self.gpu_layers.setValue(-1 if layers is None else layers)
        settings = self.store.settings()
        self.notifications.setChecked(settings.get('notifications', True))
        self.auto_resume_setting.setChecked(settings.get('auto_resume_resources', False))
        self.secondary_ocr.setChecked(options.get('secondary_ocr', False))
        self.editorial_enabled.setChecked(options.get('editorial_enabled', True))
        set_combo(self.editorial_profile, options.get('editorial_profile', 'natural'))
        set_combo(self.editorial_model, options.get('editorial_model', 'auto'))
        for key, control in self.editorial_limits.items():
            control.setValue(options.get(key, DEFAULTS[key]))
        for key, control in self.category_checks.items():
            control.setChecked(options.get(key, True))
        self.theme.setChecked(settings.get('light_theme', False))
        self.interval.setValue(settings.get('metrics_interval', 2000) // 1000)

    def choose_model(self, field=None):
        path, _ = QFileDialog.getOpenFileName(self, 'Modelo local GGUF', str(ROOT / 'models'), 'Modelo GGUF (*.gguf)')
        if path and 'mmproj' in Path(path).name.lower():
            self.toast('El proyector de visión se carga con su modelo Qwen.')
            return
        if path:
            (field if field is not None else self.model).setText(path)

    def model_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Modelos locales')
        dialog.resize(565, 330)
        layout = QVBoxLayout(dialog)
        layout.addWidget(text_label('MODELOS GGUF', 'section'))
        listing = QListWidget()
        location = ROOT / 'models'
        for path in sorted(location.glob('*.gguf')):
            if 'mmproj' in path.name.lower():
                continue
            label = (' · análisis de escena' if path.name.startswith('Qwen3.5-2B') else
                     ' · revisión bilingüe' if path.name.startswith('Qwen3.5-4B') else '')
            if label and (location / (path.name.split('-Q4')[0] + '-mmproj-F16.gguf')).is_file():
                label += ' y visión'
            item = QListWidgetItem(f'{path.name} · {path.stat().st_size / (1024**2):,.0f} MiB{label}')
            item.setData(IDENTIFIER, str(path))
            listing.addItem(item)
        listing.setCurrentRow(0)
        layout.addWidget(listing)
        label = text_label('Los modelos OPUS-MT de inglés y japonés se seleccionan con el motor ligero.')
        label.setWordWrap(True)
        layout.addWidget(label)
        controls = QHBoxLayout()

        def use_selected():
            item = listing.currentItem()
            if item:
                self.model.setText(item.data(IDENTIFIER))
                if self.backend.currentData() == 'marian':
                    set_combo(self.backend, 'auto')
                dialog.accept()
        controls.addWidget(button('Elegir para traducción', use_selected, True))
        controls.addWidget(button('Cerrar', dialog.reject))
        layout.addLayout(controls)
        dialog.exec()

    def apply_settings(self):
        result = {'source': self.source_language.currentData(), 'target': self.target_language.currentData(),
                  'direction': self.direction.currentData(), 'backend': self.backend.currentData(), 'model_path': self.model.text(),
                  'ja_model_path': self.ja_model.text(),
                  'gpu_layers': self.gpu_layers.value() if self.gpu_layers.value() >= 0 else None,
                  'sfx_preference': self.sfx_preference.currentData(),
                  'secondary_ocr': self.secondary_ocr.isChecked(),
                  'editorial_enabled': self.editorial_enabled.isChecked(),
                  'editorial_model': self.editorial_model.currentData(),
                  'editorial_profile': self.editorial_profile.currentData(),
                  **{key: control.value() for key, control in self.editorial_limits.items()},
                  **{key: control.isChecked() for key, control in self.category_checks.items()}}
        limits = (('memory_floor_mib', self.ram_reserve), ('vram_floor_mib', self.vram_reserve),
                  ('threads', self.threads), ('context_tokens', self.context), ('window', self.context_window))
        for name, widget in limits:
            result[name] = widget.value() or None
        count = 0
        if self.project_id:
            _, count = self.store.options(self.project_id, result)
        else:
            self.store.configure(result)
        self.auto_resume_enabled = self.auto_resume_setting.isChecked()
        if self.resource_wait is not None:
            self.resource_wait.safe_since, self.resource_wait.samples = None, 0
        preferences = {'light_theme': self.theme.isChecked(), 'notifications': self.notifications.isChecked(),
                       'metrics_interval': self.interval.value() * 1000, 'auto_resume_resources': self.auto_resume_enabled}
        self.store.configure(preferences)
        self.resources_timer.setInterval(preferences['metrics_interval'])
        QApplication.instance().setStyleSheet(stylesheet(preferences['light_theme']))
        self.toast(f'Ajustes guardados. {count} regiones pendientes de actualizar.' if count else 'Ajustes guardados.')

    def graphs_changed(self, enabled, save=True):
        self.graph.setVisible(enabled)
        self.graph_label.setVisible(enabled)
        if save:
            self.store.configure({'graphs': enabled})

    def setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_button.setVisible(False)
            return None
        icon = QPixmap(48, 48)
        icon.fill(QColor('#152335'))
        painter = QPainter(icon)
        painter.setPen(QColor('#72e6bf'))
        font = painter.font()
        font.setPixelSize(25)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(icon.rect(), Qt.AlignmentFlag.AlignCenter, 'M')
        painter.end()
        logo = QIcon(icon)
        self.setWindowIcon(logo)
        tray = QSystemTrayIcon(logo, self)
        tray.setToolTip('Mika Translator')
        tray.activated.connect(lambda reason: self.raise_window() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        menu = QMenu(self)
        menu.addAction('Abrir Mika Translator', self.raise_window)
        menu.addAction('Pausar cola', self.toggle_queue)
        menu.addAction('Salir', self.close)
        tray.setContextMenu(menu)
        tray.show()
        return tray

    def raise_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def toast(self, message, notify=False):
        self.statusBar().showMessage(message, 8000)
        if notify and self.tray and self.store.settings().get('notifications', True):
            self.tray.showMessage('Mika Translator', message)

    def submit(self, key, task, callback):
        future = self.executor.submit(task)

        def done(result):
            try:
                value = result.result()
            except Exception as exc:
                value = exc
            if not self.closing:
                self.completed.emit(callback, key, value)
        future.add_done_callback(done)

    def result(self, handler, key, value):
        if not self.closing:
            handler(key, value)

    @staticmethod
    def permitted_drag(event):
        return event.mimeData().hasUrls() and all(url.isLocalFile() for url in event.mimeData().urls())

    def dragEnterEvent(self, event):
        if self.permitted_drag(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.permitted_drag(event):
            self.import_paths([url.toLocalFile() for url in event.mimeData().urls()])
            event.acceptProposedAction()

    def import_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Importar obras', '', 'Obras e imágenes (*.pdf *.cbz *.zip *.png *.jpg *.jpeg *.webp *.tiff *.tif *.bmp);;Todos (*.*)')
        if paths:
            self.import_paths(paths, ask_range=len(paths) == 1)

    def import_folder(self):
        folder = QFileDialog.getExistingDirectory(self, 'Importar carpeta de imágenes')
        if folder:
            self.import_paths([folder], ask_range=True)

    def import_paths(self, paths, ask_range=False):
        def inspect():
            from .imaging import inspect_source
            valid, errors = [], 0
            for path in paths:
                try:
                    source = Path(path)
                    valid.append((source, inspect_source(source)))
                except Exception:
                    errors += 1
            return valid, errors
        self.toast('Leyendo las obras seleccionadas…')
        self.submit(ask_range, inspect, self.show_import)

    def show_import(self, ask_range, result):
        if isinstance(result, Exception):
            self.toast('No se pudo leer la selección.')
            return
        valid, errors = result
        if not valid:
            self.toast('La selección no contiene obras compatibles que se puedan leer.')
            return
        if ask_range and len(valid) == 1:
            path, refs = valid[0]
            if len(refs) > 1:
                value, accepted = QInputDialog.getText(self, 'Seleccionar páginas', f'{len(refs)} páginas disponibles. Indica un rango o páginas separadas por comas.', text=f'1-{len(refs)}')
                if not accepted:
                    return
                try:
                    indices = set()
                    for segment in value.split(','):
                        start, separator, end = segment.strip().partition('-')
                        first, last = int(start), int(end) if separator else int(start)
                        if not 1 <= first <= last <= len(refs):
                            raise ValueError()
                        indices.update(range(first, last + 1))
                    valid = [(path, [refs[number - 1] for number in sorted(indices)])]
                except ValueError:
                    self.toast('El rango de páginas es inválido.')
                    return
        def save():
            result, failed = [], errors
            for path, pages in valid:
                try:
                    result.append(self.store.add(path, pages))
                except (OSError, ValueError):
                    failed += 1
            return result, failed
        self.submit(None, save, self.import_done)

    def import_done(self, key, result):
        if isinstance(result, Exception):
            self.toast('No se pudo registrar la importación.')
            return
        saved, errors = result
        if not saved:
            self.toast('No se pudieron registrar las obras seleccionadas.')
            return
        added = sum(new for _, new in saved)
        self.refresh_projects(saved[-1][0])
        self.tick()
        self.toast(f'{added} importadas · {len(saved) - added} duplicadas · {errors} con error')

    def refresh_projects(self, chosen=None):
        projects = self.store.projects()
        signature = [(p['id'], p['status'], p['completed'], p['total'], p['priority']) for p in projects]
        if signature != self.projects_signature or chosen:
            selected = chosen or self.project_id
            self.projects_signature = signature
            self.library.blockSignals(True)
            self.library.clear()
            row = 0
            for index, project in enumerate(projects):
                item = QListWidgetItem(f"{project['title']}\n{STATUS[project['status']]} · {project['completed']}/{project['total']}")
                item.setData(IDENTIFIER, project['id'])
                self.library.addItem(item)
                if project['id'] == selected:
                    row = index
            self.library.setCurrentRow(row)
            self.library.blockSignals(False)
            item = self.library.currentItem()
            if (item.data(IDENTIFIER) if item else None) != self.project_id:
                self.select_project(item)
        return projects

    def select_project(self, item, previous=None):
        self.project_id = item.data(IDENTIFIER) if item else None
        self.page_number = None
        self.page_signature = None
        self.pages_signature = None
        self.chapter_signature = None
        self.original = self.translated = self.original_size = None
        self.adjacent = self.adjacent_key = self.adjacent_loading = None
        self.panels = []
        self.editor_region = None
        self.preview_key = self.loading_key = None
        self.preliminary = self.preliminary_key = None
        if self.project_id:
            project = self.store.project(self.project_id)
            self.load_settings(project['options'])
            self.editor.set_characters(project['options'].get('characters', []))
            self.profile.blockSignals(True)
            set_combo(self.profile, project['options']['mode'])
            self.profile.blockSignals(False)
        else:
            self.editor.set_characters([])
        self.refresh_pages()

    def refresh_pages(self):
        pages = self.store.pages(self.project_id) if self.project_id else []
        chapter_signature = [(page['chapter'], page['ref']) for page in pages]
        if chapter_signature != self.chapter_signature:
            self.chapter_signature = chapter_signature
            self.chapter_picker.clear()
            self.chapter_picker.addItem('Ir a un capítulo…', None)
            previous = None
            for number, (name, ref) in enumerate(chapter_signature, 1):
                chapter = name or Path(ref).parent.name
                if chapter != previous and chapter:
                    self.chapter_picker.addItem(f'{chapter} · p. {number}', number)
                previous = chapter
            self.chapter_picker.setVisible(self.chapter_picker.count() > 1)
        signature = [(page['number'], page['phase'], page['revision'], page['translated_image']) for page in pages]
        if signature != self.pages_signature:
            row = (self.page_number or 1) - 1
            if self.follow.isChecked() and self.project_id == self.worker_id:
                current = next((i for i, page in enumerate(pages) if page['phase'] in ('translating', 'revising', 'rendering')), None)
                if current is not None:
                    row = current
            self.pages_signature = signature
            self.pages.blockSignals(True)
            self.pages.clear()
            for page in pages:
                text = f"{page['number']:02d}  {STATUS[page['phase']]}"
                item = QListWidgetItem(text)
                item.setData(IDENTIFIER, page['number'])
                icon = self.thumbnail_cache.get((self.project_id, page['number']))
                if icon:
                    item.setIcon(icon)
                self.pages.addItem(item)
            self.pages.setCurrentRow(row)
            self.pages.blockSignals(False)
            self.select_page(self.pages.currentItem())
        return pages

    def select_page(self, item, previous=None):
        number = item.data(IDENTIFIER) if item else None
        if number != self.page_number:
            self.original = self.translated = self.original_size = None
            self.panels = []
            self.preliminary = self.preliminary_key = None
            self.editor_region = None
            self.viewer.left.auto_fit = self.viewer.right.auto_fit = True
        self.page_number = number
        self.page_text.setText(f'Página {number}' if number else 'Página —')
        self.refresh_preview()

    def refresh_preview(self):
        if not self.project_id or not self.page_number:
            self.page_view = None
            self.editor.set_page(None, [], [], None)
            self.editor.approve_button.hide()
            self.editor.recompose_button.setEnabled(False)
            self.show_page()
            return
        page = self.store.page(self.project_id, self.page_number)
        self.page_view = page
        self.editor.approve_button.setVisible(page['phase'] == 'review' and bool(page['translated_image']))
        self.editor.recompose_button.setEnabled(page['phase'] in ('done', 'review') and bool(page['translated_image']))
        preview_changed = self.preliminary_key and self.preliminary_key != (self.project_id, self.page_number, page['revision'])
        if preview_changed or page['phase'] in ('done', 'review'):
            self.preliminary = self.preliminary_key = None
        chapter = page['chapter'] or Path(page['ref']).parent.name
        self.pages_heading.setText(f'PÁGINAS · {chapter}' if chapter else 'PÁGINAS')
        sig = (self.project_id, self.page_number, page['revision'], page['regions'], page['warnings'], page.get('diagnostics'))
        if sig != self.page_signature:
            self.page_signature = sig
            focused = QApplication.focusWidget()
            typing = isinstance(focused, (QTextEdit, QLineEdit, QSpinBox, QComboBox)) and self.editor.isAncestorOf(focused)
            if not typing or self.editor.page_key != sig[:2]:
                self.editor.set_page(sig[:2], page['regions'], page['warnings'], self.original_size)
                self.show_page()
        key = (self.project_id, self.page_number, page['translated_image'])
        if key == self.preview_key or key == self.loading_key:
            return
        self.loading_key = key
        project = self.store.project(self.project_id)
        source = Path(project['source'])
        reading_order = project['options']['direction']
        native_scan = project['options'].get('native_scan', False)
        previous_original = self.original if self.preview_key and key[:2] == self.preview_key[:2] else None
        original_size = self.original_size
        current_panels = self.panels

        def decode():
            from PIL import Image
            from .imaging import detect_panels, load_page
            if previous_original is None:
                original = load_page(source, page['ref'], native_scan=native_scan)
                size = original.size
                panels = detect_panels(original, reading_order)
                original = preview_image(original)
            else:
                original, size = previous_original, original_size
                panels = current_panels
            translated = None
            if page['translated_image']:
                with Image.open(page['translated_image']) as image:
                    translated = preview_image(image.convert('RGB'))
            return original, translated, size, panels
        self.submit(key, decode, self.preview_done)

    def preview_done(self, key, result):
        if key != self.loading_key:
            return
        self.loading_key = None
        self.preview_key = key
        if isinstance(result, Exception):
            self.toast('No se pudo abrir la página seleccionada.')
            self.show_page()
            return
        self.original, self.translated, self.original_size, self.panels = result
        icon = QIcon(QPixmap.fromImage(self.original.scaled(31, 42, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))
        if len(self.thumbnail_cache) >= 160:
            self.thumbnail_cache.pop(next(iter(self.thumbnail_cache)))
        self.thumbnail_cache[key[:2]] = icon
        if self.pages.currentItem():
            self.pages.currentItem().setIcon(icon)
        self.editor.size = self.original_size
        self.show_page()

    def schedule_thumbnails(self, pages):
        if self.thumbnails_loading or not self.project_id or not self.pages.isVisible() or not pages:
            return
        top = self.pages.indexAt(QPoint(8, 6)).row()
        start = max(0, top)
        count = max(4, min(16, self.pages.viewport().height() // 35 + 2))
        identifier = self.project_id
        needed = [page for page in pages[start:start+count] if (identifier, page['number']) not in self.thumbnail_cache][:5]
        if not needed:
            return
        self.thumbnails_loading = True
        source = Path(self.store.project(identifier)['source'])

        def load_thumbnails():
            from .imaging import make_thumbnail
            images = []
            for page in needed:
                try:
                    with make_thumbnail(source, page['ref']) as image:
                        images.append((page['number'], preview_image(image)))
                except (OSError, RuntimeError, ValueError):
                    images.append((page['number'], None))
            return images
        self.submit(identifier, load_thumbnails, self.thumbnails_done)

    def thumbnails_done(self, identifier, result):
        self.thumbnails_loading = False
        if isinstance(result, Exception):
            return
        for number, image in result:
            while len(self.thumbnail_cache) >= 160:
                self.thumbnail_cache.pop(next(iter(self.thumbnail_cache)))
            icon = QIcon(QPixmap.fromImage(image)) if image else QIcon()
            self.thumbnail_cache[identifier, number] = icon
            if identifier == self.project_id and number <= self.pages.count():
                self.pages.item(number - 1).setIcon(icon)

    def show_page(self):
        page = self.page_view or {}
        mode = self.display_mode.currentData()
        image = self.preliminary if self.preliminary is not None else self.translated
        if mode == 'background':
            image = self.background_preview(page)
        rtl = False
        if mode == 'spread' and self.project_id:
            rtl = self.store.project(self.project_id)['options']['direction'] == 'rtl'
            self.load_adjacent()
        regions = self.panels if mode == 'panels' else page.get('regions', [])
        diagnostics = page.get('diagnostics', {})
        if mode == 'detections':
            entries = diagnostics.get('detection', {}).get('detections', ())
            regions = [{**entry, 'id': None, 'tooltip': ' · '.join(str(entry.get(key, '')) for key in
                                                                  ('source', 'status', 'text', 'reason') if entry.get(key)),
                        'color': '#ffbc80' if entry.get('source') != 'principal' else '#65dcee'}
                       for entry in entries if entry.get('box')]
        elif mode == 'audit':
            regions = [{**entry, 'id': entry.get('region_id'), 'tooltip': entry['message'], 'color': '#ffaf71'}
                       for entry in diagnostics.get('audit', ()) if entry.get('box')]
        elif mode == 'masks':
            regions = []
            for entry in diagnostics.get('render', ()):
                if entry.get('mask_box'):
                    label = 'Máscara de glifos' + (' · MI-GAN' if entry.get('neural_repair') else '')
                    for polygon in entry.get('mask_polygons') or [None]:
                        regions.append({'id': entry.get('region_id'), 'box': entry['mask_box'], 'polygon': polygon,
                                        'color': '#ffbd7f', 'tooltip': label})
                if entry.get('text_box'):
                    regions.append({'id': entry.get('region_id'), 'box': entry['text_box'], 'color': '#7ceccc',
                                    'tooltip': 'Rotulación'})
        self.viewer.show_pages(self.original, image, self.original_size, regions,
                               mode, self.editor_region, page.get('phase') not in ('done', 'review'), self.adjacent, rtl)
        self.set_region_crop()

    def background_preview(self, page):
        if not self.project_id or not page.get('translated_image'):
            return None
        key = (self.project_id, page['number'], page['revision'], page['translated_image'])
        if key == getattr(self, 'background_key', None):
            return self.background_image
        if key == getattr(self, 'background_loading', None):
            return None
        self.background_loading = key
        project = self.store.project(self.project_id)
        data_dir = self.store.directory
        basic = bool(self.worker_id) or self.monitor.sample()['ram_free'] < 3000

        def decode():
            from .imaging import load_page, render_page
            from .repair_cache import RepairCache
            from .worker import excluded
            options = project['options']
            layers = [region | {'skip': region.get('skip') or region.get('sfx_hold') or excluded(region, options)}
                      for region in page['regions']]
            if basic:
                layers = [region | {'repair_complex': False, 'complex_repair': False} for region in layers]
            with load_page(Path(project['source']), page['ref'], native_scan=options.get('native_scan', False)) as original:
                background, _ = render_page(original, layers, target_language=options['target'], background_only=True,
                                            repair_cache=RepairCache(data_dir / 'reparaciones'))
                with background:
                    return preview_image(background)

        self.submit(key, decode, self.background_ready)
        return None

    def background_ready(self, key, result):
        if key != getattr(self, 'background_loading', None):
            return
        self.background_loading = None
        self.background_key = key
        self.background_image = None if isinstance(result, Exception) else result
        if isinstance(result, Exception):
            self.toast('No se pudo componer la vista de fondo.')
        if self.display_mode.currentData() == 'background':
            self.show_page()

    def build_preliminary(self):
        page = self.page_view
        if not page or not self.project_id:
            return
        key = (self.project_id, page['number'], page['revision'])
        project = self.store.project(self.project_id)
        source = Path(project['source'])
        native_scan = project['options'].get('native_scan', False)
        target_language = project['options']['target']
        self.preliminary_key = key

        def render():
            from .imaging import load_page, render_page
            from .worker import excluded
            layers = [region | {'repair_complex': False, 'complex_repair': False,
                                'skip': region.get('skip') or region.get('sfx_hold') or excluded(region, project['options'])}
                      for region in page['regions']]
            with load_page(source, page['ref'], native_scan=native_scan) as image:
                translated, _ = render_page(image, layers, target_language=target_language)
                with translated:
                    return preview_image(translated)
        self.submit(key, render, self.preliminary_done)

    def preliminary_done(self, key, result):
        if key == self.preliminary_key:
            if isinstance(result, Exception):
                self.toast('No se pudo componer la vista preliminar.')
                return
            self.preliminary = result
            set_combo(self.display_mode, 'comparison')
            self.show_page()

    def set_region_crop(self):
        if not self.original or not self.original_size or not self.page_view or not self.editor_region:
            self.editor.show_crop(None)
            return
        selected = next((region for region in self.page_view['regions'] if region['id'] == self.editor_region), None)
        if not selected:
            self.editor.show_crop(None)
            return
        x0, y0, x1, y1 = selected['box']
        sx = self.original.width() / self.original_size[0]
        sy = self.original.height() / self.original_size[1]
        crop = self.original.copy(round(x0*sx), round(y0*sy), max(1, round((x1-x0)*sx)), max(1, round((y1-y0)*sy)))
        self.editor.show_crop(crop)

    def load_adjacent(self):
        if not self.page_number or self.page_number >= self.pages.count():
            self.adjacent = self.adjacent_key = self.adjacent_loading = None
            return
        page = self.store.page(self.project_id, self.page_number + 1)
        key = (self.project_id, page['number'], page['translated_image'])
        if key == self.adjacent_key or key == self.adjacent_loading:
            return
        self.adjacent = None
        self.adjacent_loading = key
        project = self.store.project(self.project_id)
        source = Path(project['source'])
        native_scan = project['options'].get('native_scan', False)

        def decode():
            from PIL import Image
            from .imaging import load_page
            if page['translated_image']:
                with Image.open(page['translated_image']) as image:
                    rgb = image.convert('RGB')
            else:
                rgb = load_page(source, page['ref'], native_scan=native_scan)
            size = rgb.size
            return preview_image(rgb), size
        self.submit(key, decode, self.adjacent_done)

    def adjacent_done(self, key, result):
        if self.adjacent_loading == key:
            self.adjacent_key, self.adjacent_loading = key, None
            self.adjacent = result if not isinstance(result, Exception) else None
            self.show_page()

    def region_changed(self, identifier):
        self.editor_region = identifier
        if self.display_mode.currentData() == 'regions':
            self.show_page()
        else:
            self.set_region_crop()

    def step(self, amount):
        self.follow.setChecked(False)
        stride = 2 if self.display_mode.currentData() == 'spread' else 1
        row = min(self.pages.count() - 1, self.pages.currentRow() + amount * stride) if amount > 0 else max(0, self.pages.currentRow() + amount * stride)
        if 0 <= row < self.pages.count():
            self.pages.setCurrentRow(row)

    def jump(self):
        if self.pages.count():
            number, ok = QInputDialog.getInt(self, 'Ir a una página', 'Número de página', self.page_number or 1, 1, self.pages.count())
            if ok:
                self.follow.setChecked(False)
                self.pages.setCurrentRow(number - 1)

    def jump_chapter(self):
        page = self.chapter_picker.currentData()
        if page:
            self.follow.setChecked(False)
            self.pages.setCurrentRow(page - 1)
            self.chapter_picker.setCurrentIndex(0)

    def edit(self, regions, phase):
        if self.page_view and self.project_id:
            if not self.store.edit_regions(self.project_id, self.page_number, regions, phase=phase,
                                           expected_revision=self.page_view['revision'], baseline=self.editor.regions):
                self.toast('La página se actualizó. Revisa los cambios y vuelve a guardar.')
                self.refresh_preview()
                return
            self.after_edit()

    def after_edit(self):
        identifier, number = self.project_id, self.page_number
        if identifier != self.worker_id:
            state = self.store.project(identifier)['status']
            if state in ('paused', 'stopped') and self.worker_id is None and self.store.page(identifier, number)['phase'] == 'translated':
                def recompose():
                    from .worker import Work
                    work = Work(self.store, identifier)
                    work.validate_source()
                    work.render(self.store.page(identifier, number))
                self.submit(None, recompose, self.recompose_done)
            else:
                self.store.status(identifier, 'queued', ('ready', 'done', 'review', 'error'))
        self.page_signature = None
        self.refresh_pages()
        self.tick()
        self.toast('Cambios guardados.')

    def recompose_done(self, key, result):
        if isinstance(result, Exception):
            self.toast('La edición se guardó. Reanuda para actualizar la imagen.')
        self.tick()

    def edit_history(self, redo):
        if self.page_number and self.store.undo(self.project_id, self.page_number, redo):
            self.after_edit()

    def retranslate_page(self):
        if self.page_view:
            if self.store.edit_regions(self.project_id, self.page_number, self.page_view['regions'], phase='ocr',
                                       clear_auto=True, expected_revision=self.page_view['revision']):
                self.after_edit()

    def recompose_current(self):
        if self.project_id and self.page_view:
            if self.store.request_render(self.project_id, self.page_number, self.page_view['revision']):
                self.after_edit()

    def approve_current(self):
        if self.project_id and self.page_view and self.store.approve_page(self.project_id, self.page_number, self.page_view['revision']):
            self.toast('Revisión confirmada. Las advertencias quedan en el historial de la página.')
            self.tick()

    def add_term(self, original, translation):
        if self.project_id:
            self.store.remember(self.project_id, original, translation, self.page_number)
            self.toast('Glosario actualizado.')

    def glossary_dialog(self):
        if not self.project_id:
            self.toast('Selecciona una obra para editar su glosario.')
            return
        from PySide6.QtWidgets import QTextEdit
        dialog = QDialog(self)
        dialog.setWindowTitle('Glosario de la obra')
        dialog.resize(540, 370)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel('Escribe un término y su traducción por línea, separados por =.'))
        editor = QTextEdit()
        previous = self.store.glossary(self.project_id)
        editor.setPlainText('\n'.join(f'{term} = {translation}' for term, translation in previous.items()))
        layout.addWidget(editor)
        decide = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        decide.accepted.connect(dialog.accept)
        decide.rejected.connect(dialog.reject)
        layout.addWidget(decide)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            entries = {}
            for line in editor.toPlainText().splitlines():
                term, separator, translation = line.partition('=')
                if separator and term.strip() and translation.strip():
                    entries[term.strip()] = translation.strip()
            for term in previous.keys() - entries.keys():
                self.store.remember(self.project_id, term, '')
            for term, value in entries.items():
                self.add_term(term, value)

    def cast_dialog(self):
        if not self.project_id:
            self.toast('Selecciona una obra para editar sus personajes.')
            return
        from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem
        from .characters import GENDERS, TITLES

        identifier = self.project_id
        dialog = QDialog(self)
        dialog.setWindowTitle('Personajes de la obra')
        dialog.resize(980, 460)
        layout = QVBoxLayout(dialog)
        hint = text_label('Separa las grafías por comas. Para conservar un nombre o una lectura específica, escribe pares como 光=Hikaru o 光=ひかる.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        table = QTableWidget(0, 6)
        table.setHorizontalHeaderLabels(('Identidad', 'Grafías originales', 'Formas de salida', 'Lecturas', 'Género', 'Tratamiento'))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(table)

        def add_row(record=None):
            record = record or {'name': '', 'aliases': [], 'gender': '', 'address': ''}
            row = table.rowCount()
            table.insertRow(row)
            identity = QTableWidgetItem(record['name'])
            identity.setData(IDENTIFIER, record.get('id'))
            table.setItem(row, 0, identity)
            table.setItem(row, 1, QTableWidgetItem(', '.join(record['aliases'])))
            for col, key in ((2, 'forms'), (3, 'readings')):
                table.setItem(row, col, QTableWidgetItem(', '.join(f'{form}={value}' for form, value in record.get(key, {}).items())))
            gender = combo(GENDERS)
            title = combo({value: value.capitalize() if value else 'Usar el nombre' for value in TITLES})
            set_combo(gender, record['gender'])
            set_combo(title, record['address'])
            table.setCellWidget(row, 4, gender)
            table.setCellWidget(row, 5, title)

        for record in self.store.project(identifier)['options'].get('characters', []):
            add_row(record)
        if not table.rowCount():
            add_row()
        actions = QHBoxLayout()
        actions.addWidget(button('Añadir personaje', lambda: add_row()))
        actions.addWidget(button('Quitar fila', lambda: table.removeRow(table.currentRow()) if table.currentRow() >= 0 else None))
        actions.addWidget(button('Ver apariciones', lambda: self.cast_appearances_dialog(identifier)))
        actions.addStretch()
        layout.addLayout(actions)
        error = text_label('', 'warningText')
        layout.addWidget(error)
        dialog_buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        dialog_buttons.rejected.connect(dialog.reject)

        def save():
            try:
                data = [{'name': table.item(row, 0).text(), 'id': table.item(row, 0).data(IDENTIFIER),
                         'aliases': table.item(row, 1).text().split(','), 'forms': self.parse_pairs(table.item(row, 2).text()),
                         'readings': self.parse_pairs(table.item(row, 3).text()),
                         'gender': table.cellWidget(row, 4).currentData(), 'address': table.cellWidget(row, 5).currentData()}
                        for row in range(table.rowCount())]
                pages, count = self.store.confirm_cast(identifier, data)
                self.editor.set_characters(self.store.project(identifier)['options'].get('characters', []))
                dialog.accept()
                self.tick()
                self.toast(f'{count} apariciones en {pages} páginas quedaron pendientes de retraducción.' if count
                           else 'Fichas de personajes guardadas.')
            except ValueError as issue:
                error.setText(str(issue))

        dialog_buttons.accepted.connect(save)
        layout.addWidget(dialog_buttons)
        dialog.exec()

    @staticmethod
    def parse_pairs(text, separator=','):
        pairs = {}
        for entry in text.split(separator):
            if not entry.strip():
                continue
            key, equals, value = entry.partition('=')
            key, value = key.strip(), value.strip()
            if not (equals and key and value) or key in pairs:
                raise ValueError('Usa una equivalencia original=resultado por entrada. Cada original debe ser único.')
            pairs[key] = value
        return pairs

    def cast_appearances_dialog(self, identifier):
        dialog = QDialog(self)
        dialog.setWindowTitle('Apariciones de personajes')
        dialog.resize(650, 440)
        layout = QVBoxLayout(dialog)
        lines = [f"P. {item['page']} · {item.get('source', '')} → {item.get('display', '')}\n{item.get('evidence', '')}"
                 for item in self.store.name_appearances(identifier)]
        text = QPlainTextEdit('\n\n'.join(lines) if lines else 'Aún no hay apariciones analizadas.')
        text.setReadOnly(True)
        layout.addWidget(text)
        layout.addWidget(button('Cerrar', dialog.accept))
        dialog.exec()

    def sfx_dialog(self):
        if not self.project_id:
            self.toast('Selecciona una obra para editar sus efectos.')
            return
        project_id = self.project_id
        dialog = QDialog(self)
        dialog.setWindowTitle('Equivalencias de efectos')
        dialog.resize(540, 360)
        layout = QVBoxLayout(dialog)
        hint = text_label('Escribe una equivalencia confirmada por línea, como バタン = ¡PAM!')
        layout.addWidget(hint)
        existing = self.store.project(project_id)['options'].get('sfx_overrides', {})
        editor = QPlainTextEdit('\n'.join(f'{key} = {value}' for key, value in existing.items()))
        layout.addWidget(editor)
        error = text_label('', 'warningText')
        layout.addWidget(error)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        actions.rejected.connect(dialog.reject)
        layout.addWidget(actions)

        def save():
            try:
                overrides = self.parse_pairs(editor.toPlainText(), '\n')
                _, count = self.store.options(project_id, {'sfx_overrides': overrides})
                dialog.accept()
                self.tick()
                self.toast(f'{count} efectos pendientes de actualizar.' if count else 'Equivalencias guardadas.')
            except ValueError as exc:
                error.setText(str(exc))

        actions.accepted.connect(save)
        dialog.exec()

    def memory_dialog(self):
        if not self.project_id:
            self.toast('Selecciona una obra para editar su memoria narrativa.')
            return
        from PySide6.QtWidgets import QTextEdit
        identifier = self.project_id
        dialog = QDialog(self)
        dialog.setWindowTitle('Memoria narrativa')
        dialog.resize(720, 560)
        layout = QVBoxLayout(dialog)
        hint = text_label('Una nota por línea con el formato tipo | página | región | descripción. Usa ? antes del tipo para guardar una duda.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addWidget(text_label(', '.join(KINDS)))
        error = text_label('', 'warningText')
        notes = QTextEdit()
        previous = self.store.narrative_notes(identifier)
        notes.setPlaceholderText('personaje | 2 | | Akira lleva la llave y evita hablar de la estación.')
        notes.setPlainText('\n'.join(f"{'' if item['confirmed'] else '?'}{item['kind']} | {item['first_page'] or ''} | {item['region_id'] or ''} | {item['description']}" for item in previous))
        layout.addWidget(notes)
        through = self.page_number or len(self.store.pages(identifier))
        extracts = self.store.page_memory(identifier, through)
        scenes = self.store.scene_history(identifier, through + 1)
        if scenes:
            layout.addWidget(text_label('ESCENAS · HIPÓTESIS DEL MODELO Y CITAS ORIGINALES', 'section'))
            scene_list = QPlainTextEdit()
            scene_list.setReadOnly(True)
            entries = []
            for scene in scenes:
                entries.append(f"P. {scene['pages'][0]} · {scene.get('model', 'Local')}")
                for key, label in [('event', 'Suceso'), ('relationship', 'Relación'), ('reference', 'Referencia')]:
                    if quote := scene.get('inferences', {}).get(key):
                        entries.append(f'  {label} · {quote}')
                for line in scene['lines'].values():
                    entries.append(f"  {line['id']} · {describe_turn(line)} · {line['source']}")
            scene_list.setPlainText('\n'.join(entries))
            layout.addWidget(scene_list)
        summary = QListWidget()
        summary.setMaximumHeight(100)
        for item in extracts[:5]:
            for cue in item['observations']:
                summary.addItem(f"P. {item['page']} · {cue['kind']} · {cue['evidence']}")
            if item['excerpts']:
                summary.addItem(f"P. {item['page']} · {' / '.join(item['excerpts'])}")
        if summary.count():
            layout.addWidget(text_label('REFERENCIAS GUARDADAS', 'section'))
            layout.addWidget(summary)
        layout.addWidget(error)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        actions.rejected.connect(dialog.reject)

        def save_notes():
            entries = []
            maximum = len(self.store.pages(identifier))
            for index, line in enumerate(notes.toPlainText().splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    kind, raw_page, region, description = (piece.strip() for piece in line.split('|', 3))
                    page = int(raw_page) if raw_page else None
                    confirmed = not kind.startswith('?') and kind != 'duda'
                    kind = kind.removeprefix('?').casefold()
                    if kind not in KINDS or not description or (page is not None and not 1 <= page <= maximum):
                        raise ValueError()
                except ValueError:
                    error.setText(f'Revisa el tipo, la página o la descripción de la línea {index}.')
                    return
                entries.append((kind, description, page, region or None, confirmed))
            self.store.replace_notes(identifier, entries)
            dialog.accept()

        actions.accepted.connect(save_notes)
        layout.addWidget(actions)
        dialog.exec()

    def profile_changed(self):
        settings = {'mode': self.profile.currentData()}
        if self.project_id:
            self.store.options(self.project_id, settings)
            self.toast('El perfil se aplicará antes de la siguiente traducción.')
        else:
            self.store.configure(settings)

    def review_summary(self, identifier=None):
        identifier = identifier or self.project_id
        if identifier:
            self.submit(identifier, lambda: read_review_summary(self.store, identifier), self.show_review_summary)

    def show_review_summary(self, identifier, groups):
        if isinstance(groups, Exception):
            self.toast('No se pudo abrir el resumen de revisión.')
            return
        try:
            project = self.store.project(identifier)
        except ValueError:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Resumen de revisión · {project['title']}")
        dialog.resize(670, 450)
        layout = QVBoxLayout(dialog)
        pages = {number for group in groups for number, _ in group['pages']}
        total = len(pages)
        status = f'{total} páginas con incidencias' if total != 1 else '1 página con incidencias'
        layout.addWidget(text_label(status if groups else 'No hay páginas pendientes de revisión.'))
        if project['status'] == 'error' and project['message']:
            warning = text_label(project['message'], 'warningText')
            warning.setWordWrap(True)
            layout.addWidget(warning)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        actions.rejected.connect(dialog.reject)
        selected = []
        if groups:
            tree = QTreeWidget()
            tree.setObjectName('reviewSummaryTree')
            tree.setHeaderLabels(('Causa o página', 'Avisos'))
            tree.header().setStretchLastSection(False)
            tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            tree.setAccessibleName('Incidencias agrupadas por causa')
            for group in groups:
                count = sum(len(warnings) for _, warnings in group['pages'])
                section = QTreeWidgetItem(tree, [group['label'], str(count)])
                for number, warnings in group['pages']:
                    entry = QTreeWidgetItem(section, [f'Página {number}', str(len(warnings))])
                    entry.setData(0, IDENTIFIER, (number, warnings))
            tree.topLevelItem(0).setExpanded(True)
            layout.addWidget(tree, 1)
            details = QPlainTextEdit(readOnly=True)
            details.setAccessibleName('Detalle de los avisos de la página')
            details.setMaximumHeight(125)
            layout.addWidget(details)
            visit = actions.addButton('Ir a la página', QDialogButtonBox.ButtonRole.ActionRole)
            visit.setEnabled(False)

            def refresh_detail():
                item = tree.currentItem()
                location = item.data(0, IDENTIFIER) if item is not None else None
                visit.setEnabled(location is not None)
                details.setPlainText('\n'.join(location[1]) if location is not None else '')

            def navigate():
                item = tree.currentItem()
                location = item.data(0, IDENTIFIER) if item is not None else None
                if location is not None:
                    selected.append(location[0])
                    dialog.accept()

            tree.currentItemChanged.connect(refresh_detail)
            tree.itemActivated.connect(lambda item, column: navigate())
            visit.clicked.connect(navigate)
        layout.addWidget(actions)
        dialog.exec()
        if selected:
            self.refresh_projects(identifier)
            if self.project_id == identifier:
                self.follow.setChecked(False)
                self.pages.setCurrentRow(selected[0] - 1)

    def queue_menu(self, position):
        item = self.library.itemAt(position)
        if not item:
            return
        identifier = item.data(IDENTIFIER)
        menu = QMenu(self)
        menu.addAction('Poner en cola', lambda: self.queue_job(identifier))
        menu.addAction('Dar prioridad', lambda: self.store.rank(identifier, True))
        menu.addAction('Enviar al final', lambda: self.store.rank(identifier, False))
        menu.addAction('Quitar de la cola', lambda: self.store.status(identifier, 'ready', ('queued',)))
        if self.store.project(identifier)['status'] in ('review', 'error'):
            menu.addAction('Resumen de revisión…', lambda: self.review_summary(identifier))
        menu.addSeparator()
        menu.addAction('Traducir desde cero…', lambda: self.archive_action(identifier, restart=True))
        menu.addAction('Quitar de la biblioteca…', lambda: self.archive_action(identifier))
        menu.exec(self.library.mapToGlobal(position))

    def archive_action(self, identifier=None, *, restart=False):
        if self.worker_id and (not identifier or identifier == self.worker_id):
            self.toast('Detén el trabajo activo antes de archivar la obra.')
            return
        if restart:
            title = 'Traducir desde cero'
            prompt = ('¿Archivar el intento actual y crear una traducción nueva? Mika volverá a leer las páginas '
                      'originales. Las fichas de personajes y los ajustes pasan al intento nuevo.')
        elif identifier:
            title = 'Quitar de la biblioteca'
            prompt = '¿Archivar esta obra y quitarla de la biblioteca y de la cola? Podrás recuperarla desde Obras archivadas.'
        else:
            title = 'Vaciar biblioteca'
            prompt = '¿Archivar todas las obras y vaciar la biblioteca y la cola? Podrás recuperarlas desde Obras archivadas.'
        yes = QMessageBox.StandardButton.Yes
        if QMessageBox.question(self, title, prompt, yes | QMessageBox.StandardButton.Cancel,
                                QMessageBox.StandardButton.Cancel) != yes:
            return
        try:
            result = self.store.archive(identifier, restart=restart)
        except (OSError, ValueError) as error:
            self.toast(str(error))
            return
        if identifier is None or self.resume_after_hold == identifier:
            self.resume_after_hold = None
            self.store.configure({'queue_resume': None})
        if self.resource_wait is not None and identifier in (None, self.resource_wait.project):
            self.resource_wait = None
        self.refresh_projects(result if restart else None)
        self.tick()
        self.toast('La obra quedó lista para traducir desde cero.' if restart else 'Biblioteca actualizada. Las obras archivadas se pueden recuperar.')

    def archive_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Obras archivadas')
        dialog.resize(510, 330)
        layout = QVBoxLayout(dialog)
        listing = QListWidget()
        for entry in self.store.archives():
            date = time.strftime('%d/%m/%Y %H:%M', time.localtime(entry['archived']))
            item = QListWidgetItem(f"{entry['title']} · {date}")
            item.setData(IDENTIFIER, entry['id'])
            listing.addItem(item)
        if listing.count():
            listing.setCurrentRow(0)
        else:
            layout.addWidget(text_label('Aún no hay obras archivadas.'))
        layout.addWidget(listing)

        def restore():
            selected = listing.currentItem()
            if not selected:
                return
            identifier = selected.data(IDENTIFIER)
            try:
                if self.store.restore_archive(identifier):
                    self.refresh_projects(identifier)
                    self.tick()
                    self.toast('Obra recuperada.')
                    dialog.accept()
            except (OSError, ValueError) as error:
                QMessageBox.information(dialog, 'Recuperar obra', str(error))

        def delete():
            selected = listing.currentItem()
            if not selected:
                return
            yes = QMessageBox.StandardButton.Yes
            if QMessageBox.question(dialog, 'Eliminar definitivamente',
                                    '¿Eliminar esta copia archivada, sus correcciones y sus imágenes internas? Esta acción no se puede deshacer.',
                                    yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) != yes:
                return
            try:
                if self.store.delete_archive(selected.data(IDENTIFIER)):
                    listing.takeItem(listing.currentRow())
                    action.setEnabled(listing.count() > 0)
                    purge.setEnabled(listing.count() > 0)
            except (OSError, ValueError) as error:
                QMessageBox.information(dialog, 'Eliminar obra archivada', str(error))

        action = button('Recuperar obra', restore, True)
        action.setEnabled(listing.count() > 0)
        layout.addWidget(action)
        purge = button('Eliminar definitivamente…', delete)
        purge.setEnabled(listing.count() > 0)
        layout.addWidget(purge)
        layout.addWidget(button('Cerrar', dialog.reject))
        dialog.exec()

    def queue_job(self, identifier):
        existing = self.store.project(identifier)
        if existing['status'] == 'error':
            self.store.retry_errors(identifier)
        self.store.status(identifier, 'queued', ('ready', 'paused', 'stopped', 'error'))
        self.tick()

    def start_job(self):
        if self.project_id:
            project = self.store.project(self.project_id)
            if project['status'] == 'error':
                self.store.retry_errors(self.project_id)
            if project['status'] == 'queued' or self.store.status(self.project_id, 'queued', ('ready', 'paused', 'stopped', 'error')):
                self.set_queue_hold(False)
                self.tick()

    def toggle_queue(self):
        if self.queue_hold:
            self.set_queue_hold(False)
        else:
            self.resume_after_hold = self.worker_id
            self.set_queue_hold(True)
            if self.worker_id:
                self.request_interrupt('pausing', self.worker_id)
        self.tick()

    def set_queue_hold(self, hold):
        if not hold:
            self.resource_wait = None
        self.queue_hold = hold
        self.queue_button.setText('Reanudar cola' if hold else 'Pausar cola')
        resume = self.resume_after_hold
        if not hold and resume and self.worker_id != resume:
            self.store.status(resume, 'queued', ('paused',))
            self.resume_after_hold = None
        self.store.configure({'queue_hold': hold, 'queue_resume': self.resume_after_hold})

    def request_interrupt(self, action, identifier=None):
        identifier = identifier or self.project_id
        if identifier and identifier == self.worker_id:
            self.manual_interrupt = identifier
        pending_resume = self.resource_wait is not None and identifier == self.resource_wait.project
        if pending_resume:
            self.resource_wait = None
        if identifier and self.store.status(identifier, action, ('running',)):
            self.worker_interrupt = time.monotonic()
        elif identifier:
            allowed = ('queued', 'paused') if pending_resume else ('queued',)
            message = 'Pausa solicitada.' if action == 'pausing' else ''
            self.store.status(identifier, 'paused' if action == 'pausing' else 'stopped', allowed, message)
        self.tick()

    def emergency(self):
        if not self.worker_id:
            return
        self.manual_interrupt = self.worker_id
        self.resource_wait = None
        self.resume_after_hold = None
        self.set_queue_hold(True)
        self.store.status(self.worker_id, 'stopping', ('running', 'pausing', 'queued'))
        self.terminate_worker()

    def process_started(self):
        try:
            self.owned_job = OwnedJob(self.process.processId())
        except OSError:
            self.owned_job = None

    def terminate_worker(self):
        terminate_owned_tree(self.process.processId())
        if self.owned_job is not None:
            self.owned_job.close()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()

    def process_finished(self, exit_code, exit_status):
        if self.owned_job is not None:
            self.owned_job.close()
            self.owned_job = None
        identifier, self.worker_id = self.worker_id, None
        manual = self.manual_interrupt == identifier
        self.manual_interrupt = None
        self.worker_interrupt = 0
        if identifier:
            project = self.store.project(identifier)
            if project['status'] in ACTIVE or project['status'] == 'queued':
                target = {'pausing': 'paused', 'stopping': 'stopped'}.get(project['status'], 'error')
                note = project['message'] if target == 'paused' else ''
                fallback = 'Último punto de control conservado.' if target != 'error' else 'El proceso se cerró inesperadamente.'
                self.store.status(identifier, target, (project['status'],), note or fallback)
            result = self.store.project(identifier)
            state = result['status']
            if state == 'paused' and not manual and not self.quit_after_worker:
                self.observe_resource_pause(result)
            notices = {'done': 'Obra completada.', 'review': 'Hay páginas pendientes en el resumen de revisión.',
                       'paused': 'Procesamiento en pausa. Recursos liberados.', 'stopped': 'Procesamiento detenido. Recursos liberados.',
                       'error': 'Una obra necesita atención. Consulta el resumen de revisión.'}
            if self.resume_after_hold == identifier and not self.queue_hold and not self.quit_after_worker:
                self.set_queue_hold(False)
            if state in notices:
                notice = notices[state]
                if state in ('done', 'review') and not self.store.next_job():
                    notice = f'La cola terminó. {notice}'
                self.toast(notice, notify=True)
        if self.quit_after_worker:
            self.close()
        else:
            self.tick()

    def observe_resource_pause(self, project):
        message = project['message']
        identifier = project['id']
        page = self.store.next_page(identifier)
        retries = self.resource_retries if self.last_resource_retry == (identifier, page) else 0
        limits = limits_for_pause(message, project['options'], retries)
        if limits is None and not any(metric in message.casefold() for metric in ('ram libre', 'ram disponible', 'vram disponible')):
            return
        self.resume_after_hold = None
        self.set_queue_hold(True)
        wait = min(300, 30 * 2 ** min(4, retries - 1)) if retries else 0
        self.resource_wait = ResourceWait(identifier, page, limits, time.monotonic() + wait) if limits and page is not None else None

    def resume_when_safe(self, data, now=None):
        wait = self.resource_wait
        if (wait is None or not self.auto_resume_enabled or self.worker_id or not self.queue_hold
                or self.quit_after_worker or self.process.state() != QProcess.ProcessState.NotRunning):
            return
        now = time.monotonic() if now is None else now
        if not wait.ready(data, now):
            return
        if self.store.status(wait.project, 'queued', ('paused',)):
            checkpoint = wait.project, wait.page
            self.resource_retries = self.resource_retries + 1 if self.last_resource_retry == checkpoint else 1
            self.last_resource_retry = checkpoint
            self.set_queue_hold(False)
            self.toast('El margen de recursos se estabilizó. La obra volvió a la cola.', notify=True)
            self.tick()
        else:
            self.resource_wait = None

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.process_finished(1, QProcess.ExitStatus.CrashExit)

    def start_next(self):
        if self.worker_id or self.queue_hold or self.quit_after_worker or self.process.state() != QProcess.ProcessState.NotRunning:
            return
        identifier = self.store.next_job()
        if identifier:
            self.worker_id, self.worker_started = identifier, time.monotonic()
            self.process.start(self.worker_program, ['-m', 'app.worker', identifier])

    def update_composition_label(self):
        if not self.project_id:
            self.composition_label.hide()
            return
        now = time.monotonic()
        identifier, previous = self.composition_refresh
        if identifier != self.project_id or now - previous >= 2:
            counts = self.store.composition_counts(self.project_id) | self.store.editorial_progress(self.project_id)
            self.composition_refresh = self.project_id, now
            self.composition_label.setText('Páginas · {recognized} con OCR · {translated_pages} con traducción · '
                                           '{composing} en composición · {supervised} supervisadas · '
                                           '{exceptions} con excepciones\nRegiones · {detected} detectadas · '
                                           '{translated} traducidas · {composed} compuestas · {recovered} recuperadas · '
                                           '{preserved} conservadas'.format(**counts))
        self.composition_label.show()

    def tick(self):
        if self.worker_interrupt and time.monotonic() - self.worker_interrupt >= 22 and self.worker_id:
            self.worker_interrupt = 0
            self.terminate_worker()
        projects = self.refresh_projects()
        pages = self.refresh_pages()
        self.refresh_preview()
        project = next((item for item in projects if item['id'] == self.project_id), None)
        status = project['status'] if project else None
        self.start_button.setEnabled(status in ('ready', 'queued', 'paused', 'stopped', 'error'))
        self.start_button.setText({'paused': 'Reanudar', 'error': 'Reintentar', 'queued': 'Activar cola'}.get(status, 'Iniciar'))
        waiting = self.resource_wait is not None and self.resource_wait.project == self.project_id and status == 'paused'
        self.pause_button.setEnabled(status in ('running', 'queued') or waiting and self.auto_resume_enabled)
        self.stop_button.setEnabled(status in ('running', 'queued') or waiting)
        self.emergency_button.setEnabled(bool(self.worker_id))
        self.review_summary_button.setVisible(bool(project and (project['warnings'] or project['errors'] or status == 'error')))
        self.export_button.setEnabled(bool(project and project['completed']))
        self.clear_library_button.setEnabled(bool(projects) and not self.worker_id)
        page = self.page_view or {}
        self.preliminary_button.setEnabled(bool(page.get('phase') not in ('done', 'review')
                                                and any(region.get('translation') for region in page.get('regions', ()))))
        active = next((item for item in projects if item['id'] == self.worker_id), None)
        self.activity.setText('Local · ' + (STATUS[active['status']] if active else 'En espera'))
        if project:
            self.title.setText(project['title'])
            self.progress.setRange(0, project['total'])
            self.progress.setValue(project['completed'])
            pct = round(100 * project['completed'] / project['total'])
            running = max(0, time.monotonic() - self.worker_started) if self.worker_id == self.project_id else 0
            elapsed = project['seconds'] + (running if status in ACTIVE else 0)
            pending = project['total'] - project['completed'] - project['errors']
            measurements = [p['elapsed'] for p in pages if p['phase'] in ('done', 'review') and p['elapsed'] > 0]
            estimate = median(measurements[-8:]) * pending if len(measurements) >= 3 and status in ACTIVE else 0
            extra = f' · Restante aprox. {elapsed_text(estimate)}' if estimate else ''
            warnings = f" · {project['warnings']} para revisar" if project['warnings'] else ''
            options = self.store.project(self.project_id)['options']
            origin = LANGUAGES.get(options['source'], options['source'].upper())
            target = LANGUAGES.get(options['target'], options['target'].upper())
            route = f'{origin} → {target}'
            speed = f" · {project['completed'] * 60 / elapsed:.1f} pág./min" if elapsed > 0 and project['completed'] else ''
            current = next((p for p in pages if p['phase'] in ('detecting', 'translating', 'revising', 'rendering')), None)
            phase = f" · Pág. {current['number']} · {STATUS[current['phase']]}" if current and status in ACTIVE else ''
            validated = project['completed'] - project['warnings']
            errors = f" · {project['errors']} con error" if project['errors'] else ''
            recovery = ' · Reanudación automática en espera' if waiting and self.auto_resume_enabled else ''
            self.subline.setText(f"{STATUS[status]} · {pct}% · Procesadas {project['completed']}/{project['total']} · "
                                 f"Validadas {validated} · Pendientes {pending}{warnings}{errors}\n"
                                 f"{route} · {MODES[options['mode']]}{phase} · {elapsed_text(elapsed)}{speed}{extra}\n"
                                 f"{project['message']}{recovery}".strip())
        else:
            self.title.setText('Tu biblioteca')
            self.subline.setText('Importa un PDF, imágenes o un archivo CBZ para empezar.')
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.page_prev.setEnabled(bool(self.page_number and self.page_number > 1))
        self.page_next.setEnabled(bool(self.page_number and self.page_number < len(pages)))
        self.update_composition_label()
        self.schedule_thumbnails(pages)
        self.start_next()

    def update_resources(self):
        data = self.monitor.sample()
        gpu = f"{data['gpu']}%" if data['gpu'] is not None else 'No disponible'
        temp = f"{data['gpu_temperature']} °C" if data['gpu_temperature'] is not None else 'No disponible'
        vram = (f"{data['vram_total'] - data['vram_free']:,} / {data['vram_total']:,} MiB"
                if data['vram_total'] is not None and data['vram_free'] is not None else 'No disponible')
        disk = 'No disponible'
        if data.get('disk_activity_unit') == 'B/s':
            disk = f"{data['disk_activity'] / (1024**2):.1f} MiB/s"
        elif data.get('disk_activity_unit') == '%':
            disk = f"{data['disk_activity']:.0f}% activo"
        self.metrics_label.setText(f"CPU total / Mika    {data['cpu']:.0f}% / {data['cpu_app']:.0f}%\n"
                                   f"RAM libre / total    {data['ram_free']:,} / {data['ram_total']:,} MiB\n"
                                   f"RAM de Mika (RSS)    {data['ram_app']:,} MiB\nGPU    {gpu}\nVRAM usada / total    {vram}\n"
                                   f"Temperatura GPU    {temp}\nTemperatura CPU    No disponible\nDisco    {disk}")
        high = (data['ram_free'] < 1800 or (data['gpu_temperature'] or 0) >= 87)
        if high and self.worker_id:
            self.pressure_ticks += 1
            causes = [f"{data['ram_free']} MiB de RAM libre"] if data['ram_free'] < 1800 else []
            if (data['gpu_temperature'] or 0) >= 87:
                causes.append(f"GPU a {data['gpu_temperature']} °C")
            note = f"Pausa automática por presión de recursos · {', '.join(causes)}."
            if self.pressure_ticks >= 2 and self.store.status(self.worker_id, 'pausing', ('running',), note):
                self.resume_after_hold = None
                self.set_queue_hold(True)
                self.worker_interrupt = time.monotonic() - 16
                self.toast('Pausa automática por presión de recursos.', notify=True)
        elif data['ram_free'] >= 2150 and (data['gpu_temperature'] or 0) <= 82:
            self.pressure_ticks = 0
        self.resume_when_safe(data)
        if self.graph_toggle.isChecked():
            self.graph.samples.append(data)
            self.graph.update()
            self.graph_toggle.setText(f'Gráfica · hasta {self.graph.samples.maxlen * self.resources_timer.interval() // 1000} s')
        if self.tabs.currentIndex() == 1:
            self.history.clear()
            for item in self.store.events():
                when = time.strftime('%d/%m %H:%M', time.localtime(item['created']))
                self.history.addItem(f"{when}  {STATUS.get(item['kind'], item['kind'])}")

    def export_dialog(self):
        if not self.project_id:
            return
        options = {'PDF': 'pdf', 'Carpeta PNG': 'png', 'Carpeta JPG': 'jpg', 'ZIP': 'zip', 'CBZ': 'cbz',
                   'Textos y coordenadas JSON': 'json', 'Traducciones CSV': 'csv', 'Glosario CSV': 'glossary',
                   'Advertencias TXT': 'review'}
        choice, ok = QInputDialog.getItem(self, 'Exportar páginas terminadas', 'Formato', list(options), editable=False)
        if not ok:
            return
        format = options[choice]
        quality = 94
        if format in ('pdf', 'jpg'):
            quality, ok = QInputDialog.getInt(self, 'Compresión de imágenes', 'Calidad JPG', quality, 50, 100)
            if not ok:
                return
        project = self.store.project(self.project_id)
        with_review = True
        if format not in ('review', 'glossary') and any(page['phase'] == 'review' for page in self.store.pages(self.project_id)):
            yes = QMessageBox.StandardButton.Yes
            no = QMessageBox.StandardButton.No
            cancel = QMessageBox.StandardButton.Cancel
            choice_warn = QMessageBox.question(
                self, 'Exportación',
                '¿Incluir también las páginas con avisos? Así se conservan todas las páginas disponibles.',
                yes | no | cancel, yes,
            )
            if choice_warn == cancel:
                return
            with_review = choice_warn == yes
        title = f"{project['title']}-traducido"
        if format in ('png', 'jpg'):
            folder = QFileDialog.getExistingDirectory(self, 'Ubicación de la carpeta exportada')
            path = str(Path(folder) / title) if folder else ''
        else:
            suffix = {'glossary': 'csv', 'review': 'txt'}.get(format, format)
            path, _ = QFileDialog.getSaveFileName(self, 'Guardar traducción', f'{title}.{suffix}', f'{choice} (*.{suffix})')
        if not path:
            return
        from .exporting import export
        identifier = self.project_id
        self.submit(None, lambda: export(self.store, identifier, path, format, quality, with_review), self.export_done)

    def export_done(self, key, result):
        if isinstance(result, Exception):
            message = str(result) if isinstance(result, ValueError) else f'No se pudo completar la exportación ({type(result).__name__}).'
            self.toast(message)
        else:
            self.toast(f'{result} páginas exportadas.')

    def closeEvent(self, event):
        if self.worker_id:
            self.quit_after_worker = True
            self.request_interrupt('pausing', self.worker_id)
            event.ignore()
            return
        self.timer.stop()
        self.resources_timer.stop()
        self.closing = True
        if self.tray:
            self.tray.hide()
        self.executor.shutdown(wait=False, cancel_futures=True)
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName('Mika Translator')
    DATA.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(DATA / 'studio.lock'))
    if not lock.tryLock(100):
        QMessageBox.information(None, 'Mika Translator', 'La aplicación ya está abierta. Revisa la bandeja del sistema.')
        return 1
    window = Studio(Store())
    window.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
