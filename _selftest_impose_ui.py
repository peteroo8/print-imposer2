# -*- coding: utf-8 -*-
"""拼版页回归自检：窄/矮窗口下参数输入框不得被压扁。

覆盖缺陷：main.py 的 QStackedWidget 垂直策略为 Ignored，拼版页左侧
参数组直接放在 QVBoxLayout 中；窗口高度不足时 QComboBox/QLineEdit
被压到 0~7px，文字只剩一条线。正确行为是参数区滚动、输入框保持可读高度。

通过公开 seam（Workbench.show_page('impose') + resize）观测实际控件高度。
可独立运行：QT_QPA_PLATFORM=offscreen python _selftest_impose_ui.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from ui import theme

app = QApplication.instance() or QApplication([])
theme.apply(app)

from main import Workbench

w = Workbench()
w.show()
w.show_page('impose')

WIDGETS = ('paper', 'ed_bleed', 'ed_gutter', 'ed_margin',
           'ed_gripper', 'ed_qty', 'ed_cols', 'ed_rows')
SIZES = ((1280, 800), (1050, 650), (960, 560), (900, 500))
MIN_H = 22  # 紧凑主题下的最小可用高度；低于此值文字会被裁切

for width, height in SIZES:
    w.resize(width, height)
    app.processEvents()
    app.processEvents()
    p = w.impose
    bad = {name: getattr(p, name).height() for name in WIDGETS
           if getattr(p, name).height() < MIN_H}
    assert not bad, '%dx%d 下输入框被压扁：%s' % (width, height, bad)
    print('[PASS] %dx%d 拼版参数输入框全部 >= %dpx' % (width, height, MIN_H))

print('\n[PASS] 拼版页输入框高度回归自检全部通过')
