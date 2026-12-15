# -*- coding: utf-8 -*-
"""拼版设计工坊：按项目 → 设计 → 拼版 → 报价组织的桌面工作流。"""
import datetime
import os
import sys

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QFrame, QStackedWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QButtonGroup, QWidget, QSizePolicy,
)
from PySide6.QtGui import QFont, QIcon
from PySide6.QtCore import Qt, QSize, QEvent

from ui import theme, icons
from ui.plate_page import PlatePage
from ui.impose_page import ImposePage
from ui.quote_page import QuotePage
from ui.project_page import ProjectPage
from ui.drop_target import ArtworkDropTarget
from core import appdata
from core.dieline import KIND_LIST, KIND_NAMES


PAGES = (
    ('home', '项目', 'home', '新建盒型设计、导入客户稿或直接试排'),
    ('plate', '设计', 'plate', '选择结构、调整成品尺寸，精修刀线并进行检查'),
    ('impose', '拼版', 'impose', '自动排版、比较纸张、调整盒位并导出大版'),
    ('quote', '报价', 'quote', '带入拼版数量，填写成本并生成报价单'),
)
PAGE_TITLES = {k: t for k, t, _i, _h in PAGES}
PAGE_HINTS = {k: h for k, _t, _i, h in PAGES}
VERSION = 'v3.5'
CUSTOM_ARTWORK_EXTENSIONS = {'.pdf', '.ai', '.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff'}


class NavItem(QPushButton):
    """Horizontal stage button; its style is fully controlled by the application theme."""

    def __init__(self, key, label, icon_name, parent=None):
        super().__init__(label, parent)
        self.key = key
        self.setProperty('Nav', True)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(label)
        self.setIconSize(QSize(17, 17))
        self.setIcon(icons.icon(icon_name, '#a9bac7', 17))


class Workbench(QMainWindow):
    def __init__(self, persist=False, parent=None):
        super().__init__(parent)
        self.persist = bool(persist)
        self.nav_collapsed = False
        self.current_key = 'home'
        self.setWindowTitle('拼版设计工坊  %s' % VERSION)
        self.setAcceptDrops(True)
        self.setWindowIcon(QIcon(icons.pixmap('plate', '#ffffff', 32, badge=theme.ACCENT)))
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440, max(1040, screen.width() - 40)),
                    min(900, max(680, screen.height() - 60)))
        self.setFont(QFont('Microsoft YaHei', 10))

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.nav_frame = self._build_nav()
        root.addWidget(self.nav_frame, 0)

        workspace = QWidget()
        workspace.setObjectName('Workspace')
        work_layout = QVBoxLayout(workspace)
        work_layout.setContentsMargins(0, 0, 0, 0)
        work_layout.setSpacing(0)
        work_layout.addWidget(self._build_topbar())

        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.plate = PlatePage()
        self.client = self.plate.client_workspace
        self.impose = ImposePage(self.plate)
        self.quote = QuotePage(self.plate, self.impose)
        self.home = ProjectPage(self.plate, self.impose, self.quote)
        self.home.enter_requested.connect(self.show_page)
        self.home.action_requested.connect(self.run_action)
        self.home.kind_requested.connect(lambda k: self.jump_to_kind(KIND_NAMES[k]))
        self.home.design_requested.connect(self._start_design)
        self.home.impose_requested.connect(self._start_impose)
        self.home.client_requested.connect(self._open_client)
        self.home.artwork_drop.paths_dropped.connect(self._open_dropped_artwork)
        self.page_map = {
            'home': self.home,
            'plate': self.plate,
            'client': self.plate,  # customer artwork is a tab within the design workspace
            'impose': self.impose,
            'quote': self.quote,
        }
        for page in (self.home, self.plate, self.impose, self.quote):
            self.stack.addWidget(page)
        work_layout.addWidget(self.stack, 1)
        work_layout.addWidget(self._build_statusbar())
        root.addWidget(workspace, 1)
        self.setCentralWidget(central)

        # 文件拖到窗口任意位置时显示明确的落点提示；导入由下面的事件过滤器统一处理。
        self.drop_overlay = QFrame(central)
        self.drop_overlay.setObjectName('FileDropOverlay')
        self.drop_overlay.setAttribute(Qt.WA_StyledBackground, True)
        self.drop_overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        overlay_layout = QVBoxLayout(self.drop_overlay)
        overlay_layout.setAlignment(Qt.AlignCenter)
        overlay_title = QLabel('松开鼠标，导入客户稿')
        overlay_title.setObjectName('FileDropTitle')
        overlay_subtitle = QLabel('支持 PDF · AI · PNG · JPG · BMP · TIFF')
        overlay_subtitle.setObjectName('FileDropSubtitle')
        overlay_layout.addWidget(overlay_title, 0, Qt.AlignCenter)
        overlay_layout.addWidget(overlay_subtitle, 0, Qt.AlignCenter)
        self.drop_overlay.setGeometry(central.rect())
        self.drop_overlay.hide()
        for widget in self.findChildren(QWidget):
            # Qt 只把文件拖放事件送给明确接受拖放的控件；让主工作区的各个页面和控件
            # 都成为目标，避免只有客户稿/3D 页里的专用框能收到文件。
            parent = widget.parentWidget()
            inside_drop_target = isinstance(widget, ArtworkDropTarget)
            while parent is not None and not inside_drop_target:
                inside_drop_target = isinstance(parent, ArtworkDropTarget)
                parent = parent.parentWidget()
            if inside_drop_target:
                continue
            widget.setAcceptDrops(True)
            widget.installEventFilter(self)

        theme.center_combos(self)
        theme.center_forms(self)
        self._apply_state(self._load_state())

    def _build_topbar(self):
        bar = QFrame()
        bar.setObjectName('TopBar')
        bar.setFixedHeight(62)
        h = QHBoxLayout(bar)
        h.setContentsMargins(26, 0, 28, 0)
        h.setSpacing(12)
        self.top_title = QLabel('项目')
        self.top_title.setObjectName('CrumbCur')
        h.addWidget(self.top_title)
        h.addStretch(1)
        local = QLabel('本机工作区')
        local.setObjectName('WorkspaceChip')
        h.addWidget(local)
        self.lbl_date = QLabel(datetime.date.today().strftime('%Y.%m.%d'))
        self.lbl_date.setObjectName('TopDate')
        h.addWidget(self.lbl_date)
        return bar

    def _build_nav(self):
        nav = QFrame()
        nav.setObjectName('StageBar')
        nav.setFixedWidth(226)
        nav.setAttribute(Qt.WA_StyledBackground, True)
        row = QVBoxLayout(nav)
        row.setContentsMargins(17, 20, 17, 18)
        row.setSpacing(7)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 2, 0, 18)
        brand_row.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(icons.pixmap('plate', '#ffffff', 21, badge=theme.ACCENT))
        logo.setFixedSize(38, 38)
        logo.setAlignment(Qt.AlignCenter)
        brand_row.addWidget(logo)
        brand = QVBoxLayout()
        brand.setContentsMargins(0, 0, 0, 0)
        brand.setSpacing(1)
        name = QLabel('拼版设计工坊')
        name.setObjectName('BrandName')
        sub = QLabel('PLATEFLOW STUDIO')
        sub.setObjectName('BrandSub')
        brand.addWidget(name)
        brand.addWidget(sub)
        brand_row.addLayout(brand, 1)
        row.addLayout(brand_row)

        section = QLabel('工作流程')
        section.setObjectName('NavSection')
        row.addWidget(section)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for key, title, icon_name, _hint in PAGES:
            button = NavItem(key, title, icon_name, nav)
            button.clicked.connect(lambda _checked=False, k=key: self.show_page(k))
            self.nav_group.addButton(button)
            setattr(self, 'nav_' + key, button)
            row.addWidget(button)
        # Compatibility alias for the former separate customer-artwork destination.
        self.nav_client = self.nav_plate
        self.nav_ai = None

        row.addStretch(1)
        footer = QFrame()
        footer.setObjectName('SidebarFooter')
        footer.setAttribute(Qt.WA_StyledBackground, True)
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(12, 11, 12, 11)
        footer_layout.setSpacing(5)
        footer_title = QLabel('生产工作台')
        footer_title.setObjectName('SidebarFooterTitle')
        footer_note = QLabel('设计 · 拼版 · 报价')
        footer_note.setObjectName('SidebarFooterNote')
        footer_layout.addWidget(footer_title)
        footer_layout.addWidget(footer_note)
        row.addWidget(footer)
        version = QLabel('%s  ·  数据保存在本机' % VERSION)
        version.setObjectName('SidebarVersion')
        version.setAlignment(Qt.AlignCenter)
        row.addWidget(version)
        return nav

    def toggle_nav(self, collapsed=None):
        """Compatibility method for the former collapsible sidebar."""
        collapsed = (not self.nav_collapsed) if collapsed is None else bool(collapsed)
        if collapsed == self.nav_collapsed:
            return
        self.nav_collapsed = collapsed
        self.nav_frame.setVisible(not collapsed)

    def _build_statusbar(self):
        bar = QFrame()
        bar.setObjectName('StatusBar')
        bar.setFixedHeight(32)
        h = QHBoxLayout(bar)
        h.setContentsMargins(18, 0, 18, 0)
        dot = QLabel()
        dot.setObjectName('StatusDot')
        dot.setFixedSize(7, 7)
        self.status_label = QLabel('就绪')
        self.status_label.setObjectName('StatusLabel')
        right = QLabel('参数化结构 %d 种  ·  数据保存在本机  ·  %s' % (len(KIND_LIST), VERSION))
        right.setObjectName('StatusRight')
        h.addWidget(dot)
        h.addWidget(self.status_label)
        h.addStretch(1)
        h.addWidget(right)
        return bar

    def notify(self, text):
        self.status_label.setText(text)

    @staticmethod
    def _artwork_paths(mime):
        if not mime.hasUrls():
            return []
        paths = []
        for url in mime.urls():
            path = url.toLocalFile()
            if path and os.path.isfile(path) and os.path.splitext(path)[1].lower() in CUSTOM_ARTWORK_EXTENSIONS:
                paths.append(path)
        return paths

    def eventFilter(self, watched, event):
        # 主窗口接受文件拖放；过滤器让拖动经过工具栏和页面子控件时也能显示提示。
        if isinstance(watched, ArtworkDropTarget):
            return False
        if event.type() == QEvent.DragEnter:
            if self._artwork_paths(event.mimeData()):
                self.drop_overlay.setGeometry(self.centralWidget().rect())
                self.drop_overlay.show()
                self.drop_overlay.raise_()
                event.acceptProposedAction()
                return True
        elif event.type() == QEvent.DragMove:
            if self._artwork_paths(event.mimeData()):
                event.acceptProposedAction()
                return True
        elif event.type() == QEvent.DragLeave:
            self.drop_overlay.hide()
            event.accept()
            return True
        elif event.type() == QEvent.Drop:
            paths = self._artwork_paths(event.mimeData())
            self.drop_overlay.hide()
            if paths:
                event.acceptProposedAction()
                self._open_dropped_artwork(paths)
                return True
        return super().eventFilter(watched, event)

    def dragEnterEvent(self, event):
        if self._artwork_paths(event.mimeData()):
            self.drop_overlay.setGeometry(self.centralWidget().rect())
            self.drop_overlay.show()
            self.drop_overlay.raise_()
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event):
        self.drop_overlay.hide()
        event.accept()

    def dropEvent(self, event):
        paths = self._artwork_paths(event.mimeData())
        self.drop_overlay.hide()
        if paths:
            event.acceptProposedAction()
            self._open_dropped_artwork(paths)
        else:
            event.ignore()

    def _open_dropped_artwork(self, paths):
        if len(paths) > 1:
            self.notify('一次拖入一份客户稿；请重新拖入要查看的文件')
            return
        self.show_page('client')
        if self.client.open_file(paths[0]):
            self.notify('已导入客户稿：%s' % os.path.basename(paths[0]))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'drop_overlay'):
            self.drop_overlay.setGeometry(self.centralWidget().rect())

    def show_page(self, key):
        if key not in self.page_map:
            return
        display_key = 'plate' if key == 'client' else key
        self.current_key = key
        if key == 'home':
            self.home.refresh()
        if display_key == 'plate':
            if key == 'client':
                self.plate.work_tabs.setCurrentWidget(self.client)
            elif self.plate.work_tabs.currentWidget() is self.client:
                self.plate.work_tabs.setCurrentIndex(0)
        self.stack.setCurrentWidget(self.page_map[key])
        # 其他工作页各有滚动区，报价页则需要给十行输入和操作栏留出整页高度。
        self.stack.setMinimumHeight(self.quote.minimumHeight() if key == 'quote' else 0)
        getattr(self, 'nav_' + display_key).setChecked(True)
        for nav_key, _title, icon_name, _hint in PAGES:
            color = '#8ee0d1' if nav_key == display_key else '#a9bac7'
            getattr(self, 'nav_' + nav_key).setIcon(icons.icon(icon_name, color, 17))
        self.top_title.setText('客户稿' if key == 'client' else PAGE_TITLES.get(key, key))
        self.notify(PAGE_HINTS.get(key, '查看客户稿件、识别刀线并预览成型效果'))

    def jump_to_kind(self, name):
        name = (name or '').strip()
        kind = next((k for k, label in KIND_NAMES.items() if label == name), None)
        if kind is None:
            hits = [k for k, label in KIND_NAMES.items() if name and name in label]
            kind = hits[0] if len(hits) == 1 else None
        if kind is None:
            return False
        self.show_page('plate')
        self.plate.select_kind(kind)
        self.notify('已载入盒型：%s' % KIND_NAMES[kind])
        return True

    def _start_design(self, kind, length, width, height):
        self.show_page('plate')
        self.plate.work_tabs.setCurrentIndex(0)
        self.plate.select_kind(kind)
        for key, value in (('L', length), ('W', width), ('H', height)):
            edit = self.plate.param_edits.get(key)
            if edit is not None:
                edit.setText('%g' % value)
        self.notify('盒型已生成，可继续精修刀线或进行自检')

    def _start_impose(self, width, height, quantity):
        self.show_page('impose')
        self.impose.chk_use_plate.setChecked(False)
        self.impose.ed_prod_w.setText('%g' % width)
        self.impose.ed_prod_h.setText('%g' % height)
        self.impose.ed_qty.setText(str(quantity))
        self.impose.calc()
        self.notify('已生成尺寸试排；如需完整盒型刀线，请从「设计」进入')

    def _open_client(self):
        self.show_page('client')
        self.client.open_file()

    def run_action(self, name):
        """Keep links from the legacy home page working for saved UI state/extensions."""
        if name == 'quick_impose':
            self.show_page('impose')
            self.impose.chk_use_plate.setChecked(False)
            self.impose.ed_prod_w.setFocus()
        elif name in ('edit_current', 'check'):
            self.show_page('plate')
            if name == 'check':
                self.plate.check_dieline()
        elif name == 'pull_quote':
            self.show_page('quote')
            self.quote.pull_from_impose()

    def _state_path(self):
        return appdata.state_path()

    def _load_state(self):
        if not self.persist:
            return {}
        try:
            appdata.migrate_dict(appdata.legacy_path(appdata.LEGACY_STATE), self._state_path())
        except OSError:
            pass
        state = appdata.read_json(self._state_path(), {})
        return state if isinstance(state, dict) else {}

    def _apply_state(self, state):
        # Start once on the new project flow; carry page choice forward from this revision.
        key = state.get('page') if state.get('ui_version') == 4 else 'home'
        self.show_page(key if key in self.page_map else 'home')

    def _save_state(self):
        try:
            appdata.write_json_atomic(self._state_path(), {'page': self.current_key, 'ui_version': 4})
        except OSError:
            pass

    def closeEvent(self, event):
        if self.persist:
            self._save_state()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    theme.apply(app)
    window = Workbench(persist=True)
    window.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
