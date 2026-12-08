# -*- coding: utf-8 -*-
"""工作台首页（参照千牛工作台）：一进来就能看到「现在什么状态、接下来去哪」。

- 数据概览条：参数化盒型数 / 当前盒型 / 拼版每版数 / 最新报价，全部取各页面的真实结果。
- 常用应用：制版 / 拼版 / 报价 三张入口卡。
- 快捷操作：把最常做的几步动作直接列出来，点了就跳到对应页面并执行。
- 推荐流程：制版 → 拼版 → 报价 的标准顺序，点任一步进入对应页面。

本页只读不写：不保存任何文件。
"""
import datetime

from PySide6.QtWidgets import (
    QWidget, QFrame, QLabel, QPushButton, QScrollArea, QVBoxLayout, QHBoxLayout, QGridLayout,
    QSizePolicy,
)
from PySide6.QtCore import Qt, Signal

from core.dieline import KIND_LIST, KIND_NAMES
from ui import theme
from ui.icons import pixmap

# 首页「常用盒型」胶囊的顺序（key 见 core.dieline.KIND_NAMES）；缺失的 key 会被自动跳过
COMMON_KINDS = ('mailer', 'tube', 'lidbase', 'drawer', 'crashlock', 'snaplock',
                'pizza', 'book', 'window', 'display', 'tray', 'hinge')


def _fixed_height(widget):
    """卡片高度由内容决定、不随窗口拉伸（否则两张并排卡片会一大一小）。"""
    widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return widget


class _Card(QFrame):
    """首页所有可点击卡片的基类。

    - 用属性 prop（EntryCard / KpiCell / QuickRow）选中样式表里对应的规则。
    - 样式背景与悬停显式打开；普通 QFrame 上的 :hover 重绘 Qt 不保证触发，
      所以鼠标移入 / 移出时主动 update()，保证悬停变色一定看得见。
    """

    def __init__(self, prop):
        super().__init__()
        self.setProperty(prop, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_Hover, True)
        self.setCursor(Qt.PointingHandCursor)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()


class EntryCard(_Card):
    """应用入口卡：图标徽章 + 名称 + 一句说明。点击发出 key。"""
    clicked = Signal(str)

    def __init__(self, key, title, desc, icon_name, tone):
        super().__init__('EntryCard')
        self.key = key
        self.setToolTip('进入「%s」' % title)
        self.setFixedHeight(112)
        fg, bg = theme.TONES[tone]
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 12, 12)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        badge = QLabel()
        badge.setPixmap(pixmap(icon_name, fg, 22, badge=bg))
        badge.setFixedSize(40, 40)
        arrow = QLabel()
        arrow.setPixmap(pixmap('chevron', theme.TEXT_SUB, 16))
        top.addWidget(badge)
        top.addStretch(1)
        top.addWidget(arrow, 0, Qt.AlignVCenter)
        v.addLayout(top)
        t = QLabel(title)
        t.setObjectName('CardTitle')
        v.addWidget(t)
        d = QLabel(desc)
        d.setObjectName('CardDesc')
        d.setWordWrap(True)
        v.addWidget(d)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.key)
        super().mousePressEvent(event)


class KpiCell(_Card):
    """概览条里的一格：标签 + 大数字 + 说明。点击发出要跳转的页面 key。"""
    clicked = Signal(str)

    def __init__(self, page, label, icon_name, tone):
        super().__init__('KpiCell')
        self.page = page
        self.setToolTip('点击进入「%s」' % label)
        fg, _bg = theme.TONES[tone]
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 10, 14, 10)
        v.setSpacing(2)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        ic = QLabel()
        ic.setPixmap(pixmap(icon_name, fg, 14))
        ic.setFixedSize(14, 14)
        lab = QLabel(label)
        lab.setObjectName('StatLabel')
        head.addWidget(ic)
        head.addWidget(lab)
        head.addStretch(1)
        self.value = QLabel('—')
        self.value.setObjectName('StatValue')
        self.note = QLabel('')
        self.note.setObjectName('StatNote')
        v.addLayout(head)
        v.addWidget(self.value)
        v.addWidget(self.note)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.page)
        super().mousePressEvent(event)


class QuickRow(_Card):
    """快捷操作的一行：图标 + 文字 + 箭头。"""
    clicked = Signal()

    def __init__(self, icon_name, text):
        super().__init__('QuickRow')
        self.setFixedHeight(34)
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 0, 8, 0)
        h.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(pixmap(icon_name, theme.ACCENT, 16))
        ic.setFixedSize(16, 16)
        self.label = QLabel(text)
        self.label.setObjectName('QuickText')
        ch = QLabel()
        ch.setPixmap(pixmap('chevron', theme.TEXT_SUB, 14))
        h.addWidget(ic, 0, Qt.AlignVCenter)
        h.addWidget(self.label, 1)
        h.addWidget(ch, 0, Qt.AlignVCenter)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class StepRow(_Card):
    """推荐流程的一步：序号圆徽 + 标题 + 说明。点击发出要进入的页面 key。"""
    clicked = Signal(str)

    def __init__(self, num, title, sub, page):
        super().__init__('QuickRow')
        self.page = page
        self.setFixedHeight(42)
        self.setToolTip('进入「%s」' % title)
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 0, 8, 0)
        h.setSpacing(10)
        n = QLabel(str(num))
        n.setObjectName('StepNum')
        n.setFixedSize(22, 22)
        n.setAlignment(Qt.AlignCenter)
        v = QVBoxLayout()
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        t = QLabel(title)
        t.setObjectName('StepTitle')
        s = QLabel(sub)
        s.setObjectName('StepSub')
        v.addWidget(t)
        v.addWidget(s)
        h.addWidget(n, 0, Qt.AlignVCenter)
        h.addLayout(v, 1)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.page)
        super().mousePressEvent(event)


class HomePage(QWidget):
    """主窗口的「工作台」页。只读各页面的状态，不改动它们。"""

    enter_requested = Signal(str)     # 请求切到某页：home / plate / impose / quote
    action_requested = Signal(str)    # 快捷操作名：quick_impose / edit_current / check / pull_quote
    kind_requested = Signal(str)      # 请求打开某个盒型（core.dieline 的盒型 key）

    def __init__(self, plate, impose, quote, parent=None):
        super().__init__(parent)
        self.plate = plate
        self.impose = impose
        self.quote = quote
        self.entry_cards = []
        self._build()
        self.refresh()

    # ── 界面 ────────────────────────────────────
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(20, 16, 20, 14)
        v.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        # 问候
        greet = QVBoxLayout()
        greet.setSpacing(1)
        self.lbl_greet = QLabel('')
        self.lbl_greet.setObjectName('Greeting')
        self.lbl_greet_sub = QLabel('制版 → 拼版 → 报价 一条线走完；左侧导航或下方入口随时切换。')
        self.lbl_greet_sub.setObjectName('GreetingSub')
        greet.addWidget(self.lbl_greet)
        greet.addWidget(self.lbl_greet_sub)
        v.addLayout(greet)
        hour = datetime.datetime.now().hour
        self.lbl_greet.setText('%s，今天做哪个盒型？' % (
            '夜深了' if hour < 6 else '上午好' if hour < 12 else '中午好' if hour < 14
            else '下午好' if hour < 18 else '晚上好'))

        # 数据概览条
        kpi = _fixed_height(theme.card())
        kpi.setFixedHeight(92)
        kh = QHBoxLayout(kpi)
        kh.setContentsMargins(6, 6, 6, 6)
        kh.setSpacing(0)
        specs = (
            ('kinds', 'plate', '参数化盒型', 'plate', 'accent'),
            ('current', 'plate', '当前盒型', 'lines', 'blue'),
            ('slot', 'impose', '拼版 · 每版', 'impose', 'green'),
            ('total', 'quote', '最新报价', 'quote', 'violet'),
        )
        for i, (key, page, label, ic, tone) in enumerate(specs):
            if i:
                line = QFrame()
                line.setObjectName('VLine')
                line.setFixedSize(1, 46)
                kh.addWidget(line, 0, Qt.AlignVCenter)
            cell = KpiCell(page, label, ic, tone)
            cell.clicked.connect(self.enter_requested)
            kh.addWidget(cell, 1)
            setattr(self, key + '_cell', cell)
            setattr(self, key + '_value', cell.value)
            setattr(self, key + '_note', cell.note)
        v.addWidget(kpi)

        # 常用应用
        v.addWidget(theme.section_title('常用应用'))
        grid = QGridLayout()
        grid.setSpacing(12)
        grid.setContentsMargins(0, 0, 0, 0)
        n = len(KIND_LIST)
        entries = (
            ('plate', '制版', '%d 种参数化盒型，精细编辑画板，导出 PDF / DXF / SVG' % n, 'plate', 'accent'),
            ('client', '客户稿 3D', '打开客户 PDF / 图片，套盒型看立体效果', 'cube', 'violet'),
            ('impose', '拼版', '输入尺寸快速出大版，纸张比选，输出拼版 PDF', 'impose', 'blue'),
            ('quote', '报价', '单价全部自填，系统只算用纸量与数量', 'quote', 'green'),
        )
        for i, (key, title, desc, ic, tone) in enumerate(entries):
            c = EntryCard(key, title, desc, ic, tone)
            c.clicked.connect(self.enter_requested)
            grid.addWidget(c, 0, i)
            grid.setColumnStretch(i, 1)
            self.entry_cards.append(c)
        v.addLayout(grid)

        # 常用盒型：点一下直接到制版页打开（与顶栏快搜走同一个入口）
        v.addWidget(theme.section_title('常用盒型'))
        kinds_card = _fixed_height(theme.card())
        kg = QGridLayout(kinds_card)
        kg.setContentsMargins(10, 10, 10, 10)
        kg.setSpacing(8)
        self.kind_chips = []
        cols = 6
        for i, k in enumerate(k for k in COMMON_KINDS if k in KIND_NAMES):
            b = QPushButton(KIND_NAMES[k])
            b.setProperty('Pill', True)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip('在「制版」页打开：%s' % KIND_NAMES[k])
            b.clicked.connect(lambda _checked=False, kk=k: self.kind_requested.emit(kk))
            kg.addWidget(b, i // cols, i % cols)
            self.kind_chips.append(b)
        v.addWidget(kinds_card)

        # 快捷操作 + 推荐流程
        row = QHBoxLayout()
        row.setSpacing(12)
        left = _fixed_height(theme.card())
        lv = QVBoxLayout(left)
        lv.setContentsMargins(10, 12, 10, 12)
        lv.setSpacing(4)
        lv.addWidget(theme.section_title('快捷操作'))
        self._quick = {}
        for name, ic, text in (
            ('quick_impose', 'bolt', '输入产品尺寸，快速拼版'),
            ('edit_current', 'plate', '继续编辑当前盒型'),
            ('check', 'shield', '刀版自检：检查刀线是否闭合'),
            ('pull_quote', 'quote', '把拼版结果带入报价'),
        ):
            q = QuickRow(ic, text)
            q.clicked.connect(lambda n=name: self.action_requested.emit(n))
            lv.addWidget(q)
            self._quick[name] = q

        right = _fixed_height(theme.card())
        rv = QVBoxLayout(right)
        rv.setContentsMargins(10, 12, 10, 12)
        rv.setSpacing(4)
        rv.addWidget(theme.section_title('推荐流程'))
        for num, title, sub, page in (
            (1, '选盒型，填长宽高', '参数化盒型全图自动重算', 'plate'),
            (2, '精修刀线并自检', '画板编辑，导出 PDF / DXF / SVG', 'plate'),
            (3, '排大版，选纸张', '快速出图，叼口 / 出血可调', 'impose'),
            (4, '核对用纸与报价', '单价自填，明细一目了然', 'quote'),
        ):
            s = StepRow(num, title, sub, page)
            s.clicked.connect(self.enter_requested)
            rv.addWidget(s)
        rv.addStretch(1)
        self.lbl_local = QLabel('')
        self.lbl_local.setObjectName('StepSub')
        rv.addWidget(self.lbl_local)

        row.addWidget(left, 10)
        row.addWidget(right, 9)
        v.addLayout(row)
        v.addStretch(1)

    # ── 数据 ────────────────────────────────────
    def refresh(self):
        """从各页面读取当前状态，刷新概览与快捷操作文字。"""
        g = getattr(self.plate, 'dieline', None)
        ck = getattr(self.plate, 'current_kind', None)
        self.kinds_value.setText(str(len(KIND_LIST)))
        self.kinds_note.setText('种参数化结构')
        self.current_value.setText(KIND_NAMES.get(ck, '—') if ck else '—')
        self.current_note.setText('展开 %g × %g mm' % (g.width, g.height) if g is not None
                                  else '到「制版」页选择盒型')
        r = getattr(self.impose, 'result', None)
        if r is not None:
            self.slot_value.setText(str(r.count))
            self.slot_note.setText('%g×%g 纸 · 利用率 %d%%' % (r.sheet_w, r.sheet_h, round(r.utilization * 100)))
        else:
            self.slot_value.setText('—')
            self.slot_note.setText('到「拼版」页生成大版')
        q = getattr(self.quote, 'result', None)
        if q is not None:
            self.total_value.setText('¥%.2f' % q.total)
            self.total_note.setText('单个 ¥%.4f' % (q.unit_price or 0))
        else:
            self.total_value.setText('—')
            self.total_note.setText('到「报价」页计算')

        if ck:
            self._quick['edit_current'].label.setText('继续编辑：%s' % KIND_NAMES.get(ck, '当前盒型'))
        else:
            self._quick['edit_current'].label.setText('到「制版」页选一个盒型')
        if r is not None:
            self._quick['pull_quote'].label.setText('把拼版结果（每版 %d 个）带入报价' % r.count)
        else:
            self._quick['pull_quote'].label.setText('拼版后把每版件数带入报价')

        try:
            n = len(self.plate._read_layouts())      # 与制版页统计卡同一数据源
        except Exception:
            n = 0
        self.lbl_local.setText('本机数据：我的版式 %d 个 · 所有数据只保存在本机' % n)

    def enter(self, key):
        self.enter_requested.emit(key)
