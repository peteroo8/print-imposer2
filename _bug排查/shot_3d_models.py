# -*- coding: utf-8 -*-
"""把 BoxPreview 渲染成 PNG，用来目视核对 3D 模型（开发用）。

用法：python _bug排查/shot_3d_models.py [盒型key ...]
不给参数就出几个有代表性的：tube 正常真折叠 / drawer 多件退回近似 /
cupholder 多件真折叠 / window 有窗口。
"""
import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication
from ui.preview3d import BoxPreview, build_model

OUT_DIR = os.path.join('D:/工作台/_源码浏览')

keys = sys.argv[1:] or ['tube', 'drawer', 'cupholder', 'window', 'lidbase', 'gable']

app = QApplication([])
os.makedirs(OUT_DIR, exist_ok=True)
for k in keys:
    m = build_model(k, 120, 80, 50)
    v = BoxPreview()
    v.resize(640, 480)
    v._auto = False
    v.set_model(m)
    v.set_fold(1.0)
    v.show()
    for _ in range(6):
        app.processEvents()
    img = v.grab()
    p = os.path.join(OUT_DIR, '_m3d_%s.png' % k)
    ok = not img.isNull() and img.width() > 100
    if ok:
        img.save(p)
    print('%-10s exact=%-5s parts=%d 面=%2d %s' % (
        k, m['exact'], m.get('parts', 1), len(m['faces']),
        ('-> ' + p) if ok else 'GRAB FAIL %dx%d' % (img.width(), img.height())))
    v.close()
