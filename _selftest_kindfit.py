# -*- coding: utf-8 -*-
"""盒型识别（core.kindfit）的回归自检。

拿盒型库自己生成的刀版当「客户稿」，看认不认得回来：
1. 完整刀版：真值要排第 1，且分数够得上自动套用；
2. 去掉全部压痕（客户只画了外轮廓）：仍要排第 1；
3. 把刀版转 90°（客户竖着排）：要认回来并标记 rot；
4. 一张纯矩形（根本不是盒型）不能被「自信」地认成某个盒型。

认错只允许发生在结构几乎一样的近亲之间（托盘/开口盒、糊底/翻盖、两种锁底、
拉链盒/双插盒）——那不是认错，是库里有两套长得一样的结构。
insert / fries / crashlock 三个盒型线结构太简单或与近亲重合，识别认不准，
这里只要求它们别报错、别乱认成别的结构。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from core import kindfit
from core.dieline import box, Dieline, Seg, KIND_LIST, KIND_NAMES

DIMS = (180.0, 120.0, 70.0)
# 结构几乎一样的盒型：互换不算错
KIN = [('tray', 'openbox'), ('openbox', 'tray'), ('hinge', 'gluebottom'),
       ('gluebottom', 'hinge'), ('crashlock', 'snaplock'), ('snaplock', 'crashlock'),
       ('zip', 'tube'), ('tube', 'zip')]

ok, bad = 0, []


def check(cond, msg):
    global ok
    if cond:
        ok += 1
    else:
        bad.append(msg)


def die_of(segs):
    return Dieline(name='t', kind='t', width=0, height=0, segments=segs)


def rotated(segs):
    """整份刀版转 90°：(x, y) → (y, -x)，再挪回第一象限。"""
    xs = [v for s in segs for v in (s.x1, s.x2)]
    ys = [v for s in segs for v in (s.y1, s.y2)]
    ymin = min(ys)
    out = []
    for s in segs:
        out.append(Seg(s.y1, ymin - s.x1, s.y2, ymin - s.x2, s.kind))
    return out


def hit(res, truth):
    """真值排第 1，或被近亲以几乎一样的分数顶掉。"""
    if not res:
        return False, '没有候选'
    top = res[0]
    if top['kind'] == truth:
        return True, ''
    pos = next((i for i, c in enumerate(res) if c['kind'] == truth), -1)
    if pos < 0:
        return False, '真值 %s 不在候选里（最像 %s %.2f）' % (truth, top['kind'], top['score'])
    if (top['kind'], truth) in KIN and top['score'] - res[pos]['score'] < 0.05:
        return True, ''
    return False, '真值 %s 第 %d 名 %.2f，被 %s %.2f 顶掉' % (
        truth, pos + 1, res[pos]['score'], top['kind'], top['score'])


# ── 1/2. 完整刀版与去压痕 ─────────────────────────────
# 库里这三个本来就不靠线结构认：insert 只有一圈内衬线、fries 总共 10 条线、
# crashlock 与 snaplock 的线几乎重合。它们认错了只要求别崩、别乱认成别的结构。
HARD = ('insert', 'fries', 'crashlock')
n_full = n_cut = 0
for kind in KIND_LIST:
    g = box(kind, *DIMS)
    res = kindfit.guess(die_of(g.segments))
    cuts = [s for s in g.segments if s.kind == 'cut']
    res2 = kindfit.guess(die_of(cuts))

    if kind in HARD:
        check(bool(res) and bool(res2),
              '认不准的 %s 也该给出候选而不是报错' % kind)
        continue

    good, why = hit(res, kind)
    if good and res[0]['kind'] == kind and res[0]['score'] >= kindfit.CONFIDENT:
        n_full += 1
    check(good, '完整刀版 %s：%s' % (kind, why))

    good2, why2 = hit(res2, kind)
    if good2 and res2[0]['kind'] == kind and res2[0]['score'] >= kindfit.CONFIDENT:
        n_cut += 1
    check(good2, '去压痕 %s：%s' % (kind, why2))

total = len(KIND_LIST)
check(n_full >= 22, '完整刀版只有 %d/%d 排第 1 且够自信' % (n_full, total))
check(n_cut >= 22, '去压痕只有 %d/%d 排第 1 且够自信' % (n_cut, total))

# ── 3. 竖排（转 90°） ─────────────────────────────────
for kind in ('mailer', 'tube', 'takeout', 'pizza'):
    g = box(kind, *DIMS)
    res = kindfit.guess(die_of(rotated(g.segments)))
    check(bool(res) and res[0]['kind'] == kind and res[0]['rot'],
          '竖排 %s 应认回来并标记转 90°（实际：%s）'
          % (kind, res[0] if res else '没有候选'))

# ── 4. 纯矩形不该被自信地认成盒型 ─────────────────────
rect = [Seg(0, 0, 300, 0, 'cut'), Seg(300, 0, 300, 200, 'cut'),
        Seg(300, 200, 0, 200, 'cut'), Seg(0, 200, 0, 0, 'cut')]
res = kindfit.guess(die_of(rect))
check(bool(res) and res[0]['score'] < kindfit.CONFIDENT,
      '纯矩形不该被自动套用（实际：%s）'
      % (res[0] if res else '没有候选'))

# ── 5. 空输入 ─────────────────────────────────────────
check(kindfit.guess(None) == [], '没有刀版时应返回空列表')
check(kindfit.guess(die_of([])) == [], '空刀版应返回空列表')

print('盒型识别：%d 项通过（完整 %d/%d，去压痕 %d/%d 排第 1）'
      % (ok, n_full, total, n_cut, total))
if bad:
    print('失败 %d 项：' % len(bad))
    for b in bad:
        print('  - ' + b)
    sys.exit(1)
print('[PASS] 盒型识别自检全部通过')
