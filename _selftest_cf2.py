# -*- coding: utf-8 -*-
"""CF2 刀版导出回归自检：文件结构 + 线型映射 + 往返坐标校验。可独立运行。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.dieline import box, KIND_LIST, LINE_CUT, LINE_CREASE
from core.cf2out import export_cf2, read_cf2_entities

# ── 1. 文件结构 ──
g = box('mailer', 220, 160, 60, glue=15)
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_wb_selftest.cf2')
export_cf2(p, g)
raw = open(p, 'rb').read()
assert b'\xef\xbb\xbf' not in raw[:3], 'CF2 不应带 BOM'
txt = raw.decode('ascii')
lines = txt.split('\r\n')
assert lines[0] == '$BOF' and 'V2' in lines[:3], 'CF2 头部不对'
assert 'UM' in lines, '缺单位声明'
assert any(l.startswith('SUB,') for l in lines), '缺 SUB 块'
assert 'SCALE,1,1' in lines, '缺 SCALE'
assert sum(1 for l in lines if l == 'END') >= 3, 'END 块数量不对'
print('[PASS] CF2 结构：$BOF/V2/UM/SUB/END 齐全，ASCII 无 BOM，CRLF 换行')

# ── 2. 线型映射与数量：刀线=1、压痕=2，糊口不导出（用自动锁底盒，其糊胶三角是 LINE_GLUE）──
g2 = box('crashlock', 120, 80, 50, glue=15)
export_cf2(p, g2)
ents = read_cf2_entities(open(p, encoding='ascii').read())
n_cut = sum(1 for s in g2.segments if s.kind == LINE_CUT)
n_crease = sum(1 for s in g2.segments if s.kind == LINE_CREASE)
n_glue = sum(1 for s in g2.segments if s.kind not in (LINE_CUT, LINE_CREASE))
tools = [e[0] for e in ents]
assert tools.count(1) == n_cut, '刀线数不符：%d vs %d' % (tools.count(1), n_cut)
assert tools.count(2) == n_crease, '压痕数不符：%d vs %d' % (tools.count(2), n_crease)
assert len(ents) == n_cut + n_crease, '糊口标示不应进 CF2（源文件另有 %d 条）' % n_glue
assert n_glue > 0, '用例应含糊口标示以验证排除逻辑'
print('[PASS] 线型映射：刀线 %d → 1，压痕 %d → 2；糊口 %d 条按规则不导出' % (n_cut, n_crease, n_glue))

# ── 3. 往返坐标：导出再读回，与源线段一一对应（允许翻 Y 与平移；用多重集合，重复线段也算数）──
from collections import Counter
x0, y0, bw, bh = g.bounds
H = bh + 20.0
src = Counter()
for s in g.segments:
    if s.kind not in (LINE_CUT, LINE_CREASE):
        continue
    a = (round(s.x1 - x0 + 10, 3), round(H - (s.y1 - y0 + 10), 3))
    b = (round(s.x2 - x0 + 10, 3), round(H - (s.y2 - y0 + 10), 3))
    src[(a, b)] += 1
dst = Counter()
for _t, x1, y1, x2, y2 in read_cf2_entities(txt):
    dst[((round(x1, 3), round(y1, 3)), (round(x2, 3), round(y2, 3)))] += 1
assert src == dst, '往返坐标不一致：%d vs %d' % (sum(src.values()), sum(dst.values()))
print('[PASS] 往返校验：%d 条线段坐标逐一对应（含翻 Y 与 10mm 边距）' % sum(src.values()))

# ── 4. 全部盒型可导出 ──
for k in KIND_LIST:
    gx = box(k, 120, 80, 50, glue=15)
    export_cf2(p, gx)
    ents = read_cf2_entities(open(p, encoding='ascii').read())
    assert len(ents) > 0, '%s 导出为空' % k
print('[PASS] %d 种盒型全部可导出 CF2' % len(KIND_LIST))

os.remove(p)
print('\n[PASS] CF2 导出回归自检全部通过')
