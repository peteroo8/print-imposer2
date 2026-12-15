# -*- coding: utf-8 -*-
"""客户稿 3D 页：打开客户的 PDF / 图片 → 看整页彩稿 → 套盒型看立体效果。

客户稿识别既可作为独立页面，也可嵌入制版页；两处复用同一套稿件状态、
刀线识别和 3D 贴图逻辑。制版页中的客户稿工作区还可把识别结果应用回画板，
继续编辑、自检和导出；拼版页仍只负责排大版。

页面上三块：
- 左：稿件（打开 / 选页）、盒型（3D 用哪套结构）、显示选项
- 中：3D 成型预览（折叠滑杆、自转、复位）
- 右：整页彩稿 + 刀线叠图（可滚轮缩放、拖动、双击复位）——「导没导全」看这里
"""
import functools
import os

from PIL import Image

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QComboBox, QCheckBox, QGroupBox, QFileDialog, QMessageBox, QScrollArea,
    QSplitter, QSizePolicy, QStackedWidget, QSlider, QInputDialog,
)
from PySide6.QtCore import (Qt, QPointF, QRectF, QObject, QRunnable,
                             QThreadPool, QTimer, Signal)
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QDoubleValidator

from core.clientdoc import ClientDoc, IMAGE_EXT, FIT_STRETCH, FIT_COVER
from core.dieline import (box, KIND_LIST, KIND_NAMES, Dieline,
                          LINE_CUT, LINE_CREASE, LINE_GLUE)
from core import kindfit
from ui import theme
from ui.drop_target import ArtworkDropTarget
from ui.canvas import qpixmap_from_pil
from ui.preview3d import (BoxPreview, build_model, build_model_from_dieline,
                          build_flat_model)

COLORS = {LINE_CUT: '#1d2129', LINE_CREASE: '#2f7fd1', LINE_GLUE: '#d0392b'}
# 「补出来的刀版」用橙色，和客户自己的刀线（黑/蓝/红）区分开：线型照样是
# 实线=裁切、虚线=压痕、点线=糊口。
EXTRA_COLORS = {LINE_CUT: '#c2410c', LINE_CREASE: '#c2410c', LINE_GLUE: '#c2410c'}
FLAT_MAX_PX = 2400          # 展开图显示用的位图上限：再大只是吃内存
ART_MAX_PX = 2400           # 贴到 3D 上的彩稿上限：预览窗口才几百像素，再大只是吃内存
NO_KIND = '（不套盒型）'


def _qimage(pil):
    """PIL 图 → QImage（自带一份拷贝，不依赖 PIL 缓冲区的生命周期）。"""
    try:
        im = pil.convert('RGBA')
        buf = im.tobytes('raw', 'RGBA')
        return QImage(buf, im.width, im.height, im.width * 4,
                      QImage.Format_RGBA8888).copy()
    except Exception:
        return None


@functools.cache
def _foldable(kind):
    """这个盒型能不能按刀版折（折得起才画得出刀线；否则只是结构示意）。

    一次 3D 建模约 4ms，而盒型下拉框每次建界面都要问 30 个盒型（两个客户稿页面
    各一遍），原来还有「sorted 的 key 问一次、addItem 再问一次」的重复——启动时
    纯为这一行提示文字跑 120 次建模。结果只取决于盒型，缓存即可。
    """
    try:
        from ui.preview3d import build_model
        return build_model(kind, 120, 80, 60).get('panels') is not None
    except Exception:
        return False


class _GuessSignals(QObject):
    done = Signal(object)


class _GuessTask(QRunnable):
    """后台认盒型：只做纯计算（kindfit 比对），不碰界面；结果用信号送回主线程。"""

    def __init__(self, crop):
        super().__init__()
        self.crop = crop
        self.signals = _GuessSignals()

    def run(self):
        try:
            cands = kindfit.guess(self.crop)
        except Exception:
            cands = []
        self.signals.done.emit(cands)


class FlatView(QWidget):
    """整页彩稿 + 刀线叠图。滚轮缩放、拖动平移、双击回到全页。

    「框选」模式下左键拖一个框，识别盒型时只看框里那一块（regionPicked）。
    """

    regionPicked = Signal(float, float, float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.art = None
        self.die = None
        self.extra = None           # 补出来的刀版（彩稿缺压痕线时按盒型补的）
        self.show_die = True
        self.region = None          # 识别范围（页面 mm）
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

    def set_extra(self, die):
        """补出来的刀版（可为空）。和彩稿同一套坐标，叠在上面看软件补了哪些线。"""
        self.extra = die
        self.update()

    def set_empty(self, text):
        self._empty = text
        self.art = self.die = self._pix = self.extra = None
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
        if self.show_die and self.extra is not None and self.extra.segments:
            for kind, color in EXTRA_COLORS.items():
                pen = QPen(QColor(color), 1.1 if kind != LINE_CUT else 1.4)
                if kind == LINE_CREASE:
                    pen.setStyle(Qt.DashLine)
                elif kind == LINE_GLUE:
                    pen.setStyle(Qt.DotLine)
                p.setPen(pen)
                for s in self.extra.segments:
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
                   '整页 %g×%g mm · 缩放 %d%%' % (self.art.w, self.art.h, round(self._zoom * 100))
                   + ('　·　橙色＝软件补的刀版' if self.extra is not None else ''))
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

    applied_to_plate = Signal()

    def __init__(self, plate=None, parent=None, compact=False):
        super().__init__(parent)
        self.plate = plate
        self.compact = bool(compact)
        self.doc = ClientDoc()
        self._model = None
        self._guess = []            # 识别出来的盒型候选
        self._guess_note = ''       # 识别结果的一句话
        self._guess_die = None      # 后台识别针对的那份刀版（回来时对不上就作废）
        self._kind_manual = False   # 用户自己选过盒型：这一份稿不再自动套
        self._region_manual = False
        self._art_cache = None      # 上一次贴到 3D 上的彩稿（按签名复用，别每次重缩）
        self._guess_timer = QTimer(self)
        self._guess_timer.setSingleShot(True)
        self._guess_timer.timeout.connect(self._run_deferred_guess)
        self._build()
        self._refresh_all()

    # ── 界面 ────────────────────────────────────────
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(10)
        if not self.compact:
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
        self.artwork_drop = ArtworkDropTarget()
        self.artwork_drop.paths_dropped.connect(self._on_dropped_paths)
        fl.addWidget(self.artwork_drop)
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
        # 能折的排前面（折起来才看得到刀线），不能折的标「只示意」
        _can = {k: _foldable(k) for k in KIND_LIST}       # 每个盒型只问一次
        _idx = {k: i for i, k in enumerate(KIND_LIST)}
        for k in sorted(KIND_LIST, key=lambda x: (not _can[x], _idx[x])):
            name = KIND_NAMES[k]
            self.cb_kind.addItem(name if _can[k] else name + ' · 只示意', k)
        self.cb_kind.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.cb_kind.currentIndexChanged.connect(self._on_kind)
        gb.addWidget(self.cb_kind)
        dims = QHBoxLayout()
        dims.setSpacing(3)
        self.ed_dim = {}
        for key, tip in (('L', '长'), ('W', '宽'), ('H', '高')):
            e = QLineEdit()
            e.setToolTip('%s（mm，内径）' % tip)
            e.setValidator(QDoubleValidator(1.0, 10000.0, 2, self))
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
        self.btn_guess = QPushButton('识别盒型')
        self.btn_guess.setToolTip('从客户刀版反推这是哪个盒型、多大尺寸。\n'
                                  '彩稿自己的刀版折得起来时只作参考，不替换结构。')
        self.btn_guess.clicked.connect(lambda: self._auto_kind(force=True))
        rowb.addWidget(self.btn_guess)
        gb.addLayout(rowb)
        self.btn_apply_plate = QPushButton('应用到制版画板')
        self.btn_apply_plate.setToolTip('把当前识别结果放到制版画板，继续编辑、自检和导出')
        self.btn_apply_plate.setVisible(bool(self.plate is not None and self.compact))
        self.btn_apply_plate.clicked.connect(self.apply_to_plate)
        gb.addWidget(self.btn_apply_plate)
        self.chk_auto = QCheckBox('打开稿件后先自动识别盒型')
        self.chk_auto.setChecked(True)
        self.chk_auto.setToolTip('认得准（相似度 ≥ %.2f）才自动套用；\n'
                                 '认不准只列候选，3D 先按客户刀版显示。' % kindfit.CONFIDENT)
        gb.addWidget(self.chk_auto)
        gb.addWidget(self._sub_label('彩稿自己的刀版折得起来时，3D 默认按它折；'
                                     '在这里选一个盒型就改按盒型折。'))
        lv.addWidget(g_box)

        g_view = QGroupBox('显示')
        vl = QVBoxLayout(g_view)
        vl.setSpacing(4)
        self.chk_die = QCheckBox('展开图上叠刀线')
        self.chk_die.setChecked(True)
        self.chk_die.toggled.connect(self._refresh_flat)
        vl.addWidget(self.chk_die)
        self.chk_art = QCheckBox('3D 上贴彩稿')
        self.chk_art.setChecked(True)
        self.chk_art.setToolTip('关掉就是白盒 + 刀线，方便对照图案和结构')
        self.chk_art.toggled.connect(self._apply_art)
        vl.addWidget(self.chk_art)
        vl.addWidget(self._sub_label('彩稿缺面板折线时，软件先按它自己已有的压痕位置补'
                                     '（展开图里橙色那几段），3D 按彩稿自己的刀版折、'
                                     '图案 1:1 贴上去；一条压痕都没有、补不出来时，'
                                     '才按选中的盒型补一套刀版。'))
        lv.addWidget(g_view)
        lv.addStretch(1)
        left_scroll.setWidget(lh)

        # 中：3D
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(6)
        self.lbl_warn = QLabel('')
        self.lbl_warn.setWordWrap(True)
        self.lbl_warn.setVisible(False)
        self.lbl_warn.setStyleSheet(
            'background:#FFF4CE; border:1px solid #F0C36D; border-radius:4px;'
            'padding:6px 8px; color:#5C4400;')
        ml.addWidget(self.lbl_warn)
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
        self.lbl_region.setToolTip('识别盒型时只看哪一块刀线（点「框选」在图上拖一个框）')
        self.btn_pick = QPushButton('框选')
        self.btn_pick.setCheckable(True)
        self.btn_pick.setToolTip('在展开图上按住左键拖一个框：识别盒型时只看框里的刀线\n'
                                 '（一页排了好几款时，不框就会把整页当成一只盒子）')
        self.btn_pick.toggled.connect(self._on_pick_mode)
        self.btn_whole = QPushButton('整页')
        self.btn_whole.setToolTip('取消框选，按整页刀线识别')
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
        self._kind_manual = False
        self._region_manual = False
        self.doc.clear_kind()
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

    def _on_dropped_paths(self, paths):
        if len(paths) != 1:
            self.status_hint('一次请拖入一份客户稿')
            return
        self.open_file(paths[0])

    def _after_load(self):
        self._auto_kind()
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
        self._kind_manual = False
        self._region_manual = False
        self._auto_kind()
        self._fill_pages()
        self._refresh_all()

    def redetect(self):
        """换个思路再认一次刀线（客户稿的线有时藏在图形组合里）。"""
        d = self.doc
        if not d.path or d.art is None or d.is_image:
            self.status_hint('先打开一页 PDF / AI 稿，图片没有可识别的矢量')
            return False
        ok, msg = d.reedetect_die()
        self._auto_kind()
        self._refresh_all()
        self.status_hint(msg if ok else ('没认出来：' + msg))
        return ok

    # ── 盒型 ────────────────────────────────────────
    def _auto_kind(self, force=False):
        """先认盒型，再做 3D。

        客户稿的刀版十有八九折不起来（压痕没画全），以前只能让用户自己猜一个
        盒型；猜错了图案和刀版对不上，3D 上就是一张灰模。这里拿客户刀线的
        线结构去比盒型库，认得准就直接套上。

        force=True 是用户点「识别盒型」：不管像不像都套最像的那个，并立刻重建 3D。
        """
        self._recognize(force)
        if force:
            self._rebuild()
            if self._guess_note:
                self.status_hint(self._guess_note)

    def _recognize(self, force=False):
        d = self.doc
        self._guess = []
        self._guess_note = ''
        if d.die is None or not d.die.segments:
            return
        if force:
            self._apply_cands(d.guess_kind(), force=True)
            return
        if d.can_fold_die:
            # 彩稿自己的刀版折得起来：结构就按它折，图案 1:1——库里的盒型面板位置
            # 和彩稿对不齐，套上去每个面都会取到别人的图案（12-09 用户报的
            # 「3D 和彩稿不一致」）。盒型照样要认（用户要的是「先认出盒型再看 3D」），
            # 认出来只当参考、不换结构。
            self._guess_note = self._own_fold_note()
        if self.chk_auto.isChecked():
            # 识别要 1.9s：载入时推到首帧画完之后、丢进后台线程，不卡开档。
            self._guess_timer.start(150)

    def _apply_cands(self, cands, force=False):
        """拿到候选之后：能按彩稿自己折的只补提示；折不起来的按置信度决定套不套。"""
        d = self.doc
        self._guess = cands
        if d.can_fold_die:
            self._guess_note = self._own_fold_note()
            return
        fold_why = d.fold_probe().get('why') or '压痕不全'
        if not cands:
            self._guess_note = ('这份刀版折不起来（%s），盒型也没认出来；'
                                '3D 先按平摊图显示，请在左边手动选一个盒型。' % fold_why)
            return
        best = cands[0]
        auto = force or (not self._kind_manual and best['score'] >= kindfit.CONFIDENT)
        if not auto:
            names = '、'.join('%s（%.2f）' % (c['name'], c['score']) for c in cands[:3])
            self._guess_note = ('这份刀版折不起来（%s），3D 先按平摊图显示。'
                                '盒型认不准，最像的是：%s。'
                                '点「识别盒型」可以强行套用最像的那个，也可以自己选。'
                                % (fold_why, names))
            return
        if not d.apply_guess(best):
            return
        if not build_model(d.kind, d.L, d.W, d.H).get('faces'):
            # 认对了盒型但这个尺寸建不出模型：宁可不套，也别给一个空白 3D
            d.clear_kind()
            self._guess_note = ('认出的盒型「%s」在 %g×%g×%g mm 下建不出模型，'
                                '请在左边手动调整尺寸或换一个盒型。'
                                % (best['name'], best['L'], best['W'], best['H']))
            return
        self._guess_note = '已自动识别盒型：%s' % kindfit.label(best)
        self._sync_kind_widgets()

    def _own_fold_note(self):
        """按彩稿自己的刀版折时的那句提示（认完盒型再补上「最像谁」）。"""
        d = self.doc
        added = d.added_die()
        n = len(added.segments) if added is not None else 0
        tail = ''
        if self._guess:
            best = self._guess[0]
            if best['score'] >= kindfit.CONFIDENT:
                tail = '；这份刀版最像「%s」（相似度 %.2f）' % (best['name'], best['score'])
            else:
                # 认不准就别点名：报一个 0.23 分的「最像」出去，用户会当成答案
                tail = '；盒型认不准，结构按彩稿自己的刀版折'
        return ('按彩稿自己的刀版折%s，图案 1:1 贴在各个面上%s。'
                % ('（软件补了 %d 段压痕）' % n if n else '', tail))

    def _run_deferred_guess(self):
        """首帧画完之后认盒型：识别放后台线程，界面不等它。"""
        d = self.doc
        if d.die is None or not d.die.segments or not self.chk_auto.isChecked():
            return
        segs = d.scope_segments()
        if not segs:
            return
        self._guess_die = d.die
        task = _GuessTask(Dieline(name='识别范围', kind='crop', width=0, height=0,
                                  segments=segs))
        task.signals.done.connect(self._guess_done)
        self._guess_task = task            # 留着引用，别让线程池里的对象被回收
        QThreadPool.globalInstance().start(task)

    def _guess_done(self, cands):
        """后台识别回来了：期间换过稿子或用户自己选过盒型，这份结果就作废。"""
        d = self.doc
        if d.die is None or d.die is not self._guess_die or self._kind_manual:
            return
        before = d.kind
        self._apply_cands(cands)
        if d.kind != before:
            self._rebuild()
        else:
            self._show_note()

    def _show_note(self):
        msg = self._guess_note
        self.lbl_warn.setText(msg)
        self.lbl_warn.setVisible(bool(msg))
        self._refresh_info()

    def _sync_kind_widgets(self):
        """把 doc 的盒型/尺寸回填到控件（不触发重算）。"""
        d = self.doc
        self.cb_kind.blockSignals(True)
        idx = self.cb_kind.findData(d.kind) if d.kind else 0
        self.cb_kind.setCurrentIndex(max(0, idx))
        self.cb_kind.blockSignals(False)
        for k, e in self.ed_dim.items():
            e.setText('%.0f' % getattr(d, k) if getattr(d, k) else '')

    def apply_to_plate(self):
        """把当前 3D 使用的结构落到制版画板。"""
        p = self.plate
        if p is None:
            return False
        d = self.doc
        kind = None
        dims = None
        if d.own_fold:
            g = d.own_die()
        elif d.kind:
            kind = d.kind
            dims = (d.L, d.W, d.H)
            g = box(kind, *dims)
        else:
            g = d.die
        if g is None or not g.segments:
            self.status_hint('还没有可应用到制版画板的刀线；请先打开稿件并识别刀线或选择盒型')
            return False
        p.apply_recognized_die(g, kind=kind, dims=dims, source=d.name or '客户稿')
        self.applied_to_plate.emit()
        self.status_hint('已应用到制版画板：%s' % g.name)
        return True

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
        self._kind_manual = True
        self._guess_note = ''
        self.doc.use_kind(kind, L, W, H, forced=True)
        self._sync_kind_widgets()
        self._rebuild()

    def _on_kind(self, *_):
        kind = self.cb_kind.currentData()
        self._guess_note = ''
        if not kind:
            self._kind_manual = True
            self.doc.clear_kind()
            self._rebuild()
            return
        try:
            L, W, H = (float(self.ed_dim[k].text() or v)
                       for k, v in (('L', 120), ('W', 80), ('H', 60)))
        except ValueError:
            return
        if not self.doc.use_kind(kind, L, W, H, forced=True):
            return
        self._kind_manual = True
        self._rebuild()

    # ── 识别范围 ────────────────────────────────────
    def _on_pick_mode(self, on):
        self.flat.pick_mode = bool(on)
        self.flat.setCursor(Qt.CrossCursor if on else Qt.OpenHandCursor)
        if on:
            self.status_hint('在右下展开图上拖一个框：识别盒型时只看框里的刀线')

    def _on_region_picked(self, x, y, w, h):
        self.doc.set_region(x, y, w, h)
        self._region_manual = True
        self.btn_pick.setChecked(False)
        self._rebuild()
        self.status_hint('识别范围已设为 %s；要重画就再点一次「框选」'
                         % self.doc.region_label())

    def _use_whole_page(self):
        self.doc.clear_region()
        self._region_manual = True
        self.btn_pick.setChecked(False)
        self._rebuild()
        self.status_hint('识别范围恢复为整页')

    # ── 3D ─────────────────────────────────────────
    def _rebuild(self):
        d = self.doc
        model = None
        self._flat = False
        die = d.die_for_view()
        own = d.own_die()
        if die is not None and die is own:
            # 彩稿自己的刀版：面板就是彩稿上的面板，贴图 1:1，不会串面
            model = build_model_from_dieline(die)
            if not model.get('faces'):
                model = None
        elif d.kind:
            model = build_model(d.kind, d.L, d.W, d.H)
            if not model.get('faces'):
                model = None
        elif d.die is not None:
            model = build_flat_model(d.die)
            self._flat = True
        if model is not None and not model.get('faces'):
            model = None
        self._model = model
        # 顶部警告条讲的是「这份稿子怎么处理的」。套了盒型之后就不再按客户刀版折了，
        # 保留打开时的提示会自相矛盾（选完盒型还写着「按彩稿自己的刀版折」）。
        msg = self._guess_note if d.own_fold else ''
        self.lbl_warn.setText(msg)
        self.lbl_warn.setVisible(bool(msg))
        if model is None:
            self.stack3d.setCurrentIndex(1)
            self.placeholder.setText(self._why_no_3d())
            self.sld_fold.setEnabled(False)
        else:
            self.preview.set_model(model)
            self.stack3d.setCurrentIndex(0)
            can_fold = model.get('panels') is not None and model.get('fixed_fold') is None
            self.preview.set_fold(1.0 if can_fold else 0.0)
            self.sld_fold.setEnabled(can_fold)
            self.lbl_fold.setText('折叠 %d%%' % self.sld_fold.value()
                                  if can_fold else ('平摊' if self._flat else '不可折叠'))
        self._apply_art()
        self._refresh_flat()
        self._refresh_info()
        self._refresh_stats()

    def _apply_art(self, *_):
        """把彩稿贴到 3D 的各个面上。

        贴图坐标必须和模型的面板是同一套：按彩稿自己的刀版折时，图案直接用整页稿
        1:1（每个面取到的都是它自己那一块）；套了盒型才需要把识别范围裁出来、
        竖排的转 90°、再对齐到刀版外框。

        贴图只跟「哪一页彩稿 + 哪个盒型 + 刀版外框」有关，折叠角度、面板怎么排都
        影响不到它。_rebuild 每次都调这里，以前每次都把 5906×2953 的整页稿重缩
        一遍（实测 160ms），拖滑块、换盒型就一卡一卡。算过一次就按签名留着。
        """
        d = self.doc
        self.preview.set_art(None, None)
        if self._model is None or not self.chk_art.isChecked() or d.art is None:
            return
        die = d.die_for_view()
        if die is None:
            die = d.die                      # 平摊图：客户自己的刀版坐标
        if die is None:
            return
        sig = (id(d.art), d.kind, d.rot90, d.fit, d.region, tuple(die.bounds))
        hit = self._art_cache
        if hit is not None and hit[0] == sig:
            self.preview.set_art(hit[1], hit[2])
            return
        art = d.art_for(die)
        if art is None:
            return
        im = art.image
        if max(im.width, im.height) > ART_MAX_PX:
            k = ART_MAX_PX / float(max(im.width, im.height))
            im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))),
                           Image.LANCZOS)
        img = _qimage(im)
        if img is None:
            return
        box = (art.x, art.y, art.w, art.h)
        self._art_cache = (sig, img, box, d.art)   # 留住 d.art，id 才不会被复用
        self.preview.set_art(img, box)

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
                    '客户稿只画了外轮廓、一条压痕都没有时，软件补不出折线；'
                    '点左边的「识别盒型」让软件反推这是哪个盒子，'
                    '或者自己选一个盒型看结构。'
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
        self.flat.set_extra(d.struct_die())
        # 按彩稿自己的刀版折时，「识别范围」不参与任何计算，画出来只会和橙色的
        # 补线混在一起
        self.flat.set_region(None if d.own_fold else d.region)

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
        note = getattr(self, '_guess_note', '')
        if approx and not m.get('exact'):
            # 「画的是近似体」必须压过一切其他说明：以前 _guess_note 优先级最高，
            # 打开客户稿时写下的「按彩稿自己的刀版折」会在换成盒型后继续显示，
            # 于是 3D 画着近似体、文字却说按客户刀版折（12-14 实测）。
            why = '3D 为结构近似：%s。' % approx
        elif note and d.own_fold:
            why = note
        elif self._flat:
            why = ('这份刀版缺压痕线，折不成立体，现在是平摊的刀版图；'
                   '在左边选个盒型可看结构。')
        tip = ['· ' + h for h in hints]
        if note:
            tip.insert(0, '· 盒型识别：' + note)
        if d.die_source:
            tip.insert(0, '· 刀线来源：%s' % {
                'dao': '稿件里的 dao / Die cut 专色层（原文件刀线）',
                'vector': '稿件里画在图案上的描边（原文件几何，误差 0）',
                'raster': '按图案外轮廓反推（约 1mm 精度，需核对）',
            }.get(d.die_source, d.die_source))
        tip.append('· 3D 画的是结构：白盒 + 刀线（裁切实线 / 压痕虚线 / 糊口点线），'
                   '有彩稿时按面贴图——图案先按识别盒型时的对齐关系落进刀版坐标，'
                   '再跟着面板一起折，所以每个面取到的都是它自己那一块')
        extra = d.struct_die()
        if extra is not None:
            if d.own_fold:
                tip.append('· 展开图里橙色那 %d 段是软件补的压痕：客户稿没画面板之间的'
                           '折线，按它自己已有的压痕位置补齐，3D 才折得起来；'
                           '图案不裁不缩，按原坐标贴在各个面上' % len(extra.segments))
            else:
                tip.append('· 展开图里橙色那套是软件补的刀版（%d 段）：彩稿只画了外轮廓、'
                           '没画面板压痕，按「%s」补齐后 3D 才折得起来'
                           % (len(extra.segments), KIND_NAMES.get(d.kind, d.kind)))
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
        self.lbl_region.setText(d.region_label())
        if self.compact:
            return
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
        if d.own_fold:
            self.stat_box_val.setText('客户刀版')
            self.stat_box_note.setText('按彩稿自己的刀版折')
        elif d.kind:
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
