# -*- coding: utf-8 -*-
"""把描边分组分别画在彩稿上，肉眼确认哪一组是刀线、哪一组是压痕。"""
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pypdf import PdfReader
from pypdf.generic import ContentStream
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication

from core import pdfart
from probe_strokes import Scan

MM = 25.4 / 72.0
PALETTE = [(255, 0, 0), (0, 120, 255), (255, 0, 255), (0, 170, 0),
           (255, 140, 0), (120, 0, 255), (0, 200, 200), (160, 90, 0)]


def main(path):
    reader = PdfReader(path)
    sc = Scan(reader)
    pg = reader.pages[0]
    cont = pg.get_contents()
    if not isinstance(cont, list):
        cont = [cont]
    for c in cont:
        sc.run(ContentStream(c.get_object(), reader), pg['/Resources'], 0)

    groups = defaultdict(list)
    for color, w, dash, segs in sc.paths:
        groups[(color, w, dash)].extend(segs)
    keys = sorted(groups.keys(), key=lambda k: -len(groups[k]))
    print('组数', len(keys), '总段', sum(len(v) for v in groups.values()))
    for i, k in enumerate(keys):
        print(i, k, len(groups[k]))

    art = pdfart.render_page(path, 0, 100)
    W, H = 1400, int(1400 * art.h / art.w)
    k = W / float(art.w)
    app = QApplication.instance() or QApplication([])   # noqa: F841
    img = QImage(W, H, QImage.Format_RGB32)
    img.fill(QColor(255, 255, 255))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    small = art.image.copy()
    small.thumbnail((W, H))
    qim = QImage(small.convert('RGB').tobytes('raw', 'RGB'), small.width, small.height,
                 small.width * 3, QImage.Format_RGB888).copy()
    p.drawImage(0, 0, qim)
    for i, key in enumerate(keys):
        if i >= len(PALETTE):
            break
        p.setPen(QPen(QColor(*PALETTE[i]), 2))
        for x1, y1, x2, y2 in groups[key]:
            # PDF y 向上 → 画布 y 向下
            p.drawLine(QPointF(x1 * MM * k, (art.h - y1 * MM) * k),
                       QPointF(x2 * MM * k, (art.h - y2 * MM) * k))
    p.end()
    out = r'D:\工作台\_源码浏览\_stroke_groups.png'
    img.save(out)
    print('save', out)


main(sys.argv[1] if len(sys.argv) > 1 else r'D:\印刷制版工作台_完整包\桃酥12.1(2).pdf')
