# -*- coding: utf-8 -*-
"""自检：生成路径上的结构体检（core.selfcheck + dieline.self_check）。

以前 core.validate 只在「刀版自检」按钮里跑：改个参数，刀线重排，没人再清一次。
现在 box() 与导入刀版的出口都跑一遍，并记下「参数被结构上限收窄」这件事。立的规矩：

  1. 29 种盒型默认参数不得报硬错误（否则每次生成就红一片，提示等于没有）；
  2. 真自交必须被抓到（构造一个交叉的 X）；
  3. 被收窄必须说出来，且提示写的是用户填的原值，不是钳制后的值；
  4. 没被收窄就不能报——误报会让用户不敢信红字；
  5. 结论同时落 g.issues 与 g.notes，界面与交接文档才查得到。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.dieline import Dieline, Seg, box, LINE_CUT, KIND_LIST   # noqa: E402
from core import selfcheck                                        # noqa: E402
from core.validate import validate                                # noqa: E402

FAILED = []


def check(cond, msg):
    if not cond:
        FAILED.append(msg)
        print('[FAIL] %s' % msg)
    return bool(cond)


# ── 1. 默认参数：全部盒型不得有硬错误 ──
bad = [k for k in KIND_LIST if selfcheck.has_error(box(k, 120, 80, 60).issues)]
check(not bad, '默认参数下盒型报硬错误：%s' % bad)
print('[PASS] %d 种盒型默认参数：0 硬错误' % len(KIND_LIST))

# ── 2. 真自交必须捕获 ──
cross = Dieline(name='交叉测试', kind='test', width=10, height=10, segments=[
    Seg(0, 0, 10, 10, LINE_CUT),
    Seg(0, 10, 10, 0, LINE_CUT),
])
r = validate(cross)
check(not r.ok, '交叉的两条刀线应判自交，实际判定通过')
check(any('自交' in e for e in r.errors), '自交错误文案不对：%s' % r.errors)
print('[PASS] 真自交被拦下：%s' % (r.errors[0] if r.errors else '—'))

# ── 3. 收窄必须说出来，且用用户填的原值 ──
g = box('tube', 120, 80, 60, overrides={'dust_h': 200})
ns = [n for n in g.narrowed if n['key'] == 'dust_h']
check(len(ns) == 1, '防尘翼 200 应记 1 条收窄，实际 %d' % len(ns))
if ns:
    n = ns[0]
    check(abs(n['want'] - 200) < 0.01, 'want 应是用户填的 200，实际 %g' % n['want'])
    check(abs(n['got'] - (120 / 2 - 1)) < 0.01, 'got 应是 长/2-1=59，实际 %g' % n['got'])
w = [it for it in g.issues if '防尘翼' in it['msg']]
check(len(w) == 1, '防尘翼被收窄应产出 1 条提示，实际 %d' % len(w))
check(bool(w) and '200' in w[0]['msg'], '提示要写原值 200：%s' % (w[0]['msg'] if w else ''))
print('[PASS] 收窄提示：%s' % (w[0]['msg'] if w else '—'))

# ── 4. 没被收窄就不能报 ──
check(not box('tube', 120, 80, 60, overrides={'dust_h': 40}).issues,
      '防尘翼 40 在 长/2-1 之内，不该报提示')
check(not box('rsc', 120, 80, 60, overrides={'glue_w': 40}).issues,
      '平口箱不用糊口，不该报糊口被收窄')
check(not box('window', 120, 80, 60, overrides={'win_w': 50}).issues,
      '开窗 50 在 长-12 之内，不该报提示')
print('[PASS] 无收窄时不误报（防尘翼 / 平口箱糊口 / 开窗）')

# ── 5. 窄盒的糊口上限（W-2）确实生效 ──
gn = box('tube', 12, 10, 60)
check(any('糊口' in n['label'] for n in gn.narrowed),
      '宽 10 时糊口 15 应收到 8，实际记录：%s' % gn.narrowed)
print('[PASS] 窄盒糊口收窄：%s' % (gn.issues[0]['msg'] if gn.issues else '—'))

# ── 6. 结果同步 ──
gw = box('window', 120, 80, 60, overrides={'win_w': 900})
check(len(gw.issues) >= 1, '开窗 900 应报收窄')
check(any(t.startswith('! ') for t in gw.notes), 'notes 应留痕，实际：%s' % gw.notes[:2])
check(selfcheck.headline(gw.issues).startswith('!'), '有提示时 headline 应以 ! 开头')
print('[PASS] 结果同步：issues %d 条 / notes 留痕 / headline 可用' % len(gw.issues))

# ── 7. 未知盒型：空刀版 + notes 说明，不重复报错 ──
u = box('不存在的盒型', 120, 80, 60)
check(u.segments == [], '未知盒型应返回空刀版')
check(u.issues == [], '空刀版不重复报错（notes 已说明）')
check(any('未知盒型' in t for t in u.notes), 'notes 应说明未知盒型')
print('[PASS] 未知盒型：空刀版 + notes 说明，不重复报错')

print('\n%s' % ('结构体检自检全部通过' if not FAILED else '结构体检自检 %d 处失败' % len(FAILED)))
sys.exit(1 if FAILED else 0)
