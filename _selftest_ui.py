# -*- coding: utf-8 -*-
"""UI 构造自检（离屏）：确认三页可实例化、联动接口存在。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv)

from ui.plate_page import PlatePage
from ui.impose_page import ImposePage
from ui.quote_page import QuotePage

plate = PlatePage()
impose = ImposePage(plate)
quote = QuotePage(plate, impose)

assert hasattr(quote, 'pull_from_impose')
assert hasattr(quote, 'calc')
quote.calc()
assert quote.result is not None
# 页面刚构造、单价未填时按"用户自填价"契约：合计应为 0 且提示未填
assert quote.result.total == 0, '未填单价时不应凭空算出合计'
assert '未填' in quote.result.note, '未填单价时应提示未填'
# 填入单价后正常计价
quote.ed_ton.setText('6500'); quote.ed_color_rate.setText('30'); quote.calc()
assert quote.result.total > 0, '填入单价后合计应大于 0'
print('[PASS] 三页构造成功；未填价合计=0并提示，填价后合计 ¥%.2f，明细 %d 行' %
      (quote.result.total, len(quote.result.lines)))
