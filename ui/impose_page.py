# -*- coding: utf-8 -*-
"""拼版页：参数 + 可视化大版画板 + 手动调整盒位 + 纸张比选 + 输出 PDF。"""
import math

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QGroupBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QFileDialog, QMessageBox, QCheckBox, QSplitter,
    QScrollArea, QFrame, QSizePolicy, QToolButton, QMenu,
)
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QDoubleValidator, QIntValidator

from core.dieline import Dieline, Seg, LINE_CUT
from core.impose import layout, recommend, PAPERS, PRESSES, paper_fits_press, sheets_needed, preflight, nested_layout, printable_rect
from ui.impose_canvas import ImposeCanvas, rot_angle
from ui import theme
from ui.icons import icon as _icon

# 叼口所在边：显示文字 -> 引擎参数值
GRIPPER_EDGE_ITEMS = (('下', 'bottom'), ('上', 'top'), ('左', 'left'), ('右', 'right'))
EDGE_NAME = {v: k for k, v in GRIPPER_EDGE_ITEMS}

# 纸张下拉里的自定义项：用户自己裁多大的纸就填多大，不受标准规格限制
SHEET_CUSTOM = '自定义…'


class ImposePage(QWidget):
    def __init__(self, plate_page, parent=None):
        super().__init__(parent)
        self.plate = plate_page
        self.result = None
        self._dieline = None
        self._origin = (0.0, 0.0)
        self._press_note = ''
        self._nest_note = ''
        self._build()
        # 制版联动：制版页换盒型/改参数/手工编辑都会发信号，勾选「跟随」时自动重排
        self.plate.dieline_changed.connect(self._on_plate_dieline_changed)

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(10)
        outer.addWidget(theme.page_header(
            '拼版', '输入产品尺寸即可出图 · 可跟随制版页盒型、按印刷机筛选纸张', self.recalc))

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_slots, self.stat_slots_val, self.stat_slots_note = theme.stat_card(
            '盒位总数', '—', '个/版', 'accent', 'impose')
        self.stat_active, self.stat_active_val, self.stat_active_note = theme.stat_card(
            '有效盒位', '—', '个', 'green', 'check')
        self.stat_util, self.stat_util_val, self.stat_util_note = theme.stat_card(
            '纸张利用率', '—', '%', 'blue', 'ruler')
        self.stat_sheets, self.stat_sheets_val, self.stat_sheets_note = theme.stat_card(
            '需用纸张', '—', '张', 'violet', 'layers')
        for c in (self.stat_slots, self.stat_active, self.stat_util, self.stat_sheets):
            stats.addWidget(c, 1)
        stats_host = QWidget(self)
        stats_host.setLayout(stats)
        stats_host.hide()

        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        outer.addWidget(body, 1)

        # ── 顶部任务条：尺寸、数量、纸张和主操作一眼可见 ──
        quick = QGroupBox('本次任务')
        quick_strip = QHBoxLayout()
        quick_strip.setContentsMargins(10, 9, 10, 9)
        quick_strip.setSpacing(12)
        self.ed_prod_w = QLineEdit('')
        self.ed_prod_w.setPlaceholderText('如 200')
        self.ed_prod_h = QLineEdit('')
        self.ed_prod_h.setPlaceholderText('如 120')
        self.ed_qty = QLineEdit('1000')
        self.paper = QComboBox()
        self.paper.addItems(list(PAPERS.keys()) + [SHEET_CUSTOM])
        self.paper.setToolTip('选择常用纸张；自定义纸张与印刷参数在高级设置中')
        self.paper.currentTextChanged.connect(self._on_paper_changed)
        self.ed_pw = QLineEdit('')
        self.ed_ph = QLineEdit('')
        self.ed_pw.setPlaceholderText('实际采购纸宽 mm')
        self.ed_ph.setPlaceholderText('实际采购纸高 mm')
        self.ed_pw.setToolTip('特殊纸张直接填实际采购纸的外形尺寸；留空则使用标准纸张。\n'
                              '系统仍按下方机台边距和叼口计算可印刷区')
        self.ed_ph.setToolTip('特殊纸张直接填实际采购纸的外形尺寸；留空则使用标准纸张。\n'
                              '系统仍按下方机台边距和叼口计算可印刷区')
        for e in (self.ed_prod_w, self.ed_prod_h, self.ed_pw, self.ed_ph):
            e.setValidator(QDoubleValidator(0.1, 10000.0, 2, self))
        self.ed_qty.setValidator(QIntValidator(1, 2147483647, self))
        for e in (self.ed_pw, self.ed_ph):
            e.textChanged.connect(self._on_custom_size)
        # 制版联动：勾选后不再手填尺寸，直接吃制版页当前盒型的展开尺寸并跟随改动
        self.chk_use_plate = QCheckBox('跟随制版页盒型')
        self.chk_use_plate.setToolTip('勾选后不用手填尺寸：用制版页当前盒型的展开尺寸拼版，\n'
                                      '制版页换盒型 / 改参数 / 手工编辑画板，这里都会自动重排')
        self.chk_use_plate.toggled.connect(self._on_link_toggled)
        self.link_label = QLabel('未联动，手动输入尺寸')
        self.link_label.setStyleSheet('color:#888; font-size:11px;')
        self.link_label.setWordWrap(True)
        # 印刷机匹配：叼口按机型预置；纸张下拉与比选表只列能上机的纸
        self.press = QComboBox()
        self.press.addItems(['不限'] + list(PRESSES.keys()))
        self.press.setToolTip('选定印刷机后：叼口宽度按机型预置，纸张只列出能上机的尺寸\n'
                              '（CD102：最大 720×1020；SM74：最大 530×740）')
        self.press.currentTextChanged.connect(self._on_press_changed)
        # 排法：普通网格 / 插拼（相邻行 180° 调头，凹凸咬合，省纸）
        self.arrange = QComboBox()
        self.arrange.addItems(['普通排法', '插拼（自动调头）'])
        self.arrange.setToolTip('插拼：相邻两行把刀版调头 180°，让插舌/凹凸互相咬合，\n'
                                '行距按刀线轮廓自动收紧，通常能多放 1~4 行；\n'
                                '刀版顶部平整无凹凸时与普通排法相同，不会更差')
        self.arrange.currentTextChanged.connect(lambda _: self.recalc())
        for e in (self.ed_prod_w, self.ed_prod_h, self.ed_qty):
            e.textChanged.connect(lambda _: self.recalc())
        def input_cell(label, widget, width):
            cell = QWidget()
            cell.setMinimumWidth(width)
            cell.setMaximumWidth(width)
            v = QVBoxLayout(cell)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(3)
            caption = QLabel(label)
            caption.setObjectName('InputCaption')
            v.addWidget(caption)
            v.addWidget(widget)
            return cell

        quick_strip.addWidget(input_cell('展开长 · mm', self.ed_prod_w, 124))
        quick_strip.addWidget(input_cell('展开宽 · mm', self.ed_prod_h, 124))
        quick_strip.addWidget(input_cell('生产数量 · 个', self.ed_qty, 124))
        quick_strip.addWidget(input_cell('纸张规格', self.paper, 156))
        link_cell = QWidget()
        link_v = QVBoxLayout(link_cell)
        link_v.setContentsMargins(2, 0, 2, 0)
        link_v.setSpacing(2)
        link_v.addWidget(self.chk_use_plate)
        link_v.addWidget(self.link_label)
        quick_strip.addWidget(link_cell, 1)
        self.btn_quick = QPushButton('生成拼版图')
        self.btn_quick.setProperty('Primary', True)
        self.btn_quick.clicked.connect(lambda: self.calc())
        self.btn_quick.setMinimumWidth(135)
        quick_strip.addWidget(self.btn_quick)
        quick.setLayout(quick_strip)
        quick.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        root.addWidget(quick)

        self.btn_export = QPushButton('输出拼版 PDF')
        self.btn_export.setProperty('Primary', True)
        self.btn_export.clicked.connect(self.export)

        self.btn_adv = QPushButton('高级选项（可选）')
        self.btn_adv.setIconSize(QSize(12, 12))
        self.btn_adv.setIcon(_icon('chevron', theme.TEXT_SUB, 12))
        self.btn_adv.setCheckable(True)
        self.btn_adv.setChecked(False)
        self.btn_adv.toggled.connect(self._toggle_advanced)
        root.addWidget(self.btn_adv)

        # 原有专业参数收进可折叠区：默认不体现，需要时再展开
        self.adv_panel = QWidget()
        adv_lay = QVBoxLayout(self.adv_panel)
        adv_lay.setContentsMargins(0, 0, 0, 0)
        adv_lay.setSpacing(10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setWidget(self.adv_panel)

        grp = QGroupBox('拼版参数')
        form = QFormLayout()
        form.addRow('特殊纸宽 (mm)', self.ed_pw)
        form.addRow('特殊纸高 (mm)', self.ed_ph)
        form.addRow('印刷机', self.press)
        form.addRow('排法', self.arrange)
        # 自定义纸尺寸已移到快速出图区；这里只保留标准纸选择和最小裁切按钮
        self.btn_minp = QPushButton('按这版裁到最小')
        self.btn_minp.setToolTip('按当前这版盒位把纸裁到最小：只留边距与叼口，宽高一次填好\n'
                                 '（先排好版再点，裁完会自动重排并核对盒位数没变少）')
        self.btn_minp.clicked.connect(self.use_min_paper)
        form.addRow('', self.btn_minp)
        self.ed_bleed = QLineEdit('3')
        self.ed_gutter = QLineEdit('3')
        self.ed_margin = QLineEdit('8')
        self.ed_gripper = QLineEdit('12')
        self.ed_waste = QLineEdit('3')
        for e in (self.ed_bleed, self.ed_gutter, self.ed_margin, self.ed_gripper):
            e.setValidator(QDoubleValidator(0.0, 10000.0, 3, self))
        self.ed_waste.setValidator(QDoubleValidator(0.0, 1000.0, 3, self))
        self.cb_gripper = QComboBox()
        for text, _v in GRIPPER_EDGE_ITEMS:
            self.cb_gripper.addItem(text)
        self.cb_gripper.setCurrentText('下')
        self.cb_gripper.setToolTip('叼口在哪一边，哪一边就让出叼口宽度、不放盒位；叼口内的内容印不出来')
        self.ed_waste.setToolTip('印刷损耗加放。纸张比选表的「需张数」与上方「需用纸张」都按 数量×(1+放数) 计算')
        for e in (self.ed_bleed, self.ed_gutter, self.ed_margin, self.ed_gripper, self.ed_waste):
            e.textChanged.connect(lambda _: self.recalc())
        self.cb_gripper.currentTextChanged.connect(lambda _: self.recalc())
        form.addRow('出血 (mm)', self.ed_bleed)
        form.addRow('刀缝 (mm)', self.ed_gutter)
        form.addRow('边距 (mm)', self.ed_margin)
        form.addRow('叼口 (mm)', self.ed_gripper)
        form.addRow('叼口位置', self.cb_gripper)
        form.addRow('放数 (%)', self.ed_waste)
        grp.setLayout(form)
        adv_lay.addWidget(grp)

        grp2 = QGroupBox('手动调整（留空 = 自动）')
        form2 = QFormLayout()
        self.ed_cols = QLineEdit('')
        self.ed_rows = QLineEdit('')
        self.ed_cols.setValidator(QIntValidator(1, 500, self))
        self.ed_rows.setValidator(QIntValidator(1, 500, self))
        self.ed_cols.setPlaceholderText('自动')
        self.ed_rows.setPlaceholderText('自动')
        self.chk_rot = QCheckBox('整体旋转 90°')
        form2.addRow('列数', self.ed_cols)
        form2.addRow('行数', self.ed_rows)
        form2.addRow('', self.chk_rot)
        grp2.setLayout(form2)
        adv_lay.addWidget(grp2)

        self.btn_calc = QPushButton('重新拼版')
        self.btn_calc.clicked.connect(lambda: self.calc())
        adv_lay.addWidget(self.btn_calc)
        self.btn_auto = QPushButton('恢复自动排布')
        self.btn_auto.clicked.connect(self.auto_layout)
        adv_lay.addWidget(self.btn_auto)
        self.btn_reset_pos = QPushButton('清除所有手动微调')
        self.btn_reset_pos.clicked.connect(self.reset_positions)
        adv_lay.addWidget(self.btn_reset_pos)

        self.adv_panel.setVisible(False)
        scroll.setVisible(False)
        self.adv_scroll = scroll
        root.addWidget(scroll)

        self.sel_label = QLabel('点选盒位后可拖动微调；右键盒位可锁定/删除。')
        self.sel_label.setWordWrap(True)
        self.sel_label.setStyleSheet('color:#555; font-size:11px;')
        self.sel_label.setMaximumHeight(28)
        root.addWidget(self.sel_label)

        # ── 右：画板 + 比选表 ──
        right = QVBoxLayout()
        canvas_bar = QHBoxLayout()
        canvas_bar.setContentsMargins(0, 0, 0, 0)
        canvas_bar.addWidget(QLabel('大版画板（滚轮缩放 · 拖拽平移 · 点选盒位拖动微调 · 右键菜单）'))
        canvas_bar.addStretch(1)
        self.btn_export.setText('导出大版 PDF')
        canvas_bar.addWidget(self.btn_export)
        optimize_menu = QMenu(self)
        optimize_menu.addAction('尝试插拼混拼（省纸）', self.use_nested_layout)
        optimize_menu.addAction('切换到最省纸方案', self.use_cheapest_paper)
        optimize_menu.addAction('恢复盒位自动位置', self.reset_positions)
        self.btn_optimize = QToolButton()
        self.btn_optimize.setText('排版优化')
        self.btn_optimize.setPopupMode(QToolButton.InstantPopup)
        self.btn_optimize.setMenu(optimize_menu)
        canvas_bar.addWidget(self.btn_optimize)
        self.btn_reset = QPushButton('一键归位')
        self.btn_reset.setToolTip('所有盒位回到自动排布位置，并清除删除和锁定；保留排法本身的旋转/调头')
        self.btn_reset.clicked.connect(self.reset_positions)
        self.btn_reset.setParent(self); self.btn_reset.hide()
        self.btn_nest = QPushButton('一键插拼混拼')
        self.btn_nest.setToolTip('自动切换到插拼排法，清除手动行列、盒位偏移/删除/锁定及单独旋转；能多放盒位才采用，没有收益时恢复普通自动排布并提示')
        self.btn_nest.clicked.connect(self.use_nested_layout)
        self.btn_nest.setParent(self); self.btn_nest.hide()
        right.addLayout(canvas_bar)
        self.canvas = ImposeCanvas()
        self.canvas.on_select = self._on_select
        self.canvas.on_move = self._on_move
        self.canvas.on_change = lambda: self._show_summary()
        right.addWidget(self.canvas, 3)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(QLabel('纸张比选（按所需张数排序）'))
        bar.addStretch(1)
        self.btn_cheap = QPushButton('换最省纸')
        self.btn_cheap.setToolTip('按「单件用纸」最小换一张能上机的纸：大版留白太多时，一点就能看到排满的样子')
        self.btn_cheap.clicked.connect(self.use_cheapest_paper)
        self.btn_cheap.setParent(self); self.btn_cheap.hide()
        right.addLayout(bar)
        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels(['纸张', '尺寸', '每版', '旋转', '利用率', '单件用纸', '需张数(含放数)'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.cellClicked.connect(self.on_row)
        right.addWidget(self.table, 1)
        self.summary = QLabel('输入产品长宽后点「生成拼版图」；纸张与刀缝等可在「高级选项（可选）」里调整。')
        self.summary.setWordWrap(True)
        right.addWidget(self.summary)
        root.addLayout(right, 1)

        # 默认联动制版页：打开拼版页就按制版页当前盒型排好；要手动输尺寸再取消勾选
        self.chk_use_plate.setChecked(True)

    def _toggle_advanced(self, on):
        self.adv_panel.setVisible(on)
        # 滚动区要跟着一起隐藏：否则收起后左栏和画板之间留着一条几乎满高的空滚动条滑块
        self.adv_scroll.setVisible(on)
        # 折叠箭头用画的图标：文字箭头（▾ ▴）在部分机器上会显示成缺字方框
        self.btn_adv.setIcon(_icon('chevron_down' if on else 'chevron',
                                   theme.ACCENT if on else theme.TEXT_SUB, 12))

    # ── 制版联动 ────────────────────────────────
    def _on_link_toggled(self, on):
        for e in (self.ed_prod_w, self.ed_prod_h):
            e.setEnabled(not on)
        self._refresh_link_label()
        if on:
            # 静默重排：启动时默认勾选也会走到这里，制版页没有盒型时只红字提示、不弹窗
            r = self._build_result(keep_edits=True, warn=False)
            if r:
                self.result = r
                self.canvas.setLayout(r, self._dieline.segments, origin=self._origin)
                self.canvas.selected = None
                self._show_summary()
                self._refresh_table()

    def _refresh_link_label(self):
        if not self.chk_use_plate.isChecked():
            self.link_label.setText('未联动，手动输入尺寸')
            return
        g = getattr(self.plate, 'dieline', None)
        if g and g.width > 0:
            self.link_label.setText('已联动：%s · 展开 %g×%g mm' % (g.name, g.width, g.height))
        else:
            self.link_label.setText('制版页还没有盒型，请先在「制版」页选盒型并填参数')

    def _on_plate_dieline_changed(self):
        if not self.chk_use_plate.isChecked():
            return
        self._refresh_link_label()
        r = self._build_result(keep_edits=True, warn=False)
        if r:
            self.result = r
            self.canvas.setLayout(r, self._dieline.segments, fit=False, origin=self._origin)
            self._show_summary()
            self._refresh_table()

    # ── 印刷机匹配 ──────────────────────────────
    def _on_press_changed(self, *_):
        press = PRESSES.get(self.press.currentText())
        if press:
            self.ed_gripper.setText('%g' % press['gripper'])    # 叼口按机型预置
        self._press_note = ''
        self._rebuild_paper_items()
        self.recalc()

    def _rebuild_paper_items(self):
        """纸张下拉只保留能上所选印刷机的纸；当前纸被排除时换到最省纸的那张。

        换纸优先「最大可用纸」是错的：大纸拼得多，但单件摊掉的纸面积往往更大
        （CD102 下 大度对开 单件 0.265m² > 正度四开 0.215m²，白搭 19%）。有刀版时
        按「单件用纸 = 纸面积 ÷ 每版个数」挑最小的；还没有刀版（刚进页面）才退回最大纸。
        """
        press_name = self.press.currentText()
        cur = self.paper.currentText()
        keep = None
        biggest = None      # (面积, 名称)
        cheapest = None     # (单件面积, 名称)
        self.paper.blockSignals(True)
        self.paper.clear()
        for pname, (pw, ph) in PAPERS.items():
            if not paper_fits_press(pw, ph, press_name):
                continue
            self.paper.addItem(pname)
            if pname == cur:
                keep = pname
            if biggest is None or pw * ph > biggest[0]:
                biggest = (pw * ph, pname)
            if self._dieline is not None:
                r = layout(self._dieline.width, self._dieline.height, pw, ph, **self._params())
                if r and r.count > 0:
                    per = pw * ph / r.count
                    if cheapest is None or per < cheapest[0]:
                        cheapest = (per, pname)
        # 自定义纸永远留在下拉里：用户自己裁的纸不代表上不了机，能不能上由他自己判断
        self.paper.addItem(SHEET_CUSTOM)
        if cur == SHEET_CUSTOM:
            keep = SHEET_CUSTOM
        if keep:
            self.paper.setCurrentText(keep)
        elif cheapest:
            self.paper.setCurrentText(cheapest[1])
            if press_name in PRESSES:
                self._press_note = '原纸上不了 %s，已换成最省纸的「%s」' % (press_name, cheapest[1])
        elif biggest:
            self.paper.setCurrentText(biggest[1])
            if press_name in PRESSES:
                self._press_note = '原纸上不了 %s，已自动换成「%s」' % (press_name, biggest[1])
        self.paper.blockSignals(False)

    def _quick_dieline(self, warn=True):
        """用用户输入的产品长宽生成一个矩形刀版，不依赖「制版」页。"""
        def pos(e, label):
            try:
                v = float(e.text())
            except ValueError:
                v = 0.0
            if v <= 0:
                if warn:
                    QMessageBox.warning(self, '提示', '请先填写有效的产品%s（mm）。' % label)
                return None
            return v
        w, h = pos(self.ed_prod_w, '长'), pos(self.ed_prod_h, '宽')
        if w is None or h is None:
            return None
        g = Dieline(
            name='产品 %gx%g mm' % (w, h), kind='custom', width=w, height=h,
            segments=[
                Seg(0, 0, w, 0, LINE_CUT), Seg(w, 0, w, h, LINE_CUT),
                Seg(w, h, 0, h, LINE_CUT), Seg(0, h, 0, 0, LINE_CUT),
            ],
        )
        g.params = {'quick_product_size': True}
        return g

    # ── 参数 ──
    def _params(self):
        def num(e, d):
            try:
                return float(e.text())
            except ValueError:
                return d
        edge = 'bottom'
        for text, val in GRIPPER_EDGE_ITEMS:
            if text == self.cb_gripper.currentText():
                edge = val
        return dict(bleed=num(self.ed_bleed, 3), gutter=num(self.ed_gutter, 3),
                    margin=num(self.ed_margin, 8), gripper=num(self.ed_gripper, 12),
                    gripper_edge=edge)

    def _waste(self):
        """放数（小数）。界面填百分数，如 3 表示 3%。"""
        try:
            w = float(self.ed_waste.text())
        except ValueError:
            w = 3.0
        return max(0.0, w) / 100.0

    def _manual(self):
        def opt(e):
            try:
                v = int(e.text())
                return v if 0 < v <= 500 else None    # 超过 500 行/列没有实际意义，且会卡死界面
            except ValueError:
                return None
        return dict(cols=opt(self.ed_cols), rows=opt(self.ed_rows), rotate=self.chk_rot.isChecked())

    def _build_result(self, keep_edits=False, warn=True):
        use_plate = self.chk_use_plate.isChecked()
        if use_plate:
            g = self.plate.build_dieline()
            if not g or g.width <= 0:
                if warn:
                    QMessageBox.warning(self, '提示', '「制版」页还没有可用盒型，请先选盒型并填参数。')
                return None
        else:
            g = self._quick_dieline(warn=warn)
            if not g:
                return None
        if not g.segments:
            if warn:
                QMessageBox.warning(
                    self, '还没有刀线',
                    '「制版」页还没有刀线，排不出盒位。\n'
                    '先选一个盒型，或用画板画出刀线再排。')
            else:
                self.summary.setStyleSheet('color:#b00020;')
                self.summary.setText('⚠ 制版页还没有刀线；选个盒型或画出刀线后才能拼版。')
                self._fit_summary()
            self.result = None
            return None
        self._dieline = g
        self._origin = (g.bounds[0], g.bounds[1])
        size = self._paper_size()
        if size is None:
            if warn:
                QMessageBox.warning(self, '提示', '自定义纸张请把宽度和高度都填成大于 0 的数字（mm）。')
            else:
                self.summary.setStyleSheet('color:#b00020;')
                self.summary.setText('⚠ 自定义纸张还没填宽/高（mm），填好才会排。')
                self._fit_summary()
            self.result = None
            return None
        sw, sh = size
        kw = self._params()
        kw.update(self._manual())
        r = layout(g.width, g.height, sw, sh, **kw)
        self._nest_note = ''
        self._edits_note = ''
        if r is not None and self.arrange.currentText().startswith('插拼') \
                and not any(self._manual().values()):
            # 插拼：相邻行 180° 调头，行距按刀线轮廓收紧。与普通网格比盒位数，不多不采用（不会更差）
            best_extra = None
            for cand in nested_layout(g.segments, sw, sh, **self._params()):
                if cand.count > r.count and (best_extra is None or cand.count > best_extra.count):
                    best_extra = cand
            if best_extra is not None:
                saved = best_extra.item_h + self._params().get('gutter', 3) \
                    - best_extra.params.get('nest_pitch', 0)
                self._nest_note = '插拼生效：行距收紧 %.1fmm，每版多放 %d 个' % (
                    max(0.0, saved), best_extra.count - r.count)
                r = best_extra
            else:
                self._nest_note = '插拼没有多放盒位（咬合后行距收不紧或列数不变），已按普通排法'
        if r is None:
            # 放不下必须说出来，不能点了按钮没反应
            msg = self._fit_failure_message(g, sw, sh, kw)
            if warn:
                QMessageBox.warning(self, '放不下', msg)
            else:
                self.summary.setStyleSheet('color:#b00020;')
                self.summary.setText('⚠ ' + msg.replace('\n', ' '))
                self._fit_summary()
            self.result = None
            self.canvas.setLayout(None, None)
            for v in (self.stat_slots_val, self.stat_active_val, self.stat_util_val, self.stat_sheets_val):
                v.setText('—')
            return None
        if keep_edits and self.result and r:
            if self._same_layout(self.result, r):
                # 同一套版：按原始格位匹配，保留手动旋转、微调、锁定与删除
                old = {(p.x, p.y): p for p in self.result.placements}
                for p in r.placements:
                    key = (p.x, p.y)
                    if key in old:
                        op = old[key]
                        p.rotated, p.flip, p.w, p.h = op.rotated, op.flip, op.w, op.h
                        p.dx, p.dy, p.locked, p.removed = op.dx, op.dy, op.locked, op.removed
            elif any(p.dx or p.dy or p.removed for p in self.result.placements):
                # 纸张/行列/排法变了：旧偏移对应的邻位已经不存在，硬套上去只会压位，直接丢掉
                self._edits_note = '版面已重排，旧的手动偏移/删除已清除'
        return r

    def _fit_failure_message(self, g, sheet_w, sheet_h, prm):
        bleed = max(0.0, float(prm.get('bleed', 3) or 0))
        margin = max(0.0, float(prm.get('margin', 8) or 0))
        gripper = max(0.0, float(prm.get('gripper', 12) or 0))
        edge = prm.get('gripper_edge', 'bottom')
        item_w, item_h = g.width + 2 * bleed, g.height + 2 * bleed
        x0, y0, x1, y1 = printable_rect(sheet_w, sheet_h, margin, gripper, edge)
        avail_w, avail_h = max(0.0, x1 - x0), max(0.0, y1 - y0)
        rotated = bool(prm.get('rotate'))
        manual = rotated or prm.get('cols') is not None or prm.get('rows') is not None
        orientations = ([(item_h, item_w)] if rotated else [(item_w, item_h)]) if manual \
            else [(item_w, item_h), (item_h, item_w)]
        single_fits = any(w <= avail_w + 1e-9 and h <= avail_h + 1e-9
                          for w, h in orientations)
        lines = [
            '产品 %g×%g mm，加四边 %g mm 出血后需 %g×%g mm，放不进当前纸张。'
            % (g.width, g.height, bleed, item_w, item_h),
            '当前纸张 %g×%g mm；扣除四周边距 %g mm 和%s边叼口 %g mm 后，'
            '可印刷区只有 %g×%g mm。'
            % (sheet_w, sheet_h, margin, EDGE_NAME.get(edge, edge), gripper,
               avail_w, avail_h),
        ]
        if single_fits:
            lines.append('单个盒位其实放得下，是手动行列数超过了可印刷区；请减少行列，或点「恢复自动排布」。')
            return '\n'.join(lines)
        need_w, need_h = (item_h, item_w) if rotated else (item_w, item_h)
        min_w = need_w + 2 * margin + (gripper if edge in ('left', 'right') else 0)
        min_h = need_h + 2 * margin + (gripper if edge in ('top', 'bottom') else 0)
        lines.append('按当前参数，%s单盒至少需要约 %g×%g mm 的纸张；%s'
                     % ('旋转 90° 后，' if rotated else '', min_w, min_h,
                        '自动旋转也放不下。' if not manual else '当前旋转方向放不下。'))

        def max_margin(grip):
            values = []
            for w, h in orientations:
                extra_w = sheet_w - w - (grip if edge in ('left', 'right') else 0)
                extra_h = sheet_h - h - (grip if edge in ('top', 'bottom') else 0)
                values.append(min(extra_w, extra_h) / 2)
            return max(values)

        margin_with_grip = max_margin(gripper)
        margin_without_grip = max_margin(0)
        if margin_with_grip >= 0:
            lines.append('若保持当前叼口，四边统一边距最多约 %g mm。' % margin_with_grip)
            if gripper > 0 and margin_without_grip > margin_with_grip + 1e-9:
                lines.append('若叼口可为 0，四边统一边距最多约 %g mm。' % margin_without_grip)
        else:
            lines.append('即使边距和叼口都为 0，这张纸也放不下单个盒位。')
        lines.append('请换更大的纸张，或减小出血 / 边距 / 叼口。')
        return '\n'.join(lines)

    @staticmethod
    def _same_layout(a, b):
        """两次排版的几何结构是否一致（纸张 / 格位 / 行列 / 排法）。"""
        if not a or not b:
            return False
        for k in ('sheet_w', 'sheet_h', 'item_w', 'item_h', 'cols', 'rows', 'count', 'rotated'):
            if abs(float(getattr(a, k, 0)) - float(getattr(b, k, 0))) > 1e-6:
                return False
        for k in ('nest', 'nest_pitch', 'nest_shift'):
            if (a.params.get(k) or 0) != (b.params.get(k) or 0):
                return False
        return True

    def calc(self, keep_edits=True):
        r = self._build_result(keep_edits=keep_edits)
        if not r:
            return
        self.result = r
        self.canvas.setLayout(r, self._dieline.segments, origin=self._origin)
        self.canvas.selected = None
        self._show_summary()
        self._refresh_table()

    def recalc(self):
        """参数变化时实时重排（保留手动微调）。"""
        if self._dieline is None:
            return
        r = self._build_result(keep_edits=True, warn=False)
        if r:
            self.result = r
            self.canvas.setLayout(r, self._dieline.segments, fit=False, origin=self._origin)
            self._show_summary()
            self._refresh_table()

    def auto_layout(self):
        self.ed_cols.clear()
        self.ed_rows.clear()
        self.chk_rot.setChecked(False)
        self.calc(keep_edits=False)

    def use_nested_layout(self):
        self.arrange.setCurrentText('插拼（自动调头）')
        self.auto_layout()
        if not self.result:
            return
        if self.result.params.get('nest'):
            self.sel_label.setText('已一键插拼混拼：恢复自动嵌套排布，手工偏移、删除、锁定和单独旋转已清除。')
        else:
            self.sel_label.setText('当前刀线插拼不能多放盒位，已恢复普通自动排布并清除手工散排。')

    def reset_positions(self):
        if not self.result:
            return
        for p in self.result.placements:
            p.dx = p.dy = 0.0
            p.removed = False
            p.locked = False
        self.canvas.selected = None
        self.canvas.update()
        self.sel_label.setText('已一键归位：所有盒位回到自动位置，删除和锁定已清除。')
        self._show_summary()

    def _refresh_table(self):
        g = self._dieline
        if not g:
            return
        press_name = self.press.currentText()
        rec = recommend(g.width, g.height, num_qty(self.ed_qty), waste=self._waste(), **self._params())
        # 选了印刷机就只比选能上机的纸：不能上机的排得再好也印不了
        rec = [x for x in rec if paper_fits_press(x['sheet'][0], x['sheet'][1], press_name)]
        # 自定义纸也进表，否则用户裁完纸在比选表里找不到自己这张，没法跟标准纸对着看
        r0 = self.result
        if self.paper.currentText() == SHEET_CUSTOM and r0 is not None and r0.active():
            n0 = len(r0.active())
            rec = [{
                'paper': '自定义', 'sheet': (r0.sheet_w, r0.sheet_h), 'count': n0,
                'rotated': r0.rotated, 'util': r0.utilization,
                'sheets': sheets_needed(num_qty(self.ed_qty), n0, self._waste()),
            }] + rec
        self.table.setRowCount(len(rec))
        for i, x in enumerate(rec):
            vals = [x['paper'], '%dx%d' % x['sheet'], str(x['count']),
                    '是' if x['rotated'] else '否',
                    '%.1f%%' % (x['util'] * 100),
                    '%.3f' % (x['sheet'][0] * x['sheet'][1] / max(1, x['count']) / 1e6),
                    str(x['sheets'])]
            for c, v in enumerate(vals):
                self.table.setItem(i, c, QTableWidgetItem(v))
        if not rec and press_name in PRESSES:
            self.summary.setStyleSheet('color:#b00020;')
            self.summary.setText(self.summary.text() +
                                 '\n⚠ %s 没有能放下这个产品的上机纸张（机型限 %s）。' % (
                                     press_name, self._press_range_text(press_name)))
            self._fit_summary()

    def use_cheapest_paper(self):
        """一键换到「能上机且单件用纸最少」的那张纸。

        摘要里那句建议只是文字，得让用户自己找到比选表对应行再点——大版留白多的时候，
        这层转换没人愿意做。这里直接给个按钮，点完就能看到排满的样子。
        换不了（已经是最省/都被机型挡住）不留空转：把原因写回摘要，别让人以为按钮坏了。
        """
        g = self._dieline
        if g is None or self.result is None:
            return
        press_name = self.press.currentText()
        active_count = max(1, len(self.result.active()))
        cur_per = self.result.sheet_w * self.result.sheet_h / active_count
        best = None
        for x in recommend(g.width, g.height, num_qty(self.ed_qty), waste=self._waste(), **self._params()):
            sw, sh = x['sheet']
            if abs(sw - self.result.sheet_w) < 1e-6 and abs(sh - self.result.sheet_h) < 1e-6:
                continue
            if not paper_fits_press(sw, sh, press_name):
                continue
            p = sw * sh / max(1, x['count'])
            if best is None or p < best[0]:
                best = (p, x)
        mini = self._min_sheet()
        if mini and paper_fits_press(mini[0], mini[1], press_name) \
                and mini[0] * mini[1] < self.result.sheet_w * self.result.sheet_h - 1e-6:
            mini_per = mini[0] * mini[1] / active_count
            if mini_per < cur_per * 0.995 and (best is None or mini_per < best[0]):
                self.use_min_paper()
                return
        if best is None or best[0] >= cur_per * 0.995:
            self.calc()
            self.summary.setText(self.summary.text() + '\n（已经是最省：没有更省的标准纸%s）'
                                 % (('能上 ' + press_name) if press_name in PRESSES else '可换'))
            self._fit_summary()
            return
        self.paper.setCurrentText(best[1]['paper'])
        self.calc()

    def on_row(self, row, col):
        name = self.table.item(row, 0).text()
        target = SHEET_CUSTOM if name == '自定义' else name
        if (target in PAPERS or target == SHEET_CUSTOM) and target != self.paper.currentText():
            self.paper.setCurrentText(target)
            self.calc()

    @staticmethod
    def _press_range_text(press_name):
        p = PRESSES.get(press_name)
        if not p:
            return ''
        (mw, mh), (nw, nh) = p['max_sheet'], p['min_sheet']
        return '纸张 %g×%g ~ %g×%g mm' % (nw, nh, mw, mh)

    def _on_paper_changed(self, *_):
        self._press_note = ''       # 手动换纸后，「自动换纸」的提示就失效了
        self.recalc()

    # ── 自定义纸张（自己裁的纸） ──────────────────
    def _paper_size(self):
        """当前纸张尺寸 (宽, 高)；自定义但没填好时返回 None。"""
        if self.paper.currentText() == SHEET_CUSTOM:
            try:
                w = float(self.ed_pw.text())
                h = float(self.ed_ph.text())
            except ValueError:
                return None
            return (w, h) if w > 0 and h > 0 else None
        return PAPERS.get(self.paper.currentText())

    def _on_custom_size(self, *_):
        # 填了宽高就认为是自定义纸：用户不会先去下拉里挑「自定义…」再回来填数
        if self.paper.currentText() != SHEET_CUSTOM and self._paper_size() is not None:
            self.paper.blockSignals(True)
            self.paper.setCurrentText(SHEET_CUSTOM)
            self.paper.blockSignals(False)
            self._press_note = ''
        self.recalc()

    def _min_sheet(self, r=None):
        """按当前版式算「刚好放下这一版」的纸尺寸 (宽, 高)；算不出返回 None。

        不能直接取盒位外框：layout 会把格位在可印刷区里居中，纸越小盒位越居中，外框里
        就带着一大块居中偏移（444×597 放 1 个，外框算出来 416×471，实际只要 388×369）。
        这里按「列数×格位 + 刀缝 + 两侧边距 + 叼口」直接算，再试排核对，确保裁完盒位数
        不掉——差一两毫米就可能从 6 个掉到 4 个，那才是真浪费。
        """
        r = r if r is not None else self.result
        if r is None or not r.active() or self._dieline is None:
            return None
        prm = r.params or self._params()
        gutter = max(0.0, float(prm.get('gutter', 3) or 0))
        margin = max(0.0, float(prm.get('margin', 8) or 0))
        grip = max(0.0, float(prm.get('gripper', 0) or 0))
        edge = prm.get('gripper_edge', 'bottom')
        p0 = r.active()[0]
        w = r.cols * p0.w + max(0, r.cols - 1) * gutter + 2 * margin
        h = r.rows * p0.h + max(0, r.rows - 1) * gutter + 2 * margin
        if edge in ('left', 'right'):
            w += grip
        else:
            h += grip
        keep = len(r.active())
        kw = self._params()
        kw.update(self._manual())
        for _ in range(60):
            wd, ht = int(math.ceil(w)), int(math.ceil(h))
            t = layout(self._dieline.width, self._dieline.height, wd, ht, **kw)
            if t is not None and len(t.active()) >= keep:
                return wd, ht
            w += 1
            h += 1
        return None

    def use_min_paper(self):
        """把纸裁到刚好放下当前这一版。

        按标准纸买，常常一整张只放一个盒子、空白一半（444×597 放 366×335 就是这样）。
        这里把算出来的刚够尺寸填进「裁切尺寸」，用户再自己微调。
        """
        size = self._min_sheet()
        if not size:
            return
        wt, ht = '%d' % size[0], '%d' % size[1]
        if self.ed_pw.text() != wt:
            self.ed_pw.setText(wt)
        if self.ed_ph.text() != ht:
            self.ed_ph.setText(ht)
        # 数字和上次一样时 QLineEdit 不发信号，纸张也不会切到自定义——这里补一脚，
        # 否则「点了按钮什么都没变」（第二次点最省纸时就会撞上）
        if self.paper.currentText() != SHEET_CUSTOM:
            self.paper.setCurrentText(SHEET_CUSTOM)
            self.calc()
        else:
            self.recalc()

    def _on_select(self, idx, p):
        ang = rot_angle(p)
        self.sel_label.setText('已选盒位 %d：位置 (%.0f,%.0f)%s　大小 %gx%gmm　偏移 (%g,%g)%s'
                               % (idx + 1, p.rx, p.ry, '　已锁定' if p.locked else '',
                                  p.w, p.h, p.dx, p.dy,
                                  ('　旋转 %d°' % ang) if ang else ''))

    def _on_move(self, idx, dx, dy):
        if not self.result:
            return
        self._show_summary()

    def _paper_hint(self, r):
        """「纸面积」这条线：单件摊到多少纸、换哪张纸能更省、省不了是为什么。

        大版上留一大片空白时，用户最想知道的是「这纸能不能再小点 / 换一张能多排几个」。
        单件用纸 = 纸面积 ÷ 每版个数，比「利用率」直观：直接就是每个盒子摊掉多少纸。
        只在能真的省下 3% 以上时才提换纸，避免为了零点几个百分点来回折腾。

        三种结论都要给全，否则用户看到空白却拿不到任何说法（实测就是这种情况）：
        ① 有能上机且更省的纸 → 直接给建议；
        ② 最省的纸被机型档住 → 说清是哪张、省多少、为什么上不了，用户才知道该换机型；
        ③ 已经是这台机器最省的 → 明确说「多排不下」，免得反复拖动试。

        结果按「刀版尺寸 + 纸张 + 参数 + 盒位数」缓存：这个函数会随拖动盒位反复调用，
        每次都把 8 种纸重排一遍太浪费。
        """
        g = self._dieline
        active = r.active()
        if not g or not active:
            return ''
        prm = self._params()
        press_name = self.press.currentText()
        key = (round(g.width, 2), round(g.height, 2), press_name,
               tuple(sorted((k, v if isinstance(v, str) else round(float(v), 3))
                            for k, v in prm.items())),
               round(r.sheet_w, 2), round(r.sheet_h, 2), len(active))
        hit = getattr(self, '_hint_cache', None)
        if hit is not None and hit[0] == key:
            return hit[1]

        per = r.sheet_w * r.sheet_h / len(active)
        best_ok = None      # 能上机且单件最省
        best_any = None     # 不看机型，单件最省（用来解释「为什么不能更省」）
        for x in recommend(g.width, g.height, num_qty(self.ed_qty), waste=self._waste(), **prm):
            sw, sh = x['sheet']
            if abs(sw - r.sheet_w) < 1e-6 and abs(sh - r.sheet_h) < 1e-6:
                continue                      # 当前这张
            p = sw * sh / max(1, x['count'])
            if paper_fits_press(sw, sh, press_name) and (best_ok is None or p < best_ok[0]):
                best_ok = (p, x)
            if best_any is None or p < best_any[0]:
                best_any = (p, x)

        mini = self._min_sheet(r)
        custom_best = None
        if mini and paper_fits_press(mini[0], mini[1], press_name) \
                and mini[0] * mini[1] < r.sheet_w * r.sheet_h - 1e-6:
            custom_best = (mini[0] * mini[1] / len(active), mini)
        best_choice = None
        if best_ok is not None and (custom_best is None or best_ok[0] <= custom_best[0]):
            best_choice = ('standard', best_ok)
        elif custom_best is not None:
            best_choice = ('custom', custom_best)

        blank = 1 - len(active) * g.width * g.height / (r.sheet_w * r.sheet_h)
        txt = '纸面积：单件 %.3f m²（纸 %g×%g，空白 %.0f%%）' % (
            per / 1e6, r.sheet_w, r.sheet_h, blank * 100)

        if best_choice is not None and best_choice[1][0] < per * 0.97:
            kind, (best_per, data) = best_choice
            if kind == 'custom':
                txt += '　｜　换「自定义最小 %d×%d」%d 个/版 → 单件 %.3f m²，省 %.0f%%（点「换最省纸」）' % (
                    data[0], data[1], len(active), best_per / 1e6,
                    (1 - best_per / per) * 100)
            else:
                txt += '　｜　换「%s」%d 个/版 → 单件 %.3f m²，省 %.0f%%（点「换最省纸」）' % (
                    data['paper'], data['count'], best_per / 1e6,
                    (1 - best_per / per) * 100)
        elif best_any is not None and best_any[0] < per * 0.97:
            # 有更省的纸，但上不了当前机型：这是用户最容易被蒙住的一步，必须点名
            x = best_any[1]
            txt += '　｜　⚠ 最省的是「%s」%d 个/版（单件 %.3f m²，省 %.0f%%），但 %g×%g 上不了 %s，要省得换机型' % (
                x['paper'], x['count'], best_any[0] / 1e6, (1 - best_any[0] / per) * 100,
                x['sheet'][0], x['sheet'][1], press_name)
        else:
            # 没有更省的标准纸：告诉他还剩一条路——自己把纸裁到刚够，标准规格本身就大
            txt += '　｜　%s已是能上机最省的纸' % (press_name if press_name in PRESSES else '')
            if blank > 0.08:
                mini = self._min_sheet(r)
                if mini and mini[0] * mini[1] < r.sheet_w * r.sheet_h * 0.98:
                    txt += '，把纸裁到 %d×%d → 单件 %.3f m²，省 %.0f%%（点「按这版裁到最小」）' % (
                        mini[0], mini[1], mini[0] * mini[1] / len(active) / 1e6,
                        (1 - mini[0] * mini[1] / (r.sheet_w * r.sheet_h)) * 100)
                else:
                    txt += '，这张已经贴着盒位了'
            else:
                txt += '，这张已经排满'
        self._hint_cache = (key, txt)
        return txt

    def _show_summary(self):
        r = self.result
        if not r:
            return
        active = r.active()
        used = sum(p.w * p.h for p in active)
        util = used / (r.sheet_w * r.sheet_h) * 100
        mode = '手动' if r.manual else ('插拼' if r.params.get('nest') else '自动')
        # 单独转向过的盒位（旋转/调头）：摘要里点明个数，避免「正放」二字让人以为整版同向
        base_ang = 90 if r.rotated else 0
        mixed = sum(1 for q in active if rot_angle(q) != base_ang)
        mixed_txt = '　｜　%d 个盒位单独转向' % mixed if mixed else ''
        nest_txt = ''
        if r.params.get('nest'):
            nest_txt = '　｜　插拼：相邻行调头 180° 咬合，行距 %.1fmm%s' % (
                r.params.get('nest_pitch', 0),
                (' · 错移 %.1fmm' % r.params['nest_shift']) if r.params.get('nest_shift') else '')
        self.summary.setText('%s排布：%d 列 × %d 行 = %d 个盒位（有效 %d，%s）· 版面利用率 %.1f%%%s%s%s　｜　编辑后点「输出拼版 PDF」'
                             % (mode, r.cols, r.rows, r.count, len(active),
                                '旋转90°' if r.rotated else '正放', util, mixed_txt, nest_txt,
                                ('　｜　' + self._nest_note) if getattr(self, '_nest_note', '') else ''))
        press_name = self.press.currentText()
        if press_name in PRESSES:
            self.summary.setText(self.summary.text() + '\n上机：%s · 叼口 %gmm%s' % (
                press_name, PRESSES[press_name]['gripper'],
                '（' + self._press_note + '）' if self._press_note else ''))
            # 自定义纸不经过下拉过滤，可能低于机型最小进纸：必须当场说，别等导出才拦
            if not paper_fits_press(r.sheet_w, r.sheet_h, press_name):
                self.summary.setText(self.summary.text() +
                                     '\n⚠ 这张 %g×%g 上不了 %s（机型进纸 %s），只能另找机器印。' % (
                                         r.sheet_w, r.sheet_h, press_name,
                                         self._press_range_text(press_name)))
        hint = self._paper_hint(r)
        if hint:
            self.summary.setText(self.summary.text() + '\n' + hint)
        self.stat_slots_val.setText(str(r.count))
        self.stat_active_val.setText(str(len(active)))
        self.stat_util_val.setText('%.1f' % util)
        self.stat_slots_note.setText('%d 列 × %d 行' % (r.cols, r.rows))
        self.stat_active_note.setText('%s · %s' % (mode, '旋转90°' if r.rotated else '正放'))
        waste = self._waste()
        try:
            qty = int(float(self.ed_qty.text() or 0))
            self.stat_sheets_val.setText(str(sheets_needed(qty, len(active), waste)))
            self.stat_sheets_note.setText('按 %d 个/版 · 含 %g%% 放数' % (max(1, len(active)), round(waste * 100, 2)))
        except ValueError:
            self.stat_sheets_val.setText('—')
        # 出片前检查：会出废品的问题必须让用户在导出前看到
        errors, notes = preflight(r, self._dieline.segments, origin=self._origin)
        if getattr(self, '_edits_note', ''):
            notes = [self._edits_note] + list(notes)
        if errors:
            self.summary.setStyleSheet('color:#b00020;')
            self.summary.setText(self.summary.text() + '\n⚠ ' + '　'.join(errors))
        else:
            self.summary.setStyleSheet('')
            if notes:
                self.summary.setText(self.summary.text() + '\n提示：' + '　'.join(notes))
        self._fit_summary()

    def _fit_summary(self):
        """按实际行数把摘要钉到需要的高度。

        开了 wordWrap 的 QLabel 在竖向布局里只会拿到「一行」的高度（最小高度提示就是
        单行），后面追加的「上机 / 纸面积 / 提示 / ⚠ 超出可印刷区」全被裁掉——用户看到的
        是半句话。这里先把最小高度清零再按当前文本量一遍，钉回真实需要的高度。
        """
        self.summary.setMinimumHeight(0)
        need = max(self.summary.sizeHint().height(),
                   self.summary.heightForWidth(max(1, self.summary.width())))
        self.summary.setMinimumHeight(need)

    def export(self):
        if not self.result:
            QMessageBox.warning(self, '提示', '请先点「重新拼版」。')
            return
        size = self._paper_size()
        if size is None:
            QMessageBox.warning(self, '提示', '自定义纸张请把宽度和高度都填好（mm）后再导出。')
            return
        sw, sh = size
        press_name = self.press.currentText()
        if press_name in PRESSES and not paper_fits_press(sw, sh, press_name):
            if self.paper.currentText() != SHEET_CUSTOM:
                # 纸张下拉已按机型过滤，正常到不了这里；双保险，绝不能出一张上不了机的版
                QMessageBox.warning(self, '上不了机',
                                    '纸张「%s」(%d×%d mm) 超出 %s 的上机范围（%s）。\n请换能上的纸后再导出。'
                                    % (self.paper.currentText(), sw, sh, press_name,
                                       self._press_range_text(press_name)))
                return
            # 自定义纸是用户自己裁的：也许要靠另一台机器印，讲清楚让他自己决定，不硬拦
            go = QMessageBox.warning(
                self, '上不了机',
                '自定义纸 %g×%g mm 上不了 %s（机型进纸 %s）。\n'
                '这台机器吃不进这张纸，只能换机器或把纸改大。\n仍要导出这张版吗？'
                % (sw, sh, press_name, self._press_range_text(press_name)),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if go != QMessageBox.Yes:
                return
        errors, _notes = preflight(self.result, self._dieline.segments, origin=self._origin)
        if errors:
            go = QMessageBox.warning(
                self, '出片前检查发现问题',
                '\n'.join(errors) + '\n\n这样导出的版会有盒位印不到 / 被裁掉。\n仍要导出吗？',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if go != QMessageBox.Yes:
                return
        path, _ = QFileDialog.getSaveFileName(self, '保存拼版 PDF', '拼版_%dx%d.pdf' % (sw, sh), 'PDF (*.pdf)')
        if not path:
            return
        g = self._dieline
        segs = g.segments
        try:
            from core.pdfout import export_impose        # 延迟导入：reportlab 只在导出时用
            export_impose(path, self.result, lambda iw, ih: segs, sw, sh, origin=self._origin)
        except OSError as ex:
            # 最常见：目标文件正被别的程序打开占用
            QMessageBox.warning(self, '导出失败',
                                '无法写入这个文件，原文件没有被改动。\n'
                                '如果它正被 PDF 阅读器打开，请先关闭后再试。\n\n' + str(ex))
            return
        QMessageBox.information(self, '完成', '已导出拼版 PDF（含当前手动调整）：\n' + path)


def num_qty(e):
    text = e.text().strip()
    if not text:
        return 0
    try:
        value = int(text)
    except ValueError:
        return 0
    return value if value > 0 else 0
