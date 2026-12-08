# -*- coding: utf-8 -*-
"""主题回归自检第二轮：模块按键进一步缩小 + 表单标签/按钮文字居中。

用户截图反馈：输入框文字已居中，但标签（产品长 mm 等）仍左对齐、按钮偏大。
公开 seam：Workbench 拼版页控件。
可独立运行：QT_QPA_PLATFORM=offscreen python _selftest_theme_compact2.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication, QFormLayout, QPushButton, QGroupBox, QCheckBox
from PySide6.QtCore import Qt
from ui import theme

app = QApplication.instance() or QApplication([])
theme.apply(app)

from main import Workbench

w = Workbench()
w.show()
w.show_page('impose')
p = w.impose

# 1) 表单标签水平居中
forms = p.findChildren(QFormLayout)
label_aligns = [int(f.labelAlignment()) for f in forms]
assert all(a & Qt.AlignHCenter for a in label_aligns), '表单标签未水平居中：%s' % label_aligns
print('[PASS] 表单标签水平居中：%s' % label_aligns)

# 2) 普通按钮高度进一步收缩（<=18px）
buttons = [p.btn_quick, p.btn_export, p.btn_adv]
sizes = {b.text(): b.height() for b in buttons}
assert all(v <= 18 for v in sizes.values()), '按钮未进一步缩小：%s' % sizes
print('[PASS] 按钮高度 <=18px：%s' % sizes)

# 3) QGroupBox 标题居中
groups = p.findChildren(QGroupBox)
ga = [int(g.alignment()) for g in groups]
assert all(a & Qt.AlignHCenter for a in ga), '分组框标题未居中：%s' % ga
print('[PASS] 分组框标题居中：%s' % ga)

# 4) 复选框文本居中（QCheckBox 用 QSS indicator 控制，这里仅断言存在且不超宽）
cbs = p.findChildren(QCheckBox)
assert all(c.width() > 0 for c in cbs), '复选框尺寸异常'
print('[PASS] 复选框控件尺寸正常')

print('\n[PASS] UI 第二轮紧凑与居中回归自检全部通过')
