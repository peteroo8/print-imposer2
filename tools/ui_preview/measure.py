# -*- coding: utf-8 -*-
"""量制版页各滚动面板：内容最小宽度 vs 可视区宽度（仅开发用，不进交付包）。

用法：QT_QPA_PLATFORM=offscreen python tools/ui_preview/measure.py [窗口宽] [窗口高]
「content min」大于「viewport」宽度就说明面板内容被裁。
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, ROOT)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QScrollArea, QSplitter, QWidget  # noqa: E402
from PySide6.QtGui import QFontDatabase  # noqa: E402

app = QApplication.instance() or QApplication([])
for f in ('msyh.ttc', 'msyhbd.ttc'):
    fp = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', f)
    if os.path.exists(fp):
        QFontDatabase.addApplicationFont(fp)

from ui import theme  # noqa: E402
theme.apply(app)
from main import Workbench  # noqa: E402

W = int(sys.argv[1]) if len(sys.argv) > 1 else 1360
H = int(sys.argv[2]) if len(sys.argv) > 2 else 840

w = Workbench()
w.resize(W, H)
w.show()
w.show_page('plate')
app.processEvents()

sp = w.plate.findChild(QSplitter)
print('window %dx%d | splitter total %d | sizes %s' % (W, H, sum(sp.sizes()), sp.sizes()))


def name_of(wid):
    n = type(wid).__name__
    if hasattr(wid, 'title') and wid.title():
        n += ':' + wid.title()[:12]
    elif hasattr(wid, 'text') and wid.text():
        n += ':' + wid.text()[:12]
    elif hasattr(wid, 'objectName') and wid.objectName():
        n += '#' + wid.objectName()
    return n


for sa in w.plate.findChildren(QScrollArea):
    content, vp = sa.widget(), sa.viewport()
    print('--- scroll area: viewport %dx%d | content %dx%d | content min %dx%d | hint %dx%d'
          % (vp.width(), vp.height(), content.width(), content.height(),
             content.minimumSizeHint().width(), content.minimumSizeHint().height(),
             content.sizeHint().width(), content.sizeHint().height()))
    lay = content.layout()
    rows = []
    for i in range(lay.count()):
        it = lay.itemAt(i)
        wid = it.widget()
        if wid is None:
            rows.append((it.minimumSize().width(), '[layout item]'))
            continue
        rows.append((wid.minimumSizeHint().width(), name_of(wid)))
    for mw, n in sorted(rows, reverse=True)[:6]:
        print('   min-width %4d  %s' % (mw, n))
