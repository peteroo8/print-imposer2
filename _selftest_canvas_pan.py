# -*- coding: utf-8 -*-
"""画板平移（拖动画布）回归自检（离屏）。

约定：
- 制版画板：「抓手」工具下左键拖拽 = 平移；任何工具下按住空格或鼠标中键拖拽 = 平移。
- 制版画板：选择工具下不按时左键拖空白 = 框选（不平移），不回归。
- 拼版画板：左键拖盒位 = 移动盒位；按住空格拖盒位 = 平移（不移动盒位）；拖空白 = 平移。

可独立运行：QT_QPA_PLATFORM=offscreen python _selftest_canvas_pan.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import Qt, QPoint  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

app = QApplication.instance() or QApplication([])

from ui.canvas import DielineCanvas  # noqa: E402
from ui.impose_canvas import ImposeCanvas  # noqa: E402
from core.dieline import box  # noqa: E402
from core import impose as imp_mod  # noqa: E402


def drag(c, x0, y0, x1, y1, btn=Qt.LeftButton):
    QTest.mousePress(c, btn, Qt.NoModifier, QPoint(x0, y0))
    QTest.mouseMove(c, QPoint((x0 + x1) // 2, (y0 + y1) // 2))
    QTest.mouseMove(c, QPoint(x1, y1))
    QTest.mouseRelease(c, btn, Qt.NoModifier, QPoint(x1, y1))
    app.processEvents()


# ── 1. 制版画板：抓手下左键平移；选择工具下左键拖空白仍是框选 ──
c = DielineCanvas()
c.resize(800, 600)
c.show()
c.setDieline(box('mailer', 300, 200, 80))
app.processEvents()
off0 = (c.offset.x(), c.offset.y())

c.tool = 'pan'
drag(c, 400, 300, 300, 220)
assert (c.offset.x(), c.offset.y()) != off0, '抓手工具左键拖拽应平移画布'
assert not c.selection and c.selected is None, '抓手工具不应选中任何线段'

# 选择工具 + 空格：平移
c.tool = 'select'
off1 = (c.offset.x(), c.offset.y())
QTest.keyPress(c, Qt.Key_Space)
assert c._space_pan, '按住空格应进入平移状态'
drag(c, 400, 300, 500, 380)
QTest.keyRelease(c, Qt.Key_Space)
assert (c.offset.x(), c.offset.y()) != off1, '空格+左键拖拽应平移画布'
assert not c._space_pan, '松开空格应退出平移状态'

# 选择工具 + 中键：平移
off2 = (c.offset.x(), c.offset.y())
drag(c, 400, 300, 350, 250, btn=Qt.MiddleButton)
assert (c.offset.x(), c.offset.y()) != off2, '中键拖拽应平移画布'

# 选择工具直接左键拖空白：框选，不平移
off3 = (c.offset.x(), c.offset.y())
drag(c, 30, 500, 200, 580)
assert (c.offset.x(), c.offset.y()) == off3, '选择工具左键拖空白应是框选，画布不应移动'
print('[PASS] 制版画板：抓手/空格/中键均可平移，选择工具框选不平移')

# ── 2. 拼版画板：空格按住时拖盒位 = 平移；平时拖盒位 = 移动盒位 ──
ic = ImposeCanvas()
ic.resize(800, 600)
ic.show()
r = imp_mod.layout(306, 206, 920, 650)
assert r is not None and r.placements, '拼版前置结果没生成'
ic.setLayout(r, [])
app.processEvents()
pl = ic.result.placements[0]
cx, cy = ic.world_to_screen(pl.rx + pl.w / 2, pl.ry + pl.h / 2)
cx, cy = int(cx), int(cy)

d0 = (pl.dx, pl.dy)
off4 = (ic.offset.x(), ic.offset.y())
QTest.keyPress(ic, Qt.Key_Space)
drag(ic, cx, cy, cx - 60, cy - 40)
QTest.keyRelease(ic, Qt.Key_Space)
assert (ic.offset.x(), ic.offset.y()) != off4, '空格+左键拖盒位应平移画布'
assert (pl.dx, pl.dy) == d0, '空格平移时不应移动盒位：%r → %r' % (d0, (pl.dx, pl.dy))

off5 = (ic.offset.x(), ic.offset.y())
drag(ic, cx, cy, cx + 30, cy + 20)
assert (ic.offset.x(), ic.offset.y()) == off5, '拖盒位不应平移画布'
assert (pl.dx, pl.dy) != d0, '左键拖盒位应移动盒位'
print('[PASS] 拼版画板：空格拖盒位=平移（盒位不动），直接拖盒位=移动盒位（不平移）')

# ── 3. 点选回归：_dist_to_seg 曾漏 @staticmethod，每次点击/悬停都抛 TypeError，选不中任何线 ──
c2 = DielineCanvas()
c2.resize(800, 600)
c2.show()
c2.setDieline(box('mailer', 300, 200, 80))
app.processEvents()
seg = c2.dieline.segments[0]
mx, my = (seg.x1 + seg.x2) / 2, (seg.y1 + seg.y2) / 2
sx, sy = c2.world_to_screen(mx, my)
QTest.mouseMove(c2, QPoint(int(sx), int(sy)))     # 悬停（走 _pick → _dist_to_seg，不应抛异常）
app.processEvents()
QTest.mouseClick(c2, Qt.LeftButton, Qt.NoModifier, QPoint(int(sx), int(sy)))
app.processEvents()
assert c2.selected is seg, '点击线段应选中：_dist_to_seg 必须能正常调用'
QTest.mouseClick(c2, Qt.LeftButton, Qt.NoModifier, QPoint(int(sx) + 300, int(sy) + 200))
app.processEvents()
assert c2.selected is None, '点空白应清空选择'
print('[PASS] 点选线段/空白清空：命中测试链路无异常')

print('\n[PASS] 画板平移回归自检全部通过')
