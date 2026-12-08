# -*- coding: utf-8 -*-
"""验证 2：按拓扑分类（闭合环=刀线 / 开口折线=压痕），并先把悬空端点吸附到轮廓上再折。"""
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

MM = 25.4 / 72.0
PDF = r'D:\印刷制版工作台_完整包\桃酥12.1(2).pdf'


def segs_of(path, w=MM):
    """把 PDF 路径段转成 mm、y 向下。"""
    out = []
    for x1, y1, x2, y2 in path:
        out.append((x1 * w, 500.0 - y1 * w, x2 * w, 500.0 - y2 * w))
    return out


def closed_of(ss, tol=0.8):
    return abs(ss[0][0] - ss[-1][2]) < tol and abs(ss[0][1] - ss[-1][3]) < tol


def area_of(ss):
    s = 0.0
    for x1, y1, x2, y2 in ss:
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def parse(path):
    reader = PdfReader(path)
    sc = Scan(reader)
    pg = reader.pages[0]
    cont = pg.get_contents()
    if not isinstance(cont, list):
        cont = [cont]
    for c in cont:
        sc.run(ContentStream(c.get_object(), reader), pg['/Resources'], 0)
    groups = {}
    for color, w, dash, segs in sc.paths:
        groups.setdefault((color, w, dash), []).append(segs)
    return groups


def pick_group(groups):
    """选「最像刀模」的一组：闭合环面积最大 + 段数最多。"""
    best, best_score = None, -1
    for k, paths in groups.items():
        nseg = sum(len(p) for p in paths)
        big = 0.0
        for p in paths:
            ss = segs_of(p)
            if len(ss) >= 8 and closed_of(ss):
                big = max(big, area_of(ss))
        score = big * nseg
        if score > best_score:
            best, best_score = k, score
    return best


def snap_to_cut(creases, cuts, tol=1.5):
    """把压痕的悬空端点吸附到最近刀线上（投影并切开那条刀线）。"""
    out = list(cuts)
    moves = 0
    for (ax, ay, bx, by) in creases:
        ends = []
        for (px, py) in ((ax, ay), (bx, by)):
            best = None
            for i, (cx1, cy1, cx2, cy2) in enumerate(out):
                dx, dy = cx2 - cx1, cy2 - cy1
                L2 = dx * dx + dy * dy
                if L2 < 1e-9:
                    continue
                t = ((px - cx1) * dx + (py - cy1) * dy) / L2
                tc = max(0.0, min(1.0, t))
                qx, qy = cx1 + tc * dx, cy1 + tc * dy
                d = ((px - qx) ** 2 + (py - qy) ** 2) ** 0.5
                if d <= tol and (best is None or d < best[0]):
                    best = (d, i, tc, qx, qy)
            if best:
                d, i, tc, qx, qy = best
                cx1, cy1, cx2, cy2 = out[i]
                if 0.01 < tc < 0.99:
                    out[i] = (cx1, cy1, qx, qy)
                    out.append((qx, qy, cx2, cy2))
                ends.append((qx, qy))
                moves += 1
            else:
                ends.append((px, py))
        creases[creases.index((ax, ay, bx, by))] = (ends[0][0], ends[0][1], ends[1][0], ends[1][1])
    return out, creases, moves


def main():
    groups = parse(PDF)
    key = pick_group(groups)
    print('选中组', key)
    paths = [segs_of(p) for p in groups[key]]
    loops = [p for p in paths if len(p) >= 8 and closed_of(p)]
    loops.sort(key=area_of, reverse=True)
    print('闭合环', [(len(p), round(area_of(p))) for p in loops])

    cuts = []
    for p in loops:
        for s in p:
            cuts.append(s)
    creases = []
    ignored = 0
    for p in paths:
        if len(p) >= 8 and closed_of(p):
            continue
        L = sum(((s[2] - s[0]) ** 2 + (s[3] - s[1]) ** 2) ** 0.5 for s in p)
        if L >= 15.0:
            creases += [s for s in p]
        else:
            ignored += len(p)
    print('刀线段 %d / 压痕段 %d / 忽略 %d' % (len(cuts), len(creases), ignored))

    cuts, creases, moves = snap_to_cut(creases, cuts)
    print('吸附端点', moves, '次 → 刀线段', len(cuts))

    segs = [Seg(*[round(v, 2) for v in s], LINE_CUT) for s in cuts]
    segs += [Seg(*[round(v, 2) for v in s], LINE_CREASE) for s in creases]

    panels = fold3d.build_panels(segs)
    print('面板', len(panels), '铰链', len(panels.creases))
    comps = fold3d.components(panels)
    tot = sum(panels.area) or 1
    kept = sum(panels.area[i] for grp in comps for i in grp)
    print('纸件', [len(c) for c in comps], '保留 %.1f%%' % (100 * kept / tot))
    faces, lines, order = fold3d.fold(panels, 90.0, with_index=True)
    xs = [p[0] for f in faces for p in f]
    ys = [p[1] for f in faces for p in f]
    zs = [p[2] for f in faces for p in f]
    print('折后 %.1f × %.1f × %.1f' % (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)))

    art = pdfart.render_page(PDF, 0, 120)
    app = QApplication.instance() or QApplication([])   # noqa: F841
    from ui.preview3d import BoxPreview
    model = {'faces': [(list(f), 'body') for f in faces], 'panels': panels,
             'exact': True, 'H': max(zs) - min(zs), 'parts': len(comps)}
    for tag, (yaw, pitch) in (('a', (0.55, 0.35)), ('b', (2.3, 0.45)), ('c', (1.2, 0.9))):
        v = BoxPreview()
        v.resize(900, 720)
        v._auto = False
        v.yaw, v.pitch = yaw, pitch
        v.set_model(model)
        v.setArt(art)
        v.set_fold(1.0)
        v.repaint()
        out = r'D:\工作台\_源码浏览\_fold2_%s.png' % tag
        print('save', v.grab().save(out), out)


main()
