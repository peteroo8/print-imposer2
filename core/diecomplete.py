# -*- coding: utf-8 -*-
"""把客户刀版里缺的压痕补上——按它自己的几何补，不套盒型库。

为什么需要
----------
客户稿常只画了外轮廓和零星几条压痕（锁底盒的斜压痕、糊口边），面板之间的
折线没画。两条路都不通：

- 直接拿它折：压痕没把纸面切成面板，一半以上的纸连成一大块，折不起来；
- 套盒型库的结构折：库里的面板位置是按参数算的，和彩稿上真实的面板边界
  差好几厘米，贴图就串到别的面上（2026-12-09 用户报的「3D 和彩稿不一致」）。

怎么补
------
判据只有一条：**客户自己在这条线上画过压痕**，这条线就是折线。

1. **压痕行**：已有的水平压痕所在的行，沿整张纸铺开——纸面到哪儿补到哪儿；
2. **压痕列**：相邻两条压痕行之间是一条带（盒身那圈墙）。带外有刀线端点落在
   带的两条边上，说明这里有一列要折，把这一列在带内补成压痕；
3. 补的每一段两头都**探出纸面**一点：端点必须真穿过纸边，平面整理才会在交点
   切开；端点悬在纸里，面板就分不开（第一次实现就栽在这里）。

只在已有压痕上做推断，不凭空造折线：完全没有压痕的稿子这里补不出来，仍然
走「套盒型」那条老路。
"""
import math

from core import fold3d
from core.dieline import Seg, LINE_CUT, LINE_CREASE

TOL = 2.0        # 归到同一条行/列的容差（mm）
LIE = 0.8        # 「这条线就躺在这条行/列上」的容差（斜着穿过的不算）
MIN_LEN = 6.0    # 短于 6mm 的不补：那是缺口、圆角，不是折线
NEAR = 4.0       # 已有线离候选列这么近就算「这一列已经画过了」
BAND_COVER = 0.6  # 已有线盖住这条带这么多就算画过了
PUSH = 10.0      # 端点最多往外探多远（mm）


def _merge(spans, eps=0.05):
    if not spans:
        return []
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + eps:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out if b - a > 1e-6]


def _minus(spans, cuts):
    """区间集合 spans 减去 cuts。"""
    out = []
    for a, b in spans:
        parts = [(a, b)]
        for c0, c1 in cuts:
            nxt = []
            for s0, s1 in parts:
                if c1 <= s0 or c0 >= s1:
                    nxt.append((s0, s1))
                    continue
                if c0 > s0:
                    nxt.append((s0, c0))
                if c1 < s1:
                    nxt.append((c1, s1))
            parts = nxt
        out.extend(parts)
    return [(a, b) for a, b in out if b - a > 1e-6]


def _spans(polys, y=None, x=None):
    """纸面在一条扫描线上的内部区间：横线给 y，竖线给 x。"""
    out = []
    for p in polys:
        hit = []
        n = len(p)
        for i in range(n):
            x1, y1 = p[i]
            x2, y2 = p[(i + 1) % n]
            if y is not None:
                if (y1 > y) != (y2 > y):
                    hit.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            elif (x1 > x) != (x2 > x):
                hit.append(y1 + (x - x1) * (y2 - y1) / (x2 - x1))
        hit.sort()
        for i in range(0, len(hit) - 1, 2):
            out.append((hit[i], hit[i + 1]))
    return _merge(out)


def _cluster(vals, tol):
    out = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def _inside(pt, polys):
    return any(fold3d._pt_in_poly(pt, p) for p in polys)


def _push_out(pt, d, polys, step=0.1):
    """从 pt 沿方向 d 往外走，直到走出纸面。"""
    x, y = pt
    t = 0.0
    while t < PUSH:
        t += step
        q = (x + d[0] * t, y + d[1] * t)
        if not _inside(q, polys):
            return q
    return (x + d[0] * PUSH, y + d[1] * PUSH)


def complete(segments):
    """补压痕。返回 (全部线段, 补上去的那几段)。

    segments 是客户刀版的线段（页面 mm，y 向下）。补的线段 kind 一律是压痕。
    """
    segs = list(segments or [])
    if not segs:
        return segs, []
    try:
        pan = fold3d.build_panels([Seg(s.x1, s.y1, s.x2, s.y2, kind=LINE_CUT)
                                   for s in segs])
    except Exception:
        return segs, []
    polys = pan.polys
    if not polys:
        return segs, []

    rows, cols = [], []
    for s in segs:
        if s.kind != LINE_CREASE:
            continue
        dx, dy = abs(s.x2 - s.x1), abs(s.y2 - s.y1)
        if dy <= TOL and dx >= MIN_LEN:
            rows.append((s.y1 + s.y2) / 2.0)
        elif dx <= TOL and dy >= MIN_LEN:
            cols.append((s.x1 + s.x2) / 2.0)
    rows = _cluster(rows, TOL)
    cols = _cluster(cols, TOL)
    if not rows:
        return segs, []

    def on_row(y):
        return [(min(s.x1, s.x2), max(s.x1, s.x2)) for s in segs
                if abs(s.y1 - y) <= LIE and abs(s.y2 - y) <= LIE
                and abs(s.y1 - s.y2) <= LIE]

    def on_col(x):
        return [(min(s.y1, s.y2), max(s.y1, s.y2)) for s in segs
                if abs(s.x1 - x) <= LIE and abs(s.x2 - x) <= LIE
                and abs(s.x1 - s.x2) <= LIE]

    added = []
    for y in rows:
        for a, b in _minus(_spans(polys, y=y), on_row(y)):
            if b - a < MIN_LEN:
                continue
            p0 = _push_out((a, y), (-1.0, 0.0), polys)
            p1 = _push_out((b, y), (1.0, 0.0), polys)
            added.append(Seg(p0[0], y, p1[0], y, kind=LINE_CREASE))

    rows_s = sorted(rows)
    for i in range(len(rows_s) - 1):
        top, bot = rows_s[i], rows_s[i + 1]
        band = bot - top
        if band < MIN_LEN:
            continue
        xs = []
        for s in segs:
            for px, py in ((s.x1, s.y1), (s.x2, s.y2)):
                if abs(py - top) <= TOL or abs(py - bot) <= TOL:
                    xs.append(px)
        for x in _cluster(xs, 5.0):
            if any(abs(x - c) <= NEAR for c in cols):
                continue
            covered = 0.0
            for s in segs:
                if abs(s.x1 - x) <= NEAR and abs(s.x2 - x) <= NEAR:
                    lo, hi = sorted((s.y1, s.y2))
                    covered += max(0.0, min(hi, bot) - max(lo, top))
            if covered >= BAND_COVER * band:
                continue
            spans = [(max(a, top), min(b, bot))
                     for a, b in _spans(polys, x=x)]
            for a, b in _minus([(a, b) for a, b in spans if b - a > 1e-6],
                               on_col(x)):
                if b - a < MIN_LEN:
                    continue
                p0 = _push_out((x, a), (0.0, -1.0), polys)
                p1 = _push_out((x, b), (0.0, 1.0), polys)
                added.append(Seg(x, p0[1], x, p1[1], kind=LINE_CREASE))
    return segs + added, added
