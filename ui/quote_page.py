# -*- coding: utf-8 -*-
"""整页印刷报价：并排录入订单和印刷费用，右侧核对报价。"""
import math

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QMessageBox, QCheckBox, QFileDialog, QFrame, QSizePolicy, QStackedWidget,
)
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QDoubleValidator, QIntValidator, QPainter

from core.materials import PAPER_SPECS, PROCESS_SPECS, SHEET_SIZES
from core.pricing import QuoteParams, calc
from core.quotetext import rmb_upper, suggest_filename
from ui import icons, theme


QUOTE_STYLE = """
#QuotePage QLabel#FieldName, #QuotePage QCheckBox { color: #314c5f; font-size: 13px; }
#QuotePage QLabel#Unit { color: #637787; font-size: 12px; }
#QuotePage QLabel#SectionTitle { font-size: 15px; color: #193345; font-weight: 700; }
#QuotePage QLineEdit, #QuotePage QComboBox {
    background: #f9fbfc; border: 1px solid #dce5eb; border-radius: 6px;
    padding: 2px 6px; min-height: 20px; max-height: 30px;
}
#QuotePage QLineEdit:focus, #QuotePage QComboBox:focus {
    background: white; border-color: #078b83;
}
#QuotePage QLineEdit:disabled { background: #f1f4f6; border-color: #eef2f5; color: #899ba8; }
#QuotePage QComboBox::down-arrow { image: none; }
#QuotePage QCheckBox::indicator:unchecked {
    background: white; border: 1px solid #9eb4bd; border-radius: 3px;
}
#QuotePage QCheckBox::indicator:unchecked:hover { border-color: #078b83; background: #e3f4f1; }
#QuotePage QCheckBox:checked { color: #06766f; font-weight: 600; }
#QuotePage QPushButton#PullQuote {
    background: #e3f4f1; color: #06766f; border: none;
    padding: 3px 9px; border-radius: 6px; font-weight: 600;
}
#QuotePage QPushButton#PullQuote:hover { background: #cfede7; }
#QuotePage QFrame#QuoteTotals {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #15374a,stop:1 #12615f);
    border: none; border-radius: 12px;
}
#QuoteTotals QLabel { background: transparent; color: #d1e9e9; font-size: 12px; }
#QuoteTotals QLabel#TotalValue { color: white; font-size: 25px; font-weight: 700; }
#QuoteTotals QLabel#UnitValue { color: #a0f0dc; font-size: 21px; font-weight: 700; }
#QuoteTotals QLabel#UpperAmount { color: #d1e9e9; }
#QuotePage QLabel#Usage { color: #38576c; font-size: 12px; }
#QuotePage QLabel#EmptyQuote { color: #637787; background: #f7fafb; border-radius: 8px; }
#QuotePage QStackedWidget { background: white; }
#QuotePage QTableWidget { border: none; background: white; font-size: 12px; }
#QuotePage QHeaderView::section {
    background: #f1f5f7; padding: 4px 5px; border: none; color: #516a7b; font-size: 12px;
}
#QuotePage QTableWidget::item { padding: 0px 5px; border-bottom: 1px solid #edf2f5; }
#QuotePage QLabel#QuoteNote { color: #506778; font-size: 12px; }
"""


class _Choice(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.drawPixmap(self.width() - 20, (self.height() - 14) // 2,
                               icons.pixmap('chevron_down', '#506778', 14))


def _label(text, role):
    widget = QLabel(text)
    widget.setObjectName(role)
    return widget


def _section(title, glyph, accessory=None):
    frame = theme.card()
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 10, 14, 10)
    layout.setSpacing(6)
    header = QHBoxLayout()
    header.setSpacing(7)
    mark = QLabel()
    mark.setPixmap(icons.pixmap(glyph, theme.ACCENT, 17))
    header.addWidget(mark)
    heading = _label(title, 'SectionTitle')
    heading.setFixedHeight(24)
    header.addWidget(heading)
    header.addStretch()
    if accessory is not None:
        header.addWidget(accessory)
    layout.addLayout(header)
    layout.setAlignment(header, Qt.AlignTop)
    return frame, layout


def _field_grid(rows):
    grid = QGridLayout()
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(3)
    grid.setColumnStretch(1, 1)
    for row, (title, editor, unit) in enumerate(rows):
        label = _label(title, 'FieldName')
        label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        label.setBuddy(editor)
        grid.addWidget(label, row, 0)
        grid.addWidget(editor, row, 1, 1, 1 if unit else 2)
        if unit:
            grid.addWidget(_label(unit, 'Unit'), row, 2, Qt.AlignRight)
        editor.setAccessibleName((title + ' ' + unit).strip())
        grid.setRowStretch(row, 1)
    return grid


class _Breakdown(QTableWidget):
    """用纸、合计和单价已独立显示，表格只排费用、小计、利润与税金。"""
    def __init__(self):
        super().__init__(0, 3)
        self.setHorizontalHeaderLabels(['费用项目', '计价说明', '金额（元）'])
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.horizontalHeaderItem(2).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.verticalHeader().hide()
        self.verticalHeader().setMinimumSectionSize(16)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSelectionBehavior(QTableWidget.SelectRows)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_rows()

    def fit_rows(self):
        # 行数随工艺数量变化。窗口缩小时同时调整行距，确保最后一行可见。
        if self.rowCount():
            height = min(39, self.viewport().height() // self.rowCount())
            self.verticalHeader().setDefaultSectionSize(max(16, height))

    def display(self, result):
        rows = [line for line in result.lines if line.kind not in ('info', 'total', 'unit')]
        self.setRowCount(len(rows))
        for row, line in enumerate(rows):
            for col, text in enumerate((line.label, line.detail, '%.2f' % line.amount)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if col == 2:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if line.kind == 'subtotal':
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                    item.setBackground(QColor(theme.ACCENT_SOFT))
                    item.setForeground(QColor(theme.ACCENT_DARK))
                elif col == 1:
                    item.setForeground(QColor('#a35a0a' if '未填' in text else '#596f80'))
                self.setItem(row, col, item)
        self.fit_rows()


class QuotePage(QWidget):
    def __init__(self, plate_page=None, impose_page=None, parent=None):
        super().__init__(parent)
        self.plate = plate_page
        self.impose = impose_page
        self.result = None
        self._build()

    def _build(self):
        self.setObjectName('QuotePage')
        self.setStyleSheet(QUOTE_STYLE)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)
        body = QHBoxLayout()
        body.setSpacing(12)
        outer.addLayout(body, 1)
        inputs = QGridLayout()
        inputs.setSpacing(10)
        inputs.setColumnStretch(0, 1)
        inputs.setColumnStretch(1, 1)
        inputs.setRowStretch(0, 65)
        inputs.setRowStretch(1, 35)
        body.addLayout(inputs, 56)

        self.btn_pull = QPushButton('从拼版带入')
        self.btn_pull.setObjectName('PullQuote')
        self.btn_pull.clicked.connect(self.pull_from_impose)
        order, form = _section('订单与用纸', 'layers', self.btn_pull)
        self.ed_customer = QLineEdit()
        self.ed_customer.setPlaceholderText('选填，用于报价单')
        self.paper = _Choice()
        for p in PAPER_SPECS.values():
            self.paper.addItem(p.name, p.key)
        self.sheet = _Choice()
        for s in SHEET_SIZES.values():
            self.sheet.addItem(s.name, s.key)
            self.sheet.setItemData(self.sheet.count() - 1, '%g × %g mm' % (s.w, s.h), Qt.ToolTipRole)
        self.ed_qty = QLineEdit('1000')
        self.ed_qty.setValidator(QIntValidator(1, 2147483647, self))
        self.ed_pp = QLineEdit('1')
        self.ed_pp.setValidator(QIntValidator(1, 50000, self))
        self.ed_waste = QLineEdit('5')
        self.ed_ton = QLineEdit()
        self.ed_ton.setPlaceholderText('实际吨价')
        form.addLayout(_field_grid([
            ('客户名称', self.ed_customer, ''),
            ('成品数量', self.ed_qty, '个'),
            ('每版件数', self.ed_pp, '个'),
            ('损耗率', self.ed_waste, '%'),
            ('纸张规格', self.paper, ''),
            ('纸尺', self.sheet, ''),
            ('纸张吨价', self.ed_ton, '元/吨'),
        ]), 1)
        inputs.addWidget(order, 0, 0)

        printing, form = _section('印刷与费用', 'circles')
        self.sides = _Choice()
        self.sides.addItem('单面', 1)
        self.sides.addItem('双面', 2)
        self.colors = _Choice()
        for text, count in [('单色', 1), ('双色', 2), ('四色 CMYK', 4), ('四色+专色', 5)]:
            self.colors.addItem(text, count)
        self.ed_color_rate = QLineEdit()
        self.ed_color_rate.setPlaceholderText('填单价')
        self.ed_setup = QLineEdit()
        self.ed_die = QLineEdit()
        self.ed_profit = QLineEdit()
        self.ed_tax = QLineEdit()
        for edit in (self.ed_setup, self.ed_die, self.ed_profit, self.ed_tax):
            edit.setPlaceholderText('选填')
        form.addLayout(_field_grid([
            ('印刷面', self.sides, ''),
            ('每面色数', self.colors, ''),
            ('色令价', self.ed_color_rate, '元/色令'),
            ('开机/制版费', self.ed_setup, '元'),
            ('刀模费', self.ed_die, '元'),
            ('利润率', self.ed_profit, '%'),
            ('税率', self.ed_tax, '%'),
        ]), 1)
        inputs.addWidget(printing, 0, 1)

        finishing, section = _section('后道工艺', 'plate', _label('勾选后填写单价', 'Unit'))
        grid = QGridLayout()
        grid.setHorizontalSpacing(9)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(5, 1)
        grid.setColumnMinimumWidth(3, 10)
        self.proc_checks = {}
        self.proc_prices = {}
        for i, ps in enumerate(PROCESS_SPECS.values()):
            row, col = i // 2, (i % 2) * 4
            cb = QCheckBox(ps.name)
            cb.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
            ed = QLineEdit()
            ed.setAccessibleName('%s单价 %s' % (ps.name, ps.unit))
            ed.setEnabled(False)
            cb.toggled.connect(ed.setEnabled)
            self.proc_checks[ps.key] = cb
            self.proc_prices[ps.key] = ed
            grid.addWidget(cb, row, col)
            grid.addWidget(ed, row, col + 1)
            grid.addWidget(_label(ps.unit.replace('平方米', 'm²'), 'Unit'), row, col + 2, Qt.AlignRight)
            grid.setRowStretch(row, 1)
        section.addLayout(grid, 1)
        inputs.addWidget(finishing, 1, 0, 1, 2)

        for edit in (self.ed_ton, self.ed_waste, self.ed_color_rate,
                     self.ed_setup, self.ed_die, self.ed_profit, self.ed_tax,
                     *self.proc_prices.values()):
            edit.setValidator(QDoubleValidator(0.0, 1_000_000_000.0, 4, self))
        for combo in (self.paper, self.sheet, self.colors, self.sides):
            combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            combo.setToolTip(combo.currentData(Qt.ToolTipRole) or combo.currentText())
            combo.currentIndexChanged.connect(
                lambda _, box=combo: box.setToolTip(box.currentData(Qt.ToolTipRole) or box.currentText()))
            combo.currentIndexChanged.connect(self._mark_changed)
        for edit in self.findChildren(QLineEdit):
            if edit is not self.ed_customer:
                edit.textChanged.connect(self._mark_changed)
        for check in self.proc_checks.values():
            check.toggled.connect(self._mark_changed)

        body.addLayout(self._results(), 44)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.note = _label('单价按实际价格填写，未填的费用按 0 计算。', 'QuoteNote')
        self.note.setWordWrap(True)
        self.note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        actions.addWidget(self.note, 1)
        self.btn_calc = QPushButton('计算报价')
        self.btn_calc.setProperty('Primary', True)
        self.btn_calc.clicked.connect(self.calc)
        self.btn_export = QPushButton('导出报价单 PDF')
        self.btn_export.setToolTip('按当前参数重新计算并导出 A4 报价单')
        self.btn_export.clicked.connect(self.export_pdf)
        for button in (self.btn_calc, self.btn_export):
            button.setFixedHeight(36)
            button.setMinimumWidth(128)
            actions.addWidget(button)
        outer.addLayout(actions)
        self.setMinimumHeight(500)

    def _results(self):
        right = QVBoxLayout()
        right.setSpacing(10)
        totals = QFrame()
        totals.setObjectName('QuoteTotals')
        prices = QGridLayout(totals)
        prices.setContentsMargins(16, 10, 16, 10)
        prices.setHorizontalSpacing(8)
        prices.setVerticalSpacing(3)
        prices.setColumnStretch(0, 55)
        prices.setColumnStretch(1, 45)
        self.stat_total_val = _label('—', 'TotalValue')
        self.stat_unit_val = _label('—', 'UnitValue')
        for col, (title, value) in enumerate((
                ('合计报价（元）', self.stat_total_val),
                ('单个价格（元/个）', self.stat_unit_val))):
            prices.addWidget(_label(title, 'PriceTitle'), 0, col)
            prices.addWidget(value, 1, col)
        self.summary = _label('合计大写  —', 'UpperAmount')
        self.summary.setWordWrap(True)
        self.summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        prices.addWidget(self.summary, 2, 0, 1, 2)
        right.addWidget(totals)

        ledger, layout = _section('费用明细', 'lines')
        self.usage = _label('用纸  —      色令  —', 'Usage')
        self.usage.setWordWrap(True)
        layout.addWidget(self.usage)
        self.pages = QStackedWidget()
        self.pages.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.empty = _label('填写左侧参数后，点击「计算报价」', 'EmptyQuote')
        self.empty.setAlignment(Qt.AlignCenter)
        self.table = _Breakdown()
        self.pages.addWidget(self.empty)
        self.pages.addWidget(self.table)
        layout.addWidget(self.pages, 1)
        right.addWidget(ledger, 1)
        return right

    def _mark_changed(self):
        if self.result is None:
            return
        self.result = None
        self.stat_total_val.setText('—')
        self.stat_unit_val.setText('—')
        self.summary.setText('合计大写  —')
        self.usage.setText('用纸  —      色令  —')
        self.usage.setToolTip('')
        self.empty.setText('参数已更改，请重新计算报价')
        self.pages.setCurrentWidget(self.empty)
        self._set_note('按当前参数重新计算后，可查看最新金额。')

    def _set_note(self, note, warning=False):
        self.note.setText(note)
        self.note.setToolTip(note)
        self.note.setStyleSheet('color: %s;' % ('#985310' if warning else '#506778'))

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
        self.stat_total_val.setText('¥%.2f' % r.total)
        self.stat_unit_val.setText('¥%.4f' % r.unit_price)
        self.summary.setText('合计大写  %s' % rmb_upper(r.total))
        self.usage.setText('用纸  %d 张（%.3f 令）    色令  %.3f（%d 色 × %d 面）' %
                           (r.sheets_needed, r.reams, r.color_reams,
                            self.colors.currentData(), self.sides.currentData()))
        self.usage.setToolTip(next((line.detail for line in r.lines if line.kind == 'info'), ''))
        self.pages.setCurrentWidget(self.table)
        self.table.display(r)
        self._set_note(r.note, '未填' in r.note)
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
