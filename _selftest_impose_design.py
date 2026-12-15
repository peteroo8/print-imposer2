# -*- coding: utf-8 -*-
"""拼版画板设计能力回归自检（离屏）：与制版画板同步的编辑能力。

约定：
- Ctrl+拖拽空白 = 框选多个盒位；Ctrl+点选 = 加选/减选；拖任一选中盒位 = 整组移动。
- 拖动盒位吸附网格/辅助线/其他盒位边；右键空白可加辅助线，辅助线可拖可删。
- 方向键微调（1mm，Shift ×10，Alt ×0.1）；R 旋转选中盒位 90°（绕中心）。
- 右键菜单：锁定/删除/旋转/对齐/分布；Ctrl+Z / Ctrl+Shift+Z 撤销重做。
- 拖空白平移保留，不回归。

可独立运行：QT_QPA_PLATFORM=offscreen python _selftest_impose_design.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import Qt, QPoint, QPointF  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

app = QApplication.instance() or QApplication([])

from ui.impose_canvas import ImposeCanvas, _pt_seg_dist as pt_seg_dist  # noqa: E402
from core import impose as imp_mod  # noqa: E402


def drag(c, x0, y0, x1, y1, btn=Qt.LeftButton, mods=Qt.NoModifier):
    # mouseMove 不支持修饰键参数：用 keyPress 按住 Ctrl/Shift 模拟
    held = []
    if mods & Qt.ControlModifier:
        QTest.keyPress(c, Qt.Key_Control)
        held.append(Qt.Key_Control)
    QTest.mousePress(c, btn, mods, QPoint(x0, y0))
    QTest.mouseMove(c, QPoint((x0 + x1) // 2, (y0 + y1) // 2))
    QTest.mouseMove(c, QPoint(x1, y1))
    QTest.mouseRelease(c, btn, mods, QPoint(x1, y1))
    for k in held:
        QTest.keyRelease(c, k)
    app.processEvents()


def scr(c, wx, wy):
    sx, sy = c.world_to_screen(wx, wy)
    return int(sx), int(sy)


ic = ImposeCanvas()
ic.resize(900, 650)
ic.show()
r = imp_mod.layout(306, 206, 920, 650)
assert r is not None and len(r.placements) >= 4, '前置排布至少 4 个盒位'
ic.setLayout(r, [])
app.processEvents()
P = r.placements

# ── 1. 框选多选 + 整组移动 ──
x0, y0 = scr(ic, -20, -20)
x1, y1 = scr(ic, P[1].rx + P[1].w / 2, P[1].ry + P[1].h / 2)
drag(ic, x0, y0, x1, y1, mods=Qt.ControlModifier)
assert len(ic.selection) >= 2, 'Ctrl+框选应选中多个盒位：%r' % ic.selection
sel = list(ic.selection)
d0 = [(P[i].dx, P[i].dy) for i in sel]
gx, gy = scr(ic, P[sel[0]].rx + P[sel[0]].w / 2, P[sel[0]].ry + P[sel[0]].h / 2)
drag(ic, gx, gy, gx + 40, gy + 25)
for i, (odx, ody) in zip(sel, d0):
    assert (P[i].dx, P[i].dy) != (odx, ody), '整组移动时盒位 %d 没动' % i
    ddx = round(P[i].dx - odx, 1)
    ddy = round(P[i].dy - ody, 1)
    assert abs(ddx - round(P[sel[0]].dx - d0[0][0], 1)) < 0.2, '整组位移应一致'
print('[PASS] Ctrl+框选选中 %d 个盒位，拖任一选中盒位整组移动且位移一致' % len(sel))

# ── 2. 撤销 / 重做 ──
ic.undo()
for i, (odx, ody) in zip(sel, d0):
    assert (P[i].dx, P[i].dy) == (odx, ody), '撤销后盒位 %d 应回到拖动前' % i
ic.redo()
assert (P[sel[0]].dx, P[sel[0]].dy) != d0[0], '重做后应恢复移动'
print('[PASS] 撤销/重做：整组移动可回退可重做')

# ── 3. 方向键微调 ──
ic.selection = [0]
ic.selected = 0
odx = P[0].dx
QTest.keyPress(ic, Qt.Key_Right)
assert abs(P[0].dx - odx - 1.0) < 1e-6, '方向键右 = +1mm：%r → %r' % (odx, P[0].dx)
QTest.keyPress(ic, Qt.Key_Right, Qt.ShiftModifier)
assert abs(P[0].dx - odx - 11.0) < 1e-6, 'Shift+右 = +10mm'
ody = P[0].dy
QTest.keyPress(ic, Qt.Key_Down, Qt.AltModifier)
assert abs(P[0].dy - ody - 0.1) < 1e-6, 'Alt+下 = +0.1mm'
ic.undo(); ic.undo(); ic.undo()
assert abs(P[0].dx - odx) < 1e-6 and abs(P[0].dy - ody) < 1e-6, '三次微调应可全部撤销'
print('[PASS] 方向键微调：1mm / Shift 10mm / Alt 0.1mm，且逐步可撤销')

# ── 4. 单盒旋转 90°（绕中心，插拼调头用）──
ic.selection = [2]
ic.selected = 2
p2 = P[2]
cx0, cy0 = p2.rx + p2.w / 2, p2.ry + p2.h / 2
w0, h0, rot0 = p2.w, p2.h, p2.rotated
n = ic.rotate_selected(avoid=False)   # 纯几何：不做避让（避让用例见第 12 段）
assert n == 1
assert (p2.w, p2.h) == (h0, w0), '旋转后宽高应互换'
assert p2.rotated == (not rot0), '旋转标记应翻转'
assert abs(p2.rx + p2.w / 2 - cx0) < 0.01 and abs(p2.ry + p2.h / 2 - cy0) < 0.01, '旋转应绕中心'
# 几何一致性：placed_segments 用同一个 p.rotated，转后线段必须落在新盒位内
from core.dieline import Seg, LINE_CUT  # noqa: E402
probe = [Seg(0.0, 0.0, w0 - 2 * r.params.get('bleed', 3), 0.0, LINE_CUT)]
out = imp_mod.placed_segments(r, probe, 2, (0.0, 0.0))
assert len(out) == 1 and out[0][4] == LINE_CUT, '旋转后刀线应照常输出'
for x1, y1, x2, y2, _k in out:
    assert p2.rx - 0.01 <= min(x1, x2) and max(x1, x2) <= p2.rx + p2.w + 0.01, '转后线段应在新盒位宽度内'
    assert p2.ry - 0.01 <= min(y1, y2) and max(y1, y2) <= p2.ry + p2.h + 0.01, '转后线段应在新盒位高度内'
ic.undo()
assert (p2.w, p2.h, p2.rotated) == (w0, h0, rot0), '旋转应可撤销'
print('[PASS] 单盒旋转 90°：宽高互换、绕中心、刀线随转且可撤销')

# ── 5. 辅助线：吸附、拖动、删除、撤销 ──
ic.guides = [('v', round(P[1].rx + 15, 1))]
ic.snap_grid = 0.0        # 关掉网格吸附：否则舍入点比辅助线更近，测不到辅助线吸附
# 把盒位 0 拖到辅助线附近（2px 内），应吸上
tx = ic.guides[0][1]
gx0, gy0 = scr(ic, P[0].rx + P[0].w / 2, P[0].ry + P[0].h / 2)
txs, _ = scr(ic, tx, 0)
drag(ic, gx0, gy0, txs + 2, gy0)
assert abs(P[0].rx - tx) < 0.2 or abs(P[0].rx + P[0].w - tx) < 0.2 or abs(P[0].rx + P[0].w / 2 - tx) < 0.2, \
    '盒位应吸附到辅助线 X=%.1f（实际 rx=%.2f w=%.2f）' % (tx, P[0].rx, P[0].w)
ic.undo()
ic.snap_grid = 1.0        # 恢复网格吸附
# 点选辅助线 + Del 删除
gx2, gy2 = scr(ic, tx, P[0].ry + P[0].h / 2)
QTest.mouseClick(ic, Qt.LeftButton, Qt.NoModifier, QPoint(gx2, gy2))
assert ic.selected_guide == 0, '点辅助线应选中它'
QTest.keyPress(ic, Qt.Key_Delete)
assert not ic.guides, 'Del 应删除选中的辅助线'
ic.undo()
assert ic.guides, '删除辅助线应可撤销'
print('[PASS] 辅助线：拖动盒位吸附、点选、Del 删除、撤销恢复')

# ── 6. 多选对齐与分布 ──
ic.selection = [0, 1, 2]
ic.selected = 0
n = ic.align_selected('left')
assert n == 3
rxs = {P[i].rx for i in (0, 1, 2)}
assert len(rxs) == 1, '左对齐后 rx 应一致：%r' % rxs
ic.undo()
ic.selection = [0, 1, 2]     # 撤销会清空选择（与制版画板一致），重新选上
ic.selected = 0
# 分布前把三个盒位挪乱
for i, d in zip((0, 1, 2), (0.0, 37.0, 12.0)):
    P[i].dx = d
n = ic.distribute_selected('h')
assert n == 3
ccs = sorted(P[i].rx + P[i].w / 2 for i in (0, 1, 2))
assert abs((ccs[1] - ccs[0]) - (ccs[2] - ccs[1])) < 0.05, '水平分布后中心距应相等：%r' % ccs
print('[PASS] 多选对齐（左对齐 rx 一致）与水平等距分布，均可撤销')

# ── 7. 原有行为不回归：拖空白平移、空格拖盒位平移 ──
off0 = (ic.offset.x(), ic.offset.y())
drag(ic, 30, 500, 120, 560)
assert (ic.offset.x(), ic.offset.y()) != off0, '左键拖空白仍应平移画布'
bx, by = scr(ic, P[3].rx + P[3].w / 2, P[3].ry + P[3].h / 2)
d3 = (P[3].dx, P[3].dy)
QTest.keyPress(ic, Qt.Key_Space)
drag(ic, bx, by, bx - 30, by - 20)
QTest.keyRelease(ic, Qt.Key_Space)
assert (P[3].dx, P[3].dy) == d3, '空格拖盒位不应移动盒位'
print('[PASS] 原有平移行为不回归：拖空白平移、空格拖盒位只平移')

# ── 8. 选中按图形整体（不是外接方块）：命中走轮廓，高亮走轮廓 ──
def ring_area(ring):
    s = 0.0
    for k in range(len(ring)):
        x1, y1 = ring[k]
        x2, y2 = ring[(k + 1) % len(ring)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0

# 前面的用例为了跑得快只给了空刀线（只验交互），这里单独起一块带真实刀线的画板
from core.dieline import box as _box  # noqa: E402
_g8 = _box('display', 306, 206, 120)
_r8 = imp_mod.layout(_g8.width, _g8.height, 1200, 900)
assert _r8 is not None and _r8.placements, '前置：tray 刀线应能排布'
ic8 = ImposeCanvas()
ic8.resize(900, 650)
ic8.show()
ic8.setLayout(_r8, _g8.segments, origin=(_g8.bounds[0], _g8.bounds[1]))
app.processEvents()
ic = ic8
pl = _r8.placements[0]
cx, cy = pl.rx + pl.w / 2, pl.ry + pl.h / 2
assert ic._hit(cx, cy) == 0, '图形中心应命中盒位'
assert ic._hit(pl.rx - 8.0, cy) != 0, '矩形外 8mm 不该命中本盒位'
# 找「在外接矩形内、但在刀线轮廓外、且离刀线 >3.5mm」的点：这种点必须点不中
segs0 = ic._place_segs(0)
pathw = ic._outline_path(segs0, to_screen=False)
cuts = [(s[0], s[1], s[2], s[3]) for s in segs0 if s[4] == 'cut']
blank = None
step = 2.0
tol_eff = max(2.0, 3.0 / max(ic.scale, 1e-6)) + 1.5   # 画布的点击容差再留点余量
gx = pl.rx + 1.0
while gx < pl.rx + pl.w and blank is None:
    gy = pl.ry + 1.0
    while gy < pl.ry + pl.h:
        if not pathw.contains(QPointF(gx, gy)) and all(
                pt_seg_dist(gx, gy, *c) > tol_eff for c in cuts):
            blank = (gx, gy)
            break
        gy += step
    gx += step
assert blank is not None, '应存在轮廓外的空白点（盒型带折片，外接矩形一定有空白）'
# 1201 回归：格位矩形内的空白（出血边 / 孔洞 / 缺口）必须仍能点中某个盒位。
# 以前这里返回 None → 清空选择 + 启动平移，用户看到「选中丢了、画面被拖走」。
assert ic._hit(*blank) is not None, '格位矩形内的空白不应落空（否则点盒子边缘会丢选择）：%r' % (blank,)
# 贴着刀线（细折片）仍要能点中
ring0 = max(ic._cut_rings(ic._place_segs(0)), key=ring_area)
mx = (ring0[0][0] + ring0[1][0]) / 2.0
my = (ring0[0][1] + ring0[1][1]) / 2.0
# 贴着刀线（细折片）仍要能点中（插拼咬合处可能落到邻位，只要点得中即可）
assert ic._hit(mx, my) is not None, '刀线上应能点中'
# 高亮路径：由刀线轮廓构成，面积明显小于外接矩形（不是方块）
path = ic._outline_path(ic._place_segs(0), to_screen=False)
assert path is not None and not path.isEmpty(), '应能由刀线求出轮廓路径'
bb = path.boundingRect()
assert ring_area(ring0) < 0.95 * bb.width() * bb.height(), '轮廓面积应小于外接矩形，否则还是方块'
assert ic._outline_path(ic._place_segs(0), to_screen=True) is not None
print('[PASS] 选中按图形整体：高亮为刀线轮廓（非方块）、刀线可点中、矩形内空白不落空')

# ── 9. 1201 回归：拖空白不丢选中、画板不会被拖成空白、点空白才清选择 ──
def paper_frac(cv, res):
    a = cv.world_to_screen(0, 0)
    b = cv.world_to_screen(res.sheet_w, res.sheet_h)
    x0, y0 = max(0, a[0]), max(0, a[1])
    x1, y1 = min(cv.width(), b[0]), min(cv.height(), b[1])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0) / float(cv.width() * cv.height())


ic.selection = [0]
ic.selected = 0
# 从纸张外拖画布：选择必须保留（这是「选取目标丢失」的直接复现）
bx, by = scr(ic, -300, -300)
QTest.mousePress(ic, Qt.LeftButton, Qt.NoModifier, QPoint(bx, by))
for k in (200, 500, 900, 1400):
    QTest.mouseMove(ic, QPoint(bx + k, by + k))
QTest.mouseRelease(ic, Qt.LeftButton, Qt.NoModifier, QPoint(bx + 1400, by + 1400))
app.processEvents()
assert ic.selection == [0], '拖空白平移不应清空选择：%r' % (ic.selection,)
assert paper_frac(ic, _r8) > 0.15, '平移后纸张必须仍留在视口内（否则画面变空白）：%.3f' % paper_frac(ic, _r8)
# 单点空白（没拖）：按惯例清空选择
QTest.mouseClick(ic, Qt.LeftButton, Qt.NoModifier, QPoint(3, 3))
app.processEvents()
assert ic.selection == [], '单点空白应清空选择：%r' % (ic.selection,)
print('[PASS] 1201 回归：拖空白不丢选中、画板不会被拖空、单点空白才清选择')

# ── 10. 1202 回归：拖动状态不许把整块画板变成空白 ──
# 以前「拖动中跳过刀线绘制」：只要松手事件没送到（拖到窗口外、右键菜单抢焦点、
# 系统卡顿），标志就永久挂着，画板白到底、选中高亮也一起消失 —— 用户看到
# 「一选就变空白、选中的目标没了」。现在刀线永远全量画，且新按下会复位旧状态。
from PySide6.QtGui import QImage, QPainter, QColor  # noqa: E402


def board_ink(cv, step=3):
    img = QImage(cv.size(), QImage.Format_ARGB32)
    img.fill(QColor('#ffffff'))
    painter = QPainter(img)
    try:
        cv.draw(painter)
    finally:
        painter.end()
    n = 0
    for yy in range(0, img.height(), step):
        for xx in range(0, img.width(), step):
            if img.pixelColor(xx, yy).lightness() < 150:
                n += 1
    return n


p0 = _r8.placements[0]
ic.selection = [0]
ic.selected = 0
base_ink = board_ink(ic)
assert base_ink > 100, '基线：画板应画得出刀线（%d 个深色像素）' % base_ink

# (a) 按在盒位上拖动但松手事件丢失：拖动期间画板必须照样有刀线
bx, by = scr(ic, p0.rx + p0.w / 2, p0.ry + p0.h / 2)
QTest.mousePress(ic, Qt.LeftButton, Qt.NoModifier, QPoint(bx, by))
QTest.mouseMove(ic, QPoint(bx + 40, by + 20))
app.processEvents()
mid_ink = board_ink(ic)
assert mid_ink > base_ink * 0.9, '拖动中画板不许留白：%d vs 基线 %d' % (mid_ink, base_ink)
assert ic._sel_paths, '拖动中选中高亮也不许消失'

# (b) 旧拖动状态挂着时再按一次：必须自行复位，且画板仍然完整
QTest.mousePress(ic, Qt.LeftButton, Qt.NoModifier, QPoint(bx + 40, by + 20))
app.processEvents()
assert ic._dragging_view is False, '新按下应复位旧的拖动标志'
ic._move_drag = {'items': [], 'start': (0.0, 0.0), 'moved': True}
ic._dragging_view = True
stuck_ink = board_ink(ic)
assert stuck_ink > base_ink * 0.9, '即使拖动标志卡住，画板也不许留白：%d vs %d' % (stuck_ink, base_ink)

# (c) 手抖点击不许挪动盒位（否则用户看到「选中的目标跑了」）
ic._move_drag = None
ic._blank_press = None
ic._dragging_view = False
ic.selection = []
ic.selected = None
p0.dx = p0.dy = 0.0
QTest.mousePress(ic, Qt.LeftButton, Qt.NoModifier, QPoint(bx, by))
QTest.mouseMove(ic, QPoint(bx + 3, by + 2))
QTest.mouseRelease(ic, Qt.LeftButton, Qt.NoModifier, QPoint(bx + 3, by + 2))
app.processEvents()
assert (p0.dx, p0.dy) == (0.0, 0.0), '3px 手抖不应挪动盒位：(%g, %g)' % (p0.dx, p0.dy)
assert ic.selection == [0], '手抖点击仍应选中该盒位：%r' % (ic.selection,)
print('[PASS] 1202 回归：拖动/松手丢失都不会留白，手抖点击不挪动盒位')

# ── 11. 单盒位旋转：四档 0/90/180/270、双向、只影响选中 ──
from ui.impose_canvas import rot_angle  # noqa: E402
from core.dieline import box as _box  # noqa: E402

rc = ImposeCanvas()
rc.resize(900, 650)
rc.show()
_g = _box('pillow', 150, 100, 50)
_rr = imp_mod.layout(_g.width, _g.height, 1400, 900)
assert _rr is not None and len(_rr.placements) >= 2, '旋转用例至少要 2 个盒位'
rc.setLayout(_rr, _g.segments)
app.processEvents()
rp = _rr.placements[0]
_bleed = _rr.params.get('bleed', 0.0)
w0, h0 = rp.w, rp.h
dx0, dy0 = rp.dx, rp.dy
others0 = [(q.w, q.h, bool(q.rotated), bool(q.flip), q.rx, q.ry) for q in _rr.placements[1:]]


def _rbbox(idx):
    segs = imp_mod.placed_segments(_rr, _g.segments, idx, getattr(rc, '_origin', (0.0, 0.0)))
    xs = [v for s in segs for v in (s[0], s[2])]
    ys = [v for s in segs for v in (s[1], s[3])]
    return min(xs), min(ys), max(xs), max(ys)


rc.selection = [0]
rc.selected = 0

# (a) 顺时针四档：角度正确、90/270 档宽高互换、图形实际跟着转
#     本段只测「绕中心 / 四档 / 双向」这套几何，避让在第 12 段单独测，
#     所以一律 avoid=False——会动位置的是避让，不是旋转本身。
for want in (90, 180, 270, 0):
    rc.rotate_selected(1, avoid=False)
    assert rot_angle(rp) == want, '顺时针应到 %d°，实际 %d°' % (want, rot_angle(rp))
    x0, y0, x1, y1 = _rbbox(0)
    bw, bh = (h0, w0) if want in (90, 270) else (w0, h0)
    assert abs((x1 - x0) - (bw - 2 * _bleed)) < 0.05, \
        '%d° 档刀线包围盒宽应 %.1f，实际 %.1f' % (want, bw - 2 * _bleed, x1 - x0)
    assert abs((y1 - y0) - (bh - 2 * _bleed)) < 0.05, \
        '%d° 档刀线包围盒高应 %.1f，实际 %.1f' % (want, bh - 2 * _bleed, y1 - y0)
assert (rp.w, rp.h) == (w0, h0) and (rp.dx, rp.dy) == (dx0, dy0), \
    '顺时针转满四档应回到原位：%r / %r' % ((rp.w, rp.h), (rp.dx, rp.dy))

# (b) 逆时针四档：0 → 270 → 180 → 90 → 0
for want in (270, 180, 90, 0):
    rc.rotate_selected(-1, avoid=False)
    assert rot_angle(rp) == want, '逆时针应到 %d°，实际 %d°' % (want, rot_angle(rp))

# (c) 顺一次 + 逆一次 = 原位（方向必须严格互逆）
rc.rotate_selected(1, avoid=False)
rc.rotate_selected(-1, avoid=False)
assert rot_angle(rp) == 0 and (rp.w, rp.h) == (w0, h0), \
    '顺逆各一次应回到 0°：angle=%d w=%.1f h=%.1f' % (rot_angle(rp), rp.w, rp.h)

# (d) 只转选中的那一个，其它盒位不受影响
rc.rotate_selected(1, avoid=False)
assert others0 == [(q.w, q.h, bool(q.rotated), bool(q.flip), q.rx, q.ry)
                   for q in _rr.placements[1:]], '旋转只应影响选中的盒位'
rc.rotate_selected(-1, avoid=False)

# (e) 锁定的盒位不参与旋转
rp.locked = True
assert rc.rotate_selected(1, avoid=False) == 0 and rot_angle(rp) == 0, '锁定盒位不应被旋转'
rp.locked = False

# (f) 键盘：R 顺时针、Shift+R 逆时针（单盒位 + 大纸，转得下，不触发避让）
rk = ImposeCanvas()
rk.resize(900, 650)
rk.show()
_rk = imp_mod.layout(_g.width, _g.height, 1400, 900, cols=1, rows=1)
assert _rk is not None and len(_rk.placements) == 1, '键盘用例应是单个盒位'
rk.setLayout(_rk, _g.segments)
pk = _rk.placements[0]
kcx, kcy = pk.rx + pk.w / 2, pk.ry + pk.h / 2      # 转得下就不许挪位：中心必须钉住
rk.selection = [0]
rk.selected = 0
QTest.keyClick(rk, Qt.Key_R)
app.processEvents()
assert rot_angle(pk) == 90, 'R 键应顺时针到 90°，实际 %d°' % rot_angle(pk)
assert abs(pk.rx + pk.w / 2 - kcx) < 0.01 and abs(pk.ry + pk.h / 2 - kcy) < 0.01, \
    '转得下就不许挪位：中心应在 (%.2f,%.2f)，实际 (%.2f,%.2f)' % (
        kcx, kcy, pk.rx + pk.w / 2, pk.ry + pk.h / 2)
QTest.keyClick(rk, Qt.Key_R, Qt.ShiftModifier)
app.processEvents()
assert rot_angle(pk) == 0, 'Shift+R 应逆时针回 0°，实际 %d°' % rot_angle(pk)
rk.deleteLater()
print('[PASS] 单盒位旋转：四档 0/90/180/270 双向可转、只影响选中、锁定保护')

# ── 12. 旋转自动避让：压邻位就挪空位，实在放不下整体回滚 ──
import inspect  # noqa: E402

assert inspect.signature(ImposeCanvas.rotate_selected).parameters['avoid'].default is True, \
    '旋转默认必须开避让：界面上按 R / 右键旋转都走默认参数'


def _overlap_ids(rr, gap=0.05):
    act = [(q.rx, q.ry, q.w, q.h) for q in rr.placements if not q.removed]
    bad = []
    for a in range(len(act)):
        x1, y1, w1, h1 = act[a]
        for b in range(a + 1, len(act)):
            x2, y2, w2, h2 = act[b]
            if x1 < x2 + w2 - gap and x2 < x1 + w1 - gap and \
                    y1 < y2 + h2 - gap and y2 < y1 + h1 - gap:
                bad.append((a, b))
    return bad


# (a) 压到邻位：自动挪开，挪完不压任何盒位、不出可印刷区、刀线跟着走
ra = ImposeCanvas()
ra.resize(900, 650)
ra.show()
_ga = _box('pillow', 150, 100, 50)
_ra = imp_mod.layout(_ga.width, _ga.height, 2400, 1400, cols=4, rows=2)
assert _ra is not None and len(_ra.placements) == 8, '避让用例应有 8 个盒位'
# 与界面一致：刀版最小角点作为 origin（pillow 的下部刀线在 y<0，传 0 会算错格位）
_o = (min(v for sg in _ga.segments for v in (sg.x1, sg.x2)),
      min(v for sg in _ga.segments for v in (sg.y1, sg.y2)))
ra.setLayout(_ra, _ga.segments, origin=_o)
pa = _ra.placements[0]
ax0, ay0, aw0, ah0 = pa.rx, pa.ry, pa.w, pa.h
ra.selection = [0]
ra.selected = 0
assert ra.rotate_selected(1) == 1, '有空的版面：旋转应成功'
assert rot_angle(pa) == 90 and (pa.w, pa.h) == (ah0, aw0), '避让后角度与宽高仍应正确'
assert (pa.rx, pa.ry) != (ax0, ay0), '原地压邻位时必须挪位，否则就是叠在一起'
assert _overlap_ids(_ra) == [], '避让后不许有盒位重叠：%r' % (_overlap_ids(_ra),)
bx0, by0, bx1, by1 = ra._printable_bounds()
for q in _ra.active():
    assert q.rx >= bx0 - 1e-6 and q.ry >= by0 - 1e-6 and \
        q.rx + q.w <= bx1 + 1e-6 and q.ry + q.h <= by1 + 1e-6, '避让后盒位必须在可印刷区内'
_sg = imp_mod.placed_segments(_ra, _ga.segments, 0, getattr(ra, '_origin', (0.0, 0.0)))
for x1, y1, x2, y2, _k in _sg:
    assert pa.rx - 0.01 <= min(x1, x2) and max(x1, x2) <= pa.rx + pa.w + 0.01, '避让后刀线应落在新格位内'
    assert pa.ry - 0.01 <= min(y1, y2) and max(y1, y2) <= pa.ry + pa.h + 0.01, '避让后刀线应落在新格位内'
assert '移位避让' in ra._toast_text, '挪位后要明确告诉用户，实际提示=%r' % ra._toast_text
ra.undo()
assert (pa.rx, pa.ry, pa.w, pa.h, rot_angle(pa)) == (ax0, ay0, aw0, ah0, 0), \
    '撤销应精确回到旋转前的位置与角度'
ra._clear_toast(ra._toast_seq)
assert ra._toast_text == '', '提示应能按时消失'
print('[PASS] 旋转避让：压到邻位自动挪空位、刀线随格位走、提示+可撤销')

# (b) 整版塞满：转不下就整体回滚，绝不悄悄叠上去
rb = ImposeCanvas()
rb.resize(700, 400)
rb.show()
_gb = _box('pillow', 100, 50, 40)
_rb = imp_mod.layout(100, 50, 200, 100, bleed=0, gutter=0, margin=0, gripper=0)
assert _rb is not None and len(_rb.placements) == 4, '塞满用例应是 2×2 = 4 个盒位'
rb.setLayout(_rb, _gb.segments)
pb = _rb.placements[0]
b0 = (pb.dx, pb.dy, pb.w, pb.h, rot_angle(pb), bool(pb.flip))
rb.selection = [0]
rb.selected = 0
assert rb.rotate_selected(1) == 0, '塞满的版面转不下，必须返回 0（一个都不转）'
assert (pb.dx, pb.dy, pb.w, pb.h, rot_angle(pb), bool(pb.flip)) == b0, '转不下时一个字段都不许改'
assert '放不下' in rb._toast_text, '转不下必须明确提示，实际提示=%r' % rb._toast_text
assert len(rb._undo) == 0, '失败的旋转不许留空撤销记录：%d' % len(rb._undo)

# (c) 盒位已被拖到纸张外：旋转不应再被可印刷区边界拦住，原地转且不能压到别的盒位
_bx0, _by0, _bx1, _by1 = rb._printable_bounds()
pb.dx = _bx1 + 40.0 - pb.x
pb.dy = 0.0
_out_state = (pb.dx, pb.dy, pb.w, pb.h, rot_angle(pb), bool(pb.flip))
_out_w, _out_h = pb.w, pb.h
_out_center = (pb.rx + pb.w / 2, pb.ry + pb.h / 2)
assert rb.rotate_selected(1) == 1, '纸张外的盒位也应能旋转'
assert rot_angle(pb) == 90 and (pb.w, pb.h) == (_out_h, _out_w), '纸张外旋转后角度与宽高应正确'
assert abs(pb.rx + pb.w / 2 - _out_center[0]) < 0.01 and \
    abs(pb.ry + pb.h / 2 - _out_center[1]) < 0.01, '纸张外旋转应保持中心不变'
assert _overlap_ids(_rb) == [], '纸张外旋转也不能压到其他盒位：%r' % (_overlap_ids(_rb),)
rb.undo()
assert (pb.dx, pb.dy, pb.w, pb.h, rot_angle(pb), bool(pb.flip)) == _out_state, \
    '纸张外旋转也应可撤销'
pb.dx, pb.dy = b0[:2]
rb.selection = [0]
rb.selected = 0

# (d) avoid=False 保留旧行为（原地转、允许重叠）——纯几何/老用法
assert rb.rotate_selected(1, avoid=False) == 1
assert rot_angle(pb) == 90 and _overlap_ids(_rb) != [], 'avoid=False 应原地转、允许重叠'
rb.undo()
assert (pb.dx, pb.dy, pb.w, pb.h, rot_angle(pb), bool(pb.flip)) == b0, '撤销应回到旋转前'

# (d) 多选整体回滚：有一个放不下，就一个都不转
rb.selection = [0, 1]
rb.selected = 0
snap = [(q.dx, q.dy, q.w, q.h, rot_angle(q)) for q in _rb.placements]
assert rb.rotate_selected(1) == 0, '多选里只要有一个转不下，整体都不许转'
assert snap == [(q.dx, q.dy, q.w, q.h, rot_angle(q)) for q in _rb.placements], '整体回滚必须干净'
print('[PASS] 旋转放不下：整体回滚、有提示、不留空撤销、多选全或无')


# ── 13. 盒位压位：拖动当场提示、出片前报警、插拼咬合不误报 ──
oc = ImposeCanvas()
oc.resize(900, 650)
oc.show()
_go = _box('pillow', 150, 100, 50)
_ro = imp_mod.layout(_go.width, _go.height, 1400, 900)
_o3 = (min(v for sg in _go.segments for v in (sg.x1, sg.x2)),
       min(v for sg in _go.segments for v in (sg.y1, sg.y2)))
oc.setLayout(_ro, _go.segments, origin=_o3)
op0, op1 = _ro.placements[0], _ro.placements[1]

# (a) 真的压在一起：overlap_pairs / preflight 都要报
op1.dx = op0.rx - op1.x + 20.0          # 1 号压到 0 号身上 20mm
pairs = imp_mod.overlap_pairs(_ro)
assert (0, 1) in pairs or (1, 0) in pairs, '压位应被查出：%r' % (pairs,)
assert imp_mod.overlap_pairs(_ro, only=[1]), 'only 指定被拖盒位时也要查得到'
errs, _notes = imp_mod.preflight(_ro)
assert any('压住' in e for e in errs), '出片前检查必须报压位：%r' % (errs,)

# (b) 相贴不算压：回到正常排布后不许再有压位报警
op1.dx, op1.dy = 0.0, 0.0
assert imp_mod.overlap_pairs(_ro) == [], '正常排布不该报压位：%r' % (imp_mod.overlap_pairs(_ro),)
assert not any('压住' in e for e in imp_mod.preflight(_ro)[0]), '正常排布不该报压位'

# (c) 拖到邻位身上：不硬拦（要能临时腾位），但必须当场提示
oc.selection = [1]
oc.selected = 1
_c1 = oc.world_to_screen(op1.rx + op1.w / 2, op1.ry + op1.h / 2)
_c0 = oc.world_to_screen(op0.rx + op0.w / 2, op0.ry + op0.h / 2)
QTest.mousePress(oc, Qt.LeftButton, Qt.NoModifier, QPoint(int(_c1[0]), int(_c1[1])))
for _k in range(1, 9):
    QTest.mouseMove(oc, QPoint(int(_c1[0] + (_c0[0] - _c1[0]) * _k / 8.0),
                               int(_c1[1] + (_c0[1] - _c1[1]) * _k / 8.0)))
QTest.mouseRelease(oc, Qt.LeftButton, Qt.NoModifier, QPoint(int(_c0[0]), int(_c0[1])))
app.processEvents()
assert imp_mod.overlap_pairs(_ro), '拖到邻位身上应真的产生压位（拖动不硬拦）'
assert '压住' in oc._toast_text, '压位必须当场提示，实际=%r' % oc._toast_text

# (d) 插拼版格位本来就咬合：不许被当成压位误报
_rn = imp_mod.nested_layout(_go.segments, 1400, 900)
_rn = max(_rn, key=lambda x: len(x.placements))
oc.setLayout(_rn, _go.segments, origin=_o3)
assert imp_mod.overlap_pairs(_rn), '插拼版格位应确实互相咬合（用例前提）'
assert oc._blocked_by_neighbours([0]) == [], '插拼版不许把咬合当压位报警'
assert not any('压住' in e for e in imp_mod.preflight(_rn)[0]), '插拼版出片前也不许误报压位'
print('[PASS] 压位：拖动当场提示、出片前报警、插拼咬合不误报')

print('\n[PASS] 拼版画板设计能力自检全部通过')
