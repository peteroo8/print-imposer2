# -*- coding: utf-8 -*-
"""Project start page for the simplified print-imposition workflow."""
from PySide6.QtWidgets import (
    QWidget, QFrame, QLabel, QPushButton, QComboBox, QLineEdit,
    QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout, QCompleter,
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDoubleValidator, QIntValidator

from core.dieline import KIND_LIST, KIND_NAMES
from ui import theme


class ProjectPage(QWidget):
    """A short guided start: choose a structure, inspect artwork, or make a quick layout."""

    design_requested = Signal(str, float, float, float)
    impose_requested = Signal(float, float, int)
    client_requested = Signal()
    enter_requested = Signal(str)
    action_requested = Signal(str)
    kind_requested = Signal(str)

    def __init__(self, plate, impose, quote, parent=None):
        super().__init__(parent)
        self.plate, self.impose, self.quote = plate, impose, quote
        self.entry_cards = []
        self.kind_chips = []
        self._build()

    @staticmethod
    def _card(title, subtitle):
        card = QFrame()
        card.setObjectName('WorkflowCard')
        card.setFrameShape(QFrame.NoFrame)
        card.setAttribute(Qt.WA_StyledBackground, True)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(5)
        heading = QLabel(title)
        heading.setObjectName('WorkflowTitle')
        description = QLabel(subtitle)
        description.setObjectName('WorkflowSubtitle')
        description.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(description)
        return card, layout

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 24)
        outer.setSpacing(18)

        hero = QFrame()
        hero.setObjectName('ProjectHero')
        hero.setAttribute(Qt.WA_StyledBackground, True)
        hv = QVBoxLayout(hero)
        hv.setContentsMargins(28, 24, 28, 24)
        hv.setSpacing(6)
        eyebrow = QLabel('PLATEFLOW  /  拼版设计工坊')
        eyebrow.setObjectName('HeroEyebrow')
        title = QLabel('从盒型到大版，一步步完成')
        title.setObjectName('HeroTitle')
        subtitle = QLabel('选择最接近当前工作的入口。常用操作直接呈现，精细参数在需要时再展开。')
        subtitle.setObjectName('HeroSubtitle')
        subtitle.setWordWrap(True)
        hv.addWidget(eyebrow)
        hv.addWidget(title)
        hv.addWidget(subtitle)
        outer.addWidget(hero)

        section = QLabel('新建工作')
        section.setObjectName('WorkflowSection')
        outer.addWidget(section)
        cards = QGridLayout()
        cards.setSpacing(14)

        design, design_lay = self._card('01  盒型设计', '选一个结构，输入成品长宽高，自动生成展开刀版。')
        form = QFormLayout()
        form.setContentsMargins(0, 8, 0, 4)
        form.setHorizontalSpacing(12)
        self.kind_combo = QComboBox()
        self.kind_combo.setEditable(True)
        self.kind_combo.setInsertPolicy(QComboBox.NoInsert)
        self.kind_combo.addItem('选择盒型…', '')
        for kind in KIND_LIST:
            self.kind_combo.addItem(KIND_NAMES[kind], kind)
        self.kind_combo.setCurrentIndex(0)
        self.kind_combo.lineEdit().setPlaceholderText('搜索盒型')
        completer = QCompleter([KIND_NAMES[k] for k in KIND_LIST], self.kind_combo)
        completer.setFilterMode(Qt.MatchContains)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.kind_combo.setCompleter(completer)
        form.addRow('结构', self.kind_combo)
        self.ed_dims = {}
        dimrow = QHBoxLayout()
        for key, label, default in (('L', '长', '120'), ('W', '宽', '80'), ('H', '高', '60')):
            edit = QLineEdit(default)
            edit.setValidator(QDoubleValidator(1.0, 10000.0, 2, self))
            edit.setPlaceholderText(label)
            edit.setToolTip('%s（mm）' % label)
            edit.setMaximumWidth(104)
            dimrow.addWidget(edit)
            self.ed_dims[key] = edit
        form.addRow('成品尺寸 (mm)', dimrow)
        design_lay.addLayout(form)
        self.btn_design = QPushButton('开始设计盒型')
        self.btn_design.setProperty('Primary', True)
        self.btn_design.clicked.connect(self._start_design)
        design_lay.addWidget(self.btn_design)

        artwork, artwork_lay = self._card('02  客户稿检查', '打开 PDF、AI 或图片，识别刀线并查看彩稿与 3D 折叠效果。')
        drop_hint = QFrame()
        drop_hint.setObjectName('ArtworkDropHint')
        drop_hint.setAttribute(Qt.WA_StyledBackground, True)
        drop_hint.setMinimumHeight(62)
        drop_lay = QVBoxLayout(drop_hint)
        drop_lay.setContentsMargins(12, 7, 12, 7)
        drop_lay.setSpacing(2)
        drop_title = QLabel('把客户稿拖到软件窗口')
        drop_title.setObjectName('ArtworkDropTitle')
        drop_format = QLabel('PDF  ·  AI  ·  PNG  ·  JPG  ·  TIFF')
        drop_format.setObjectName('ArtworkDropFormat')
        drop_lay.addWidget(drop_title, 0, Qt.AlignCenter)
        drop_lay.addWidget(drop_format, 0, Qt.AlignCenter)
        artwork_lay.addWidget(drop_hint)
        self.btn_client = QPushButton('打开客户稿')
        self.btn_client.setProperty('Primary', True)
        self.btn_client.clicked.connect(self.client_requested.emit)
        artwork_lay.addWidget(self.btn_client)

        impose, impose_lay = self._card('03  快速试排', '已有展开尺寸时，直接自动排版并比较常用纸张。')
        form2 = QFormLayout()
        form2.setContentsMargins(0, 8, 0, 4)
        self.ed_impose_w = QLineEdit('120')
        self.ed_impose_h = QLineEdit('80')
        self.ed_qty = QLineEdit('1000')
        for edit in (self.ed_impose_w, self.ed_impose_h):
            edit.setValidator(QDoubleValidator(0.1, 10000.0, 2, self))
        self.ed_qty.setValidator(QIntValidator(1, 2147483647, self))
        form2.addRow('展开长 (mm)', self.ed_impose_w)
        form2.addRow('展开宽 (mm)', self.ed_impose_h)
        form2.addRow('生产数量', self.ed_qty)
        impose_lay.addLayout(form2)
        self.btn_impose = QPushButton('生成拼版方案')
        self.btn_impose.setProperty('Primary', True)
        self.btn_impose.clicked.connect(self._start_impose)
        impose_lay.addWidget(self.btn_impose)

        self.entry_cards = [design, artwork, impose]
        for col, card in enumerate(self.entry_cards):
            cards.addWidget(card, 0, col)
            cards.setColumnStretch(col, 1)
        outer.addLayout(cards)

        footer = QHBoxLayout()
        note = QLabel('后续：精修刀线  →  排版与选纸  →  核算报价  →  导出生产文件')
        note.setObjectName('WorkflowFooter')
        footer.addWidget(note)
        footer.addStretch(1)
        self.btn_quote = QPushButton('查看报价')
        self.btn_quote.clicked.connect(lambda: self.enter_requested.emit('quote'))
        footer.addWidget(self.btn_quote)
        outer.addLayout(footer)
        outer.addStretch(1)

    def _start_design(self):
        text = self.kind_combo.currentText().strip()
        kind = self.kind_combo.currentData()
        if not kind:
            kind = next((k for k in KIND_LIST if KIND_NAMES[k] == text), None)
        if not kind:
            return
        try:
            dims = [float(self.ed_dims[k].text()) for k in ('L', 'W', 'H')]
        except ValueError:
            return
        if any(v <= 0 for v in dims):
            return
        self.design_requested.emit(kind, *dims)

    def _start_impose(self):
        try:
            w, h, qty = float(self.ed_impose_w.text()), float(self.ed_impose_h.text()), int(self.ed_qty.text())
        except ValueError:
            return
        if w <= 0 or h <= 0 or qty <= 0:
            return
        self.impose_requested.emit(w, h, qty)

    def refresh(self):
        """Keep the method used by the application shell; project state stays in module pages."""
        return None

    def enter(self, key):
        self.enter_requested.emit(key)
