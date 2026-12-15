# -*- coding: utf-8 -*-
"""刀线自动识别 + 折叠朝向 的回归自检。

两件事必须钉住：
1. 客户稿把刀线画成普通描边（没有 dao 专色层）时，要能认出来，几何不能偏；
2. 折起来的盒子法向必须朝外——朝里的话渲染会把外表面当内壁，看着像个敞口托盘
   （12-08 用户报的「折叠逻辑不对」）。
"""
import os
import sys
import math

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])   # noqa: F841

from core import die_extract
from core.clientdoc import ClientDoc
from core.dieline import KIND_LIST
from ui.preview3d import (build_model, build_model_from_dieline, BoxPreview,
                          _signed_volume, _face_normal, _inside_2d,
                          _glued_flags, _plane_of, _dot)

PDF = r'D:\印刷制版工作台\桃酥12.1(2).pdf'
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

        # 12-10 用户报的「刀版线就识别错了」：两个侧面板四周的折线（K 黑）是画在
        # 纸面内部的两条闭合环，旧版把「闭合环」一律当开窗/版面框丢掉，结果侧面板
        # 之间一条折线都没有，全靠后面按几何硬补。
        for x in (354.8, 515.2, 815.1, 975.5):
            hit = [s for s in d.segments if s.kind == 'crease'
                   and abs(s.x1 - x) < 1.0 and abs(s.x2 - x) < 1.0
                   and min(s.y1, s.y2) < 200.0 and max(s.y1, s.y2) > 320.0]
            check(bool(hit), '侧面板竖折线 x≈%g 应被识别为压痕' % x)

        from core import diecomplete, fold3d
        segs, _added2 = diecomplete.complete(d.segments)
        pan = fold3d.build_panels(segs)
        faces, _lines, _order = fold3d.fold(pan, 90.0, with_index=True)
        if faces:
            xs = [q[0] for f in faces for q in f]
            ys = [q[1] for f in faces for q in f]
            zs = [q[2] for f in faces for q in f]
            box = sorted((max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)))
            check(all(abs(a - b) < 2.0 for a, b in zip(box, (158.0, 160.0, 300.0))),
                  '折出来应是 300×160×158 的盒子，实际 %s' % (box,))
        else:
            check(False, '补完压痕后应能折出立体')

    doc = ClientDoc()
    doc.open(PDF)
    check(doc.die is not None and doc.die_source == 'vector',
          '客户稿页应自动接上识别出的刀线（实际 %s）' % doc.die_source)
    probe = doc.fold_probe()
    # 12-09 改：这份稿面板之间的折线没画，但压痕位置是齐的——软件按它自己已有的
    # 压痕补齐后必须折得起来，3D 才和彩稿对得上（原来判成不可折，只能套盒型库，
    # 面板位置和彩稿差几厘米，贴图串面）。
    check(probe['ok'] is True, '补完压痕后这份稿应该折得起来（实际：%s）' % probe['why'])
    check(probe['added'] >= 4, '应补出若干段压痕，实际 %d 段' % probe['added'])
    check(doc.own_fold is True, '3D 应按彩稿自己的刀版折')
    model = build_model_from_dieline(doc.own_die())
    check(model.get('exact') is True, '客户刀版应建成真折叠模型')
    check(len(model.get('faces') or []) == 15 and model.get('glue_flaps') == 1,
          '成型模型应保留 15 块面板且只吸附 1 片粘口（实际面数 %s，粘口 %s）'
          % (len(model.get('faces') or []), model.get('glue_flaps')))
    pan = model.get('panels')
    glue = []
    if pan is not None:
        for i, poly in enumerate(pan.polys):
            xs = [q[0] for q in poly]
            ys = [q[1] for q in poly]
            if max(xs) < 60 and min(ys) < 200 and max(ys) > 320 and 3000 < pan.area[i] < 4000:
                glue.append(i)
    check(len(glue) == 1, '应找到左侧那片独立粘口，实际 %s' % glue)
    comps = fold3d.components(pan) if pan is not None else []
    check(bool(glue) and any(glue[0] in c and len(c) >= 10 for c in comps),
          '粘口应接入主纸件，不能被当成不足 5%% 的废料丢掉')
    if glue and any(glue[0] in c for c in comps):
        faces, _lines, order = fold3d.fold(pan, 90.0, with_index=True)
        kg = order.index(glue[0])
        nb = [j for (_a, _b), i, j in pan.creases if i == glue[0]]
        nb += [i for (_a, _b), i, j in pan.creases if j == glue[0]]
        check(bool(nb), '粘口应有一条与盒身相连的折线')
        if nb:
            kn = order.index(nb[0])
            ng, nn = _face_normal(faces[kg]), _face_normal(faces[kn])
            cg = tuple(sum(p[k] for p in faces[kg]) / len(faces[kg]) for k in range(3))
            dot = abs(sum(ng[k] * nn[k] for k in range(3)))
            check(dot > 0.999 and _inside_2d(cg, faces[kn], nn),
                  '粘口应沿接边折 180° 贴到盒身面板内侧')
    if pan is not None:
        w = BoxPreview()
        w._timer.stop()
        w.set_model(model)
        glued = _glued_flags(w._faces)
        pairs = []
        for i, flag in enumerate(glued):
            if not flag:
                continue
            ni, di = _plane_of(w._faces[i][0])
            ci = tuple(sum(p[k] for p in w._faces[i][0]) / len(w._faces[i][0])
                       for k in range(3))
            for j in range(len(w._faces)):
                if i == j or glued[j]:
                    continue
                nj, dj = _plane_of(w._faces[j][0])
                if abs(abs(_dot(ni, nj)) - 1.0) > 0.004 or abs(abs(di) - abs(dj)) > 0.3:
                    continue
                if _inside_2d(ci, w._faces[j][0], nj):
                    pairs.append((i, j))
                    break
        inversions = []
        for pitch in (-60, 0, 18, 60):
            w.pitch = math.radians(pitch)
            for deg in range(0, 360, 15):
                w.yaw = math.radians(deg)
                pos = {v: k for k, v in enumerate(w.layout()['order'])}
                inversions.extend((pitch, deg, i, j) for i, j in pairs if pos[i] > pos[j])
        check(bool(pairs) and not inversions,
              '旋转时共面粘口必须始终画在墙板之前，实际反转 %d 次（样例 %s）'
              % (len(inversions), inversions[:3]))
    added = doc.added_die()
    check(added is not None and all(s.kind == 'crease' for s in added.segments),
          '补出来的线应全是压痕')
    # 图案与刀版是同一套坐标，贴图必须 1:1（不裁不缩）
    art = doc.art_for(doc.own_die())
    check(art is not None and art is doc.art,
          '按彩稿自己的刀版折时，图案应直接用整页稿（同一坐标系）')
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
