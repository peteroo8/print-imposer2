# -*- coding: utf-8 -*-
"""原型：把「彩稿轮廓」和 29 个盒型的生成轮廓做形状比对（尺度归一），看能否认出盒型。

两边的轮廓都按自己 bbox 拉成 160×160 网格，再算 IoU。
尺度归一之后，比的是「形状」——同一盒型换尺寸形状基本不变，正好。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QImage, QPainter, QPolygonF, QColor, QBrush

from core.dieline import box, KIND_NAMES
from core import fold3d

GRID = 160


def mask_from_polys(polys, grid=GRID, fill=0.94):
    """一组多边形（mm，任意 bbox）→ 归一化 mask（bytearray）。"""
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    if not xs:
        return None, None
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return None, None
    k = (grid * fill) / max(w, h)
    img = QImage(grid, grid, QImage.Format_Grayscale8)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, False)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(255, 255, 255)))
    ox = (grid - w * k) / 2.0
    oy = (grid - h * k) / 2.0
    for poly in polys:
        p.drawPolygon(QPolygonF([QPointF(ox + (x - x0) * k, oy + (y - y0) * k) for x, y in poly]))
    p.end()
    return img, (w, h)


def iou(a, b):
    ba, bb = a.bits().tobytes(), b.bits().tobytes()
    inter = sum(1 for x, y in zip(ba, bb) if x and y)
    uni = sum(1 for x, y in zip(ba, bb) if x or y)
    return inter / float(uni or 1)


def dieline_polys(kind, L, W, H):
    g = box(kind, L, W, H)
    panels = fold3d.build_panels(g.segments)
    if not len(panels):
        return [], g
    return panels.polys, g


def main():
    from probe_extract import to_mask, fill_outside
    from core import pdfart
    art = pdfart.render_page(r'D:\印刷制版工作台_完整包\桃酥12.1(2).pdf', 0, 150)

    # 彩稿轮廓：直接用 mask 的连通墨区（不做描边，避免引入描边误差）
    m, mmpp = to_mask(art, max_edge=1600)
    m = fill_outside(m)
    pts = m.tobytes()
    w, h = m.size
    xs = [i % w for i, v in enumerate(pts) if v == 255]
    ys = [i // w for i, v in enumerate(pts) if v == 255]
    print('墨区 bbox px', min(xs), max(xs), min(ys), max(ys))
    # 归一化到 GRID
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    bw, bh = x1 - x0, y1 - y0
    k = GRID * 0.94 / max(bw, bh)
    ox, oy = (GRID - bw * k) / 2.0, (GRID - bh * k) / 2.0
    ref = QImage(GRID, GRID, QImage.Format_Grayscale8)
    ref.fill(0)
    refp = ref.bits()
    import struct
    buf = bytearray(ref.sizeInBytes())
    stride = ref.bytesPerLine()
    for i, v in enumerate(pts):
        if v != 255:
            continue
        px, py = i % w, i // w
        gx = int(ox + (px - x0) * k)
        gy = int(oy + (py - y0) * k)
        if 0 <= gx < GRID and 0 <= gy < GRID:
            buf[gy * stride + gx] = 255
    ref = QImage(bytes(buf), GRID, GRID, stride, QImage.Format_Grayscale8).copy()
    ref.save(r'D:\工作台\_源码浏览\_fit_ref.png')
    print('参考形状 mm: %.1f × %.1f' % (bw / mmpp, bh / mmpp))

    res = []
    for kind in KIND_NAMES:
        try:
            polys, g = dieline_polys(kind, 120, 80, 60)
            if not polys:
                continue
            mk, sz = mask_from_polys(polys)
            res.append((iou(ref, mk), kind, sz, (g.width, g.height)))
        except Exception as e:
            print('  skip', kind, e)
    res.sort(reverse=True)
    print('\n形状相似度（尺度归一）：')
    for s, kind, sz, gw in res:
        print('  %.3f  %-10s %s  展开 %s' % (s, kind, KIND_NAMES.get(kind, ''), gw))


main()
