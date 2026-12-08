# -*- coding: utf-8 -*-
"""对 HTML 截图做一次目视检查（开发用）。

坑：QtWebEngine 不 show() 时 grab() 得到空白、rect 为 0，所以离屏也要 show。
"""
import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--no-sandbox --disable-gpu')

from PySide6.QtCore import QTimer, QUrl, QSize
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineWidgets import QWebEngineView

URL = sys.argv[1] if len(sys.argv) > 1 else 'D:/工作台/_源码浏览/3D预览源码.html'
OUT = sys.argv[2] if len(sys.argv) > 2 else 'D:/工作台/_源码浏览/_shot.png'
SCROLL = int(sys.argv[3]) if len(sys.argv) > 3 else 0

app = QApplication([])
v = QWebEngineView()
v.resize(QSize(1440, 940))
v.show()

state = {'n': 0}


def shoot():
    state['n'] += 1
    if state['n'] == 1 and SCROLL:
        v.page().runJavaScript('document.getElementById("f0-L%d").scrollIntoView({block:"center"});' % SCROLL)
        QTimer.singleShot(700, shoot)
        return
    if state['n'] < 3:
        QTimer.singleShot(700, shoot)
        return
    img = v.grab()
    ok = not img.isNull() and img.width() > 100
    if ok:
        img.save(OUT)
        print('saved %s  %dx%d' % (OUT, img.width(), img.height()))
    else:
        print('FAIL grab %dx%d' % (img.width(), img.height()))
    app.quit()


v.loadFinished.connect(lambda ok: QTimer.singleShot(1200, shoot))
v.load(QUrl.fromLocalFile(URL))
QTimer.singleShot(15000, app.quit)
sys.exit(app.exec())
