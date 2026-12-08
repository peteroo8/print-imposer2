# -*- coding: utf-8 -*-
"""
刀版几何自检（参考 pacxio 的生产检查规范）。
检查项：
1. 线段有效性：零长线、过短碎线（< min_seg）
2. 刀线自交：非相邻 CUT 段相交 → 割样机路径错误，必须拦下
3. 刀线闭合：按 CUT 段端点的度数判断，孤立端点=开口轮廓（部分盒型合法，给警告不报错）
注意：压痕/糊口与刀线共享端点属正常（T 型接点），只对 CUT 做自交/闭合判定。
"""
from collections import Counter
import os
import sys

if __package__ in (None, ''):   # 允许直接 python core/validate.py 运行
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.consts import LINE_CUT

EPS = 1e-6


class CheckResult:
    def __init__(self):
        self.errors = []
        self.warnings = []
        self.ok = True

    def error(self, msg):
        self.errors.append(msg)
        self.ok = False

    def warn(self, msg):
        self.warnings.append(msg)

    def summary(self):
        if self.ok and not self.warnings:
            return '检查通过：刀版无自交、无碎线，刀线轮廓闭合。'
        parts = []
        if self.errors:
            parts.append('错误 %d 项' % len(self.errors))
        if self.warnings:
            parts.append('警告 %d 项' % len(self.warnings))
        return '；'.join(parts) + '（详见下方）'


def _orient(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _seg_intersect(a, b):
    """两线段是否真交叉（不含仅端点接触）。"""
    ax, ay, bx, by = a
    cx, cy, dx, dy = b
    d1 = _orient(cx, cy, dx, dy, ax, ay)
    d2 = _orient(cx, cy, dx, dy, bx, by)
    d3 = _orient(ax, ay, bx, by, cx, cy)
    d4 = _orient(ax, ay, bx, by, dx, dy)
    return ((d1 > EPS and d2 < -EPS) or (d1 < -EPS and d2 > EPS)) and \
           ((d3 > EPS and d4 < -EPS) or (d3 < -EPS and d4 > EPS))


def validate(dieline, min_seg=0.5):
    """返回 CheckResult。min_seg 单位 mm，低于此长度的线段视为碎线。"""
    r = CheckResult()
    segs = dieline.segments
    if not segs:
        r.error('刀版为空，没有任何线段。')
        return r

    cuts = [s for s in segs if s.kind == LINE_CUT]

    # 1. 零长 / 碎线
    zero = 0
    short = 0
    for s in segs:
        length = ((s.x2 - s.x1) ** 2 + (s.y2 - s.y1) ** 2) ** 0.5
        if length < EPS:
            zero += 1
        elif length < min_seg:
            short += 1
    if zero:
        r.error('存在 %d 条零长度线段。' % zero)
    if short:
        r.warn('存在 %d 条短于 %.1fmm 的碎线，建议核对。' % (short, min_seg))

    # 2. CUT 自交（O(n²)，展开图段数在数百量级足够快）
    csegs = [(s.x1, s.y1, s.x2, s.y2) for s in cuts]
    n = len(csegs)
    cross = 0

    def near(x1, y1, x2, y2):
        return (x1 - x2) ** 2 + (y1 - y2) ** 2 <= 1e-4

    for i in range(n):
        for j in range(i + 1, n):
            # 几何相邻（共端点）才跳过：按列表索引跳过会漏检交叉的相邻段
            a, b = csegs[i], csegs[j]
            if (near(a[0], a[1], b[0], b[1]) or near(a[0], a[1], b[2], b[3]) or
                    near(a[2], a[3], b[0], b[1]) or near(a[2], a[3], b[2], b[3])):
                continue
            if _seg_intersect(a, b):
                cross += 1
    if cross:
        r.error('刀线存在 %d 处自交，割样机会走错路径，必须修正。' % cross)

    # 3. CUT 闭合：统计每个端点出现次数，度数为奇数=开口
    #    孤立短线（齿刀撕拉线、切口，两端都不与其它刀线相连）不是轮廓，不计入
    deg = Counter()
    for s in cuts:
        deg[(round(s.x1, 4), round(s.y1, 4))] += 1
        deg[(round(s.x2, 4), round(s.y2, 4))] += 1

    def lone(p):
        return deg[p] == 1

    marks = sum(1 for s in cuts
                if lone((round(s.x1, 4), round(s.y1, 4))) and lone((round(s.x2, 4), round(s.y2, 4))))
    odd = sum(1 for p, d in deg.items() if d % 2 == 1) - 2 * marks
    if odd:
        r.warn('刀线有 %d 个开放端点，轮廓可能未完全闭合（部分盒型属正常）。' % odd)

    return r


if __name__ == '__main__':
    from core.dieline import box, KIND_LIST, KIND_NAMES
    for k in KIND_LIST:
        g = box(k, 120, 80, 50, glue=15)
        r = validate(g)
        print('%-10s %-6s %s | err=%d warn=%d'
              % (k, KIND_NAMES[k], 'OK' if r.ok else 'FAIL', len(r.errors), len(r.warnings)))
        for e in r.errors[:2]:
            print('    ERR:', e)
