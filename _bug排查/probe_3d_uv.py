# -*- coding: utf-8 -*-
"""贴图错位的判定性实验：每个面板涂一种纯色，渲染后看每个面是否单色。

原理：3D 里每个面的明暗系数是固定的（只与法线有关），所以**同一个面内的像素
颜色应当完全一致**。如果 UV 映射错了，一个面里会出现两种以上的颜色块，
或者出现一条斜的分界——那是相邻三角形取到了别的面板的纹理。

用法：python _bug排查/probe_3d_uv.py [盒型key]
"""
import math
import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication

from core.dieline import box
from core.fold3d import build_panels
from core.pdfart import Art
from ui.preview3d import BoxPreview, build_model

OUT = 'D:/工作台/_源码浏览'

# 高对比、彼此区分度大的颜色
PALETTE = [(230, 30, 30), (30, 90, 230), (30, 170, 60), (240, 200, 20),
           (200, 40, 200), (20, 200, 200), (250, 130, 20), (120, 60, 220),
           (150, 90, 20), (20, 120, 90), (220, 100, 150), (90, 150, 240),
           (170, 200, 40), (240, 90, 90)]


def make_art(g, pan, ppm=6.0):
    x, y, w, h = g.bounds
    iw, ih = int(round(w * ppm)), int(round(h * ppm))
    im = Image.new('RGB', (iw, ih), (255, 255, 255))
    d = ImageDraw.Draw(im)
    for i, poly in enumerate(pan.polys):
        pts = [((px - x) * ppm, (py - y) * ppm) for px, py in poly]
        d.polygon(pts, fill=PALETTE[i % len(PALETTE)])
    return Art(im, x, y, w, h, ppm, ppm * 25.4, 0, 'uv-probe'), im


def _edge_dist(pt, poly):
    x, y = pt
    best = 1e18
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        if L2 < 1e-9:
            d = math.hypot(x - x1, y - y1)
        else:
            t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / L2))
            d = math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))
        best = min(best, d)
    return best


def sample(img, poly, k=13, lay=None, i=None, pad=3.0):
    """在多边形内取 k×k 网格点，返回非背景颜色列表。

    给了 lay/i 时跳过「被更近的面盖住」的点：画家算法下，屏幕上重叠处看到的是
    最后画的那个面，拿它去判当前面的 UV 会全是误报。
    pad：离边界太近的点不要——描边和抗锯齿会把颜色混掉。
    """
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    out = []
    iw, ih = img.width(), img.height()
    for a in range(1, k):
        for b in range(1, k):
            px = int(x0 + (x1 - x0) * a / k)
            py = int(y0 + (y1 - y0) * b / k)
            if not (0 <= px < iw and 0 <= py < ih):
                continue
            p = (px, py)
            if not _inside(p, poly) or _edge_dist(p, poly) < pad:
                continue
            if lay is not None and topmost_at(p, lay) != i:
                continue
            c = img.pixelColor(px, py)
            out.append((c.red(), c.green(), c.blue()))
    return out


def topmost_at(pt, lay):
    """该屏幕点最上面（最后画）的那个面。"""
    best = None
    for k in lay['order']:
        if _inside(pt, lay['polys'][k]):
            best = k
    return best


def _inside(pt, poly):
    x, y = pt
    n = len(poly)
    inside = False
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xi > x:
                inside = not inside
    return inside


def near(a, b, tol=70):
    return sum((x - y) ** 2 for x, y in zip(a, b)) <= tol * tol


def cluster(pts):
    """按颜色聚簇。跳过三角形接缝的白线与描边深色——它们不是错位。
    同一面内明暗系数固定，所以真错位会表现为「两种差异很大的颜色」。"""
    cl = []
    for c in pts:
        if min(c) > 232:            # 白缝（底色兜出来的发丝缝）
            continue
        if max(c) < 70:             # 描边
            continue
        for g in cl:
            if near(c, g[0]):
                g.append(c)
                break
        else:
            cl.append([c])
    return cl


def main():
    key = sys.argv[1] if len(sys.argv) > 1 else 'tube'
    g = box(key, 120, 80, 50)
    pan = build_panels(g.segments)
    art, src_img = make_art(g, pan)
    m = build_model(key, 120, 80, 50)
    app = QApplication.instance() or QApplication([])
    v = BoxPreview()
    v.resize(760, 580)
    v._auto = False
    v.set_model(m)
    v.setArt(art)
    v.set_fold(1.0)
    v.show()
    for _ in range(8):
        app.processEvents()
    shot = v.grab().toImage()
    lay = v.layout()

    print('%-4s %-6s %-5s %-9s %s' % ('面', '面板', '采样', '颜色种类', '判定'))
    print('-' * 60)
    bad = 0
    for i in range(len(v._faces)):
        poly = lay['polys'][i]
        n = lay['normal'][i]
        if n[1] >= 0:
            continue                     # 背朝镜头，看不到
        pts = sample(shot, poly, lay=lay, i=i)
        if len(pts) < 4:
            continue
        cl = cluster(pts)
        total = sum(len(g) for g in cl) or 1
        main = max(cl, key=len) if cl else []
        ok = (len(main) / total >= 0.80) and len(cl) <= 2
        if not ok:
            bad += 1
        print('%-4d %-6d %-5d %-9d %s%s' % (
            i, v._order[i], total, len(cl),
            '单色' if ok else '多色（疑似错位）',
            '' if ok else '  主色占 %.0f%%  %s' % (100 * len(main) / total, main[:1])))
    p = os.path.join(OUT, '_uv_%s.png' % key)
    shot.save(p)
    src_img.save(os.path.join(OUT, '_uvsrc_%s.png' % key))
    print('\n多色面：%d / %d' % (bad, len([1 for i in range(len(v._faces)) if lay['normal'][i][1] < 0])))
    print('-> %s' % p)


if __name__ == '__main__':
    main()
