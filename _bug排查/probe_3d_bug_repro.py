"""复现用户报的 3D 预览 bug：桃酥12.1(2).pdf + 飞机盒 120×80×60。

输出：100% 折叠、0% 平摊各一张，另加一张「整页彩稿+刀线」对照。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication

from core.clientdoc import ClientDoc, FIT_STRETCH, FIT_COVER
from ui.preview3d import BoxPreview, build_model

OUT = 'D:/工作台/_源码浏览'
PDF = sys.argv[1] if len(sys.argv) > 1 else 'D:/印刷制版工作台_完整包/桃酥12.1(2).pdf'
KIND = sys.argv[2] if len(sys.argv) > 2 else 'mailer'
L, W, H = 120.0, 80.0, 60.0


def main():
    app = QApplication([])          # noqa: F841
    stamp = time.strftime('%H%M%S')

    d = ClientDoc()
    ok, msg = d.open(PDF)
    print('open:', ok, msg)
    if not ok:
        return
    d.use_kind(KIND, L, W, H)
    die = d.die_for_view()
    print('die:', die.name if die else None, 'segments',
          len(die.segments) if die else 0, 'bounds', die.bounds if die else None)
    print('region:', d.region, d.region_label())
    art = d.art_for(die)
    print('art:', art, 'x/y/w/h', (art.x, art.y, art.w, art.h) if art else None)

    m = build_model(KIND, L, W, H)
    print('model: exact=%s parts=%s faces=%d panels=%s why=%r dropped=%r' % (
        m['exact'], m.get('parts'), len(m['faces']),
        len(m['panels']) if m['panels'] else None,
        m.get('why'), m.get('dropped')))

    v = BoxPreview()
    v.resize(900, 700)
    v._auto = False
    v.yaw, v.pitch = 0.55, 0.42
    v.set_model(m)
    v.setArt(art)
    for ratio, tag in ((1.0, 'full'), (0.0, 'flat')):
        v.set_fold(ratio)
        v.repaint()
        p = os.path.join(OUT, '_bug_%s_%s_%s.png' % (KIND, tag, stamp))
        print('save', tag, v.grab().save(p), p)

    # 对照：整页彩稿 + 刀线（客户稿页右侧小图的那套画法）
    die2 = d.die
    print('客户 dao 刀线段数:', len(die2.segments) if die2 else 0)


main()
