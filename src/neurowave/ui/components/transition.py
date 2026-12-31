"""Короткий уход предыдущего экрана без блокировки ввода и таймеров в покое."""

from PySide6.QtCore import QEasingCurve, Qt, QVariantAnimation
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QStackedWidget, QWidget


class PageTransition(QWidget):
    def __init__(self, pages: QStackedWidget):
        super().__init__(pages)
        self.pages = pages
        self.hide()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.frame = QPixmap()
        self.fade = QVariantAnimation(self)
        self.fade.setDuration(115)
        self.fade.setStartValue(1.0)
        self.fade.setEndValue(0.0)
        self.fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.fade.valueChanged.connect(self.update_frame)
        self.fade.finished.connect(self.clear)

    def update_frame(self, value):
        self.update()

    def clear(self):
        self.fade.stop()
        self.hide()
        self.frame = QPixmap()

    def switch(self, index: int, reduced: bool):
        if self.pages.currentIndex() == index:
            return
        self.clear()
        page = self.pages.currentWidget()
        if not reduced and page is not None and page.isVisible() and not self.window().isMinimized():
            self.frame = page.grab()
        self.pages.setCurrentIndex(index)
        if not self.frame.isNull():
            self.setGeometry(self.pages.rect())
            self.raise_()
            self.show()
            self.fade.start()

    def paintEvent(self, event):
        if self.frame.isNull() or self.window().property("reduced"):
            return
        with QPainter(self) as p:
            opacity = float(self.fade.currentValue())
            p.setOpacity(opacity)
            p.drawPixmap(round(7 * (opacity - 1)), 0, self.frame)
