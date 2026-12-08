# -*- coding: utf-8 -*-
"""客户稿 3D 页：打开客户的 PDF / 图片 → 看整页彩稿 → 套盒型看立体效果。

这一页是「客户稿」的唯一入口，别的页面不再挂客户稿的按钮：
制版页只管制版（盒型 / 刀线 / 导出），拼版页只管排大版。客户稿在这里
自成一套，互不干扰——之前把它塞进制版页，入口一多，加载一张没有刀线的
稿子要先回答「垫在刀版下还是换底图」，答完还要裁、还要铺满，每一步都可能
只显示其中一块，最后谁也说不清「稿子到底导没导全」。

页面上三块：
- 左：稿件（打开 / 选页）、盒型（3D 用哪套结构）、显示选项
- 中：3D 成型预览（折叠滑杆、自转、复位）
- 右：整页彩稿 + 刀线叠图（可滚轮缩放、拖动、双击复位）——「导没导全」看这里
"""
import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QComboBox, QCheckBox, QGroupBox, QFileDialog, QMessageBox, QScrollArea,
    QSplitter, QSizePolicy, QStackedWidget, QSlider, QInputDialog,
)
from PySide6.QtCore import Qt, QPointF, QRectF, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from core.clientdoc import ClientDoc, IMAGE_EXT
from core.dieline import KIND_LIST, KIND_NAMES, LINE_CUT, LINE_CREASE, LINE_GLUE
from ui import theme
from ui.canvas import qpixmap_from_pil
from ui.preview3d import (BoxPreview, build_model, build_model_from_dieline,
                          build_flat_model)

COLORS = {LINE_CUT: '#1d2129', LINE_CREASE: '#2f7fd1', LINE_GLUE: '#d0392b'}
FLAT_MAX_PX = 2400          # 展开图显示用的位图上限：再大只是吃内存
NO_KIND = '（不套盒型）'


def _foldable(kind):
    """这个盒型能不能按刀版折（折得起才能贴图案；否则只是结构示意）。"""
    try:
        from ui.preview3d import build_model
        return build_model(kind, 120, 80, 60).get('panels') is not None
    except Exception:
        return False


class FlatView(QWidget):
    """整页彩稿 + 刀线叠图。滚轮缩放、拖动平移、双击回到全页。

    「框选」模式下左键拖一个框，框里就是贴到盒子上的那一块（regionPicked）。
    """

    regionPicked = Signal(float, float, float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.art = None
        self.die = None
        self.show_die = True
        self.region = None          # 贴图范围（页面 mm）
        self.pick_mode = False
        self._pix = None
        self._zoom = 1.0
        self._pan = QPointF(0, 0)
        self._drag = None
        self._pick = None           # 正在框的矩形（屏幕坐标）
        self._empty = '打开客户稿件后，这里显示整页彩稿'
        self.setMinimumSize(220, 180)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip('整页彩稿 + 客户刀线\n滚轮缩放 · 拖动平移 · 双击回到全页')

    # ── 数据 ──
    def set_region(self, rect):
        self.region = tuple(rect) if rect else None
        self.update()

    def set_content(self, art, die, show_die=True):
        changed = (art is not self.art or die is not self.die)
        self.art, self.die, self.show_die = art, die, show_die
        if changed or self._pix is None:
            self._pix = qpixmap_from_pil(art.image, FLAT_MAX_PX) if art is not None else None
            self._zoom, self._pan = 1.0, QPointF(0, 0)
        self.update()

    def set_empty(self, text):
        self._empty = text
        self.art = self.die = self._pix = None
        self.update()

    # ── 几何 ──
    def _rect(self):
        """彩稿在屏幕上的矩形（已含缩放与平移）。"""
        if self.art is None:
            return QRectF()
        m = 10.0
        aw = max(1e-6, self.art.w)
        ah = max(1e-6, self.art.h)
        s = min((self.width() - 2 * m) / aw, (self.height() - 2 * m) / ah) * self._zoom
        w, h = aw * s, ah * s
        cx = self.width() / 2.0 + self._pan.x()
        cy = self.height() / 2.0 + self._pan.y()
        return QRectF(cx - w / 2, cy - h / 2, w, h)

    def _to_screen(self, r, x, y):
        return (r.left() + (x - self.art.x) * (r.width() / max(1e-6, self.art.w)),
                r.top() + (y - self.art.y) * (r.height() / max(1e-6, self.art.h)))

    # ── 绘制 ──
    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.BG))
        if self._pix is None or self.art is None:
            p.setPen(QColor(theme.TEXT_SUB))
            p.setFont(QFont('Microsoft YaHei', 10))
            p.drawText(self.rect().adjusted(14, 14, -14, -14),
                       Qt.AlignCenter | Qt.TextWordWrap, self._empty)
            p.end()
            return
        r = self._rect()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawPixmap(r, self._pix, QRectF(self._pix.rect()))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor('#c9ced6'), 1))
        p.drawRect(r)
        if self.show_die and self.die is not None and self.die.segments:
            for kind, color in COLORS.items():
                pen = QPen(QColor(color), 1.1 if kind != LINE_CUT else 1.4)
                if kind == LINE_CREASE:
                    pen.setStyle(Qt.DashLine)
                elif kind == LINE_GLUE:
                    pen.setStyle(Qt.DotLine)
                p.setPen(pen)
                for s in self.die.segments:
                    if s.kind != kind:
                        continue
                    a = self._to_screen(r, s.x1, s.y1)
                    b = self._to_screen(r, s.x2, s.y2)
                    p.drawLine(QPointF(*a), QPointF(*b))
        if self.region is not None:
            a = self._to_screen(r, self.region[0], self.region[1])
            b = self._to_screen(r, self.region[0] + self.region[2],
                                self.region[1] + self.region[3])
            pen = QPen(QColor(theme.ACCENT), 1.6, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(QPointF(*a), QPointF(*b)).normalized())
        if self._pick is not None:
            p.setPen(QPen(QColor(theme.ACCENT), 1.2, Qt.DotLine))
            p.setBrush(QColor(255, 106, 0, 28))
            p.drawRect(self._pick.normalized())
            p.setBrush(Qt.NoBrush)
        p.setPen(QColor(theme.TEXT_SUB))
        p.setFont(QFont('Microsoft YaHei', 8))
        p.drawText(QRectF(8, self.height() - 18, self.width() - 16, 14),
                   Qt.AlignLeft | Qt.AlignVCenter,
                   '整页 %g×%g mm · 缩放 %d%%' % (self.art.w, self.art.h, round(self._zoom * 100)))
        p.end()

    # ── 交互 ──
    def wheelEvent(self, e):
        if self.art is None:
            return
        k = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self._zoom = max(0.3, min(12.0, self._zoom * k))
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or self.art is None:
            return
        if self.pick_mode:
            self._pick = QRectF(e.position(), e.position())
            self.update()
            return
        self._drag = (e.position(), QPointF(self._pan))
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._pick is not None:
            self._pick.setBottomRight(e.position())
            self.update()
            return
        if self._drag is not None:
            start, base = self._drag
            self._pan = base + (e.position() - start)
            self.update()

    def mouseReleaseEvent(self, _e):
        if self._pick is not None:
            rect, self._pick = self._pick.normalized(), None
            self.update()
            self._emit_pick(rect)
            return
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)

    def _emit_pick(self, rect):
        """屏幕矩形 → 页面 mm，交给页面去设 region。"""
        r = self._rect()
        if r.width() <= 0 or r.height() <= 0:
            return
        sx = self.art.w / r.width()
        sy = self.art.h / r.height()
        x = self.art.x + (rect.left() - r.left()) * sx
        y = self.art.y + (rect.top() - r.top()) * sy
        w = rect.width() * sx
        h = rect.height() * sy
        if w < 5 or h < 5:
            return
        self.regionPicked.emit(x, y, w, h)

    def mouseDoubleClickEvent(self, _e):
        self._zoom, self._pan = 1.0, QPointF(0, 0)
        self.update()


class ClientPage(QWidget):
    """客户稿 3D 页。所有状态在 self.doc（core.clientdoc.ClientDoc）里。"""

    def __init__(self, plate=None, parent=None):
        super().__init__(parent)
        self.plate = plate
        self.doc = ClientDoc()
        self._model = None
        self._build()
        self._sync_from_plate()
        self._refresh_all()

    # ── 界面 ────────────────────────────────────────
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(10)
        outer.addWidget(theme.page_header(
            '客户稿 3D', '打开客户的 PDF / 图片 → 看整页彩稿 → 套盒型看立体效果'))

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_page, self.stat_page_val, self.stat_page_note = theme.stat_card(
            '稿件页数', '—', '页', 'blue', 'layers')
        self.stat_lines, self.stat_lines_val, self.stat_lines_note = theme.stat_card(
            '客户刀线', '—', '段（dao 层）', 'accent', 'lines')
        self.stat_box, self.stat_box_val, self.stat_box_note = theme.stat_card(
            '3D 盒子', '—', '长×宽×高 mm', 'green', 'cube')
        for c in (self.stat_page, self.stat_lines, self.stat_box):
            stats.addWidget(c, 1)
        outer.addLayout(stats)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        # 左：稿件 / 盒型 / 显示
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_scroll.setMinimumWidth(200)
        lh = QWidget()
        lv = QVBoxLayout(lh)
        lv.setContentsMargins(2, 2, 2, 2)
        lv.setSpacing(6)

        g_file = QGroupBox('客户稿件')
        fl = QVBoxLayout(g_file)
        fl.setSpacing(4)
        self.btn_open = QPushButton('打开客户稿件')
        self.btn_open.setProperty('Primary', True)
        self.btn_open.setToolTip('支持 PDF / AI（PDF 兼容格式）/ PNG / JPG / TIFF\n'
                                 '刀线层（dao / Die cut 专色）有就一起叠上，没有也能看彩稿')
        self.btn_open.clicked.connect(lambda: self.open_file())
        fl.addWidget(self.btn_open)
        self.lbl_file = QLabel('还没有打开稿件')
        self.lbl_file.setWordWrap(True)
        self.lbl_file.setProperty('Sub', True)
        fl.addWidget(self.lbl_file)
        self.cb_page = QComboBox()
        self.cb_page.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.cb_page.currentIndexChanged.connect(self._on_page)
        fl.addWidget(self.cb_page)
        self.btn_redie = QPushButton('重新识别刀线')
        self.btn_redie.setToolTip('从这一页重新找刀线：先认稿件里画好的描边（原文件几何），\n'
                                  '找不到就按图案外轮廓反推。')
        self.btn_redie.clicked.connect(self.redetect)
        fl.addWidget(self.btn_redie)
        lv.addWidget(g_file)

        g_box = QGroupBox('3D 用的盒型')
        gb = QVBoxLayout(g_box)
        gb.setSpacing(4)
        self.cb_kind = QComboBox()
        self.cb_kind.addItem(NO_KIND, None)
        # 能折的排前面（能贴图案），不能折的标「只示意」，别让人选了半天看不到图案
        for k in sorted(KIND_LIST, key=lambda x: (not _foldable(x), KIND_LIST.index(x))):
            name = KIND_NAMES[k]
            self.cb_kind.addItem(name if _foldable(k) else name + ' · 只示意', k)
        self.cb_kind.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.cb_kind.currentIndexChanged.connect(self._on_kind)
        gb.addWidget(self.cb_kind)
        dims = QHBoxLayout()
        dims.setSpacing(3)
        self.ed_dim = {}
        for key, tip in (('L', '长'), ('W', '宽'), ('H', '高')):
            e = QLineEdit()
            e.setToolTip('%s（mm，内径）' % tip)
            # QLineEdit 默认 sizeHint 241px，三个一排会把整栏撑到 700 多，
            # 窄窗口里左栏就被裁掉了；这里给定宽
            e.setFixedWidth(56)
            e.editingFinished.connect(self._on_kind)
            dims.addWidget(e)
            self.ed_dim[key] = e
        gb.addLayout(dims)
        rowb = QHBoxLayout()
        rowb.setSpacing(4)
        b_plate = QPushButton('用制版页的')
        b_plate.setToolTip('取制版页当前的盒型和长宽高（推荐：那边尺寸是准的）')
        b_plate.clicked.connect(self._sync_from_plate)
        rowb.addWidget(b_plate)
        gb.addLayout(rowb)
        gb.addWidget(self._sub_label('盒子按这个盒型的结构算，图案仍是客户稿；'
                                     '留空则不套盒型。'))
        lv.addWidget(g_box)

        g_view = QGroupBox('显示')
        vl = QVBoxLayout(g_view)
        vl.setSpacing(4)
        self.chk_art = QCheckBox('贴客户图案')
        self.chk_art.setChecked(True)
        self.chk_art.toggled.connect(lambda _on: self._rebuild())
        self.chk_die = QCheckBox('展开图上叠刀线')
        self.chk_die.setChecked(True)
        self.chk_die.toggled.connect(self._refresh_flat)
        self.cb_fit = QComboBox()
        self.cb_fit.addItem('图案铺满刀版（拉伸）', 'stretch')
        self.cb_fit.addItem('等比铺满、多出的裁掉', 'cover')
        self.cb_fit.setToolTip('客户稿的展开尺寸和自己的盒型对不上时：\n'
                               '拉伸 = 整张稿压进刀版，图案一个不丢；\n'
                               '等比 = 不变形，但四边会裁掉一点。')
        self.cb_fit.currentIndexChanged.connect(self._on_fit)
        vl.addWidget(self.chk_art)
        vl.addWidget(self.chk_die)
        vl.addWidget(self.cb_fit)

        lv.addWidget(g_view)
        lv.addStretch(1)
        left_scroll.setWidget(lh)

        # 中：3D
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(6)
        self.stack3d = QStackedWidget()
        self.preview = BoxPreview()
        self.stack3d.addWidget(self.preview)
        self.placeholder = QLabel('')
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.placeholder.setProperty('Sub', True)
        ph = QWidget()
        phl = QVBoxLayout(ph)
        phl.addWidget(self.placeholder, 1)
        self.stack3d.addWidget(ph)
        ml.addWidget(self.stack3d, 1)
        ctl = QHBoxLayout()
        ctl.setSpacing(6)
        self.btn_reset = QPushButton('复位视角')
        self.btn_reset.clicked.connect(self._reset_view)
        self.chk_spin = QCheckBox('自转')
        self.chk_spin.setChecked(True)
        self.chk_spin.toggled.connect(lambda on: setattr(self.preview, '_auto', on))
        self.lbl_fold = QLabel('折叠 100%')
        self.lbl_fold.setMinimumWidth(66)
        self.sld_fold = QSlider(Qt.Horizontal)
        self.sld_fold.setRange(0, 100)
        self.sld_fold.setValue(100)
        self.sld_fold.setToolTip('从平摊（0%）拖到成型（100%），看盒子怎么立起来')
        self.sld_fold.valueChanged.connect(self._on_fold)
        ctl.addWidget(self.btn_reset)
        ctl.addWidget(self.chk_spin)
        ctl.addWidget(self.sld_fold, 1)
        ctl.addWidget(self.lbl_fold)
        ml.addLayout(ctl)

        # 右：整页彩稿
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        caprow = QHBoxLayout()
        caprow.setSpacing(4)
        cap = QLabel('整页彩稿 + 刀线')
        cap.setProperty('Sub', True)
        self.lbl_region = QLabel('整页')
        self.lbl_region.setProperty('Sub', True)
        self.lbl_region.setToolTip('贴到盒子上的图案取自哪一块（点「框选」在图上拖一个框）')
        self.btn_pick = QPushButton('框选')
        self.btn_pick.setCheckable(True)
        self.btn_pick.setToolTip('在展开图上按住左键拖一个框：框里那块图案贴到盒子上')
        self.btn_pick.toggled.connect(self._on_pick_mode)
        self.btn_whole = QPushButton('整页')
        self.btn_whole.setToolTip('取消框选，整页图案贴到盒子上')
        self.btn_whole.clicked.connect(self._use_whole_page)
        caprow.addWidget(cap)
        caprow.addStretch(1)
        caprow.addWidget(self.lbl_region)
        caprow.addWidget(self.btn_pick)
        caprow.addWidget(self.btn_whole)
        rl.addLayout(caprow)
        self.flat = FlatView()
        self.flat.regionPicked.connect(self._on_region_picked)
        rl.addWidget(self.flat, 1)
        self.info = QLabel('')
        self.info.setWordWrap(True)
        self.info.setProperty('Sub', True)
        self.info.setStyleSheet('font-size:10px;')
        self.info.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.info.setMinimumWidth(180)
        self.info.setMinimumHeight(46)
        self.info.setMaximumHeight(78)
        rl.addWidget(self.info)

        split.addWidget(left_scroll)
        split.addWidget(mid)
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 3)
        split.setStretchFactor(2, 2)
        split.setSizes([220, 520, 360])
        outer.addWidget(split, 1)

    @staticmethod
    def _sub_label(text):
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setStyleSheet('font-size:10px;')
        return lab

    # ── 打开 ────────────────────────────────────────
    def open_file(self, path=None):
        """打开客户稿件。path 为空时弹文件框；图片会先问实际印刷宽度。"""
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, '打开客户稿件', '',
                '客户稿件 (*.pdf *.ai *.png *.jpg *.jpeg *.bmp *.tif *.tiff);;'
                'PDF / Illustrator (*.pdf *.ai);;'
                '图片 (*.png *.jpg *.jpeg *.bmp *.tif *.tiff);;所有文件 (*.*)')
        if not path:
            return False
        ext = os.path.splitext(path)[1].lower()
        if ext in IMAGE_EXT:
            # 像素没有物理尺寸：不猜，问一次
            ok, msg = self.doc.open(path)
            if not ok:
                self._warn('打不开', msg)
                return False
            from PIL import Image
            try:
                w_px = Image.open(path).width
            except Exception:
                w_px = 1000
            dflt = w_px / 300.0 * 25.4
            w_mm, ok2 = QInputDialog.getDouble(
                self, '实际印刷宽度',
                '这张图印出来有多宽（mm）？\n按 300dpi 估算约 %.0f mm，请改成实际成品尺寸。' % dflt,
                dflt, 5.0, 20000.0, 1)
            if not ok2:
                return False
            if not self.doc.set_image(path, w_mm):
                self._warn('打不开', self.doc.problem)
                return False
            self._after_load()
            return True

        ok, msg = self.doc.open(path)
        if not ok:
            self._warn('打不开', msg)
            self._after_load()
            return False
        self._after_load()
        return True

    def _after_load(self):
        self._fill_pages()
        self._refresh_all()

    def _fill_file(self):
        d = self.doc
        if not d.path:
            self.lbl_file.setText('还没有打开稿件')
        else:
            self.lbl_file.setText(d.name)

    def _fill_pages(self):
        self.cb_page.blockSignals(True)
        self.cb_page.clear()
        for i in range(self.doc.page_count):
            self.cb_page.addItem(self.doc.page_label(i))
        if self.doc.page_count:
            self.cb_page.setCurrentIndex(min(self.doc.page, self.doc.page_count - 1))
        self.cb_page.setEnabled(self.doc.page_count > 1)
        self.cb_page.blockSignals(False)

    def _on_page(self, i):
        if i < 0 or not self.doc.page_count or i == self.doc.page:
            return
        self.doc.set_page(i)
        self._fill_pages()
        self._refresh_all()

    def redetect(self):
        """换个思路再认一次刀线（客户稿的线有时藏在图形组合里）。"""
        d = self.doc
        if not d.path or d.art is None or d.is_image:
            self.status_hint('先打开一页 PDF / AI 稿，图片没有可识别的矢量')
            return False
        ok, msg = d.reedetect_die()
        self._refresh_all()
        self.status_hint(msg if ok else ('没认出来：' + msg))
        return ok

    # ── 盒型 ────────────────────────────────────────
    def _sync_kind_widgets(self):
        """把 doc 的盒型/尺寸回填到控件（不触发重算）。"""
        d = self.doc
        self.cb_kind.blockSignals(True)
        idx = self.cb_kind.findData(d.kind) if d.kind else 0
        self.cb_kind.setCurrentIndex(max(0, idx))
        self.cb_kind.blockSignals(False)
        for k, e in self.ed_dim.items():
            e.setText('%.0f' % getattr(d, k) if getattr(d, k) else '')

    def _sync_from_plate(self):
        """拿制版页当前的盒型和长宽高当起点。"""
        p = self.plate
        if p is None or not getattr(p, 'current_kind', None):
            self.status_hint('制版页还没有选盒型')
            return
        kind = p.current_kind
        try:
            L = float(p.param_edits['L'].text() or 120)
            W = float(p.param_edits['W'].text() or 80)
            H = float(p.param_edits['H'].text() or 60)
        except Exception:
            L, W, H = 120.0, 80.0, 60.0
        self.doc.use_kind(kind, L, W, H)
        self._sync_kind_widgets()
        self._rebuild()

    def _on_kind(self, *_):
        kind = self.cb_kind.currentData()
        if not kind:
            self.doc.clear_kind()
            self._rebuild()
            return
        try:
            L, W, H = (float(self.ed_dim[k].text() or v)
                       for k, v in (('L', 120), ('W', 80), ('H', 60)))
        except ValueError:
            return
        if not self.doc.use_kind(kind, L, W, H):
            return
        self._rebuild()

    def _on_fit(self, _i):
        self.doc.fit = self.cb_fit.currentData() or 'stretch'
        self._rebuild()

    # ── 贴图范围 ────────────────────────────────────
    def _on_pick_mode(self, on):
        self.flat.pick_mode = bool(on)
        self.flat.setCursor(Qt.CrossCursor if on else Qt.OpenHandCursor)
        if on:
            self.status_hint('在右下展开图上拖一个框，框里那块图案会贴到盒子上')

    def _on_region_picked(self, x, y, w, h):
        self.doc.set_region(x, y, w, h)
        self.btn_pick.setChecked(False)
        self._rebuild()
        self.status_hint('贴图范围已设为 %s；要重画就再点一次「框选」'
                         % self.doc.region_label())

    def _use_whole_page(self):
        self.doc.clear_region()
        self.btn_pick.setChecked(False)
        self._rebuild()
        self.status_hint('贴图范围恢复为整页')

    # ── 3D ─────────────────────────────────────────
    def _rebuild(self):
        d = self.doc
        model = None
        art = None
        self._art_skip = ''
        self._flat = False
        if d.kind:
            model = build_model(d.kind, d.L, d.W, d.H)
            if not model.get('faces'):
                model = None
            if model is not None and self.chk_art.isChecked():
                # 「整页图案压进刀版」只有两边是同一套展开图时才成立。
                # 不是的话每个面都会取到别人的图案——用户看到的就是「图错了」。
                ok, pct, why = d.art_fit(d.die_for_view())
                if ok:
                    art = d.art_for(d.die_for_view())
                elif d.die is not None:
                    self._art_skip = why
                else:
                    # 稿子里没有刀线可参照，只能按整页贴，标明是示意图
                    art = d.art_for(d.die_for_view())
                    self._art_skip = ('这一页没有刀线，图案是按整页贴上去的示意效果，'
                                      '各面对应关系不保证')
        elif d.die is not None:
            probe = d.fold_probe()
            if probe['ok']:
                model = build_model_from_dieline(d.die)
            else:
                model = build_flat_model(d.die, d.art)
                self._flat = True
            if model and model.get('faces') and self.chk_art.isChecked():
                art = d.art_for(d.die)
        if model is not None and not model.get('faces'):
            model = None
        self._model = model
        self._no_art = bool(self._art_skip) or art is None
        if model is None:
            self.stack3d.setCurrentIndex(1)
            self.placeholder.setText(self._why_no_3d())
            self.sld_fold.setEnabled(False)
            self.preview.setArt(None)
        else:
            self.preview.set_model(model)
            self.stack3d.setCurrentIndex(0)
            self.preview.setArt(art)
            can_fold = model.get('panels') is not None and model.get('fixed_fold') is None
            self.preview.set_fold(1.0 if can_fold else 0.0)
            self.sld_fold.setEnabled(can_fold)
            self.lbl_fold.setText('折叠 %d%%' % self.sld_fold.value()
                                  if can_fold else ('平摊' if self._flat else '不可折叠'))
        self._refresh_flat()
        self._refresh_info()
        self._refresh_stats()

    def _why_no_3d(self):
        d = self.doc
        if not d.loaded:
            return ('先点左上「打开客户稿件」。\n\n'
                    '支持 PDF / AI（PDF 兼容格式）/ PNG / JPG / TIFF。\n'
                    '稿子里有刀线（专色层，或画在图案上的描边）会自动认出来；'
                    '没有的话按图案轮廓反推外框。')
        if d.kind is None:
            if d.die is None:
                return ('这一页没有刀线，自动识别也没找到可用的线。\n\n'
                        '在左边「3D 用的盒型」里选一个盒子（尺寸可改），'
                        '就能看这个盒型的结构。')
            return ('这份刀版折不起来：%s。\n\n'
                    '在左边「3D 用的盒型」里选一个盒子可以看结构；'
                    '要按客户刀版折，得让客户提供带完整压痕线的刀版。'
                    % (d.fold_probe().get('why') or '压痕不全'))
        return ('这个盒型在当前尺寸下建不出模型，\n'
                '改一下长宽高，或换一个盒型。')

    def _reset_view(self):
        self.preview.reset_view()
        self.sld_fold.setValue(self.sld_fold.maximum())

    def _on_fold(self, v):
        self.preview.set_fold(v / 100.0)
        if self._model is not None and self._model.get('panels') is not None:
            self.lbl_fold.setText('折叠 %d%%' % v)

    # ── 展开图 / 信息 ──────────────────────────────
    def _refresh_flat(self, *_):
        d = self.doc
        if d.art is None:
            self.flat.set_empty('这一页渲染不出彩稿' if d.path
                                else '打开客户稿件后，这里显示整页彩稿')
            return
        self.flat.set_content(d.art, d.die, self.chk_die.isChecked())
        self.flat.set_region(d.region if d.kind else None)

    def _refresh_info(self):
        """信息区只留「这是什么稿 + 为什么 3D 长这样」两行，其余进悬停提示。

        换行标签的高度靠 sizeHint 算不准（只按一行算），塞太多行会被压成一条缝，
        所以固定只显示两行，长篇说明放 tooltip。
        """
        d = self.doc
        if not d.path:
            self.info.setText('客户稿只用来看，不写进任何导出文件，也不上传网络。')
            self.info.setToolTip('')
            return
        hints = d.hints()
        why = hints[0] if hints else ''
        m = getattr(self, '_model', None) or {}
        approx = (m.get('why') or '') if m else ''
        if getattr(self, '_flat', False):
            why = ('这份刀版缺压痕线，折不成立体，现在是平摊图（图案与刀版 1:1）；'
                   '在左边选个盒型可看结构。')
        elif getattr(self, '_art_skip', ''):
            why = self._art_skip
        elif approx and not m.get('exact'):
            why = '3D 为结构近似：%s。' % approx
        tip = ['· ' + h for h in hints]
        if d.die_source:
            tip.insert(0, '· 刀线来源：%s' % {
                'dao': '稿件里的 dao / Die cut 专色层（原文件刀线）',
                'vector': '稿件里画在图案上的描边（原文件几何，误差 0）',
                'raster': '按图案外轮廓反推（约 1mm 精度，需核对）',
            }.get(d.die_source, d.die_source))
        if getattr(self, '_art_skip', ''):
            tip.append('· 为什么没贴图案：' + self._art_skip)
        if approx:
            tip.append('· 为什么不是真折叠：' + approx)
        if m.get('parts', 1) > 1:
            tip.append('· 这个盒型由 %d 件纸组成（如盒身 + 抽屉），已分别折叠后并排摆放'
                       % m['parts'])
        if m.get('dropped'):
            tip.append('· 另有 %d 片小翼（窗口废料、加强片）没有参与折叠，占比不到 5%%'
                       % m['dropped'])
        self.info.setText(d.summary() + (('\n' + why) if why else ''))
        self.info.setToolTip('\n'.join(tip))

    def _refresh_stats(self):
        d = self.doc
        self.stat_page_val.setText(str(d.page_count) if d.page_count else '—')
        if d.page_count:
            self.stat_page_note.setText('第 %d 页' % (d.page + 1))
        else:
            self.stat_page_note.setText('页')
        self.stat_lines_val.setText(str(len(d.die.segments)) if d.die else '—')
        self.stat_lines_note.setText({
            'dao': '段 · 稿件刀线层',
            'vector': '段 · 自动识别（描边）',
            'raster': '段 · 自动识别（轮廓）',
        }.get(d.die_source, '段') if d.die else '没有刀线')
        self.lbl_region.setText(d.region_label() if d.kind else '整页')
        if d.kind:
            self.stat_box_val.setText('%g×%g×%g' % (d.L, d.W, d.H))
            self.stat_box_note.setText(KIND_NAMES.get(d.kind, d.kind))
        else:
            self.stat_box_val.setText('—')
            self.stat_box_note.setText('未套盒型')

    def _refresh_all(self):
        self._fill_file()
        self._sync_kind_widgets()
        self._rebuild()

    def _warn(self, title, text):
        QMessageBox.warning(self, title, text)

    def status_hint(self, text):
        """状态栏反馈：挂在主窗口上就用主窗口的，离屏自检时退回信息区。"""
        win = self.window()
        if hasattr(win, 'notify'):
            win.notify(text)
        else:
            self.info.setText(text)
