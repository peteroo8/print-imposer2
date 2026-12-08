"""判定实验：UV 有没有上下翻转。

做一张只含方向信息的图（四角彩色块 + 正立的大字 F + 指上的箭头），
覆盖整个刀版 bounds，贴到 0% 平摊的盒型上，接近垂直俯视。

正确的话：屏幕上应该看到 F 正立、箭头指上、红块在左上。
若 F 倒立 / 红块跑到左下，就是 y 轴翻了一次。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image, ImageDraw, ImageFont
from PySide6.QtWidgets import QApplication

from core.dieline import box
from core.pdfart import Art
from ui.preview3d import BoxPreview, build_model

OUT = 'D:/工作台/_源码浏览'
KIND = sys.argv[1] if len(sys.argv) > 1 else 'mailer'
L, W, H = 120.0, 80.0, 60.0


def make_img(w_mm, h_mm, ppm=2.0):
    iw, ih = int(w_mm * ppm), int(h_mm * ppm)
    im = Image.new('RGB', (iw, ih), (255, 255, 255))
    d = ImageDraw.Draw(im)
    s = max(24, min(iw, ih) // 6)
    d.rectangle([0, 0, s, s], fill=(220, 40, 40))                 # 左上 红
    d.rectangle([iw - s, 0, iw, s], fill=(40, 170, 70))           # 右上 绿
    d.rectangle([0, ih - s, s, ih], fill=(40, 90, 220))           # 左下 蓝
    d.rectangle([iw - s, ih - s, iw, ih], fill=(240, 200, 40))    # 右下 黄
    # 十字参考线：竖线偏左、横线偏上，用来判断镜像
    d.line([iw // 3, 0, iw // 3, ih], fill=(0, 0, 0), width=3)
    d.line([0, ih // 3, iw, ih // 3], fill=(0, 0, 0), width=3)
    # 正立的大字
    font = None
    for cand in ('C:/Windows/Fonts/arialbd.ttf', 'C:/Windows/Fonts/arial.ttf'):
        if os.path.exists(cand):
            font = ImageFont.truetype(cand, int(min(iw, ih) * 0.30))
            break
    txt = 'F'
    if font:
        bb = d.textbbox((0, 0), txt, font=font)
        d.text(((iw - (bb[2] - bb[0])) / 2, (ih - (bb[3] - bb[1])) / 2 - bb[1]),
               txt, fill=(0, 0, 0), font=font)
    return im


def main():
    app = QApplication([])          # noqa: F841
    stamp = time.strftime('%H%M%S')
    g = box(KIND, L, W, H)
    x, y, w, h = g.bounds
    ppm = 2.0
    im = make_img(w, h, ppm)
    art = Art(im, x, y, w, h, ppm, ppm * 25.4, 0, 'probe')

    m = build_model(KIND, L, W, H)
    v = BoxPreview()
    v.resize(900, 700)
    v._auto = False
    v.yaw, v.pitch = 0.55, 0.42
    v.set_model(m)
    v.setArt(art)
    v.set_fold(0.0)
    v.repaint()
    p = os.path.join(OUT, '_uvdir_%s_flat_%s.png' % (KIND, stamp))
    print('save', v.grab().save(p), p)

    v.set_fold(1.0)
    v.repaint()
    p2 = os.path.join(OUT, '_uvdir_%s_full_%s.png' % (KIND, stamp))
    print('save', v.grab().save(p2), p2)


main()
