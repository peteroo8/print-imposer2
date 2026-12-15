# -*- coding: utf-8 -*-
"""印刷制版工作台 —— 单窗口工作台布局（参照千牛）：左侧导航 + 顶栏 + 内容区 + 底部状态栏。

页面顺序：工作台 / 制版 / 拼版 / 报价。

- 左侧导航可折叠成纯图标栏；选中项左侧有橙色指示条。
- 顶栏：页名、盒型快搜（选中即跳到制版页并切盒型）、日期。
- 状态栏：随页面切换给出操作提示；快搜等动作的结果也在这里反馈。
- persist=True 时记住上次停留的页面和导航折叠状态，存程序目录下的 data/ui_state.json
  （旧版本存在 ~/.printworkbench_ui.json，首次启动自动搬过来）。
  直接构造 Workbench()（自检脚本、二次开发）不读也不写这个文件。
"""
import datetime
import sys

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QFrame, QStackedWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QButtonGroup, QWidget, QSizePolicy,
    QLineEdit, QCompleter,
)
from PySide6.QtGui import QFont, QIcon, QPainter, QColor
from PySide6.QtCore import Qt, QSize, QRectF

from ui import theme
from ui import icons
from ui.plate_page import PlatePage
from ui.client_page import ClientPage
from ui.impose_page import ImposePage
from ui.quote_page import QuotePage
from ui.home_page import HomePage
from core import appdata
from core.dieline import KIND_LIST, KIND_NAMES

# key, 页名, 图标名, 状态栏提示
PAGES = (
    ('home', '工作台', 'home', '概览当前状态；从「制版」开始，或直接用首页的快捷操作'),
    ('plate', '制版', 'plate', '选盒型 → 填长宽高 → 画板精修 → 导出刀版（PDF / DXF / SVG）'),
    ('client', '客户稿', 'cube', '打开客户的 PDF / 图片 → 看整页彩稿 → 套盒型看 3D 效果（图案不导出）'),
    ('impose', '拼版', 'impose', '输入产品长宽即可出大版；纸张、出血、叼口在「高级选项」里调整'),
    ('quote', '报价', 'quote', '单价全部自填，系统只算用纸量与数量；可从拼版结果带入'),
)
PAGE_TITLES = {k: t for k, t, _i, _h in PAGES}
PAGE_HINTS = {k: h for k, _t, _i, h in PAGES}

NAV_WIDE, NAV_NARROW = 208, 60
VERSION = 'v2.0'


class NavItem(QPushButton):
    """导航项：底色和左侧橙色指示条自己画，文字 / 图标交给样式表。"""

    def __init__(self, key, label, icon_name, parent=None):
        super().__init__(parent)
        self.key = key
        self.label = label
        self.icon_name = icon_name
        self.setProperty('Nav', True)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(label)
        self.setIconSize(QSize(18, 18))
        self.toggled.connect(self._retint)
        self._retint(False)

    def _retint(self, on):
        color = theme.ACCENT if on else theme.NAV_TEXT
        self.setIcon(icons.icon(self.icon_name, color, self.iconSize().width()))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        r = QRectF(self.rect())
        if self.isChecked():
            p.setBrush(QColor(theme.ACCENT_SOFT))
            p.drawRoundedRect(r, 8, 8)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(0, (r.height() - 16) / 2, 3, 16), 1.5, 1.5)
        elif self.underMouse():
            p.setBrush(QColor(theme.NAV_HOVER))
            p.drawRoundedRect(r, 8, 8)
        p.end()
        super().paintEvent(event)


class Workbench(QMainWindow):
    def __init__(self, persist=False, parent=None):
        super().__init__(parent)
        self.persist = bool(persist)
        self.nav_collapsed = False
        self.current_key = 'home'
        self.setWindowTitle('印刷制版工作台  %s' % VERSION)
        # 窗口图标 = 橙色圆角底 + 白色刀版图形（透明底上的白图形在任务栏上看不见）
        self.setWindowIcon(QIcon(icons.pixmap('plate', '#ffffff', 32, badge=theme.ACCENT)))
        screen = QApplication.primaryScreen().availableGeometry()
        w = min(1360, max(900, screen.width() - 40))
        h = min(840, max(620, screen.height() - 60))
        self.resize(w, h)
        self.setFont(QFont('Microsoft YaHei', 10))

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.nav_frame = self._build_nav()

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self._build_topbar())

        self.stack = QStackedWidget()
        # 不让某一页（如报价表格）的最小高度撑大整个内容区，否则其它页底部控件会被裁掉
        self.stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.plate = PlatePage()
        self.client = ClientPage(self.plate)
        self.impose = ImposePage(self.plate)
        self.quote = QuotePage(self.plate, self.impose)
        self.home = HomePage(self.plate, self.impose, self.quote)
        self.home.enter_requested.connect(self.show_page)
        self.home.action_requested.connect(self.run_action)
        self.home.kind_requested.connect(lambda k: self.jump_to_kind(KIND_NAMES[k]))
        self.page_map = {
            'home': self.home,
            'plate': self.plate,
            'client': self.client,
            'impose': self.impose,
            'quote': self.quote,
        }
        for p in (self.home, self.plate, self.client, self.impose, self.quote):
            self.stack.addWidget(p)
        right.addWidget(self.stack, 1)
        right.addWidget(self._build_statusbar())

        root.addWidget(self.nav_frame)
        root.addLayout(right, 1)
        self.setCentralWidget(central)
        # 必须等页面挂到主窗口对象树后再统一居中：此时 findChildren 才能遍历到各页控件
        theme.center_combos(self)
        theme.center_forms(self)

        self._apply_state(self._load_state())

    # ── 左侧导航 ────────────────────────────────
    def _build_nav(self):
        nav = QFrame()
        nav.setObjectName('SideBar')
        nav.setFixedWidth(NAV_WIDE)
        nv = QVBoxLayout(nav)
        nv.setContentsMargins(10, 12, 10, 12)
        nv.setSpacing(2)

        brand = QHBoxLayout()
        brand.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(icons.pixmap('plate', '#ffffff', 20, badge=theme.ACCENT))
        logo.setFixedSize(34, 34)
        logo.setAlignment(Qt.AlignCenter)
        self.brand_text = QWidget()
        bt = QVBoxLayout(self.brand_text)
        bt.setContentsMargins(0, 0, 0, 0)
        bt.setSpacing(0)
        name = QLabel('印刷制版工作台')
        name.setObjectName('BrandName')
        sub = QLabel('PRINT WORKBENCH')
        sub.setObjectName('BrandSub')
        bt.addWidget(name)
        bt.addWidget(sub)
        brand.addWidget(logo)
        brand.addWidget(self.brand_text)
        nv.addLayout(brand)
        nv.addSpacing(16)

        self.nav_section = QLabel('工作区')
        self.nav_section.setObjectName('NavSection')
        nv.addWidget(self.nav_section)
        self.nav_group = QButtonGroup()
        self.nav_group.setExclusive(True)
        for key, title, ic, _hint in PAGES:
            b = NavItem(key, title, ic)
            b.clicked.connect(lambda _, k=key: self.show_page(k))
            self.nav_group.addButton(b)
            setattr(self, 'nav_' + key, b)
            nv.addWidget(b)
        nv.addStretch(1)

        user = QHBoxLayout()
        user.setSpacing(8)
        avatar = QLabel()
        avatar.setPixmap(icons.pixmap('user', theme.ACCENT, 16, badge=theme.ACCENT_SOFT))
        avatar.setFixedSize(30, 30)
        avatar.setAlignment(Qt.AlignCenter)
        self.user_text = QWidget()
        ut = QVBoxLayout(self.user_text)
        ut.setContentsMargins(0, 0, 0, 0)
        ut.setSpacing(0)
        un = QLabel('本机用户')
        un.setObjectName('NavUserName')
        us = QLabel('数据不上传')
        us.setObjectName('NavUserSub')
        ut.addWidget(un)
        ut.addWidget(us)
        user.addWidget(avatar)
        user.addWidget(self.user_text)
        nv.addLayout(user)
        return nav

    def toggle_nav(self, collapsed=None):
        """折叠 / 展开左侧导航。不传参数则在两种状态间切换。"""
        collapsed = (not self.nav_collapsed) if collapsed is None else bool(collapsed)
        if collapsed == self.nav_collapsed:
            return
        self.nav_collapsed = collapsed
        narrow = NAV_NARROW if collapsed else NAV_WIDE
        self.nav_frame.setFixedWidth(narrow)
        for w in (self.brand_text, self.nav_section, self.user_text):
            w.setVisible(not collapsed)
        # 展开时图标靠左、文字紧跟其后；折叠后两侧留白相等，图标正好居中
        pad = 10 if not collapsed else (narrow - 20 - 20) // 2
        self.nav_frame.setStyleSheet('QPushButton[Nav="true"] { padding: 0 %dpx; }' % pad)
        for key, title, ic, _hint in PAGES:
            b = getattr(self, 'nav_' + key)
            b.setIconSize(QSize(20, 20) if collapsed else QSize(18, 18))
            b.setText('' if collapsed else title)
            b._retint(b.isChecked())
        self.btn_menu.setToolTip('展开左侧导航' if collapsed else '折叠左侧导航')

    # ── 顶栏 ────────────────────────────────────
    def _build_topbar(self):
        bar = QFrame()
        bar.setObjectName('TopBar')
        bar.setFixedHeight(46)
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 0, 16, 0)
        h.setSpacing(6)

        self.btn_menu = QPushButton()
        self.btn_menu.setProperty('Ghost', True)
        self.btn_menu.setIcon(icons.icon('menu', theme.NAV_TEXT, 18))
        self.btn_menu.setIconSize(QSize(18, 18))
        self.btn_menu.setFixedSize(30, 30)
        self.btn_menu.setToolTip('折叠左侧导航')
        self.btn_menu.clicked.connect(lambda: self.toggle_nav())
        h.addWidget(self.btn_menu)

        self.btn_crumb_home = QPushButton('工作台')
        self.btn_crumb_home.setProperty('Link', True)
        self.btn_crumb_home.setToolTip('回到工作台首页')
        self.btn_crumb_home.clicked.connect(lambda: self.show_page('home'))
        self.lbl_crumb_sep = QLabel('/')
        self.lbl_crumb_sep.setObjectName('CrumbSep')
        self.top_title = QLabel('工作台')
        self.top_title.setObjectName('CrumbCur')
        h.addWidget(self.btn_crumb_home)
        h.addWidget(self.lbl_crumb_sep)
        h.addWidget(self.top_title)
        h.addStretch(1)

        # 盒型快搜：下拉按「包含」匹配，选中即跳到制版页并切换盒型
        self.search = QLineEdit()
        self.search.setProperty('Search', True)
        self.search.setPlaceholderText('搜索盒型，如：飞机盒')
        self.search.setFixedWidth(220)
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon('search', theme.TEXT_SUB, 16), QLineEdit.LeadingPosition)
        self.search.setToolTip('输入盒型名称，回车或从下拉里选中：跳到「制版」页并切换到该盒型')
        names = [KIND_NAMES[k] for k in KIND_LIST]
        self._kind_by_name = dict(zip(names, KIND_LIST))
        comp = QCompleter(names, self.search)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setFilterMode(Qt.MatchContains)
        comp.setMaxVisibleItems(12)
        self.search.setCompleter(comp)
        comp.activated.connect(self._on_search)
        self.search.returnPressed.connect(self._on_search_enter)
        h.addWidget(self.search)

        d = datetime.date.today()
        self.lbl_date = QLabel('%d月%d日 周%s' % (d.month, d.day, '一二三四五六日'[d.weekday()]))
        self.lbl_date.setObjectName('TopDate')
        h.addWidget(self.lbl_date)
        return bar

    def _on_search(self, text):
        if self.jump_to_kind(text):
            self.search.clear()

    def _on_search_enter(self):
        text = self.search.text().strip()
        if not text:
            return
        if not self.jump_to_kind(text):
            self.notify('未找到与「%s」匹配的盒型（可试试：飞机盒、锁底、书型盒）' % text)

    def jump_to_kind(self, name):
        """按名称切换盒型并跳到制版页。找不到返回 False，且不改动当前状态。"""
        name = (name or '').strip()
        kind = self._kind_by_name.get(name)
        if kind is None and name:
            hits = [k for n, k in self._kind_by_name.items() if name in n]
            if len(hits) == 1:
                kind = hits[0]
        if kind is None:
            return False
        self.show_page('plate')
        self.plate.select_kind(kind)
        self.notify('已切换到盒型：%s' % KIND_NAMES[kind])
        return True

    # ── 状态栏 ──────────────────────────────────
    def _build_statusbar(self):
        sb = QFrame()
        sb.setObjectName('StatusBar')
        sb.setFixedHeight(26)
        h = QHBoxLayout(sb)
        h.setContentsMargins(12, 0, 12, 0)
        h.setSpacing(6)
        dot = QLabel()
        dot.setObjectName('StatusDot')
        dot.setFixedSize(6, 6)
        self.status_label = QLabel('就绪')
        self.status_label.setObjectName('StatusLabel')
        right = QLabel('参数化盒型 %d 种 · 本机运行 · %s' % (len(KIND_LIST), VERSION))
        right.setObjectName('StatusRight')
        h.addWidget(dot, 0, Qt.AlignVCenter)
        h.addWidget(self.status_label)
        h.addStretch(1)
        h.addWidget(right)
        return sb

    def notify(self, text):
        """在状态栏给出一句反馈（不打断操作）。"""
        self.status_label.setText(text)

    # ── 切页与动作 ──────────────────────────────
    def show_page(self, key):
        if key not in self.page_map:
            return
        self.current_key = key
        if key == 'home':
            self.home.refresh()
        self.stack.setCurrentWidget(self.page_map[key])
        getattr(self, 'nav_' + key).setChecked(True)
        on_home = (key == 'home')
        self.btn_crumb_home.setVisible(not on_home)
        self.lbl_crumb_sep.setVisible(not on_home)
        self.top_title.setText(PAGE_TITLES[key])
        self.status_label.setText(PAGE_HINTS[key])

    def run_action(self, name):
        """首页「快捷操作」：切到对应页面并执行。"""
        if name == 'quick_impose':
            self.show_page('impose')
            # 这条快捷操作就是来手动输尺寸的：拼版页默认联动制版页，先解开
            self.impose.chk_use_plate.setChecked(False)
            self.impose.ed_prod_w.setFocus()
            self.impose.ed_prod_w.selectAll()
            self.notify('填好产品长宽后点「生成拼版图」')
        elif name == 'edit_current':
            self.show_page('plate')
        elif name == 'check':
            self.show_page('plate')
            self.plate.check_dieline()
        elif name == 'pull_quote':
            self.show_page('quote')
            self.quote.pull_from_impose()

    # ── 记住上次界面状态（仅 persist=True）──────
    def _state_path(self):
        return appdata.state_path()

    def _load_state(self):
        if not self.persist:
            return {}
        try:
            appdata.migrate_dict(appdata.legacy_path(appdata.LEGACY_STATE),
                                 self._state_path())
        except OSError:
            pass
        st = appdata.read_json(self._state_path(), {})
        return st if isinstance(st, dict) else {}

    def _apply_state(self, st):
        if st.get('nav_collapsed'):
            self.toggle_nav(True)
        key = st.get('page')
        self.show_page(key if key in self.page_map else 'home')

    def _save_state(self):
        try:
            appdata.write_json_atomic(
                self._state_path(),
                {'page': self.current_key, 'nav_collapsed': self.nav_collapsed})
        except OSError:
            pass   # 状态文件写不进去不影响使用，下次照常打开

    def closeEvent(self, event):
        if self.persist:
            self._save_state()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    theme.apply(app)
    w = Workbench(persist=True)
    w.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()

