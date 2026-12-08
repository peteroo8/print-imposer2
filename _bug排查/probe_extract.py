# -*- coding: utf-8 -*-
"""原型：从彩稿像素提取刀版外轮廓，看能不能还原客户刀线。

思路（不需要 numpy/opencv，只用 PIL）：
1. 整页渲染 → 缩到长边 ≤2400px 的灰度/彩色图；
2. 二值化：非纸白 = 有墨；
3. 外扩一圈白边后从角点 flood fill，「连到页面外的白」= 纸外；
4. 剩下的 255 就是墨区（= 成品形状），Moore 邻域描边取外轮廓；
5. Douglas-Peucker 化简 + 近水平/垂直段吸附成直角。

输出：轮廓点（mm）、bbox、每列的上下轮廓剖面。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from PIL import Image, ImageDraw

from core import pdfart

MAX_EDGE = 2400           # 分析分辨率（长边像素）
PAPER = 244               # 亮度阈值：≥ 这个值当纸白（客户稿底白 255，纸纹 250+）
SAT = 14                  # 色差阈值：max-min > 这个算彩色墨（浅色底纹也算有墨）


def to_mask(art, max_edge=MAX_EDGE):
    """整页 Art → (二值 mask(L, 255=墨), 每毫米像素数)。"""
    im = art.image.convert('RGB')
    k = min(1.0, max_edge / float(max(im.width, im.height)))
    if k < 1.0:
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
    mmpp = im.width / float(art.w)          # px / mm
    px = im.load()
    w, h = im.size
    out = Image.new('L', (w + 2, h + 2), 0)   # 外扩 1px 白边（=0 表示纸外）
    op = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if min(r, g, b) < PAPER or (max(r, g, b) - min(r, g, b)) > SAT:
                op[x + 1, y + 1] = 255
    return out, mmpp


def fill_outside(mask):
    """从角点 flood fill，把「连到页面外的空白」标成 128；返回墨区 mask。"""
    im = mask.copy()
    ImageDraw.floodfill(im, (0, 0), 128, thresh=0)
    return im


def trace_outline(im, start=None):
    """Moore 邻域描边：返回墨区最外轮廓的像素点（含外扩偏移）。"""
    w, h = im.size
    data = im.tobytes()
    idx = lambda x, y: y * w + x          # noqa: E731

    if start is None:
        start = None
        for y in range(h):
            row = data[y * w:(y + 1) * w]
            x = row.find(255)
            if x >= 0:
                start = (x, y)
                break
        if start is None:
            return []
    sx, sy = start
    # 起点在最上一行的第一块墨，所以起始方向指向左（顺时针走外圈）
    dirs = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]
    pts = [(sx, sy)]
    cx, cy = sx, sy
    d = 6                                  # 朝左
    for _ in range(4 * w * h):
        found = False
        for i in range(8):
            nd = (d + 6 + i) % 8
            nx, ny = cx + dirs[nd][0], cy + dirs[nd][1]
            if 0 <= nx < w and 0 <= ny < h and data[idx(nx, ny)] == 255:
                pts.append((nx, ny))
                cx, cy, d, found = nx, ny, nd, True
                break
        if not found:
            break
        if (cx, cy) == (sx, sy) and len(pts) > 4:
            break
    return pts


def simplify(pts, tol=1.6):
    """Douglas-Peucker。"""
    if len(pts) < 3:
        return list(pts)

    def seg_dist(p, a, b):
        ax, ay = a
        bx, by = b
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        if L2 == 0:
            return ((p[0] - ax) ** 2 + (p[1] - ay) ** 2) ** 0.5
        t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
        qx, qy = ax + t * dx, ay + t * dy
        return ((p[0] - qx) ** 2 + (p[1] - qy) ** 2) ** 0.5

    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        dmax, kmax = -1.0, i
        for k in range(i + 1, j):
            dd = seg_dist(pts[k], pts[i], pts[j])
            if dd > dmax:
                dmax, kmax = dd, k
        if dmax > tol:
            keep[kmax] = True
            stack.append((i, kmax))
            stack.append((kmax, j))
    return [p for p, k in zip(pts, keep) if k]


def snap(poly, tol=1.2):
    """把近水平/近垂直的段吸附成严格水平/垂直，并去掉共线中间点。"""
    n = len(poly)
    out = [list(p) for p in poly]
    for i in range(n):
        j = (i + 1) % n
        dx = out[j][0] - out[i][0]
        dy = out[j][1] - out[i][1]
        if abs(dy) <= tol and abs(dx) > tol:
            y = (out[i][1] + out[j][1]) / 2.0
            out[i][1] = out[j][1] = y
        elif abs(dx) <= tol and abs(dy) > tol:
            x = (out[i][0] + out[j][0]) / 2.0
            out[i][0] = out[j][0] = x
    ded = []
    for p in out:
        if not ded or abs(p[0] - ded[-1][0]) > 0.4 or abs(p[1] - ded[-1][1]) > 0.4:
            ded.append(p)
    if len(ded) > 2 and abs(ded[0][0] - ded[-1][0]) < 0.4 and abs(ded[0][1] - ded[-1][1]) < 0.4:
        ded.pop()
    return [tuple(p) for p in ded]


def profiles(poly, mmpp, step_mm=2.0):
    """沿 x 采样上下轮廓（mm），给盒型识别看「哪一列高多少」。"""
    xs = [p[0] for p in poly]
    x0, x1 = min(xs), max(xs)
    return x0, x1


def main(path, page=0):
    art = pdfart.render_page(path, page=page, dpi=150)
    if art is None:
        print('渲染失败')
        return
    print('page', art.w, art.h, art.image.size, 'dpi', art.dpi)
    mask, mmpp = to_mask(art)
    print('mask', mask.size, 'px/mm %.3f' % mmpp)
    im = fill_outside(mask)
    pts = trace_outline(im)
    print('轮廓像素点', len(pts))
    simp = simplify(pts, tol=2.0)
    print('化简后', len(simp))
    poly = [(round((x - 1) / mmpp, 1), round((y - 1) / mmpp, 1)) for x, y in simp]
    poly = snap(poly, tol=1.5)
    print('吸附后顶点', len(poly))
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    print('bbox mm: (%.1f, %.1f) %.1f × %.1f' % (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)))
    for p in poly:
        print('  %.1f, %.1f' % p)

    # 画出来核对
    from PySide6.QtGui import QImage, QPainter, QPen, QColor, QPolygonF
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])   # noqa: F841
    W, H = 1100, 600
    k = W / float(art.w)
    img = QImage(W, H, QImage.Format_RGB32)
    img.fill(QColor(255, 255, 255))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    small = art.image.copy()
    small.thumbnail((W, H))
    qim = QImage(small.convert('RGB').tobytes('raw', 'RGB'), small.width, small.height,
                 small.width * 3, QImage.Format_RGB888).copy()
    p.drawImage(0, 0, qim)
    p.setPen(QPen(QColor(255, 0, 0), 2))
    p.setBrush(Qt.NoBrush)
    p.drawPolygon(QPolygonF([QPointF(x * k, y * k) for x, y in poly]))
    p.end()
    out = r'D:\工作台\_源码浏览\_extract_outline.png'
    img.save(out)
    print('save', out)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else r'D:\印刷制版工作台_完整包\桃酥12.1(2).pdf')
