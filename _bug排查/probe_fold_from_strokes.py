# -*- coding: utf-8 -*-
"""验证：把客户稿里那组「刀模描边」抽成 Dieline，能不能真的折起来。

分类规则（只用几何，不看颜色）：
- 端点/中点贴着「有墨轮廓边界」的段 → 刀线（cut）
- 完全落在轮廓内部的段 → 压痕（crease）
- 内部闭合环 → 也算刀线（开窗）
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pypdf import PdfReader
from pypdf.generic import ContentStream
from PySide6.QtWidgets import QApplication

from core import fold3d, pdfart
from core.dieline import Dieline, Seg, LINE_CUT, LINE_CREASE
from probe_strokes import Scan
from probe_extract import to_mask, fill_outside, trace_outline, simplify

MM = 25.4 / 72.0
PDF = r'D:\印刷制版工作台_完整包\桃酥12.1(2).pdf'


def stroke_groups(path):
    reader = PdfReader(path)
    sc = Scan(reader)
    pg = reader.pages[0]
    cont = pg.get_contents()
    if not isinstance(cont, list):
        cont = [cont]
    for c in cont:
        sc.run(ContentStream(c.get_object(), reader), pg['/Resources'], 0)
    out = {}
    for color, w, dash, segs in sc.paths:
        out.setdefault((color, w, dash), []).extend(segs)
    return out


def dist_to_polyline(px, py, poly):
    best = 1e9
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        if L2 < 1e-12:
            d = ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
        else:
            t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
            d = ((px - (ax + t * dx)) ** 2 + (py - (ay + t * dy)) ** 2) ** 0.5
        if d < best:
            best = d
    return best


def main():
    art = pdfart.render_page(PDF, 0, 150)
    m, mmpp = to_mask(art, max_edge=2000)
    m = fill_outside(m)
    pts = trace_outline(m)
    poly = [((x - 1) / mmpp, (y - 1) / mmpp) for x, y in simplify(pts, 2.0)]
    print('轮廓 %d 顶点' % len(poly))

    groups = stroke_groups(PDF)
    key = max(groups, key=lambda k: len(groups[k]))
    print('选中组', key, len(groups[key]), '段')
    segs = []
    n_crease = 0
    for x1, y1, x2, y2 in groups[key]:
        ax, ay = x1 * MM, 500.0 - y1 * MM
        bx, by = x2 * MM, 500.0 - y2 * MM
        mx, my = (ax + bx) / 2, (ay + by) / 2
        on_edge = dist_to_polyline(mx, my, poly) < 2.0
        kind = LINE_CUT if on_edge else LINE_CREASE
        if kind == LINE_CREASE:
            n_crease += 1
        segs.append(Seg(round(ax, 2), round(ay, 2), round(bx, 2), round(by, 2), kind))
    print('刀线 %d / 压痕 %d' % (len(segs) - n_crease, n_crease))

    g = Dieline(name='描边刀线', kind='imported', width=0, height=0, segments=segs)
    x0, y0, w, h = g.bounds
    g.width, g.height = w, h
    print('bbox %.1f,%.1f %.1f×%.1f' % (x0, y0, w, h))

    panels = fold3d.build_panels(segs)
    print('面板', len(panels), '压痕铰链', len(panels.creases))
    comps = fold3d.components(panels)
    tot = sum(panels.area) or 1
    kept = sum(panels.area[i] for grp in comps for i in grp)
    print('纸件', [len(c) for c in comps], '保留 %.1f%%' % (100 * kept / tot))
    faces, lines, order = fold3d.fold(panels, 90.0, with_index=True)
    xs = [p[0] for f in faces for p in f]
    ys = [p[1] for f in faces for p in f]
    zs = [p[2] for f in faces for p in f]
    print('折后包围盒 %.1f × %.1f × %.1f' % (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)))

    # 画 3D + 贴图
    app = QApplication.instance() or QApplication([])   # noqa: F841
    from ui.preview3d import BoxPreview
    v = BoxPreview()
    v.resize(1000, 760)
    v._auto = False
    v.yaw, v.pitch = 0.55, 0.35
    model = {'faces': [(list(f), 'body') for f in faces], 'panels': panels,
             'exact': True, 'H': max(zs) - min(zs), 'parts': len(comps)}
    v.set_model(model)
    v.setArt(art)
    v.set_fold(1.0)
    v.repaint()
    out = r'D:\工作台\_源码浏览\_fold_from_strokes.png'
    print('save', v.grab().save(out), out)


main()
