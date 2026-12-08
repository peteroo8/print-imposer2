"""数值化验证源码浏览页：版式几何 + 语法着色 + 搜索（不依赖截图）。"""
import json
import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu --no-sandbox')

from PySide6.QtCore import QTimer, QUrl                    # noqa: E402
from PySide6.QtWidgets import QApplication                # noqa: E402
from PySide6.QtWebEngineWidgets import QWebEngineView     # noqa: E402

HTML = r'D:\工作台\_源码浏览\源码浏览.html'
app = QApplication(sys.argv)
view = QWebEngineView()
view.resize(1440, 900)
view.load(QUrl.fromLocalFile(HTML))


JS_LAYOUT = r"""
(() => {
  const r = s => { const e = document.querySelector(s); if(!e) return null;
                   const b = e.getBoundingClientRect();
                   return [+b.x.toFixed(1), +b.y.toFixed(1),
                           +b.width.toFixed(1), +b.height.toFixed(1)]; };
  return JSON.stringify({
    aside: r('aside'), tree: r('#tree'), scroller: r('#scroller'),
    gutter: r('#gutter'), code: r('#code'), q: r('#q'),
    items: document.querySelectorAll('.item').length,
    groups: document.querySelectorAll('.grp').length,
    hiddenItems: [...document.querySelectorAll('.item')]
                  .filter(e => e.getBoundingClientRect().width === 0).length,
    overflowX: document.documentElement.scrollWidth > window.innerWidth,
    kw: document.querySelectorAll('#code span.k').length,
    str: document.querySelectorAll('#code span.s').length,
    com: document.querySelectorAll('#code span.c').length,
    firstLine: (() => {
      const g = document.getElementById('gutter');
      const c = document.getElementById('code');
      const gr = g.getBoundingClientRect(), cr = c.getBoundingClientRect();
      return [+(gr.top + parseFloat(getComputedStyle(g).paddingTop)).toFixed(1),
              +(cr.top + parseFloat(getComputedStyle(c).paddingTop)).toFixed(1)];
    })()
  });
})()
"""

JS_SEARCH = r"""
(() => {
  try {
    const q = document.getElementById('q');
    q.value = 'placed_segments';
    q.dispatchEvent(new Event('input', {bubbles: true}));
    return JSON.stringify({
      hits: document.querySelectorAll('#hits .hit').length,
      boxClass: document.getElementById('hits').className,
      first: (document.querySelector('#hits .hit') || {}).innerText || '',
      shownItems: [...document.querySelectorAll('.item')]
                  .filter(e => e.style.display !== 'none').length
    });
  } catch (e) { return 'ERR ' + e.message; }
})()
"""

JS_CLICK_HIT = r"""
(() => {
  const h = document.querySelector('#hits .hit');
  if(!h) return 'no hit';
  h.click();
  return JSON.stringify({path: document.getElementById('path').innerText,
                         scrollTop: +document.getElementById('scroller').scrollTop.toFixed(0)});
})()
"""


def ask(js, then):
    view.page().runJavaScript(js, then)


def step1():
    ask(JS_LAYOUT, lambda s: (print('LAYOUT', s), step2()))


def step2():
    ask(JS_SEARCH, lambda s: (print('SEARCH', s), QTimer.singleShot(300, step3)))


def step3():
    ask(JS_CLICK_HIT, lambda s: (print('CLICK', s), app.quit()))


QTimer.singleShot(1600, step1)
app.exec()
