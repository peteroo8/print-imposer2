# -*- coding: utf-8 -*-
"""从客户刀版反推「这是哪个盒型、多大尺寸」。

为什么需要
----------
客户稿 3D 以前要用户自己选盒型：选错了，图案和刀版对不上，3D 上就是一张灰模。
但盒型是可以认的——刀线 + 压痕的「线画在哪」就是盒型的指纹。

怎么认
------
1. **归一化**：两边都按各自外框拉进 1×1，比的是结构不是尺寸；
2. **Chamfer**：各取长线段上的 3 个采样点，双向算「最近点距离 / 容差」，
   再取调和平均。带容差，所以客户稿少画几条压痕、坐标偏 1mm 都不要紧；
3. **尺寸**：盒型展开图的外框对 (L,W,H) 是仿射的（糊口、插舌是常数），
   用 4 次 box() 测出系数，解出「外框正好等于客户外框」的尺寸族
   （2 个方程 3 个未知数 → 一条直线），沿直线扫一遍，只留尺寸合理的；
4. **转 90°**：客户稿常把展开图竖着排，所以两个方向都试。

分数怎么读
----------
标定样例（外卖手提盒 / 汉堡盒 / 蛋糕盒）真值都在第 1 名，0.43~0.83；
认不准的稿子（只有外轮廓、压痕缺失）普遍 ≤ 0.28。
所以 CONFIDENT 以上的才敢自动套用，MAYBE 以上的只当候选。
"""
import math

from core.consts import LINE_CUT
from core.dieline import box, KIND_NAMES, KIND_LIST

TOL = 0.025          # 容差：外框的 2.5%
MIN_LEN = 0.015      # 归一化后短于 1.5% 的碎线不参与（文字轮廓、圆角细分）
LO, HI = 20.0, 1200.0
MAX_RATIO = 6.0      # 最大/最小尺寸：真盒子不会差 6 倍以上
N_SCAN = 9           # 尺寸族上扫几个点
BBOX_MISS = 0.05     # 外框对不上 5% 以上的候选直接丢
REFINE_TOP = 8       # 只给粗扫前几名做局部细化（再细就拖慢打开稿件）
CONFIDENT = 0.35     # 到这个分数才自动套用
MAYBE = 0.20         # 到这个分数才值得当候选给人看


def _pts(segs, x0, y0, w, h, rot=False):
    """线段 → 归一化采样点。rot=True 表示把版面转 90° 再比。"""
    if w <= 0 or h <= 0:
        return []
    out = []
    for s in segs:
        ax, ay = (s.x1 - x0) / w, (s.y1 - y0) / h
        bx, by = (s.x2 - x0) / w, (s.y2 - y0) / h
        if rot:
            ax, ay, bx, by = ay, 1.0 - ax, by, 1.0 - bx
        if math.hypot(bx - ax, by - ay) < MIN_LEN:
            continue
        for t in (0.25, 0.5, 0.75):
            out.append((ax + (bx - ax) * t, ay + (by - ay) * t))
    return out


class _Grid(object):
    """采样点的网格哈希：最近点查询只看 3×3 邻域。"""

    def __init__(self, pts, cell):
        self.cell = cell
        self.d = {}
        for p in pts:
            self.d.setdefault((int(p[0] / cell), int(p[1] / cell)), []).append(p)
        self.n = len(pts)

    def score(self, pts, tol):
        if not pts or not self.n:
            return 0.0
        c = self.cell
        lim = tol * tol
        inv = 1.0 / tol
        tot = 0.0
        for (px, py) in pts:
            cx, cy = int(px / c), int(py / c)
            best = lim
            for ix in (cx - 1, cx, cx + 1):
                for iy in (cy - 1, cy, cy + 1):
                    for (qx, qy) in self.d.get((ix, iy), ()):
                        dx, dy = px - qx, py - qy
                        d = dx * dx + dy * dy
                        if d < best:
                            best = d
            if best < lim:
                tot += 1.0 - math.sqrt(best) * inv
        return tot / len(pts)


def _bbox(kind, L, W, H):
    _x, _y, w, h = box(kind, L, W, H).bounds
    return w, h


def _family(kind, tw, th):
    """外框等于 (tw, th) 的尺寸族：d = dp + s*n。返回 (dp, n) 或 (None, None)。"""
    base = (100.0, 100.0, 100.0)
    try:
        b0 = _bbox(kind, *base)
        cols = []
        for i in range(3):
            d = list(base)
            d[i] += 10.0
            b = _bbox(kind, *d)
            cols.append(((b[0] - b0[0]) / 10.0, (b[1] - b0[1]) / 10.0))
    except Exception:
        return None, None
    a11, a12, a13 = cols[0][0], cols[1][0], cols[2][0]
    a21, a22, a23 = cols[0][1], cols[1][1], cols[2][1]
    cx = b0[0] - (a11 + a12 + a13) * 100.0
    cy = b0[1] - (a21 + a22 + a23) * 100.0
    rx, ry = tw - cx, th - cy
    m11 = a11 * a11 + a12 * a12 + a13 * a13
    m12 = a11 * a21 + a12 * a22 + a13 * a23
    m22 = a21 * a21 + a22 * a22 + a23 * a23
    det = m11 * m22 - m12 * m12
    if abs(det) < 1e-9:
        return None, None
    u1 = (m22 * rx - m12 * ry) / det
    u2 = (-m12 * rx + m11 * ry) / det
    dp = (a11 * u1 + a21 * u2, a12 * u1 + a22 * u2, a13 * u1 + a23 * u2)
    n = (a12 * a23 - a13 * a22, a13 * a21 - a11 * a23, a11 * a22 - a12 * a21)
    return dp, n


def _plausible(dims):
    lo, hi = min(dims), max(dims)
    return lo >= LO and hi <= HI and hi / lo <= MAX_RATIO


def dim_candidates(kind, tw, th, n_scan=N_SCAN):
    """这个盒型要长成 (tw, th) 的外框，尺寸可能是哪些。"""
    dp, n = _family(kind, tw, th)
    if dp is None:
        return []
    s_lo, s_hi = -1e9, 1e9
    for i in range(3):
        ni = n[i]
        if abs(ni) < 1e-9:
            if not (LO <= dp[i] <= HI):
                return []
            continue
        a, b = (LO - dp[i]) / ni, (HI - dp[i]) / ni
        if a > b:
            a, b = b, a
        s_lo, s_hi = max(s_lo, a), min(s_hi, b)
    if s_lo > s_hi:
        return []
    out = []
    for i in range(n_scan):
        s = s_lo + (s_hi - s_lo) * i / float(n_scan - 1) if s_hi > s_lo else 0.0
        dims = tuple(dp[j] + s * n[j] for j in range(3))
        if _plausible(dims):
            out.append(dims)
    return out


def _score(kind, dims, rot, fw, fh, tpts, tgrid):
    """这个盒型在这个尺寸下像不像。返回 (分数, 外框差) 或 None（外框对不上）。"""
    try:
        g = box(kind, *dims)
    except Exception:
        return None
    gx, gy, gw, gh = g.bounds
    miss = abs(gw - fw) / fw + abs(gh - fh) / fh
    if miss > BBOX_MISS:
        return None
    gp = _pts(g.segments, gx, gy, gw, gh, rot)
    if not gp:
        return None
    sa = _Grid(gp, TOL).score(tpts, TOL)
    sb = tgrid.score(gp, TOL)
    return (2.0 * sa * sb / (sa + sb) if (sa + sb) > 0 else 0.0), miss


def _refine(kind, dims, rot, fw, fh, tpts, tgrid, rounds=4, step=0.25):
    """沿尺寸做一次坐标下降。

    仿射族只是「外框对得上」的近似：有的盒型外框对尺寸不是线性的（fries 就不是），
    族上的点离真值可能差一截；而且粗扫只有 9 个点，容易错过最像的那一组。
    这里直接拿真实分数做局部搜索，步长从 25% 一路收到 1% 以下。
    """
    cur = list(dims)
    r = _score(kind, cur, rot, fw, fh, tpts, tgrid)
    if r is None:
        return tuple(cur), 0.0, 0.0
    cur_s, cur_m = r
    for _ in range(rounds):
        moved = False
        for i in range(3):
            for sgn in (1.0, -1.0):
                trial = list(cur)
                trial[i] *= (1.0 + sgn * step)
                if not _plausible(trial):
                    continue
                r = _score(kind, trial, rot, fw, fh, tpts, tgrid)
                if r is not None and r[0] > cur_s + 1e-4:
                    cur, cur_s, cur_m = trial, r[0], r[1]
                    moved = True
        if not moved:
            step /= 2.0
            if step < 0.01:
                break
    return tuple(cur), cur_s, cur_m


def guess(die, kinds=None, allow_rot=True, limit=5, refine_top=REFINE_TOP):
    """客户刀版 → 按像不像排序的盒型候选。

    返回 [{'kind','name','L','W','H','score','rot','miss'}]，score 0~1。
    die 为 None 或没有线段时返回空列表。
    kinds 默认全库；调用方一般只传「能折出 3D」的盒型（见 ui.client_page._foldable）。
    """
    if die is None or not getattr(die, 'segments', None):
        return []
    x0, y0, tw, th = die.bounds
    if tw <= 1 or th <= 1:
        return []
    tpts = _pts(die.segments, x0, y0, tw, th)
    if not tpts:
        return []
    tgrid = _Grid(tpts, TOL)
    coarse = []
    for kind in (kinds if kinds is not None else KIND_LIST):
        best = None
        for rot in ((False, True) if allow_rot else (False,)):
            fw, fh = (th, tw) if rot else (tw, th)
            for dims in dim_candidates(kind, fw, fh):
                r = _score(kind, dims, rot, fw, fh, tpts, tgrid)
                if r is not None and (best is None or r[0] > best[0]):
                    best = (r[0], dims, rot, r[1])
        if best is not None:
            coarse.append((best[0], kind, best[1], best[2], best[3]))
    coarse.sort(key=lambda t: -t[0])

    out = []
    for i, (sc, kind, dims, rot, miss) in enumerate(coarse):
        if i < refine_top:
            fw, fh = (th, tw) if rot else (tw, th)
            dims, sc, miss = _refine(kind, dims, rot, fw, fh, tpts, tgrid)
        out.append({'kind': kind, 'name': KIND_NAMES.get(kind, kind),
                    'L': round(dims[0], 1), 'W': round(dims[1], 1),
                    'H': round(dims[2], 1), 'score': round(sc, 3),
                    'rot': bool(rot), 'miss': round(miss, 4)})
    out.sort(key=lambda c: -c['score'])
    return out[:limit]


def label(cand):
    """候选 → 一行人话。"""
    if not cand:
        return ''
    return '%s %g×%g×%g mm%s（相似度 %.2f）' % (
        cand['name'], cand['L'], cand['W'], cand['H'],
        '，客户稿竖排已转 90°' if cand['rot'] else '', cand['score'])
