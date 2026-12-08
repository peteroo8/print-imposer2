# -*- coding: utf-8 -*-
"""插拼（自动调头嵌套）回归自检（离屏）。

约定：
- Placement.flip = 在 rotated 基础上再转 180°，placed_segments 输出与之一致（画板/PDF 同源）。
- nested_layout：相邻两行一转一正，行距按整行刀线轮廓收紧；相邻行刀线最小间距 ≥ 刀缝（碰撞安全）。
- 顶部平整的刀版（矩形）插拼无收益，候选不得多于普通网格（插拼永远不会更差）。
- 界面「排法」选插拼后，有收益时结果带 nest 参数，无收益时摘要明说。
- 画板 F 键/右键可调头单个盒位，且可撤销。

可独立运行：QT_QPA_PLATFORM=offscreen python _selftest_impose_nest.py
"""
import sys, os, math, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from core.dieline import box, Seg, LINE_CUT  # noqa: E402
from core import impose as imp  # noqa: E402


def seg_dist(a, b):
    def pt_seg(px, py, s):
        dx, dy = s[2] - s[0], s[3] - s[1]
        L2 = dx * dx + dy * dy
        t = 0 if L2 == 0 else max(0, min(1, ((px - s[0]) * dx + (py - s[1]) * dy) / L2))
        return math.hypot(px - (s[0] + t * dx), py - (s[1] + t * dy))
    def ccw(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    d1, d2 = ccw(a[2:], a[:2], b[:2]), ccw(a[2:], a[:2], b[2:])
    d3, d4 = ccw(b[:2], b[2:], a[:2]), ccw(b[:2], b[2:], a[2:])
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)):
        return 0.0
    return min(pt_seg(a[0], a[1], b), pt_seg(a[2], a[3], b),
               pt_seg(b[0], b[1], a), pt_seg(b[2], b[3], a))


# ── 1. flip 几何：180° 调头后线段绕格位中心 ──
r = imp.layout(100, 60, 889, 597, bleed=3, gutter=3)
p = r.placements[0]
p.flip = True
probe = [Seg(0, 0, 94, 54, LINE_CUT)]
uw, uh = p.w - 6, p.h - 6      # flip 在「格位」内镜像，不是在探测线段范围内
out = imp.placed_segments(r, probe, 0, (0.0, 0.0))
x1, y1, x2, y2, _k = out[0]
assert abs(x1 - (p.rx + 3 + uw)) < 0.01 and abs(x2 - (p.rx + 3 + uw - 94)) < 0.01, \
    'flip 后 x 应在格位内镜像：%r（格宽 %.1f）' % (out[0], uw)
assert abs(y1 - (p.ry + 3 + uh)) < 0.01 and abs(y2 - (p.ry + 3 + uh - 54)) < 0.01, \
    'flip 后 y 应在格位内镜像：%r（格高 %.1f）' % (out[0], uh)
p.flip = False
out0 = imp.placed_segments(r, probe, 0, (0.0, 0.0))[0]
assert abs(out0[0] - (p.rx + 3)) < 0.01 and abs(out0[1] - (p.ry + 3)) < 0.01, '不 flip 时应原样输出'
print('[PASS] flip 几何：调头 180° 线段在格位内镜像，不调头时不变')

# ── 2. 插拼收益：小锁底盒在大纸上必须多放 ──
d = box('snaplock', 80, 60, 40)
r_grid = imp.layout(d.width, d.height, 889, 1194, bleed=3, gutter=3)
cands = imp.nested_layout(d.segments, 889, 1194, bleed=3, gutter=3)
assert cands, '插拼应产出候选'
best = max(cands, key=lambda x: x.count)
assert best.count > r_grid.count, '锁底盒插拼应比网格多放：%d vs %d' % (best.count, r_grid.count)
assert best.params.get('nest') == 'rows' and best.params['nest_pitch'] < r_grid.item_h + 3, \
    '嵌套行距应小于普通行距'
flips = [p.flip for p in best.placements]
assert any(flips) and not all(flips), '插拼应相邻行一转一正'
print('[PASS] 插拼收益：锁底盒 %d → %d 个/版（行距 %.1f → %.1fmm）'
      % (r_grid.count, best.count, r_grid.item_h + 3, best.params['nest_pitch']))

# ── 3. 碰撞安全：相邻行刀线最小间距 ≥ 刀缝 ──
for kind in ('snaplock', 'tube', 'gable', 'pillow'):
    d2 = box(kind, 80, 60, 40)
    ox, oy = d2.bounds[0], d2.bounds[1]
    cands2 = imp.nested_layout(d2.segments, 889, 1194, bleed=3, gutter=3)
    b2 = max(cands2, key=lambda x: x.count)
    rows = {}
    for i, pl in enumerate(b2.placements):
        rows.setdefault(round(pl.ry, 1), []).append(i)
    ys = sorted(rows)
    cache = {i: imp.placed_segments(b2, d2.segments, i, (ox, oy)) for i in range(len(b2.placements))}
    mind = 1e9
    for ra, rb in zip(ys, ys[1:]):
        for i in rows[ra]:
            for j in rows[rb]:
                for sa in cache[i]:
                    for sb in cache[j]:
                        dd = seg_dist(sa[:4], sb[:4])
                        if dd < mind:
                            mind = dd
    assert mind >= 3.0 - 0.01, '%s 相邻行刀线间距 %.2f < 刀缝 3mm（会撞刀！）' % (kind, mind)
    print('[PASS] 碰撞安全：%s 相邻行刀线最小间距 %.2fmm ≥ 3mm' % (kind, mind))

# ── 4. 无收益不更差：矩形刀版插拼候选不得多于网格 ──
rect = [Seg(0, 0, 100, 0, LINE_CUT), Seg(100, 0, 100, 60, LINE_CUT),
        Seg(100, 60, 0, 60, LINE_CUT), Seg(0, 60, 0, 0, LINE_CUT)]
r_grid_r = imp.layout(100, 60, 889, 597, bleed=3, gutter=3)
cands_r = imp.nested_layout(rect, 889, 597, bleed=3, gutter=3)
worst = max((c.count for c in cands_r), default=0)
assert worst <= r_grid_r.count, '矩形插拼不应多于网格：%d vs %d' % (worst, r_grid_r.count)
print('[PASS] 无收益不更差：矩形刀版插拼 %d 个 = 网格 %d 个' % (worst, r_grid_r.count))

# ── 5. 界面：排法选插拼 → 结果带 nest 参数，摘要显示插拼信息 ──
from ui import theme  # noqa: E402
theme.apply(app)
from main import Workbench  # noqa: E402

w = Workbench()
w.resize(1320, 820)
w.show()
w.plate.select_kind('snaplock')
w.plate.param_edits['L'].setText('80')
w.plate.param_edits['W'].setText('60')
w.plate.param_edits['H'].setText('40')
app.processEvents()
w.show_page('impose')
p_page = w.impose
p_page.paper.setCurrentText('大度全张')
p_page.arrange.setCurrentText('插拼（自动调头）')
p_page.calc()
app.processEvents()
assert p_page.result is not None
assert p_page.result.params.get('nest') == 'rows', '有收益的盒型选插拼后应采用嵌套排法'
assert '插拼' in p_page.summary.text(), '摘要应显示插拼信息：%s' % p_page.summary.text()
assert '多放' in p_page.summary.text() or '行距' in p_page.summary.text()
# 切回普通排法：结果不应带 nest
p_page.arrange.setCurrentText('普通排法')
p_page.calc()
app.processEvents()
assert not p_page.result.params.get('nest'), '普通排法不应带 nest 参数'
print('[PASS] 界面：排法切换生效，插拼结果带 nest 参数，摘要显示行距与多放数量')

# ── 6. 插拼结果导出 PDF（flip 线段随版输出，文件可读）──
from core.pdfout import export_impose  # noqa: E402
p_page.arrange.setCurrentText('插拼（自动调头）')
p_page.calc()
app.processEvents()
assert p_page.result.params.get('nest')
tmp = os.path.join(tempfile.gettempdir(), 'nest_test.pdf')
export_impose(tmp, p_page.result, lambda iw, ih: p_page._dieline.segments,
              889, 1194, origin=p_page._origin)
from pypdf import PdfReader  # noqa: E402
assert len(PdfReader(tmp).pages) == 1, '插拼 PDF 应为 1 页'
os.remove(tmp)
print('[PASS] 插拼结果可导出 PDF（含调头盒位）')

# ── 7. 画板手工调头：F 键调头单盒 + 撤销恢复 ──
from ui.impose_canvas import ImposeCanvas  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

ic = ImposeCanvas()
ic.resize(900, 650)
ic.show()
ic.setLayout(p_page.result, p_page._dieline.segments, origin=p_page._origin)
app.processEvents()
ic.selection = [0]
ic.selected = 0
f0 = ic.result.placements[0].flip
QTest.keyPress(ic, Qt.Key_F)
assert ic.result.placements[0].flip == (not f0), 'F 键应调头选中盒位'
ic.undo()
assert ic.result.placements[0].flip == f0, '调头应可撤销'
print('[PASS] 画板：F 键调头单盒，可撤销')

print('\n[PASS] 插拼（自动调头嵌套）自检全部通过')
