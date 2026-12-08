# -*- coding: utf-8 -*-
"""刀线自动识别 + 折叠朝向 的回归自检。

两件事必须钉住：
1. 客户稿把刀线画成普通描边（没有 dao 专色层）时，要能认出来，几何不能偏；
2. 折起来的盒子法向必须朝外——朝里的话渲染会把外表面当内壁，看着像个敞口托盘
   （12-08 用户报的「折叠逻辑不对」）。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])   # noqa: F841

from core import die_extract
from core.clientdoc import ClientDoc
from core.dieline import KIND_LIST
from ui.preview3d import build_model, _signed_volume

PDF = r'D:\印刷制版工作台_完整包\桃酥12.1(2).pdf'
ok, bad = 0, []


def check(cond, msg):
    global ok
    if cond:
        ok += 1
    else:
        bad.append(msg)


# ── 1. 描边刀线识别 ───────────────────────────────────
if os.path.exists(PDF):
    r = die_extract.extract(PDF)
    check(r['ok'], '桃酥稿应能识别出刀线（实际：%s）' % r.get('why'))
    d = r.get('die')
    if d:
        n_cut = sum(1 for s in d.segments if s.kind == 'cut')
        check(r['source'] == 'vector', '这一页的刀线是画在图案上的描边，应走矢量路（实际 %s）'
              % r['source'])
        check(len(d.segments) >= 60, '刀线段数太少：%d' % len(d.segments))
        check(n_cut >= 40, '刀线段数太少：%d' % n_cut)
        bx, by, bw, bh = d.bounds
        # 稿件的成品范围约 945×418mm（按有墨轮廓量出来的）
        check(abs(bw - 945) < 8 and abs(bh - 418) < 8,
              '识别出的刀线范围不对：%g×%g' % (bw, bh))
        check(bx > 20 and by > 15, '刀线 bbox 原点不对：(%g,%g)' % (bx, by))

    doc = ClientDoc()
    doc.open(PDF)
    check(doc.die is not None and doc.die_source == 'vector',
          '客户稿页应自动接上识别出的刀线（实际 %s）' % doc.die_source)
    probe = doc.fold_probe()
    check(probe['ok'] is False, '这份稿只有外轮廓 + 少量压痕，不该判成可折')
    check('压痕' in probe['why'] or '纸' in probe['why'], '应说明折不起来的原因：%s' % probe['why'])
    # 图案与刀版是同一套坐标，平摊贴图必须 1:1
    art = doc.art_for(doc.die)
    check(art is not None and abs(art.x - doc.art.x) < 0.01,
          '没有套盒型时图案应取整页（和刀版同一坐标系）')
else:
    print('[SKIP] 没有测试稿 %s' % PDF)

# ── 2. 折起来的盒子法向必须朝外 ───────────────────────
neg = []
for k in KIND_LIST:
    try:
        m = build_model(k, 200, 140, 80)
    except Exception as e:
        bad.append('盒型 %s 建模型出错：%s' % (k, e))
        continue
    if not m.get('exact'):
        continue                       # 近似体本来就是正着拼的
    if _signed_volume(m['faces']) <= 0:
        neg.append(k)
check(not neg, '这些盒型折出来是「里朝外」（法向朝内）：%s' % ', '.join(neg))

# ── 3. 空白页不该硬编出刀线 ───────────────────────────
try:
    from core import pdfart
    from PIL import Image
    blank = pdfart.Art(Image.new('RGB', (400, 300), (255, 255, 255)),
                       0, 0, 100.0, 75.0, 4.0, 100, 0, 'blank')
    r2 = die_extract.extract('', page=0, art=blank)
    check(r2['ok'] is False and r2['why'], '空白页应如实说找不到刀线')
except Exception as e:
    bad.append('空白页用例异常：%s' % e)

print('刀线识别与折叠朝向：%d 项通过' % ok)
if bad:
    print('失败 %d 项：' % len(bad))
    for b in bad:
        print('  - ' + b)
    sys.exit(1)
print('[PASS] 刀线自动识别 + 折叠法向朝向自检全部通过')
