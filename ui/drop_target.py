# -*- coding: utf-8 -*-
"""Visible customer-artwork drop target shared by the project and client pages."""
import os

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout
from PySide6.QtCore import Qt, Signal


SUPPORTED_EXTENSIONS = {'.pdf', '.ai', '.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff'}


class ArtworkDropTarget(QFrame):
    paths_dropped = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('ArtworkDropHint')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAcceptDrops(True)
        self.setMinimumHeight(82)
        self.setCursor(Qt.ArrowCursor)
        self.setToolTip('把一份客户稿拖到此区域即可导入')

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(3)
        title = QLabel('拖放客户稿到这里')
        title.setObjectName('ArtworkDropTitle')
        title.setAlignment(Qt.AlignCenter)
        subtitle = QLabel('松开后自动打开识别页')
        subtitle.setObjectName('ArtworkDropFormat')
        subtitle.setAlignment(Qt.AlignCenter)
        formats = QLabel('PDF  ·  AI  ·  PNG  ·  JPG  ·  BMP  ·  TIFF')
        formats.setObjectName('ArtworkDropFormat')
        formats.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(formats)

    @staticmethod
    def _paths(event):
        mime = event.mimeData()
        if not mime.hasUrls():
            return []
        paths = []
        for url in mime.urls():
            path = url.toLocalFile()
            ext = os.path.splitext(path)[1].lower()
            if path and os.path.isfile(path) and ext in SUPPORTED_EXTENSIONS:
                paths.append(path)
        return paths

    def _set_active(self, active):
        self.setProperty('DropActive', bool(active))
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def dragEnterEvent(self, event):
        if self._paths(event):
            self._set_active(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_active(False)
        event.accept()

    def dropEvent(self, event):
        paths = self._paths(event)
        self._set_active(False)
        if paths:
            event.acceptProposedAction()
            self.paths_dropped.emit(paths)
        else:
            event.ignore()
