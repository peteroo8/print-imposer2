# -*- coding: utf-8 -*-
"""盒型折叠几何回归：折出来的三维尺寸必须等于标称尺寸。

为什么需要这条：原来的 27 项自检里，没有任何一项校验「折出来的盒子有多大」。
于是托盘盒 200×140×80 折成 200×261×80 也能全绿——直到有人用眼睛看出来。

这条断言直接绕过 build_model 的近似体回退（exact=False 时 faces 会被换成按
L×W×H 画的方盒子，用它量尺寸等于自己验自己），走
box() → build_panels() → components() → fold() → orient_out() → 主件 bbox。

判据：
  1. 主件包围盒（三维排序后）与标称 (L,W,H)（排序后）每维偏差 ≤ TOL
  2. orient_out 后体积 > 0（法向朝外；平面件豁免，它本来就没有体积）
  3. 被折叠丢弃的面板面积 ≤ 5%（丢的是小翼可以，丢大面不行）

已知缺陷进 KNOWN_BAD 名单，带原因。名单内仍失败 → xfail（不算回归）；
名单内意外通过 → XPASS（提示可以摘掉豁免）；名单外失败 → FAIL。
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication

app = QApplication([])

from core import fold3d
from core.dieline import KIND_NAMES, box
from ui import preview3d

TOL = 3.0
SIZE = (200.0, 140.0, 80.0)      # 生成刀版用
WANT = SIZE                       # 期望折出来的尺寸（反例里单独改它）

# 这几类盒型的盒高不是参数 H：壁高被特意降低（展示架前壁矮、蛋糕盒底深盖浅、
# 汉堡盒是对折的 clamshell，合盖高度=下盒高 base_h=0.5H）。
# 期望值显式写死，不复用生产里那段「wall_h 低于 H 就改判据」的逻辑——否则生产
# 判据哪天被改坏，自检会跟着一起错，等于没有守门人。
# 注意：数值绑定 SIZE=(200,140,80)。改 SIZE 会让这里变红，属于预期，届时同步更新。
WANT_H = {
    'shelf':   48.0,     # wall_h = 0.6H
    'cakebox': 49.6,     # wall_h = 0.62H
    'burger':  40.0,     # 对折盒：合盖高 = base_h = 0.5H（盖只降下来罩住，不叠高）
}

# 书型盒的展开图是「外糊面」——一张包面纸，不是盒子：200 封面 + 8 书脊 + 200 封面，
# 四边 12 包边包灰板。参数 H 在 _book 里根本没被用到，所以不能拿 80 去比。
# 判据：封面两维必须是 L×W，厚度落在一本书该有的范围里（书脊 8 + 包边 12 → ≤22）。
THIN = {'book': (200.0, 140.0, 22.0)}

# ── 反例验证：断言必须真的会红，否则它只是个摆设 ──────────────────
# SELFTEST_NEG=1  把正常盒型 mailer 谎报成已知缺陷 → 期望报 XPASS
# SELFTEST_NEG=2  把 tray 从名单里摘掉（它确实是坏的）→ 期望报 FAIL
# SELFTEST_NEG=3  把标称高度改成 60（所有盒型都不对）→ 期望大面积 FAIL
NEG = os.environ.get('SELFTEST_NEG', '')

# 2026-12-14 修完 6 项后，这份名单应该是空的。留空字典而不是删掉它：
# 名单机制本身要一直可用，以后发现新的「暂时修不动」的盒型照样往里记（必须带原因）。
#
# 已修并移出的 6 项（每个都有对应用例守着，见 commit 记录与工作日志）：
#   crashlock  压痕端点差 0.75mm 没接到墙角 → 墙与锁底翼并成一块 200×185 刚性板
#              修法：fold3d._close_crease_gaps 沿压痕方向把端点补到 ≤1.5mm 的近邻点
#   sleeve     端部半圆「拇指缺口」画成外凸 8mm 舌片且无压痕 → 壁高 80 变 96
#              修法：_end 的 notch 弧线改成向内凹（切掉材料）
#   book       书脊两侧的包边条画成一整条 408 连通 → 折叠树绕过书脊压痕、整张摊平
#              修法：_book 在书脊缝处补两刀（它自己的注释就写着「需在书脊缝处断开」）
#   burger     合盖高 = base_h = 0.5H（clamshell 语义），不是 H —— 判据错，非折叠错
#   fries      锥台单片面靠卷合成型，刚性折叠折不出曲面 → 声明 curved，走锥台近似体
#   insert     两片开槽卡纸、一条压痕都没有 → 声明 flat_part，走十字插接近似体
KNOWN_BAD = {}

# 声明「不真折、必须走近似体」的盒型。断言方向反过来——最终必须真的落到近似体
# （exact=False），哪天有人让它们真折了，这里会报 XPASS 提示把声明摘掉。
# 两类原因不能混：
#   不可真折 —— 刚性折叠表达不出这种成型方式（弧形压痕靠捏合）；
#   多件     —— 展开图上本来就是并排两张纸（天地盖底盘+盖盘、抽屉套筒+内盘），
#               真折只能得到「两件各自立起、相隔几百毫米」，那是图纸不是成品。
NO_FOLD = {
    'pillow':  '弧形压痕靠捏合成型，刚性折叠表达不出弧度',
    'lidbase': '两件（底盘 + 盖盘），成品要看扣合后的样子',
    'drawer':  '两件（套筒 + 内盘），成品要看插合后的样子',
    'fries':   '锥台单片面靠卷合成型，口/底尺寸是卷起来的周长，不是直边',
    'insert':  '两片开槽卡纸十字插接，一条压痕都没有，折不出立体',
}

if NEG == '1':
    KNOWN_BAD['mailer'] = '反例：故意把正常盒型谎报成已知缺陷，断言应报 XPASS'
elif NEG == '2':
    # 反例：把「3D 侧补角部肩线」这一步关掉，托盘族必须立刻折错。
    # 验的是修复机制真的在起作用，不是名单里少了一条。
    preview3d._fold_segments = lambda g: g.segments
elif NEG == '3':
    WANT = (200.0, 140.0, 60.0)       # 只改期望、不改进刀参数 → 应大面积 FAIL
elif NEG == '4':
    # 反例：关掉「压痕端点补缝」，自动锁底盒必须立刻折错（墙与锁底翼重新粘成一块）。
    # 这是 crashlock 那条修复的机制验证。
    fold3d._close_crease_gaps = lambda segs, tol=1.5: (list(segs), 0)
elif NEG == '5':
    # 反例：把书型盒的厚度上限压到 0.5mm（等于要求它是一张纸），必须 FAIL。
    THIN['book'] = (200.0, 140.0, 0.5)


def bbox_of(polys):
    pts = [q for p in polys for q in p]
    if not pts:
        return (0.0, 0.0, 0.0)
    xs = [q[0] for q in pts]
    ys = [q[1] for q in pts]
    zs = [q[2] for q in pts]
    return (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))


def vol_of(polys):
    v = 0.0
    for p in polys:
        for i in range(1, len(p) - 1):
            a, b, c = p[0], p[i], p[i + 1]
            cr = (b[1] * c[2] - b[2] * c[1],
                  b[2] * c[0] - b[0] * c[2],
                  b[0] * c[1] - b[1] * c[0])
            v += (a[0] * cr[0] + a[1] * cr[1] + a[2] * cr[2]) / 6.0
    return v


def measure(kind, L, W, H):
    """返回 (主件bbox, 体积, 主件最小维度, 丢弃面积占比, 面板数, 出face数)。"""
    g = box(kind, L, W, H)
    # 与生产同源：盘类补角部肩线这一步必须走 preview3d 的实现，
    # 否则这里测的是「没补线的那张图」，修好了也会被判错。
    segments, _glue = fold3d.attach_glue_flaps(preview3d._fold_segments(g))
    panels = fold3d.build_panels(segments)
    panels.stand = float(H)
    comps = fold3d.components(panels)
    faces, _h, order = fold3d.fold(panels, 90.0, with_index=True)
    if preview3d._upside_down(panels):
        faces = preview3d._flip_faces(faces)
    shown, _rev = preview3d.orient_out([(list(f), i) for f, i in zip(faces, order)])
    if not comps:
        raise RuntimeError('切不出任何纸件（%d 块面板）' % len(panels))
    total = sum(panels.area) or 1.0
    parts = []
    for grp in comps:
        gs = set(grp)
        polys = [p for p, i in shown if i in gs]
        parts.append((sum(panels.area[i] for i in grp), polys))
    parts.sort(key=lambda t: -t[0])
    _area, polys = parts[0]
    kept = sum(a for a, _p in parts)
    return (bbox_of(polys), vol_of(polys), min(bbox_of(polys)),
            1.0 - kept / total, len(panels), len(shown))


fails = []
xfails = []
xpass = []
nofold = []
nofold_bad = []
n_ok = 0

for kind in sorted(KIND_NAMES):
    name = KIND_NAMES[kind]
    if kind in NO_FOLD:
        # 声明走近似体的盒型：要求反过来——最终必须真的落到 exact=False。
        # 若哪天有人给它做出了真折叠，这里会报 XPASS，提示把声明摘掉。
        try:
            m = preview3d.build_model(kind, SIZE[0], SIZE[1], SIZE[2])
        except Exception as e:
            nofold_bad.append((kind, name, 'build_model 出错：%s' % e))
            continue
        if m.get('exact'):
            xpass.append((kind, name))
        elif not m.get('faces'):
            nofold_bad.append((kind, name, '声明走近似体，但近似体也没画出来'))
        else:
            nofold.append((kind, name, '%s；3D 现给：%s'
                           % (NO_FOLD[kind], m.get('why') or '')))
        continue

    try:
        bb, v, thin, lost, np_, nf = measure(kind, *SIZE)
    except Exception as e:
        fails.append((kind, name, '测不出来：%s: %s' % (type(e).__name__, e), False))
        continue

    dims = sorted(bb)
    flat = thin < 5.0
    bad = []
    if kind in THIN:
        # 包面纸/薄片类：看封面两维 + 厚度上限，不拿第三维去对标称 H
        face_l, face_w, tmax = THIN[kind]
        big2 = sorted(bb, reverse=True)[:2]
        err = max(abs(big2[0] - max(face_l, face_w)), abs(big2[1] - min(face_l, face_w)))
        if err > TOL:
            bad.append('封面 %.1fx%.1f，应为 %.1fx%.1f（差 %.1f）'
                       % (big2[0], big2[1], max(face_l, face_w), min(face_l, face_w), err))
        if min(bb) > tmax:
            bad.append('厚度 %.1fmm 超过上限 %g（当成盒子而不是包面纸了）'
                       % (min(bb), tmax))
    else:
        want = sorted((WANT[0], WANT[1], WANT_H.get(kind, WANT[2])))
        err = max(abs(a - b) for a, b in zip(dims, want))
        if err > TOL:
            bad.append('折后 %gx%gx%g，应为 %gx%gx%g（差 %.1f）'
                       % (bb[0], bb[1], bb[2], want[2], want[1], want[0], err))
    if v <= 0 and not flat:
        bad.append('体积 %.0f ≤ 0，法向朝内' % v)
    if not flat and lost > 0.05:
        bad.append('丢了 %.0f%% 纸面' % (lost * 100))

    if bad:
        msg = '；'.join(bad)
        if kind in KNOWN_BAD:
            xfails.append((kind, name, msg))
        else:
            fails.append((kind, name, msg, True))
    else:
        n_ok += 1
        if kind in KNOWN_BAD:
            xpass.append((kind, name))

for kind, name, msg in xfails:
    print('[xfail] %-12s %-9s %s' % (kind, name, msg))
    print('        已知原因：%s' % KNOWN_BAD[kind])
for kind, name, why in nofold:
    print('[n/a  ] %-12s %-9s 已声明不可真折，走近似体（%s）' % (kind, name, why))
for kind, name, why in nofold_bad:
    print('[FAIL ] %-12s %-9s %s' % (kind, name, why))
for kind, name in xpass:
    print('[XPASS] %-12s %-9s 现在能列出来/能折了，检查后可从名单里摘掉'
          % (kind, name))
for kind, name, msg, _ in fails:
    print('[FAIL ] %-12s %-9s %s' % (kind, name, msg))

print()
print('通过 %d · 已知缺陷 %d · 不可真折 %d · 意外通过 %d · 失败 %d（共 %d）'
      % (n_ok - len(xpass), len(xfails), len(nofold), len(xpass),
         len(fails) + len(nofold_bad), len(KIND_NAMES)))

if NEG:
    # 反例：断言必须在「故意造出来的错」面前变红，否则它测不出任何东西。
    # 这一支要在正常退出判定之前，否则 sys.exit(1) 会抢先结束，反例永远报不出结论。
    if NEG == '1':
        good = any(k == 'mailer' for k, _n in xpass)
        print('[NEG-1] %s 谎报 mailer 为已知缺陷 → %s'
              % ('PASS' if good else 'FAIL', '捕捉到 XPASS' if good else '没捕捉到'))
        sys.exit(0 if good else 1)
    if NEG == '2':
        good = any(k == 'tray' for k, _n, _m, _f in fails)
        print('[NEG-2] %s 摘掉 tray 的豁免 → %s'
              % ('PASS' if good else 'FAIL', '捕捉到 FAIL' if good else '仍放行'))
        sys.exit(0 if good else 1)
    if NEG == '3':
        good = len(fails) >= 5
        print('[NEG-3] %s 标称高度改错 → %d 个盒型报错（要求 ≥5）'
              % ('PASS' if good else 'FAIL', len(fails)))
        sys.exit(0 if good else 1)
    if NEG == '4':
        good = any(k == 'crashlock' for k, _n, _m, _f in fails)
        print('[NEG-4] %s 关掉压痕端点补缝 → %s'
              % ('PASS' if good else 'FAIL',
                 '自动锁底盒立刻折错' if good else '照样放行，补缝没起作用'))
        sys.exit(0 if good else 1)
    if NEG == '5':
        good = any(k == 'book' for k, _n, _m, _f in fails)
        print('[NEG-5] %s 书型盒厚度上限压到 0.5mm → %s'
              % ('PASS' if good else 'FAIL',
                 '厚度断言会红' if good else '厚度断言抓不到'))
        sys.exit(0 if good else 1)

if fails or nofold_bad:
    print('\n[FAIL] 盒型折叠几何回归：%d 个未经登记的盒型折错了，'
          '%d 个「不可真折」声明没兑现' % (len(fails), len(nofold_bad)))
    sys.exit(1)
print('[PASS] 盒型折叠几何回归：%d 个盒型折后尺寸命中标称（±%gmm），'
      '%d 个在已知缺陷名单内，%d 个已声明不可真折'
      % (n_ok - len(xpass), TOL, len(xfails), len(nofold)))
sys.exit(0)
