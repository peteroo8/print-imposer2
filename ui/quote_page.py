# -*- coding: utf-8 -*-
"""报价页：专业印刷报价（材料库 + 色令 + 后道 + 损耗利润税）。"""
import math

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QGroupBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QCheckBox, QScrollArea, QFrame, QFileDialog,
    QSizePolicy,
)
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QDoubleValidator, QIntValidator

from core.materials import PAPER_SPECS, PROCESS_SPECS, SHEET_SIZES
from core.pricing import QuoteParams, calc
from core.quotetext import rmb_upper, suggest_filename
from ui import theme


class QuotePage(QWidget):
    def __init__(self, plate_page=None, impose_page=None, parent=None):
        super().__init__(parent)
        self.plate = plate_page
        self.impose = impose_page
        self.result = None
        self._build()

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(10)
        outer.addWidget(theme.page_header(
            '报价', '印刷报价 · 单价全部自填 · 系统只算数量', self.calc))

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_total, self.stat_total_val, self.stat_total_note = theme.stat_card(
            '合计报价', '¥0.00', '含利润与税', 'accent', 'quote')
        self.stat_unit, self.stat_unit_val, self.stat_unit_note = theme.stat_card(
            '单个价格', '¥0.0000', '元/个', 'green', 'check')
        self.stat_sheet, self.stat_sheet_val, self.stat_sheet_note = theme.stat_card(
            '用纸量', '—', '张 / 令', 'blue', 'layers')
        self.stat_color, self.stat_color_val, self.stat_color_note = theme.stat_card(
            '色令', '—', '色令', 'violet', 'circles')
        for c in (self.stat_total, self.stat_unit, self.stat_sheet, self.stat_color):
            stats.addWidget(c, 1)
        outer.addLayout(stats)

        body = QWidget()
        root = QHBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(body, 1)

        left = QVBoxLayout()
        # 参数区放进滚动容器：窗口高度不足时滚动，而不是把输入框压扁（placeholder 只剩一条线）
        inner = QWidget()
        inner_lay = QVBoxLayout(inner)
        inner_lay.setContentsMargins(0, 0, 0, 0)
        inner_lay.setSpacing(10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        grp = QGroupBox('报价参数')
        form = QFormLayout()

        self.ed_customer = QLineEdit('')
        self.ed_customer.setPlaceholderText('可留空，仅用于报价单抬头')
        form.addRow('客户名称', self.ed_customer)

        self.paper = QComboBox()
        for p in PAPER_SPECS.values():
            # 只显示纸种/克重，不显示内置吨价——价格一律由用户填
            self.paper.addItem('%s（%g g/m²）' % (p.name, p.gsm), p.key)
        form.addRow('纸张', self.paper)

        self.sheet = QComboBox()
        for s in SHEET_SIZES.values():
            self.sheet.addItem(s.name, s.key)
        self.sheet.setCurrentIndex(0)
        form.addRow('纸尺', self.sheet)

        self.ed_ton = QLineEdit('')
        self.ed_ton.setPlaceholderText('请填实际吨价，如 6500')
        form.addRow('纸张吨价 (元/吨)', self.ed_ton)
        self.ed_qty = QLineEdit('1000')
        self.ed_qty.setValidator(QIntValidator(1, 2147483647, self))
        form.addRow('数量 (个)', self.ed_qty)
        self.ed_pp = QLineEdit('1')
        self.ed_pp.setValidator(QIntValidator(1, 50000, self))
        form.addRow('每版件数', self.ed_pp)
        self.ed_waste = QLineEdit('5')
        form.addRow('损耗 (%)', self.ed_waste)

        extra_form = QFormLayout()
        self.sides = QComboBox()
        self.sides.addItem('单面', 1)
        self.sides.addItem('双面', 2)
        extra_form.addRow('印面', self.sides)

        self.colors = QComboBox()
        self.colors.addItem('单色', 1)
        self.colors.addItem('双色', 2)
        self.colors.addItem('四色 CMYK', 4)
        self.colors.addItem('四色+专色', 5)
        extra_form.addRow('每面色数', self.colors)

        self.ed_color_rate = QLineEdit('')
        self.ed_color_rate.setPlaceholderText('请填，如 30')
        extra_form.addRow('色令价 (元/色令)', self.ed_color_rate)
        self.ed_setup = QLineEdit('')
        self.ed_setup.setPlaceholderText('请填')
        extra_form.addRow('开机/制版费 (元)', self.ed_setup)
        self.ed_die = QLineEdit('')
        self.ed_die.setPlaceholderText('请填')
        extra_form.addRow('刀模费 (元)', self.ed_die)
        self.ed_profit = QLineEdit('')
        self.ed_profit.setPlaceholderText('如 20')
        extra_form.addRow('利润率 (%)', self.ed_profit)
        self.ed_tax = QLineEdit('')
        self.ed_tax.setPlaceholderText('如 13，不填=0')
        extra_form.addRow('税率 (%)', self.ed_tax)

        grp.setLayout(form)
        inner_lay.addWidget(grp)

        proc = QGroupBox('后道工艺（勾选并填写单价）')
        pv = QVBoxLayout()
        self.proc_checks = {}
        self.proc_prices = {}
        for ps in PROCESS_SPECS.values():
            row = QHBoxLayout()
            cb = QCheckBox(ps.name)
            cb.setMinimumWidth(76)
            ed = QLineEdit('')
            ed.setPlaceholderText('单价 元/%s' % ps.unit.replace('元/', ''))
            ed.setEnabled(False)
            cb.toggled.connect(ed.setEnabled)
            self.proc_checks[ps.key] = cb
            self.proc_prices[ps.key] = ed
            row.addWidget(cb)
            row.addWidget(ed)
            pv.addLayout(row)
        proc.setLayout(pv)
        self.btn_more_costs = QPushButton('更多印刷费用与后道工艺')
        self.btn_more_costs.setCheckable(True)
        self.btn_more_costs.setChecked(False)
        self.btn_more_costs.toggled.connect(self._toggle_cost_details)
        self.cost_details = QWidget()
        cost_layout = QVBoxLayout(self.cost_details)
        cost_layout.setContentsMargins(0, 0, 0, 0)
        print_grp = QGroupBox('印刷与利润参数')
        print_grp.setLayout(extra_form)
        cost_layout.addWidget(print_grp)
        cost_layout.addWidget(proc)
        self.cost_details.setVisible(False)
        inner_lay.addWidget(self.btn_more_costs)
        inner_lay.addWidget(self.cost_details)

        # 报价数字输入限定为非负数。空白仍可用于表示「未填」，由报价明细明确提示。
        for edit in (self.ed_ton, self.ed_waste, self.ed_color_rate,
                     self.ed_setup, self.ed_die, self.ed_profit, self.ed_tax,
                     *self.proc_prices.values()):
            edit.setValidator(QDoubleValidator(0.0, 1_000_000_000.0, 4, self))

        scroll.setWidget(inner)
        left.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        self.btn_calc = QPushButton('计算报价')
        self.btn_calc.setProperty('Primary', True)
        self.btn_calc.clicked.connect(self.calc)
        btn_row.addWidget(self.btn_calc)
        self.btn_pull = QPushButton('从拼版带入')
        self.btn_pull.clicked.connect(self.pull_from_impose)
        btn_row.addWidget(self.btn_pull)
        left.addLayout(btn_row)
        # 导出按钮单独一行：980px 窗口下左栏仅约 260px，三个按钮横排会被截字
        self.btn_export = QPushButton('导出报价单 PDF')
        self.btn_export.setToolTip('生成 A4 报价单：明细、大写金额、报价说明与签章区，可直接打印或发客户')
        self.btn_export.clicked.connect(self.export_pdf)
        left.addWidget(self.btn_export)
        # 按钮默认按 sizeHint 靠左堆叠，和上面的输入框对不齐；让它们均分左栏宽度
        for _b in (self.btn_calc, self.btn_pull, self.btn_export):
            _b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        left.addStretch(1)
        root.addLayout(left, 1)

        right = QVBoxLayout()
        right.addWidget(QLabel('报价明细'))
        self.table = QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(['项目', '说明', '金额 / 数值'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        right.addWidget(self.table)
        self.summary = QLabel('填好参数后点「计算报价」，或先到「制版」「拼版」页生成数据再带入。')
        self.summary.setWordWrap(True)
        right.addWidget(self.summary)
        root.addLayout(right, 2)

    def _toggle_cost_details(self, show):
        self.cost_details.setVisible(show)
        self.btn_more_costs.setText('收起费用与工艺' if show else '更多印刷费用与后道工艺')

    def _n(self, e, d=0.0):
        try:
            return float(e.text())
        except ValueError:
            return d

    def _validate_inputs(self):
        """阻止空数量、非法数字或超范围值被静默替换成默认值后继续报价。"""
        errors = []
        for label, edit in (('数量', self.ed_qty), ('每版件数', self.ed_pp)):
            value = edit.text().strip()
            try:
                n = int(value)
            except (TypeError, ValueError):
                errors.append('%s必须填写正整数。' % label)
                continue
            if n <= 0 or n > (2147483647 if label == '数量' else 50000):
                errors.append('%s超出允许范围。' % label)

        numeric = [
            ('纸张吨价', self.ed_ton), ('损耗率', self.ed_waste),
            ('色令价', self.ed_color_rate), ('开机/制版费', self.ed_setup),
            ('刀模费', self.ed_die), ('利润率', self.ed_profit), ('税率', self.ed_tax),
        ] + [('后道单价（%s）' % PROCESS_SPECS[key].name, self.proc_prices[key])
             for key in self.proc_prices if self.proc_checks[key].isChecked()]
        for label, edit in numeric:
            value = edit.text().strip()
            if not value:
                continue
            try:
                number = float(value)
            except (TypeError, ValueError):
                errors.append('%s不是有效数字。' % label)
                continue
            if not math.isfinite(number) or number < 0 or number > 1_000_000_000:
                errors.append('%s必须在 0 到 1,000,000,000 之间。' % label)

        if errors:
            QMessageBox.warning(self, '报价参数需要检查', '\n'.join(errors))
            return False
        return True

    def _params(self):
        return QuoteParams(
            qty=int(self._n(self.ed_qty, 1000)),
            pieces_per_sheet=int(self._n(self.ed_pp, 1)),
            sides=self.sides.currentData() or 1,
            colors_per_side=self.colors.currentData() or 4,
            paper_key=self.paper.currentData() or 'card_250',
            sheet_key=self.sheet.currentData() or 'dd_full',
            ton_price=self._n(self.ed_ton, 0),
            waste_pct=self._n(self.ed_waste, 5),
            # 单价一律用户自填：留空按 0，由引擎标注"未填"，绝不注入参考价
            color_rate=self._n(self.ed_color_rate, 0),
            setup_fee=self._n(self.ed_setup, 0),
            die_fee=self._n(self.ed_die, 0),
            profit_pct=self._n(self.ed_profit, 0),
            tax_pct=self._n(self.ed_tax, 0),
            processes={k: cb.isChecked() for k, cb in self.proc_checks.items()},
            process_prices={k: self._n(e, 0) for k, e in self.proc_prices.items()},
        )

    def calc(self):
        if not self._validate_inputs():
            return False
        self.result = calc(self._params())
        r = self.result
        self.table.setRowCount(0)
        for l in r.lines:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(l.label))
            self.table.setItem(row, 1, QTableWidgetItem(l.detail))
            if l.kind == 'info':
                val = '%d 张' % int(l.amount)
            elif l.kind == 'unit':
                val = '¥ %.4f' % l.amount
            else:
                val = '¥ %.2f' % l.amount
            item = QTableWidgetItem(val)
            if l.kind in ('total', 'unit'):
                f = item.font()
                f.setBold(True)
                item.setFont(f)
                item.setForeground(Qt.red)
            self.table.setItem(row, 2, item)
        self.summary.setText('%s\n合计大写：%s' % (r.note, rmb_upper(r.total)))
        # 仪表盘统计卡片
        self.stat_total_val.setText('¥%.2f' % r.total)
        self.stat_unit_val.setText('¥%.4f' % (r.unit_price or 0))
        subtotal = next((l.amount for l in r.lines if l.kind == 'subtotal'), 0)
        self.stat_total_note.setText('成本 ¥%.2f' % subtotal)
        self.stat_sheet_val.setText('%d' % r.sheets_needed)
        self.stat_sheet_note.setText('%.3f 令' % r.reams)
        self.stat_color_val.setText('%.3f' % r.color_reams)
        self.stat_color_note.setText('%d 色 × %d 面' % (self.colors.currentData() or 0, self.sides.currentData() or 0))
        return True

    def pull_from_impose(self):
        """从拼版页带入：每版件数（删过盒位按有效数）、数量、放数、纸尺；制版页带入盒型提示。"""
        got = []
        if self.impose and getattr(self.impose, 'result', None):
            r = self.impose.result
            active = r.active()
            cnt = len(active) if active else r.count
            self.ed_pp.setText(str(cnt))
            got.append('每版件数 %d' % cnt)
            # 数量与放数同步带入，保证报价口径与拼版页「需张数」一致
            imp_qty = getattr(self.impose, 'ed_qty', None)
            if imp_qty is not None and imp_qty.text().strip():
                self.ed_qty.setText(imp_qty.text().strip())
                got.append('数量 %s' % imp_qty.text().strip())
            imp_waste = getattr(self.impose, '_waste', None)
            if callable(imp_waste):
                self.ed_waste.setText('%g' % round(imp_waste() * 100, 2))
                got.append('放数 %g%%' % round(imp_waste() * 100, 2))
            # 纸尺映射：拼版页纸张名 → 报价 SHEET_SIZES（四开/A3/A4 也要对得上）
            imp_paper = self.impose.paper.currentText() if getattr(self.impose, 'paper', None) else ''
            name2key = {s.name: s.key for s in SHEET_SIZES.values()}
            if imp_paper in name2key:
                self.sheet.setCurrentIndex(self.sheet.findData(name2key[imp_paper]))
                got.append('纸尺 %s' % imp_paper)
        if self.plate and getattr(self.plate, 'dieline', None):
            g = self.plate.dieline
            got.append('盒型 %s 展开 %.0f×%.0fmm' % (g.name, g.width, g.height))
        if got:
            QMessageBox.information(self, '已带入', '\n'.join(got) + '\n\n请核对数量等参数后点「计算报价」。')
        else:
            QMessageBox.warning(self, '提示', '请先到「拼版」页点「计算拼版」生成每版件数。')

    def _product_desc(self):
        """报价单里的产品描述：用制版页当前盒型的名称与展开尺寸。"""
        g = getattr(self.plate, 'dieline', None) if self.plate else None
        if not g:
            return ''
        return '%s 展开 %.0f×%.0fmm' % (g.name, g.width, g.height)

    def export_pdf(self):
        """把当前报价导出为 A4 报价单 PDF（先重算，保证与屏幕一致）。"""
        if not self.calc():
            return
        meta = {
            'customer': self.ed_customer.text().strip(),
            'product': self._product_desc(),
            'valid_days': 30,
        }
        path, _ = QFileDialog.getSaveFileName(
            self, '导出报价单 PDF', suggest_filename(meta), 'PDF (*.pdf)')
        if not path:
            return
        if not path.lower().endswith('.pdf'):
            path += '.pdf'
        try:
            from core.quoteout import export_quote_pdf   # reportlab 只在导出时才导入
            export_quote_pdf(path, self.result, self._params(), meta)
        except Exception as e:                     # 磁盘占用/权限/字体等
            QMessageBox.critical(self, '导出失败', '%s\n\n目标：%s' % (e, path))
            return
        if QMessageBox.question(self, '导出完成', '报价单已保存：\n%s\n\n现在打开吗？' % path
                                ) == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
