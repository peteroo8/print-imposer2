"""核对三件事（只读）：
1. 参数 lambda 有没有引用「同 schema 里后声明」的参数（顺序依赖风险）。
2. 每个盒型的参数说明里的硬约束（如 dust_h ≤ L/2-1）在 resolve() 层是否落实。
3. 运行时 validate() 是否随生成自动执行。
"""
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import params                             # noqa: E402
from core.dieline import KIND_LIST, box             # noqa: E402
from core.validate import validate                  # noqa: E402

print('== 1. 参数引用顺序 ==')
bad = []
for kind, plist in params.SCHEMA.items():
    order = {p.key: i for i, p in enumerate(plist)}
    for i, p in enumerate(plist):
        if not callable(p.default):
            continue
        try:
            src = p.default.__code__.co_consts
        except Exception:
            continue
        refs = [c for c in src if isinstance(c, str)]
        for r in refs:
            if r in order and order[r] > i:
                bad.append((kind, p.key, r))
print('引用「后声明参数」的处数：', len(bad))
for x in bad[:12]:
    print('  ', x)

print()
print('== 2. 说明里的硬约束 vs resolve 结果 ==')
# dust_h 说明：≤ L/2-1；tuck_h 说明：min(0.2W+6,25,H/2)
cases = [(120, 80, 50), (400, 60, 200), (60, 400, 30), (200, 150, 45)]
for kind in ('mailer', 'tube'):
    for (L, W, H) in cases:
        v = params.resolve(kind, L, W, H, {})
        line = '%-7s L=%-4g W=%-4g H=%-4g ' % (kind, L, W, H)
        if 'dust_h' in v:
            lim = max(0.0, L / 2 - 1)
            ok = v['dust_h'] <= lim + 1e-9
            line += 'dust_h=%-6.1f 限=%-.1f %s  ' % (v['dust_h'], lim, 'OK' if ok else '越界')
        if 'tuck_h' in v:
            line += 'tuck_h=%-6.1f 说明式=%.1f' % (
                v['tuck_h'], round(min(0.2 * W + 6, 25, 0.5 * H), 1)
                if kind == 'tube' else round(max(H - 5, 8), 1))
        print(line)

print()
print('== 3. box() 之后 validate() 是否自动跑 ==')
for kind in KIND_LIST:
    g = box(kind, 120, 80, 50)
    r = validate(g)
    if not r.ok:
        print('  %-10s err=%d %s' % (kind, len(r.errors), r.errors[:1]))
r = validate(box('mailer', 366, 335, 60))
print('  mailer 366x335x60 ->', r.summary())
print('  err=%d warn=%d' % (len(r.errors), len(r.warnings)))
for w in r.warnings[:3]:
    print('   !', w)

print()
print('== 4. 说明与默认值一致性抽查（desc 里出现的数字）==')
for kind in ('tube', 'crashlock', 'snaplock'):
    for p in params.SCHEMA[kind]:
        if p.key in ('tuck_h', 'notch_d', 'lock_step', 'major_depth'):
            v = params.resolve(kind, 120, 80, 50, {})
            print('  %-10s %-12s default=%s  desc=%s'
                  % (kind, p.key, round(v[p.key], 1), p.desc[:46]))
