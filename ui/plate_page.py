# -*- coding: utf-8 -*-
"""制版页：参数化盒型库 + 精细编辑画板 + 导出。"""
import json
import math
import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QCheckBox, QGroupBox, QFileDialog, QMessageBox,
    QScrollArea, QButtonGroup, QSpinBox, QDoubleSpinBox,
    QInputDialog, QSplitter, QSizePolicy, QTabWidget, QToolButton, QMenu,
)
from PySide6.QtCore import Qt, QSize, Signal, QTimer
from PySide6.QtGui import QDoubleValidator

from core.dieline import Seg, Dieline, LINE_CUT, LINE_CREASE, LINE_GLUE, KIND_NAMES, KIND_LIST, box
from core import kindmeta
from core import appdata
from core import selfcheck
from core.params import schema_for, resolve, effective_outer
from core.ai_import import import_dieline, page_list
from core.dxfout import export_dxf
from core.cf2out import export_cf2
from ui.preview3d import show_preview
from ui.client_page import ClientPage
from core.validate import validate
from ui.canvas import DielineCanvas
from ui import theme
from ui.icons import icon as _icon

KIND_NAME = {LINE_CUT: '刀线', LINE_CREASE: '压痕线', LINE_GLUE: '糊口/粘口'}


class _SlimEdit(QLineEdit):
    """坐标输入框：只填数字，不需要默认那么大的最小宽度。

    默认最小宽度下，X1/Y1/X2/Y2 四框并排会把右栏撑到 318px 以上，窄一点的窗口里内容就被裁掉了。
    """

    def minimumSizeHint(self):
        s = super().minimumSizeHint()
        return QSize(34, s.height())

# 参数面板默认只显示这三项；纸厚/糊口/插舌等结构参数收进「更多参数」开关，需要时手动展开。
# 隐藏只是不显示：输入框仍然存在并按当前值参与重算，不会悄悄回到默认值。
BASIC_PARAM_KEYS = ('L', 'W', 'H')


class PlatePage(QWidget):
    dieline_changed = Signal()      # 刀版被换掉或手工编辑过（供拼版页联动跟随）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.dieline = None
        self.current_kind = None         # 参数化盒型 key
        self._updating_prop = False
        self._updating_param = False
        self.param_edits = {}            # 参数 key -> QLineEdit
        self.param_rows = []             # [(key, QLabel, QLineEdit)]，含被收起的行
        # 手工线保护：画板有手工修改时，参数重算前弹窗确认（防抖避免逐键弹窗）
        self._param_batch_open = False   # 本批参数改动进行中（等待防抖确认）
        self._param_committed = {}       # 最近一次生效（重算/回滚/建面板）的参数文本
        self._param_timer = QTimer(self)
        self._param_timer.setSingleShot(True)
        self._param_timer.setInterval(400)
        self._param_timer.timeout.connect(self._param_timer_fire)
        self._build()
        if KIND_LIST:
            self.select_kind('mailer')
        moved = self._migrate_layouts()
        self._refresh_custom_combo()
        if moved:
            self.check_label.setText(
                '已把原有 %d 个手工版式从 C 盘搬到 %s（原文件改名留底，未删除）'
                % (moved, self._layouts_path()))

    def _build(self):
        # 外层：窄标题区 + 大画布 + 单侧属性栏
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(10)
        outer.addWidget(theme.page_header(
            '结构设计', '搜索盒型并调整尺寸；画板工具按需展开', self._refresh_stats))

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_kinds, self.stat_kinds_val, self.stat_kinds_note = theme.stat_card(
            '参数化盒型', str(len(KIND_LIST)), '种结构可调', 'accent', 'plate')
        self.stat_segs, self.stat_segs_val, self.stat_segs_note = theme.stat_card(
            '当前刀线', '—', '段线段', 'blue', 'lines')
        self.stat_size, self.stat_size_val, self.stat_size_note = theme.stat_card(
            '展开尺寸', '—', '外径 mm', 'green', 'ruler')
        self.stat_custom, self.stat_custom_val, self.stat_custom_note = theme.stat_card(
            '我的版式', '0', '个本机稿', 'violet', 'layers')
        for c in (self.stat_kinds, self.stat_segs, self.stat_size, self.stat_custom):
            stats.addWidget(c, 1)
        # Keep the existing live counters available to the model while removing the
        # dashboard strip from the production canvas.
        stats_host = QWidget(self)
        stats_host.setLayout(stats)
        stats_host.hide()

        body = QWidget()
        root = QHBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(body, 1)

        self.work_tabs = QTabWidget()
        self.work_tabs.setDocumentMode(True)
        root.addWidget(self.work_tabs)
        die_workspace = QWidget()
        die_layout = QVBoxLayout(die_workspace)
        die_layout.setContentsMargins(0, 0, 0, 0)
        self.work_tabs.addTab(die_workspace, '参数化制版')

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        # ── 左：参数化盒型库 ──
        left = QVBoxLayout()
        lib_scroll = QScrollArea()
        lib_scroll.setWidgetResizable(True)
        lib_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lib_scroll.setMinimumWidth(150)
        lib_host = QWidget()
        lib_box = QVBoxLayout(lib_host)
        lib_box.setContentsMargins(2, 2, 2, 2)
        lib_box.setSpacing(4)

        # 参数化盒型（可调尺寸）
        # 分组框的最小宽度 = 标题宽度：标题要短，长解释放进提示，否则窄窗口里整栏被撑宽、内容被裁
        g_param = QGroupBox('盒型库（%d 种）' % len(KIND_LIST))
        g_param.setToolTip('参数化盒型：改长宽高 / 纸厚 / 糊口 / 插舌等，全图自动重算')
        gb2 = QVBoxLayout(g_param)
        gb2.setContentsMargins(4, 4, 4, 4)
        gb2.setSpacing(3)

        self.kind_search = QLineEdit()
        self.kind_search.setPlaceholderText('搜索盒型，如：披萨')
        self.kind_search.setClearButtonEnabled(True)
        self.kind_search.setToolTip('输入盒型名或关键字过滤；清空(K 或 ×)恢复全部')
        self.kind_search.textChanged.connect(self._filter_kinds)
        self.kind_search.setVisible(False)
        self.kind_combo = QComboBox()
        self.kind_combo.setEditable(True)
        self.kind_combo.setInsertPolicy(QComboBox.NoInsert)
        self.kind_combo.addItem('选择盒型…', '')
        for k in KIND_LIST:
            self.kind_combo.addItem(KIND_NAMES[k], k)
        self.kind_combo.lineEdit().setPlaceholderText('搜索盒型名称')
        self.kind_combo.setToolTip('输入盒型名称快速搜索，或从列表选择')
        self.kind_combo.activated.connect(
            lambda i: self.select_kind(self.kind_combo.itemData(i)) if self.kind_combo.itemData(i) else None)
        gb2.addWidget(self.kind_combo)

        self.kind_buttons = {}
        self._kind_groups = []
        for _gid, _gname, _desc, _kinds in kindmeta.groups_for():
            gbox = QGroupBox(_gname)
            gbox.setToolTip(_desc)
            gl = QGridLayout(gbox)
            gl.setContentsMargins(4, 4, 4, 4)
            gl.setHorizontalSpacing(3)
            gl.setVerticalSpacing(3)
            for i, k in enumerate(_kinds):
                b = QPushButton(KIND_NAMES[k])
                b.setCheckable(True)
                b.setStyleSheet('QPushButton:checked{background:%s;color:white;border-color:%s;}'
                                % (theme.ACCENT, theme.ACCENT))
                b.setToolTip('参数化盒型：改长宽高/纸厚/糊口/插舌等，全图自动重算')
                b.clicked.connect(lambda _, kk=k: self.select_kind(kk))
                self.kind_buttons[k] = b
                gl.addWidget(b, i, 0)
            self._kind_groups.append((gbox, _kinds))
            gb2.addWidget(gbox)
            # Use one searchable selector instead of an always-open wall of box-type buttons.
            gbox.setVisible(False)
        lib_box.addWidget(g_param)
        lib_box.addStretch(1)
        lib_scroll.setWidget(lib_host)
        left.addWidget(lib_scroll, 1)
        tip = QLabel('选盒型→改右侧长宽高/结构参数，全图自动重算；画板上可增删元素。')
        tip.setWordWrap(True)
        tip.setStyleSheet('font-size:10px;')
        left.addWidget(tip)

        # ── 中：可编辑画板 + 工具栏 ──
        mid = QVBoxLayout()
        # The canvas exposes three common tools; specialist tools live in one menu.
        tools = QVBoxLayout()
        tool_head = QHBoxLayout()
        tool_grid = QGridLayout()
        self.tool_group = QButtonGroup()
        self.tool_buttons = {}
        for i, (key, text, tiptext) in enumerate((
            ('select', '选择/抓取', '点选线段；拖动端点或整条移动'),
            ('pan', '抓手', '按住左键拖动画布平移视图（任何工具下按住空格或鼠标中键也可以）'),
            ('line', '画线', '按住拖拽画一条刀线'),
            ('rect', '矩形', '按住拖拽画矩形'),
            ('circle', '圆/椭圆', '按住拖拽画圆；Shift 画正圆'),
            ('guide', '辅助线', '拖拽创建水平/垂直参考线；点选后 Del 删除'),
            ('erase', '点删除', '点击线段或辅助线即删除'),
        )):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setMinimumHeight(23)
            b.setToolTip(tiptext)
            b.clicked.connect(lambda _, kk=key: self.set_tool(kk))
            self.tool_group.addButton(b)
            self.tool_buttons[key] = b
            tool_grid.addWidget(b, i // 6, i % 6)
        self.tool_buttons['select'].setChecked(True)
        draw_menu = QMenu(self)
        for key, label in (('pan', '抓手 / 平移'), ('circle', '圆形 / 椭圆'),
                           ('guide', '辅助线'), ('erase', '点删除')):
            draw_menu.addAction(label, lambda _checked=False, k=key: self.set_tool(k))
            tool_grid.removeWidget(self.tool_buttons[key])
            self.tool_buttons[key].setParent(self)
            self.tool_buttons[key].setVisible(False)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        for key in ('select', 'line', 'rect'):
            tool_grid.removeWidget(self.tool_buttons[key])
            toolbar.addWidget(self.tool_buttons[key])
        self.btn_draw_more = QToolButton()
        self.btn_draw_more.setText('其他绘图工具')
        self.btn_draw_more.setPopupMode(QToolButton.InstantPopup)
        self.btn_draw_more.setMenu(draw_menu)
        toolbar.addWidget(self.btn_draw_more)
        toolbar.addStretch(1)
        tool_head.addLayout(toolbar, 1)
        tools.addLayout(tool_head)

        kind_row = QHBoxLayout()
        kind_row.addWidget(QLabel('新元素线型：'))
        self.cb_kind = QComboBox()
        self.cb_kind.addItems([KIND_NAME[LINE_CUT], KIND_NAME[LINE_CREASE], KIND_NAME[LINE_GLUE]])
        self.cb_kind.currentIndexChanged.connect(self._kind_changed)
        kind_row.addWidget(self.cb_kind)
        self.cb_snap = QCheckBox('吸附')
        self.cb_snap.setChecked(True)
        self.cb_snap.setToolTip('开启后吸附网格、端点、中点和辅助线')
        self.cb_snap.stateChanged.connect(self.toggle_snap)
        kind_row.addWidget(self.cb_snap)
        kind_row.addStretch(1)
        tools.addLayout(kind_row)
        mid.addLayout(tools)

        edit_menu = QMenu(self)
        edit_menu.addAction('全选线段', self.canvas_select_all)
        edit_menu.addAction('清空画板', self.canvas_clear)
        edit_menu.addSeparator()
        for label, slot in (
            ('复制', self.canvas_copy), ('粘贴', self.canvas_paste),
            ('左右镜像', self.canvas_mirror_v), ('上下镜像', self.canvas_mirror_h),
            ('旋转', self.canvas_rotate), ('阵列复制', self.canvas_array),
            ('偏移线', self.canvas_offset), ('打断线段', self.canvas_break),
            ('删除重复线', self.canvas_dedup),
        ):
            edit_menu.addAction(label, slot)
        edit_menu.addSeparator()
        self.cb_align = QComboBox()
        self.cb_align.addItems(['左对齐', '右对齐', '水平居中', '顶对齐', '底对齐', '垂直居中'])
        self.cb_align.setToolTip('按选中范围对齐多条线')
        self.cb_align.setParent(self)
        self.cb_align.hide()
        align_menu = edit_menu.addMenu('对齐选中线段')
        for index, label in enumerate(['左对齐', '右对齐', '水平居中', '顶对齐', '底对齐', '垂直居中']):
            align_menu.addAction(label, lambda _checked=False, i=index:
                                 (self.cb_align.setCurrentIndex(i), self.canvas_align()))

        edit_bar = QHBoxLayout()
        self.btn_undo = QPushButton('撤销')
        self.btn_undo.clicked.connect(self.canvas_undo)
        self.btn_redo = QPushButton('重做')
        self.btn_redo.clicked.connect(self.canvas_redo)
        self.btn_delete = QPushButton('删除选中')
        self.btn_delete.clicked.connect(self.canvas_delete)
        edit_bar.addWidget(self.btn_undo)
        edit_bar.addWidget(self.btn_redo)
        edit_bar.addWidget(self.btn_delete)
        self.btn_edit_more = QToolButton()
        self.btn_edit_more.setText('更多编辑')
        self.btn_edit_more.setPopupMode(QToolButton.InstantPopup)
        self.btn_edit_more.setMenu(edit_menu)
        edit_bar.addWidget(self.btn_edit_more)
        edit_bar.addStretch(1)
        mid.addLayout(edit_bar)

        self.canvas = DielineCanvas()
        self.canvas.setMinimumWidth(420)
        self.canvas.callback = self._on_hover_seg
        self.canvas.on_edit = self._on_canvas_edit
        mid.addWidget(self.canvas, 1)
        self.hover_label = QLabel('框选/Ctrl 多选 · 拖端点或整组 · Shift 正交 / Ctrl 45° · 辅助线可拖 · Del 删除')
        self.hover_label.setAlignment(Qt.AlignCenter)
        self.hover_label.setStyleSheet('font-size:11px;')
        mid.addWidget(self.hover_label)
        mid.addWidget(QLabel('黑实线=刀线　蓝虚线=压痕　红点线=糊口/粘口　青绿色=选中'))

        # ── 右：AI 助手 + 参数面板 + 元素属性 + 导出 ──
        right = QVBoxLayout()
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setMinimumWidth(260)
        rh = QWidget()
        rb = QVBoxLayout(rh)
        rb.setContentsMargins(2, 2, 2, 2)

        # Move the searchable structure selector into the inspector. This replaces
        # the old three-column library/canvas/properties arrangement with a wide canvas.
        lib_box.removeWidget(g_param)
        rb.addWidget(g_param)

        # AI 助手是主窗口左侧导航第四页（Ctrl+Shift+A 切换），不在制版页内嵌面板。

        # 参数化参数面板
        g_par = QGroupBox('盒型参数')
        pl = QVBoxLayout(g_par)
        pl.setContentsMargins(5, 5, 5, 5)
        # 默认只露长/宽/高；其余结构参数按需展开（展开状态在切换盒型时保持）
        self.btn_more = QPushButton('更多参数')
        self.btn_more.setIconSize(QSize(12, 12))
        self.btn_more.setCheckable(True)
        self.btn_more.setToolTip('展开纸厚 / 糊口 / 插舌 / 防尘翼 / 锁底等结构参数。\n'
                                 '收起时这些参数仍按当前值参与计算，不会被重置。')
        self.btn_more.toggled.connect(self._apply_param_visibility)
        pl.addWidget(self.btn_more)
        self.param_host = QWidget()
        self.param_grid = QGridLayout(self.param_host)
        self.param_grid.setContentsMargins(2, 2, 2, 2)
        pl.addWidget(self.param_host)
        rb.addWidget(g_par)

        # 元素属性
        prop = QGroupBox('元素属性')
        prop.setToolTip('选中线段后可改：坐标框只改主选中段；线型选择对多选批量生效')
        form = QGridLayout(prop)
        form.setContentsMargins(6, 6, 6, 6)
        self.ed_x1 = _SlimEdit(); self.ed_y1 = _SlimEdit()
        self.ed_x2 = _SlimEdit(); self.ed_y2 = _SlimEdit()
        for col, lab in enumerate(('X1', 'Y1', 'X2', 'Y2')):
            form.addWidget(QLabel(lab), 0, col)
        for col, e in enumerate((self.ed_x1, self.ed_y1, self.ed_x2, self.ed_y2)):
            form.addWidget(e, 1, col)
            e.textChanged.connect(self._prop_changed)
        self.lbl_len = QLabel('长度：—')
        form.addWidget(self.lbl_len, 2, 0, 1, 2)
        self.lbl_angle = QLabel('角度：—')
        form.addWidget(self.lbl_angle, 3, 0, 1, 2)
        self.lbl_sel = QLabel('已选 0 段')
        form.addWidget(self.lbl_sel, 2, 2, 1, 2)
        self.cb_sel_kind = QComboBox()
        self.cb_sel_kind.addItems([KIND_NAME[LINE_CUT], KIND_NAME[LINE_CREASE], KIND_NAME[LINE_GLUE]])
        self.cb_sel_kind.currentIndexChanged.connect(self._sel_kind_changed)
        form.addWidget(self.cb_sel_kind, 3, 2, 1, 2)
        # 这行说明必须可换行：否则整行宽度会成为右栏的最小宽度，窄窗口里面板内容被裁
        tip_sel = QLabel('线型选择对多选批量生效；坐标框只改主选中段。')
        tip_sel.setWordWrap(True)
        form.addWidget(tip_sel, 4, 0, 1, 4)
        rb.addWidget(prop)

        # 本机手工版式（用户自己编辑的稿，不进盒型库、不含客户快照）
        g_custom = QGroupBox('我的版式')
        g_custom.setToolTip('本机手工设计稿：只保存你自己画完/改完的稿，不进盒型库')
        cl = QVBoxLayout(g_custom)
        crow = QHBoxLayout()
        self.cb_custom = QComboBox()
        # 允许下拉框被压窄：它和「保存/加载/删除」同一行，不压窄的话右栏最小宽度超过窄窗口的可视区
        self.cb_custom.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.cb_custom.setMinimumWidth(70)
        crow.addWidget(self.cb_custom, 1)
        layout_menu = QMenu(self)
        layout_menu.addAction('保存当前版式', self.save_custom_layout)
        layout_menu.addAction('加载已保存版式', self.load_custom_layout)
        layout_menu.addAction('删除已保存版式', self.delete_custom_layout)
        self.btn_layout_menu = QToolButton()
        self.btn_layout_menu.setText('版式操作')
        self.btn_layout_menu.setPopupMode(QToolButton.InstantPopup)
        self.btn_layout_menu.setMenu(layout_menu)
        crow.addWidget(self.btn_layout_menu)
        cl.addLayout(crow)
        g_custom.setToolTip('只在本机保存手工版式；加载后参数面板会收起，避免覆盖手工线。')
        rb.addWidget(g_custom)

        self.info = QLabel('')
        self.info.setWordWrap(True)
        self.info.setStyleSheet('font-size:11px;')
        rb.addWidget(self.info)

        # 结构自检结论：固定单行（wordWrap 的高度按单行算，多行会被裁），细节进 tooltip
        self.issue = QLabel('')
        self.issue.setStyleSheet('font-size:11px; color:%s;' % theme.RED)
        self.issue.setVisible(False)
        rb.addWidget(self.issue)

        btnrow = QHBoxLayout()
        b1 = QPushButton('导出生产刀版 PDF')
        b1.setProperty('Primary', True)
        b1.clicked.connect(self.export_pdf)
        btnrow.addWidget(b1, 1)
        export_menu = QMenu(self)
        export_menu.addAction('导出 SVG', self.export_svg)
        export_menu.addAction('导出 DXF（刀线分层）', self.export_dxf_file)
        export_menu.addAction('导出 CF2（刀模格式）', self.export_cf2_file)
        self.btn_export_more = QToolButton()
        self.btn_export_more.setText('其他格式')
        self.btn_export_more.setPopupMode(QToolButton.InstantPopup)
        self.btn_export_more.setMenu(export_menu)
        btnrow.addWidget(self.btn_export_more)
        rb.addLayout(btnrow)
        self.btn_check = QPushButton('刀版自检'); self.btn_check.clicked.connect(self.check_dieline)
        self.btn_check.setParent(self); self.btn_check.hide()
        self.btn_3d = QPushButton('3D 成型预览')
        self.btn_3d.setToolTip('按当前刀版沿压痕真实折起，看成型后的立体效果\n'
                               '折叠滑杆可从平摊拖到成型 · 拖拽旋转 · 滚轮缩放 · 双击复位')
        self.btn_3d.clicked.connect(self.preview_3d)
        self.btn_3d.setParent(self); self.btn_3d.hide()
        self.btn_import = QPushButton('导入客户刀版')
        self.btn_import.setToolTip(
            '优先读取客户 PDF / AI 里的 dao / Die cut 专色刀线层。\n'
            '没有专色层时自动打开「客户稿识别」，从彩稿提取刀线、识别盒型并预览 3D')
        self.btn_import.clicked.connect(self.import_die_file)
        self.btn_import.setParent(self); self.btn_import.hide()
        inspect_menu = QMenu(self)
        inspect_menu.addAction('运行刀版自检', self.check_dieline)
        inspect_menu.addAction('查看 3D 成型', self.preview_3d)
        inspect_menu.addSeparator()
        inspect_menu.addAction('导入客户刀版', self.import_die_file)
        self.btn_inspect_more = QToolButton()
        self.btn_inspect_more.setText('检查与导入')
        self.btn_inspect_more.setPopupMode(QToolButton.InstantPopup)
        self.btn_inspect_more.setMenu(inspect_menu)
        rb.addWidget(self.btn_inspect_more)

        self.check_label = QLabel(''); self.check_label.setWordWrap(True)
        rb.addWidget(self.check_label)
        rb.addStretch(1)
        right_scroll.setWidget(rh)
        right.addWidget(right_scroll)

        # 三栏放进可拖动分隔栏：窄屏也不会把右栏挤出窗口
        left_host = QWidget(self); left_host.setLayout(left); left_host.hide()
        mid_host = QWidget(); mid_host.setLayout(mid)
        right_host = QWidget(); right_host.setLayout(right)
        splitter.addWidget(mid_host)
        splitter.addWidget(right_host)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([930, 360])
        die_layout.addWidget(splitter)

        self.client_workspace = ClientPage(self, compact=True)
        self.client_workspace.applied_to_plate.connect(
            lambda: self.work_tabs.setCurrentIndex(0))
        self.work_tabs.addTab(self.client_workspace, '客户稿识别')

    # ── AI 助手联动 ──────────────────────────────
    def _ai_done(self, g, desc):
        """AI 助手页生成盒型后回调：把结果落到制版页画板。"""
        for k, b in self.kind_buttons.items():
            b.setChecked(k == getattr(g, 'kind', None))
        self.current_kind = getattr(g, 'kind', None)
        self._build_param_panel(g)
        self._set_dieline(g, fit=True)
        self.check_label.setText('AI 生成：' + desc)

    def apply_recognized_die(self, g, kind=None, dims=None, source=''):
        """接收客户稿工作区的识别结果，回到可编辑、可导出的制版画板。"""
        if kind and dims:
            self.current_kind = kind
            for k, b in self.kind_buttons.items():
                b.setChecked(k == kind)
            self._build_param_panel(g)
            self._set_dieline(g, fit=True)
            self.check_label.setText(
                '客户稿识别：%s\n已按 %s %g×%g×%g mm 生成参数化刀版，可继续改尺寸和导出。'
                % (source or '客户稿', KIND_NAMES.get(kind, kind), *dims))
        else:
            self._clear_kind()
            self._set_dieline(g, fit=True)
            self.check_label.setText(
                '客户稿识别：%s\n已应用客户刀版（%d 段），可继续编辑、自检和导出。'
                % (source or '客户稿', len(g.segments)))

    # ── 参数化盒型 ──────────────────────────────
    def select_kind(self, kind):
        if not kind:
            return
        g = box(kind, 120, 80, 60)
        self.current_kind = kind
        if hasattr(self, 'kind_combo'):
            idx = self.kind_combo.findData(kind)
            if idx >= 0 and self.kind_combo.currentIndex() != idx:
                self.kind_combo.setCurrentIndex(idx)
        for k, b in self.kind_buttons.items():
            b.setChecked(k == kind)
        self._build_param_panel(g)
        self._set_dieline(g, fit=True)
        self.check_label.setText('参数化盒型：%s\n改右侧参数后自动重算刀线。' % KIND_NAMES[kind])

    def _filter_kinds(self, text):
        """按关键字过滤盒型按钮；整组无命中则隐藏该组。"""
        t = (text or '').strip().lower()
        for gbox, kinds in getattr(self, '_kind_groups', []):
            shown = 0
            for k in kinds:
                b = self.kind_buttons.get(k)
                if b is None:
                    continue
                hit = (not t) or (t in KIND_NAMES.get(k, k).lower()) or (t in k.lower())
                b.setVisible(hit)
                if hit:
                    shown += 1
            gbox.setVisible(shown > 0)

    def _build_param_panel(self, g):
        """根据当前盒型 schema 生成参数输入框。"""
        self._updating_param = True
        while self.param_grid.count():
            item = self.param_grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self.param_edits = {}
        self.param_rows = []
        kind = getattr(g, 'kind', None)
        if not kind or kind not in KIND_NAMES:
            self.param_host.setVisible(False)
            self._updating_param = False
            return
        self.param_host.setVisible(True)
        v = dict(g.params or {})
        specs = schema_for(kind)
        for i, p in enumerate(specs):
            lab = QLabel(p.label)
            lab.setToolTip(p.desc or p.group)
            self.param_grid.addWidget(lab, i, 0)
            e = QLineEdit()
            val = v.get(p.key, '')
            e.setText('%.2f' % float(val) if val != '' else '')
            e.setValidator(QDoubleValidator(float(p.lo), float(p.hi), 2, self))
            e.setToolTip('%s\n范围 %g~%g　%s' % (p.desc or p.label, p.lo, p.hi, p.group))
            e.textChanged.connect(lambda _t, kk=p.key: self._param_changed(kk))
            self.param_grid.addWidget(e, i, 1)
            self.param_edits[p.key] = e
            self.param_rows.append((p.key, lab, e))
        self._apply_param_visibility()
        self._param_committed = {k: e.text() for k, e in self.param_edits.items()}
        self._updating_param = False

    def _apply_param_visibility(self, *_):
        """长/宽/高 始终显示；其余结构参数仅在「更多参数」展开时显示（只隐藏，不清除）。"""
        btn = getattr(self, 'btn_more', None)
        if btn is None:
            return
        more = bool(btn.isChecked())
        btn.setText('收起更多参数' if more else '更多参数')
        # 折叠箭头用画的图标：文字箭头（▸ ▾）在部分机器上会显示成缺字方框
        btn.setIcon(_icon('chevron_down' if more else 'chevron',
                          theme.ACCENT if more else theme.TEXT_SUB, 12))
        btn.setIconSize(QSize(12, 12))
        for key, lab, e in getattr(self, 'param_rows', []):
            hide = (key not in BASIC_PARAM_KEYS) and not more
            lab.setHidden(hide)
            e.setHidden(hide)

    def _param_changed(self, key):
        if self._updating_param or not self.current_kind:
            return
        if getattr(self.canvas, 'customized', False):
            # 手工线保护：防抖 400ms 后弹窗确认，避免逐键弹窗打断输入。
            # 旧值以 _param_committed 为准（textChanged 触发时文本已是新值）。
            self._param_batch_open = True
            self._param_timer.start()
            return
        self._apply_params()

    def _param_timer_fire(self):
        """防抖到期：手工线存在时弹强确认框，确认才覆盖。"""
        if not self.current_kind:
            self._param_batch_open = False
            return
        if not getattr(self.canvas, 'customized', False):
            self._apply_params()
            return
        ret = QMessageBox.question(
            self, '覆盖手工线？',
            '画板上有手工修改的线段，参数重算会覆盖这些手工线。\n'
            '若要保留手工稿，请选「保留手工线」，并到「我的版式」保存。\n\n'
            '确定用参数化结果覆盖手工修改吗？',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret == QMessageBox.Yes:
            self._apply_params()
        else:
            self._restore_params()

    def _apply_params(self):
        """按当前参数框重算刀线。"""
        self._param_batch_open = False
        ov = {}
        for k, e in self.param_edits.items():
            if k in ('L', 'W', 'H'):
                continue
            t = e.text().strip()
            if t:
                try:
                    ov[k] = float(t)
                except ValueError:
                    pass
        try:
            L = float(self.param_edits['L'].text() or 120)
            W = float(self.param_edits['W'].text() or 80)
            H = float(self.param_edits['H'].text() or 60)
        except (KeyError, ValueError):
            return
        g = box(self.current_kind, L, W, H, overrides=ov)
        self._set_dieline(g, fit=False)
        self._param_committed = {k: e.text() for k, e in self.param_edits.items()}

    def _restore_params(self):
        """用户拒绝覆盖：参数框回滚到最近生效值，手工线原样保留。"""
        self._param_batch_open = False
        self._updating_param = True
        try:
            for k, e in self.param_edits.items():
                prev = self._param_committed.get(k)
                if prev is not None and e.text() != prev:
                    e.setText(prev)
        finally:
            self._updating_param = False
        self.check_label.setText(
            '已保留手工线：参数改动已撤销，画板未重算。\n'
            '要应用参数，请先到「我的版式」保存手工稿，再重新输入参数。')

    # ── 工具 ────────────────────────────────────
    def preview_3d(self):
        """按当前刀版弹出 3D 成型预览（非模态，可边调参数边看）。

        参数化盒型走「盒型 → 重新生成」；导入的客户刀版、手工描出来的版
        都没有参数可还原，直接拿现有 segments 切面板。客户彩稿不在这里贴——
        看客户稿请到「客户稿 3D」页。
        """
        from core.dieline import KIND_NAMES
        g = self.dieline
        if g is None or not g.segments:
            QMessageBox.information(
                self, '还没有刀线',
                '画板上没有刀线，3D 无从折起。\n'
                '从左侧选一个盒型，或用上方「画线 / 矩形 / 圆」画出刀线与压痕。')
            return
        if g.kind not in KIND_NAMES:
            # 导入的刀版、照着稿件描出来的版都走这条：没有参数，只有线段
            from ui.preview3d import build_model_from_dieline
            model = build_model_from_dieline(g)
            if not model.get('faces'):
                QMessageBox.information(
                    self, '3D 预览',
                    '当前线段还切不出可折叠的面板（面板不足 4 块，或刀线没有闭合）。\n'
                    '把刀线画成闭合轮廓后再试。')
                return
            note = None
            pan = model.get('panels')
            if pan is not None and not getattr(pan, 'creases', None):
                note = ('注意：这份刀版的线里没有压痕（折线），3D 只能平摊显示；'
                        '要立体效果请描出折线，或让客户提供含压痕层的刀版文件。')
            elif not model.get('exact'):
                note = '这份刀版的线有断口，切不出可折叠的面板，只能平摊显示。'
            self._pv3d = show_preview(
                self, g.kind, g.name, g.width, g.height, model=model, note=note,
                title='3D 预览 · %s %g×%g mm' % (g.name, g.width, g.height))
            return
        try:
            L = float(self.param_edits['L'].text() or 120)
            W = float(self.param_edits['W'].text() or 80)
            H = float(self.param_edits['H'].text() or 60)
        except (KeyError, ValueError):
            return
        self._pv3d = show_preview(self, self.current_kind,
                                  KIND_NAMES.get(self.current_kind, self.current_kind), L, W, H)

    def set_tool(self, key):
        self.canvas.tool = key
        for k, b in self.tool_buttons.items():
            b.setChecked(k == key)
        self.canvas.setCursor(self.canvas._idle_cursor())

    def _kind_changed(self, idx):
        self.canvas.new_kind = [LINE_CUT, LINE_CREASE, LINE_GLUE][idx]

    def toggle_snap(self, state):
        self.canvas.snap_enabled = bool(state)

    def canvas_select_all(self):
        self.canvas.select_all()
        self._refresh_prop()

    def canvas_delete(self):
        self.canvas.delete_selected()
        self._refresh_prop()

    def canvas_undo(self):
        self.canvas.undo()
        self._refresh_prop()

    def canvas_redo(self):
        self.canvas.redo()
        self._refresh_prop()

    def canvas_copy(self):
        n = self.canvas.copy_selection()
        self.hover_label.setText('已复制 %d 段；Ctrl+V 粘贴（默认偏移 10mm）' % n)

    def canvas_paste(self):
        n = self.canvas.paste()
        if not n:
            self.hover_label.setText('剪贴板为空，请先选中线段并复制。')

    def canvas_mirror_v(self):
        n = self.canvas.mirror_selection('v')
        if not n:
            self.hover_label.setText('请先框选或点选要镜像的线段。')

    def canvas_mirror_h(self):
        n = self.canvas.mirror_selection('h')
        if not n:
            self.hover_label.setText('请先框选或点选要镜像的线段。')

    def canvas_rotate(self):
        ang, ok = QInputDialog.getDouble(self, '旋转副本', '旋转角度（°）：', 90, -360, 360, 1)
        if not ok:
            return
        n = self.canvas.rotate_selection(ang)
        if not n:
            self.hover_label.setText('请先选中要旋转的线段。')

    def canvas_array(self):
        text, ok = QInputDialog.getText(
            self, '阵列副本', '列数, 行数, 横向间距mm, 纵向间距mm：',
            QLineEdit.Normal, '2,2,20,20')
        if not ok:
            return
        try:
            parts = [float(x.strip()) for x in text.split(',')]
            if len(parts) != 4:
                raise ValueError
            cols, rows = max(1, int(parts[0])), max(1, int(parts[1]))
            dx, dy = parts[2], parts[3]
        except ValueError:
            QMessageBox.warning(self, '参数错误', '请按格式填写：列数,行数,横向间距,纵向间距，例如 2,2,20,20')
            return
        n = self.canvas.array_selection(cols, rows, dx, dy)
        if not n:
            self.hover_label.setText('请先选中线段，且列数或行数需大于 1。')

    def canvas_offset(self):
        d, ok = QInputDialog.getDouble(self, '偏移线', '偏移距离（mm，负数反向）：', 3, -1000, 1000, 2)
        if not ok:
            return
        n = self.canvas.offset_selected(d)
        if not n:
            self.hover_label.setText('请先选中要偏移的线段。')

    def canvas_break(self):
        n = self.canvas.break_selected()
        if not n:
            self.hover_label.setText('请先选中要打断的线段。')

    def canvas_dedup(self):
        n = self.canvas.remove_duplicates()
        self.hover_label.setText('已清理 %d 条零长/重复线。' % n if n else '未发现零长或重复线。')

    def canvas_align(self):
        modes = ['left', 'right', 'hcenter', 'top', 'bottom', 'vcenter']
        self.canvas.align_selection(modes[min(len(modes) - 1, self.cb_align.currentIndex())])

    def canvas_clear(self):
        if self.dieline and self.dieline.segments and \
                QMessageBox.question(self, '确认', '清空当前画板全部线段？可用撤销恢复。') == QMessageBox.Yes:
            self.canvas.clear_all()
            self._refresh_prop()

    def _on_canvas_edit(self):
        self._refresh_info()
        self._refresh_prop()
        self.dieline_changed.emit()     # 手工编辑会改展开尺寸，联动拼版要跟着重排

    # ── 选中元素属性 ────────────────────────────
    def _refresh_prop(self):
        self._updating_prop = True
        items = self.canvas.selection if self.canvas else []
        s = self.canvas.selected if self.canvas else None
        self.lbl_sel.setText('已选 %d 段' % len(items))
        if not s:
            for e in (self.ed_x1, self.ed_y1, self.ed_x2, self.ed_y2):
                e.setText('')
            self.lbl_len.setText('长度：—')
            self.lbl_angle.setText('角度：—')
            self._updating_prop = False
            return
        self.ed_x1.setText('%.2f' % s.x1); self.ed_y1.setText('%.2f' % s.y1)
        self.ed_x2.setText('%.2f' % s.x2); self.ed_y2.setText('%.2f' % s.y2)
        length = math.hypot(s.x2 - s.x1, s.y2 - s.y1)
        angle = math.degrees(math.atan2(s.y2 - s.y1, s.x2 - s.x1)) % 180
        self.lbl_len.setText('长度：%.2f mm' % length)
        self.lbl_angle.setText('角度：%.1f°' % angle)
        self.cb_sel_kind.setCurrentIndex([LINE_CUT, LINE_CREASE, LINE_GLUE].index(s.kind)
                                         if s.kind in (LINE_CUT, LINE_CREASE, LINE_GLUE) else 0)
        self._updating_prop = False

    def _prop_changed(self):
        if self._updating_prop:
            return
        s = self.canvas.selected
        if not s:
            return
        try:
            self.canvas._snapshot()
            s.x1 = float(self.ed_x1.text() or s.x1); s.y1 = float(self.ed_y1.text() or s.y1)
            s.x2 = float(self.ed_x2.text() or s.x2); s.y2 = float(self.ed_y2.text() or s.y2)
        except ValueError:
            return
        self._updating_prop = True
        length = math.hypot(s.x2 - s.x1, s.y2 - s.y1)
        angle = math.degrees(math.atan2(s.y2 - s.y1, s.x2 - s.x1)) % 180
        self.lbl_len.setText('长度：%.2f mm' % length)
        self.lbl_angle.setText('角度：%.1f°' % angle)
        self._updating_prop = False
        self.canvas._changed()

    def _sel_kind_changed(self, idx):
        if self._updating_prop:
            return
        self.canvas.apply_kind([LINE_CUT, LINE_CREASE, LINE_GLUE][idx])

    # ── 盒型载入 ────────────────────────────────
    def _set_dieline(self, g, fit=True):
        self.dieline = g
        self.canvas.setDieline(g, fit=fit)
        self._refresh_info()
        self._refresh_prop()
        self._refresh_stats()
        self.dieline_changed.emit()     # 通知拼版页：联动的盒型换过了

    def _refresh_stats(self):
        g = self.dieline
        self.stat_segs_val.setText(str(len(g.segments)) if g else '—')
        if g:
            self.stat_size_val.setText('%g × %g' % (g.width, g.height))
        else:
            self.stat_size_val.setText('—')
        n = len(self._read_layouts())
        self.stat_custom_val.setText(str(n))
        self.stat_custom_note.setText('%d 个本机稿' % n)
        self.stat_segs_note.setText('已选 %d 段' % len(self.canvas.selection))

    def _refresh_info(self):
        self._refresh_issue()
        if not self.dieline:
            self.info.setText('')
            return
        g = self.dieline
        tail = '　（已手工编辑）' if getattr(self.canvas, 'customized', False) else ''
        self.info.setText(
            '%s%s　展开 %g×%g mm　共 %d 段\n%s'
            % (g.name, tail, g.width, g.height,
               len(g.segments), self._info_line2(g)))

    def _info_line2(self, g):
        """信息区第二行：优先给外径（刀模厂、装箱都要这个数）。

        内径参数在手才敢算；导入的客户刀版、手工稿没有内径，就退回操作提示。
        """
        p = g.params or {}
        try:
            L, W, H = float(p['L']), float(p['W']), float(p['H'])
            T = float(p.get('T', 0.5))
        except (KeyError, TypeError, ValueError):
            return '选中 %d 段 · 辅助线 %d 条；改完到「拼版」页排大版。' % (
                len(self.canvas.selection), len(self.canvas.guides))
        ol, ow, oh = effective_outer(L, W, H, T, 2)
        tip = ('外径 = 内径 + 2×纸厚（%gmm × 2 面）。刀模/装箱按外径对；'
               '手工编辑过的稿以画板实际线段为准。' % T)
        self.info.setToolTip(tip)
        return '外径 %g×%g×%g mm　选中 %d 段' % (ol, ow, oh, len(self.canvas.selection))

    def _refresh_issue(self):
        """自检结论标红。

        issues 是生成时的快照：手工改线之后它已经不准了，宁可先不显示，
        交给「刀版自检」和导出前的实时校验去兜（避免拿旧结论吓人或哄人）。
        """
        issues = []
        if self.dieline and not getattr(self.canvas, 'customized', False):
            issues = list(getattr(self.dieline, 'issues', None) or [])
        text = selfcheck.headline(issues) if issues else ''
        self.issue.setText(text)
        self.issue.setToolTip('\n'.join(selfcheck.lines(issues)))
        self.issue.setVisible(bool(text))

    # ── 本机手工版式 ────────────────────────────
    # ── 本机手工版式（数据放程序目录下的 data/，见 core.appdata）──
    def _layouts_path(self):
        return appdata.layouts_path()

    def _migrate_layouts(self):
        """把 C 盘旧位置的手工版式搬过来，返回搬了几条。

        旧文件改名 .migrated-<日期> 留底而不是删除：万一解析出岔子，原数据还在。
        """
        try:
            return appdata.migrate_list(
                appdata.legacy_path(appdata.LEGACY_LAYOUTS), self._layouts_path())
        except OSError:
            return 0

    def _read_layouts(self):
        path = self._layouts_path()
        if not os.path.exists(path):
            return []
        data = appdata.read_json(path, None)
        if not isinstance(data, list):
            # 别静默当成"没有版式"：那会让用户以为存的东西全丢了。
            if not getattr(self, '_layout_warned', False):
                self._layout_warned = True
                issue = 'JSON 解析失败' if data is None else '顶层内容不是版式列表'
                QMessageBox.warning(
                    self, '版式文件读不了',
                    '这个文件无法加载（%s）：\n%s\n\n'
                    '文件没有被改动，建议复制一份备份后再重新保存版式。'
                    % (issue, path))
            return []
        return data

    def _write_layouts(self, data):
        try:
            appdata.write_json_atomic(self._layouts_path(), data)
            return True
        except OSError as e:
            QMessageBox.warning(self, '保存失败',
                                '写不进 %s\n%s' % (self._layouts_path(), e))
            return False

    def _refresh_custom_combo(self, keep=None):
        names = [d.get('name', '') for d in self._read_layouts() if d.get('name')]
        self.cb_custom.clear()
        self.cb_custom.addItems(names)
        if keep in names:
            self.cb_custom.setCurrentText(keep)
        if hasattr(self, 'stat_custom_val'):
            self._refresh_stats()

    def save_custom_layout(self):
        if not self.dieline:
            return
        default = getattr(self.dieline, 'name', '') or '手工版式'
        name, ok = QInputDialog.getText(self, '保存版式', '版式名称：', QLineEdit.Normal, default)
        if not ok or not name.strip():
            return
        name = name.strip()
        entry = {
            'name': name,
            'kind': getattr(self.dieline, 'kind', '') or '',
            'params': dict(getattr(self.dieline, 'params', {}) or {}),
            'segments': [[s.x1, s.y1, s.x2, s.y2, s.kind] for s in self.dieline.segments],
            'guides': [[axis, pos] for axis, pos in self.canvas.guides],
        }
        data = [d for d in self._read_layouts() if d.get('name') != name]
        data.append(entry)
        if self._write_layouts(data):
            self._refresh_custom_combo(name)
            self.check_label.setText('已保存手工版式「%s」到本机（不进盒型库，不含客户快照）。' % name)

    def load_custom_layout(self):
        name = self.cb_custom.currentText().strip()
        if not name:
            return
        entry = next((d for d in self._read_layouts() if d.get('name') == name), None)
        if not entry:
            return
        segs = []
        for row in entry.get('segments', []):
            try:
                segs.append(Seg(float(row[0]), float(row[1]), float(row[2]), float(row[3]), str(row[4])))
            except (ValueError, TypeError, IndexError):
                continue
        g = Dieline(name=name, kind=entry.get('kind', '') or '', width=0, height=0,
                    segments=segs, notes=['本机手工设计稿（非盒型库快照）'],
                    params=dict(entry.get('params', {}) or {}))
        x, y, w, h = g.bounds
        g.width, g.height = round(w, 2), round(h, 2)
        self.current_kind = None
        for b in self.kind_buttons.values():
            b.setChecked(False)
        self.param_host.setVisible(False)
        self._set_dieline(g, fit=True)
        guides = []
        for row in entry.get('guides', []):
            try:
                guides.append((str(row[0]), float(row[1])))
            except (ValueError, TypeError, IndexError):
                continue
        self.canvas.guides = guides
        self.canvas.update()
        self.check_label.setText('已加载手工版式「%s」：%d 段。参数面板已隐藏，避免覆盖手工线。'
                                 % (name, len(segs)))

    def delete_custom_layout(self):
        name = self.cb_custom.currentText().strip()
        if not name:
            return
        if QMessageBox.question(self, '确认', '删除本机保存的手工版式「%s」？' % name) != QMessageBox.Yes:
            return
        data = [d for d in self._read_layouts() if d.get('name') != name]
        if self._write_layouts(data):
            self._refresh_custom_combo()
            self.check_label.setText('已删除本机版式「%s」。' % name)

    # ── 导入客户刀版 ──────────────────────────────
    def import_die_file(self):
        """优先导入专色刀线层；没有专色层时转客户稿自动识别。"""
        path, _ = QFileDialog.getOpenFileName(
            self, '导入客户刀版', '',
            'PDF / Illustrator (*.pdf *.ai);;所有文件 (*.*)')
        if not path:
            return
        try:
            pages = page_list(path)
        except Exception as e:
            QMessageBox.warning(
                self, '打不开',
                '读取文件出错：%s\n\n'
                '客户稿读不出来时，可以到「客户稿 3D」页直接看整页彩稿（那里走渲染内核，'
                '比解析刀线宽容得多）。' % e)
            return
        if not pages:
            QMessageBox.warning(self, '打不开', '这个 PDF 里一页都没有。')
            return
        die_pages = [p for p in pages if p['has_die']]
        if not die_pages:
            self.work_tabs.setCurrentIndex(1)
            if self.client_workspace.open_file(path):
                self.client_workspace.status_hint(
                    '没有专色刀线层，已转为从彩稿自动识别刀线和盒型')
            return
        idx = self._choose_page(path, pages)
        if idx is None:
            return
        try:
            g = import_dieline(path, page=idx)
        except Exception as e:
            QMessageBox.warning(self, '导入失败', '读取刀线出错：\n%s' % e)
            return
        if not g:
            QMessageBox.warning(
                self, '导入失败',
                '第 %d 页有刀线专色，但解析不出线段。\n'
                '可以试试别的页，或让客户把刀线单独存一页。' % (idx + 1))
            return
        self._clear_kind()
        self._set_dieline(g, fit=True)
        n_cut = sum(1 for s in g.segments if s.kind == LINE_CUT)
        n_cre = sum(1 for s in g.segments if s.kind == LINE_CREASE)
        self.check_label.setText(
            '客户刀版：%s\n刀线 %d 条 / 压痕 %d 条，展开 %g×%g mm。\n'
            '这是照搬快照，尺寸锁死；要改结构请从左侧重选盒型。'
            % (os.path.basename(path), n_cut, n_cre, g.width, g.height))

    def _choose_page(self, path, pages):
        """多页稿让用户挑一页：刀线经常不在第 1 页（封面/展开图/刀线图分页）。"""
        if len(pages) <= 1:
            return 0
        items, cur = [], 0
        for x in pages:
            state = ('含刀线 %d 段' % x['segments']) if x['has_die'] else '无刀线层'
            items.append('第 %d 页 · %g×%g mm · %s' % (x['index'] + 1, x['w'], x['h'], state))
        for i, x in enumerate(pages):
            if x['has_die']:
                cur = i
                break
        text, ok = QInputDialog.getItem(
            self, '选择页码', '这份文件有 %d 页，导入哪一页的刀线？' % len(pages),
            items, cur, False)
        if not ok:
            return None
        return items.index(text) if text in items else cur

    def _clear_kind(self):
        """切到「非盒型库」状态：取消盒型按钮、收起参数面板。"""
        for b in self.kind_buttons.values():
            b.setChecked(False)
        self.current_kind = None
        self.param_host.setVisible(False)

    def on_outer_toggle(self, state):
        # 盒型库已全部为参数化结构，始终显示完整刀线，此开关保留但不再改变结构
        pass

    def build_dieline(self):
        """供拼版页使用：返回当前（可能已编辑的）刀版拷贝。"""
        if not self.dieline:
            return None
        from core.dieline import Dieline
        return Dieline(
            name=self.dieline.name, kind=self.dieline.kind,
            width=self.dieline.width, height=self.dieline.height,
            segments=list(self.dieline.segments),
            notes=list(self.dieline.notes), params=dict(self.dieline.params or {}),
            narrowed=list(getattr(self.dieline, 'narrowed', None) or []),
            issues=list(getattr(self.dieline, 'issues', None) or []),
        )

    # ── 悬停 / 自检 / 导出 ──────────────────────
    def _on_hover_seg(self, seg, wx, wy, **kwargs):
        # 文本去重：鼠标每移动一次都会调用，相同内容不重复 setText 触发重排
        if kwargs.get('copied'):
            txt = '已复制 %d 段；Ctrl+V 粘贴（默认偏移 10mm）' % kwargs['copied']
        elif not seg:
            txt = ('框选/Ctrl 多选 · 拖端点或整组 · Shift 正交 / Ctrl 45° · '
                   '辅助线可拖 · Del 删除')
        else:
            length = ((seg.x2 - seg.x1) ** 2 + (seg.y2 - seg.y1) ** 2) ** 0.5
            txt = '%s　长度 %.1fmm　(%.0f,%.0f)→(%.0f,%.0f)' % (
                KIND_NAME.get(seg.kind, seg.kind), length, seg.x1, seg.y1, seg.x2, seg.y2)
        if txt != getattr(self, '_last_hover_text', None):
            self._last_hover_text = txt
            self.hover_label.setText(txt)

    def check_dieline(self):
        if not self.dieline:
            return
        r = validate(self.dieline)
        lines = [r.summary()]
        lines += ['✗ ' + e for e in r.errors]
        lines += ['! ' + w for w in r.warnings]
        # 参数被结构上限收窄这类问题 validate 查不出来（几何是合法的），一并列出
        extra = [x for x in selfcheck.lines(getattr(self.dieline, 'issues', None) or [])
                 if x not in lines]
        if extra:
            lines += ['—'] + extra
        self.check_label.setText('\n'.join(lines))
        (QMessageBox.information if (r.ok and not r.warnings) else QMessageBox.warning)(
            self, '刀版自检', '\n'.join(lines))

    def _need_lines(self, what='导出'):
        """导出/自检的前置检查：一条刀线都没有时别产出空文件。"""
        if self.dieline is not None and self.dieline.segments:
            return True
        QMessageBox.information(
            self, '还没有刀线',
            '画板上没有刀线，%s不了。\n'
            '从左侧选一个盒型，或用上方「画线 / 矩形 / 圆」画出刀线。' % what)
        return False

    def _export_guard(self, what='导出'):
        """导出前实时校一遍：自交的刀版割样机会走错路径，默认不让导。

        这里不信 g.issues——它是生成时的快照，手工改线之后就过期了。
        """
        if not self._need_lines(what):
            return False
        r = validate(self.dieline)
        if r.ok:
            return True
        msg = ('刀版有 %d 项硬错误，割样机会走错路径：\n\n%s\n\n'
               '仍要%s吗？（建议先修：错误段可在画板上选中后删除/重画）'
               % (len(r.errors), '\n'.join('✗ ' + e for e in r.errors[:4]), what))
        return QMessageBox.warning(
            self, '刀版未通过校验', msg,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    def export_dxf_file(self):
        if not self._export_guard('导出 DXF'):
            return
        path, _ = QFileDialog.getSaveFileName(self, '保存 DXF 刀版',
                                              self.dieline.name + '_刀版.dxf', 'DXF (*.dxf)')
        if path:
            try:
                export_dxf(path, self.dieline)
            except OSError as ex:
                self._export_failed(ex)
                return
            QMessageBox.information(self, '完成', '已导出 DXF R12（刀线/压痕/糊口分层）：\n' + path)

    def export_cf2_file(self):
        if not self._export_guard('导出 CF2'):
            return
        path, _ = QFileDialog.getSaveFileName(self, '保存 CF2 刀版',
                                              self.dieline.name + '_刀版.cf2', 'CF2 (*.cf2)')
        if path:
            try:
                export_cf2(path, self.dieline)
            except OSError as ex:
                self._export_failed(ex)
                return
            QMessageBox.information(self, '完成',
                                    '已导出 CF2（刀线=1、压痕=2，糊口标示不导出）：\n%s\n\n'
                                    '投产前请先让刀模厂用其软件试开一次。' % path)

    def _export_failed(self, ex):
        """导出写不进去（最常见：目标文件正被别的程序打开）。如实告知，不让程序崩掉。"""
        QMessageBox.warning(self, '导出失败',
                            '无法写入这个文件，原文件没有被改动。\n'
                            '如果它正被阅读器 / 设计软件打开，请先关闭，或换个文件名再试。\n\n' + str(ex))

    def export_pdf(self):
        if not self._export_guard('导出 PDF'):
            return
        path, _ = QFileDialog.getSaveFileName(self, '保存展开刀版 PDF',
                                              self.dieline.name + '_刀版.pdf', 'PDF (*.pdf)')
        if path:
            try:
                from core.pdfout import export_dieline   # 延迟导入：reportlab 只在导出时用
                export_dieline(path, self.dieline)
            except OSError as ex:
                self._export_failed(ex)
                return
            QMessageBox.information(self, '完成', '已导出：\n' + path)

    def export_svg(self):
        if not self._export_guard('导出 SVG'):
            return
        path, _ = QFileDialog.getSaveFileName(self, '保存 SVG', self.dieline.name + '.svg', 'SVG (*.svg)')
        if not path:
            return
        x0, y0, bw, bh = self.dieline.bounds
        pad = 10
        colors = {'cut': '#000', 'crease': '#2f7fd1', 'glue': '#d0392b'}
        lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="%dmm" height="%dmm" viewBox="0 0 %d %d">'
                 % (bw + 2*pad, bh + 2*pad, bw + 2*pad, bh + 2*pad)]
        for s in self.dieline.segments:
            dash = ' stroke-dasharray="3,2"' if s.kind == 'crease' else (' stroke-dasharray="1,2"' if s.kind == 'glue' else '')
            lines.append('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="0.3"%s/>'
                         % (s.x1 - x0 + pad, s.y1 - y0 + pad, s.x2 - x0 + pad, s.y2 - y0 + pad,
                            colors.get(s.kind, '#000'), dash))
        lines.append('</svg>')
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines))
        except OSError as ex:
            self._export_failed(ex)
            return
        QMessageBox.information(self, '完成', '已导出 SVG：\n' + path)
