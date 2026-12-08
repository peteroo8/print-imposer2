# -*- coding: utf-8 -*-
"""离屏渲染各页截图，供 UI 改版前后目检（仅开发用，不进交付包）。

用法：QT_QPA_PLATFORM=offscreen python tools/ui_preview/render.py <输出前缀> [页名,...] [--collapse]
示例：QT_QPA_PLATFORM=offscreen python tools/ui_preview/render.py D:/工作台/_界面预览/新版 home,plate --collapse
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, ROOT)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QFontDatabase, QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
# 离屏平台不带系统中文字体：显式加载微软雅黑，否则截图里中文全是方框
loaded = []
for f in ('msyh.ttc', 'msyhbd.ttc', 'segoeui.ttf', 'segoeuib.ttf'):
    fp = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', f)
    if os.path.exists(fp):
        QFontDatabase.addApplicationFont(fp)
        loaded.append(f)
from ui import theme  # noqa: E402
theme.apply(app)

from main import Workbench  # noqa: E402

prefix = sys.argv[1]
pages = sys.argv[2].split(',') if len(sys.argv) > 2 else ['plate', 'impose', 'quote', 'ai']

w = Workbench()
w.resize(1320, 820)
w.show()
app.processEvents()
out_dir = os.path.dirname(prefix)
for key in pages:
    if not hasattr(w, 'show_page'):
        break
    w.show_page(key)
    app.processEvents()
    path = '%s_%s.png' % (prefix, key)
    w.grab().save(path)
    print('saved', path)

if '--collapse' in sys.argv:
    w.toggle_nav(True)
    app.processEvents()
    path = '%s_collapsed.png' % prefix
    w.grab().save(path)
    print('saved', path)

print('fonts loaded:', loaded, '| family sample:', QFont('Microsoft YaHei').family())
