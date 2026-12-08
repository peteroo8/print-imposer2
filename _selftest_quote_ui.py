# -*- coding: utf-8 -*-
"""报价页回归自检：用户留空的单价必须按 0 计算并明确标注未填。

覆盖缺陷：ui/quote_page.py 的 _params() 曾对色令价/开机费/刀模费
注入 30/300/300 默认值，导致留空被静默按参考价收费、且不报未填，
违反"所有单价用户自填、未填按 0"的项目约定。

通过公开 seam（QuotePage 输入框 -> _params() -> calc() -> 明细/note）断言。
可独立运行：QT_QPA_PLATFORM=offscreen python _selftest_quote_ui.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from ui import theme

app = QApplication.instance() or QApplication([])
theme.apply(app)

from ui.quote_page import QuotePage


def _blank_price_page():
    """构造一个只填数量与吨价、其余单价全部留空的报价页。"""
    p = QuotePage()
    p.ed_qty.setText('1000')
    p.ed_ton.setText('6500')          # 吨价用户填了
    p.ed_waste.setText('5')
    for name in ('ed_color_rate', 'ed_setup', 'ed_die', 'ed_profit', 'ed_tax'):
        getattr(p, name).clear()      # 这些全部留空
    for e in p.proc_prices.values():
        e.clear()
    return p


# ── 用例 1：留空的单价传给引擎必须是 0 ────────────────────────
p = _blank_price_page()
prm = p._params()
assert prm.color_rate == 0, '色令价留空却被注入 %g' % prm.color_rate
assert prm.setup_fee == 0, '开机费留空却被注入 %g' % prm.setup_fee
assert prm.die_fee == 0, '刀模费留空却被注入 %g' % prm.die_fee
assert prm.ton_price == 6500, '用户已填的吨价不应被改写'
assert prm.waste_pct == 5, '用户已填的损耗不应被改写'
print('[PASS] 留空单价 -> 引擎收到 0；已填参数保持原值')

# ── 用例 2：必填单价（色令价）留空 -> 金额 0 且明细标注未填 ─────
p.calc()
lines = {l.label: l for l in p.result.lines}
assert abs(lines['印刷费'].amount) < 1e-9, '色令价未填却计出 %.2f' % lines['印刷费'].amount
assert '未填' in lines['印刷费'].detail, '印刷费明细未标注未填'
# 可选费用（开机费/刀模费）留空 -> 不产生费用行，等价于不收取
assert '开机/制版费' not in lines, '开机费留空却产生了费用行'
assert '刀模费' not in lines, '刀模费留空却产生了费用行'
assert abs(lines['纸张费'].amount) > 0, '已填吨价应正常计价，不受其它留空影响'
print('[PASS] 必填单价留空 -> 金额0并标注；可选费用留空 -> 不产生费用行')

# ── 用例 3：note 必须列出未填的必填单价，不得谎报"全部已填" ─────
note = p.result.note
assert '未填' in note, 'note 未提示存在未填单价'
assert '色令价' in note, 'note 未列出未填的色令价'
assert '所有单价均按你填写的价格计算' not in note, \
    '存在未填项却谎报"所有单价均按你填写"'
print('[PASS] note 明确列出未填项，无误导性声明')

# ── 用例 4：全部填写时正常计价、note 不报未填 ──────────────────
q = QuotePage()
q.ed_qty.setText('1000')
q.ed_ton.setText('6500')
q.ed_color_rate.setText('30')
q.ed_setup.setText('300')
q.ed_die.setText('300')
q.calc()
assert q.result.total > 0, '全部填价后合计应大于 0'
assert '未填' not in q.result.note, '全部填价后不应报未填'
print('[PASS] 全部填写 -> 正常计价，note 无未填提示')

# ── 用例 5：报价单导出（客户名进抬头、大写金额一致、按钮不截字）──
# 离屏跑必须拦掉模态对话框，否则 QFileDialog/QMessageBox 会把进程挂住
import tempfile
from PySide6.QtWidgets import QFileDialog, QMessageBox

tmpdir = tempfile.mkdtemp(prefix='qw_quoteui_')
target = os.path.join(tmpdir, 'ui_quote.pdf')
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (target, 'PDF (*.pdf)'))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.Ok)

q.ed_customer.setText('测试客户A')
q.paper.setCurrentIndex(0)
q.calc()
assert '合计大写' in q.summary.text(), '报价页未显示合计大写'
q.export_pdf()
assert os.path.exists(target), '导出未生成文件：%s' % target
assert os.path.getsize(target) > 20000, '导出的报价单过小'
assert open(target, 'rb').read(5) == b'%PDF-', '导出文件不是 PDF'
print('[PASS] 导出报价单：%.0fKB，客户名「%s」' % (os.path.getsize(target) / 1024.0,
                                                q.ed_customer.text()))

# 导出按钮单独占一行，宽度必须容得下文字（980px 窗口下左栏约 260px）
q.resize(980, 700)
q.show()
app.processEvents()
b = q.btn_export
assert b.sizeHint().width() <= b.width(), \
    '导出按钮被截字：需要 %d px，实得 %d px' % (b.sizeHint().width(), b.width())
print('[PASS] 导出按钮宽度 %d >= 所需 %d' % (b.width(), b.sizeHint().width()))
q.hide()

print('\n[PASS] 报价页留空单价回归自检全部通过')
