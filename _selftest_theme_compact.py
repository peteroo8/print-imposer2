# -*- coding: utf-8 -*-
"""主题回归自检：控件紧凑且输入文字居中。

用户反馈 UI 模块过大、文本未居中。通过公开 seam（Workbench 页面控件）
断言：按钮/输入框高度收缩到合理范围，QLineEdit 文本水平居中。
可独立运行：QT_QPA_PLATFORM=offscreen python _selftest_theme_compact.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from ui import theme

app = QApplication.instance() or QApplication([])
theme.apply(app)

from main import Workbench

w = Workbench()
w.show()
w.show_page('impose')
p = w.impose

assert p.ed_prod_w.alignment() & Qt.AlignHCenter, '输入框文本未水平居中'
print('[PASS] 输入框文本水平居中')

sizes = {
    'btn_quick': p.btn_quick.height(),
    'btn_export': p.btn_export.height(),
    'btn_adv': p.btn_adv.height(),
    'ed_prod_w': p.ed_prod_w.height(),
    'ed_prod_h': p.ed_prod_h.height(),
    'ed_qty': p.ed_qty.height(),
}
assert all(14 <= v <= 32 for v in sizes.values()), '控件高度未收缩到紧凑范围：%s' % sizes
print('[PASS] 模块高度紧凑：%s' % sizes)

print('\n[PASS] UI 紧凑与文本居中回归自检全部通过')
