"""判定实验（像素级）：_paint_face_art 的 UV 是否与图像一致。

绕开投影和折叠：手工给一个屏幕矩形 + 一个 mm 矩形，两者顶点一一对应，
看渲染出来的四个象限颜色是否和原图一致。

正确 → 屏幕左上=图像左上（红），右上=绿，左下=蓝，右下=黄。
若上下翻 → 左上变蓝。
若左右镜像 → 左上变绿。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPointF
from PySide6.QtGui import QPolygonF

from core.pdfart import Art
from ui.preview3d import BoxPreview


def make_img():
    iw = ih = 200
    im = Image.new('RGB', (iw, ih), (255, 255, 255))
    px = im.load()
    for y in range(ih):
        for x in range(iw):
            left = x < iw // 2
            top = y < ih // 2
            if top and left:
                c = (220, 40, 40)      # 左上 红
            elif top:
                c = (40, 170, 70)      # 右上 绿
            elif left:
                c = (40, 90, 220)      # 左下 蓝
            else:
                c = (240, 200, 40)     # 右下 黄
            px[x, y] = c
    return im


class FakePanels(object):
    def __init__(self, poly):
        self.polys = [poly]
        self.area = [1.0]


def main():
    app = QApplication([])          # noqa: F841
    stamp = time.strftime('%H%M%S')
    out_dir = 'D:/工作台/_源码浏览'

    im = make_img()
    data = im.tobytes('raw', 'RGB')
    qimg = QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888).copy()

    # mm 矩形（刀版坐标，y 向下）：宽 100 高 100，原点 (10, 20)
    poly_mm = [(10.0, 20.0), (110.0, 20.0), (110.0, 120.0), (10.0, 120.0)]
    art = Art(im, 10.0, 20.0, 100.0, 100.0, 2.0, 50.8, 0, 'probe')

    v = BoxPreview()
    v._art = art
    v._art_img = qimg
    v._art_ppm = 2.0
    v._panels = FakePanels(poly_mm)
    v._order = [0]

    # 屏幕矩形（和 mm 顶点同序）：左上(100,100) 右上(300,100) 右下(300,300) 左下(100,300)
    scr = [(100.0, 100.0), (300.0, 100.0), (300.0, 300.0), (100.0, 300.0)]
    qpoly = QPolygonF([QPointF(x, y) for x, y in scr])

    canvas = QImage(400, 400, QImage.Format_RGB888)
    canvas.fill(0)
    p = QPainter(canvas)
    v._paint_face_art(p, 0, qpoly)
    p.end()

    path = os.path.join(out_dir, '_uvunit_%s.png' % stamp)
    canvas.save(path)
    print('save', path)

    def at(x, y):
        c = canvas.pixelColor(x, y)
        return (c.red(), c.green(), c.blue())

    def name(c):
        r, g, b = c
        if r > 180 and g < 100:
            return '红'
        if g > 140 and r < 100:
            return '绿'
        if b > 180:
            return '蓝'
        if r > 200 and g > 150 and b < 100:
            return '黄'
        return '背景/其他(%d,%d,%d)' % c

    print('屏幕矩形左上(150,150) =', name(at(150, 150)), '（应为 红）')
    print('屏幕矩形右上(250,150) =', name(at(250, 150)), '（应为 绿）')
    print('屏幕矩形左下(150,250) =', name(at(150, 250)), '（应为 蓝）')
    print('屏幕矩形右下(250,250) =', name(at(250, 250)), '（应为 黄）')


main()
