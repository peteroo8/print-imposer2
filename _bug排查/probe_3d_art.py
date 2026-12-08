# -*- coding: utf-8 -*-
"""贴图对齐探针：给可折盒型贴一张带刻度网格的测试稿，渲染成 PNG。

用法：python _bug排查/probe_3d_art.py [盒型key]
默认 tube。图上每 10mm 一条浅线、每 50mm 一条深线，四角四个色块
（左上红/右上蓝/左下绿/右下黄），任何缩放错、Y 翻转、原点偏移都会直接看出来。
"""
import os
import sys
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication

from core.dieline import box
from core.pdfart import Art
from ui.preview3d import BoxPreview, build_model

OUT = 'D:/工作台/_源码浏览'


def make_art(g, ppm=8.0):
    x, y, w, h = g.bounds
    iw, ih = int(round(w * ppm)), int(round(h * ppm))
    im = Image.new('RGB', (iw, ih), (255, 255, 255))
    d = ImageDraw.Draw(im)
    for mm in range(0, int(w) + 1, 10):
        c = (120, 120, 120) if mm % 50 == 0 else (215, 215, 215)
        xx = min(iw - 1, int(mm * ppm))
        d.line([(xx, 0), (xx, ih)], fill=c, width=1)
    for mm in range(0, int(h) + 1, 10):
        c = (120, 120, 120) if mm % 50 == 0 else (215, 215, 215)
        yy = min(ih - 1, int(mm * ppm))
        d.line([(0, yy), (iw, yy)], fill=c, width=1)
    s = int(12 * ppm)
    d.rectangle([0, 0, s, s], fill=(220, 40, 40))                 # 左上 红
    d.rectangle([iw - s, 0, iw, s], fill=(40, 80, 220))           # 右上 蓝
    d.rectangle([0, ih - s, s, ih], fill=(40, 160, 60))           # 左下 绿
    d.rectangle([iw - s, ih - s, iw, ih], fill=(230, 200, 40))    # 右下 黄
    r = min(iw, ih) * 0.12
    d.ellipse([iw / 2 - r, ih / 2 - r, iw / 2 + r, ih / 2 + r],
              outline=(200, 0, 120), width=3)
    return Art(im, x, y, w, h, ppm, ppm * 25.4, 0, 'probe')


def main():
    key = sys.argv[1] if len(sys.argv) > 1 else 'tube'
    g = box(key, 120, 80, 50)
    art = make_art(g)
    m = build_model(key, 120, 80, 50)
    app = QApplication.instance() or QApplication([])
    v = BoxPreview()
    v.resize(680, 520)
    v._auto = False
    v.set_model(m)
    v.setArt(art)
    v.set_fold(1.0)
    v.show()
    for _ in range(6):
        app.processEvents()
    stamp = time.strftime('%H%M%S')
    p0 = os.path.join(OUT, '_art3d_%s_flat_%s.png' % (key, stamp))
    v.set_fold(0.0)
    for _ in range(6):
        app.processEvents()
    print('save flat', v.grab().save(p0))       # 0°：应当是整张测试图连续可见
    v.set_fold(1.0)
    for _ in range(6):
        app.processEvents()
    p = os.path.join(OUT, '_art3d_%s_%s.png' % (key, stamp))
    print('save full', v.grab().save(p))
    v.set_fold(0.55)
    for _ in range(6):
        app.processEvents()
    p2 = os.path.join(OUT, '_art3d_%s_half_%s.png' % (key, stamp))
    print('save half', v.grab().save(p2))
    print('%s exact=%s 面=%d 刀版 bbox=(%.0f,%.0f,%.0f,%.0f) ppm=%.1f'
          % (key, m['exact'], len(m['faces']), *g.bounds, art.ppm))
    print('-> %s\n-> %s' % (p, p2))


if __name__ == '__main__':
    main()
