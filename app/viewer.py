from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QGraphicsItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget


class Canvas(QGraphicsView):
    region_selected = Signal(str)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setBackgroundBrush(QColor('#10141c'))
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.auto_fit = True
        self.clip = None

    def display(self, image, exact_size, regions=(), selected=None):
        scene = self.scene()
        keep = self.transform()
        center = self.mapToScene(self.viewport().rect().center())
        scene.clear()
        self.clip = None
        if image is None:
            scene.setSceneRect(0, 0, 0, 0)
            return
        pixmap = QPixmap.fromImage(image)
        scene.addPixmap(pixmap)
        scene.setSceneRect(0, 0, pixmap.width(), pixmap.height())
        sx, sy = pixmap.width() / exact_size[0], pixmap.height() / exact_size[1]
        for region in regions:
            x, y, x1, y1 = region['box']
            active = bool(selected and selected == region['id'])
            pen = QPen(QColor('#ffb567' if active else region.get('color', '#51e6bd')), 3 if active else 2)
            pen.setCosmetic(True)
            polygon = region.get('polygon')
            if polygon:
                item = scene.addPolygon(QPolygonF([QPointF(px * sx, py * sy) for px, py in polygon]), pen)
            else:
                item = scene.addRect(x * sx, y * sy, (x1 - x) * sx, (y1 - y) * sy, pen)
            item.setData(0, region['id'])
            if region.get('tooltip'):
                item.setToolTip(region['tooltip'])
        if self.auto_fit:
            self.fit()
        else:
            self.setTransform(keep)
            self.centerOn(center)

    def split_translation(self, image, ratio):
        if image is None or self.sceneRect().isEmpty():
            return
        rect = self.sceneRect()
        self.clip = QGraphicsRectItem()
        self.clip.setPen(QPen(Qt.PenStyle.NoPen))
        self.clip.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape)
        self.scene().addItem(self.clip)
        item = self.scene().addPixmap(QPixmap.fromImage(image))
        item.setParentItem(self.clip)
        item.setScale(rect.width() / image.width())
        self.set_split(ratio)

    def set_split(self, ratio):
        if self.clip is not None:
            rect = self.sceneRect()
            self.clip.setRect(QRectF(0, 0, rect.width() * ratio, rect.height()))

    def fit(self, width=False):
        rect = self.sceneRect()
        if rect.isEmpty():
            return
        self.auto_fit = not width
        self.resetTransform()
        if width:
            scale = max(0.05, (self.viewport().width() - 12) / rect.width())
            self.scale(scale, scale)
            self.centerOn(rect.center().x(), 0)
        else:
            self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    def zoom(self, ratio):
        if self.sceneRect().isEmpty():
            return
        proposed = self.transform().m11() * ratio
        if 0.025 <= proposed <= 12:
            self.auto_fit = False
            self.scale(ratio, ratio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.auto_fit:
            self.fit()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.2 if event.angleDelta().y() > 0 else 1 / 1.2)
            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event):
        for item in self.items(event.position().toPoint()):
            if item.data(0):
                self.region_selected.emit(item.data(0))
                break
        super().mousePressEvent(event)


class Viewer(QWidget):
    region_selected = Signal(str)

    def __init__(self):
        super().__init__()
        self.left = Canvas()
        self.right = Canvas()
        self.left.region_selected.connect(self.region_selected)
        self.right.region_selected.connect(self.region_selected)
        self.left_title = QLabel()
        self.right_title = QLabel()
        self.left_title.setObjectName('viewerLegend')
        self.right_title.setObjectName('viewerLegend')
        self.left_frame = self.panel(self.left, self.left_title)
        self.right_frame = self.panel(self.right, self.right_title)
        self.split_slider = QSlider(Qt.Orientation.Horizontal)
        self.split_slider.setRange(0, 100)
        self.split_slider.setValue(50)
        self.split_slider.setAccessibleName('Proporción de traducción en la comparación')
        self.split_slider.valueChanged.connect(lambda value: self.left.set_split(value / 100))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.left_frame, 1)
        layout.addWidget(self.right_frame, 1)
        outer.addLayout(layout, 1)
        outer.addWidget(self.split_slider)
        self.show_pages(None, None, None, [], 'comparison')

    @staticmethod
    def panel(canvas, label):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(label)
        layout.addWidget(canvas, 1)
        return panel

    def show_pages(self, original, translated, size, regions, mode, selected=None, provisional=False, adjacent=None, rtl=False):
        self.right_frame.setVisible(mode in ('comparison', 'spread'))
        self.split_slider.setVisible(mode == 'slider' and translated is not None)
        left_is_translation = mode in ('translated', 'audit', 'masks')
        self.left_title.setText('TRADUCCIÓN' if left_is_translation else 'ORIGINAL')
        self.right_title.setText('TRADUCCIÓN PRELIMINAR' if provisional else 'TRADUCCIÓN' if translated else 'TRADUCCIÓN PENDIENTE')
        primary = translated if mode in ('translated', 'background') or left_is_translation and translated is not None else original
        if mode == 'spread':
            primary = translated if translated is not None else original
            next_image, next_size = adjacent or (None, None)
            left, right = ((next_image, next_size), (primary, size)) if rtl else ((primary, size), (next_image, next_size))
            self.left_title.setText('PÁGINA SIGUIENTE' if rtl else 'PÁGINA ACTUAL')
            self.right_title.setText('PÁGINA ACTUAL' if rtl else 'PÁGINA SIGUIENTE')
            self.left.display(*left)
            self.right.display(*right)
        else:
            if mode == 'slider' and translated is not None:
                self.left_title.setText('DESLIZA PARA COMPARAR')
            if mode == 'panels':
                self.left_title.setText('VIÑETAS DETECTADAS' if regions else 'SIN VIÑETAS DETECTADAS')
            if mode == 'background':
                self.left_title.setText('FONDO SIN ROTULACIÓN' if translated is not None else 'FONDO PENDIENTE')
            diagnostics = {'detections': 'DETECCIONES · CIAN PRINCIPAL, NARANJA COMPLEMENTARIA',
                           'masks': 'MÁSCARAS Y ROTULACIÓN', 'audit': 'AUDITORÍA DE PÁGINA'}
            if mode in diagnostics:
                self.left_title.setText(diagnostics[mode] if regions else 'SIN ANOTACIONES GUARDADAS')
            self.left.display(primary, size, regions if mode in ('regions', 'panels', *diagnostics) else (), selected)
            if mode == 'slider':
                self.left.split_translation(translated, self.split_slider.value() / 100)
            self.right.display(translated if mode == 'comparison' else None, size)

    def fit(self, width=False):
        self.left.fit(width)
        self.right.fit(width)

    def zoom(self, ratio):
        self.left.zoom(ratio)
        self.right.zoom(ratio)
