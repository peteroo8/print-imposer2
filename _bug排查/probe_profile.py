# -*- coding: utf-8 -*-
"""打印彩稿轮廓的上下剖面（每个 x 的最高墨点/最低墨点），看面板结构。

输出连续的「等高段」：x 范围 + 上沿 y + 下沿 y，单位 mm。
盒型的每一列、每个翼片都会在这里变成一段。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from core import pdfart
from probe_extract import to_mask, fill_outside

TOL = 1.0          # mm：相邻列的上下沿差超过它才算「换段」


def profile(art, max_edge=2000):
    m, mmpp = to_mask(art, max_edge=max_edge)
    m = fill_outside(m)
    data = m.tobytes()
    w, h = m.size
    cols = []
    for x in range(1, w - 1):
        top = bot = -1
        base = 0
        for y in range(h):
            if data[base + x] == 255:
                if top < 0:
                    top = y
                bot = y
            base += w
        if top < 0:
            cols.append(None)
        else:
            cols.append(((y - 0) * 0, (top - 1) / mmpp, (bot - 1) / mmpp))
    return cols, mmpp, (w, h)


def segments(cols, tol=TOL):
    out = []
    cur = None
    for i, c in enumerate(cols):
        if c is None:
            if cur:
                out.append(cur)
                cur = None
            continue
        y0, y1 = c[1], c[2]
        if cur and abs(cur['y0'] - y0) <= tol and abs(cur['y1'] - y1) <= tol:
            cur['x1'] = i
            cur['y0'] = (cur['y0'] + y0) / 2.0
            cur['y1'] = (cur['y1'] + y1) / 2.0
        else:
            if cur:
                out.append(cur)
            cur = {'x0': i, 'x1': i, 'y0': y0, 'y1': y1}
    if cur:
        out.append(cur)
    return out


def main(path):
    art = pdfart.render_page(path, 0, 150)
    cols, mmpp, size = profile(art)
    print('page %.0f×%.0f mm, mask %d×%d, %.3f px/mm' % (art.w, art.h, size[0], size[1], mmpp))
    segs = segments(cols)
    print('\n%d 段（x 范围 / 上沿 / 下沿 / 高）：' % len(segs))
    for s in segs:
        x0, x1 = s['x0'] / mmpp, s['x1'] / mmpp
        print('  x %7.1f → %7.1f (宽 %6.1f)   y %6.1f → %6.1f  (高 %6.1f)'
              % (x0, x1, x1 - x0, s['y0'], s['y1'], s['y1'] - s['y0']))


main(sys.argv[1] if len(sys.argv) > 1 else r'D:\印刷制版工作台_完整包\桃酥12.1(2).pdf')
