# -*- coding: utf-8 -*-
"""悬停反馈检查（仅开发用）：模拟鼠标移入首页卡片，确认边框 / 底色确实变了。

离屏截图不会触发悬停，所以这里手动发 HoverEnter 事件再取像素。

用法：QT_QPA_PLATFORM=offscreen python tools/ui_preview/hover_check.py
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, ROOT)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QFrame  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402

app = QApplication.instance() or QApplication([])
from ui import theme  # noqa: E402
theme.apply(app)
from main import Workbench  # noqa: E402

w = Workbench()
w.resize(1360, 840)
w.show()
w.show_page('home')
app.processEvents()


def hover(widget, enter):
    """模拟鼠标移入 / 移出：更新 Qt 的「鼠标在控件上」状态，再投递 Enter / Leave 事件
    （真实使用时由 Qt 自己完成，顺序相同，卡片基类在 Enter / Leave 时会主动重绘）。"""
    widget.setAttribute(Qt.WA_UnderMouse, enter)
    app.sendEvent(widget, QEvent(QEvent.Enter if enter else QEvent.Leave))
    app.processEvents()


def border_color(widget):
    """取卡片上边缘中点的颜色（边框所在处）。"""
    img = widget.grab().toImage()
    return img.pixelColor(img.width() // 2, 0).name()


def fill_color(widget):
    """取卡片内部留白处的底色。"""
    img = widget.grab().toImage()
    return img.pixelColor(6, img.height() // 2).name()


ok = True
card = w.home.entry_cards[1]
before = border_color(card)
hover(card, True)
after = border_color(card)
print('应用卡片 边框：悬停前 %s → 悬停后 %s' % (before, after))
ok &= (after.lower() == theme.ACCENT.lower())
hover(card, False)
back = border_color(card)
print('应用卡片 边框：移开后 %s' % back)
ok &= (back.lower() == before.lower())

for label, widget in (('快捷操作行', w.home._quick['quick_impose']),
                      ('概览格', w.home.kinds_cell),
                      ('流程步骤', w.home.findChild(QFrame, 'StepNum').parentWidget())):
    b0 = fill_color(widget)
    hover(widget, True)
    b1 = fill_color(widget)
    hover(widget, False)
    b2 = fill_color(widget)
    print('%s 底色：悬停前 %s → 悬停后 %s → 移开后 %s' % (label, b0, b1, b2))
    ok &= (b0.lower() != b1.lower()) and (b0.lower() == b2.lower())

w.ai.cleanup()
print('HOVER_CHECK', 'PASS' if ok else 'FAIL')
sys.exit(0 if ok else 1)
