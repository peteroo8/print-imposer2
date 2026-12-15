# -*- coding: utf-8 -*-
"""刀版折叠：把平面刀版沿压痕折成立体（纯几何，无 Qt 依赖，可单测）。

为什么要它
----------
3D 预览以前按盒型手写面片：29 种盒型只有 13 个分支，其余一律画一个长方体，
飞机盒、锁底盒这些常用款看到的就是一个方盒，等于没预览。

这里改成从刀版本身算，任何盒型（含以后新加的）都自动成立：
1. **平面整理**：线段在交点处切开（T 型接点、十字交叉、共线重叠都处理），
   再按 0.01mm 量化去重——刀版里压痕端点是常常落在别的刀线中间的；
2. **切面板**：半边（half-edge）绕行，得到每块面板的逆时针多边形；
3. **折叠**：压痕是面板之间的铰链，以面积最大的面板为底做生成树，
   每块面板绕父级那条「按父级边界方向取出」的压痕轴旋转。
   统一手性（同一侧、同一方向）折叠 = 纸盒的真实折法，不需要给盒型写特判；
4. 折叠角可从 0（平摊）连续到 90（成型），界面据此做折叠动画。

约定
----
- `LINE_GLUE`（糊口上胶区）不参与，那是标示线不是纸边。
- 返回 3D 顶点列表，不带材质；着色由界面负责。
"""

import copy
import math

LINE_GLUE = 'glue'
GLUE_CREASE = 'glue_crease'
_Q = 100.0                 # 量化精度：0.01mm
GLUE_GAP = 2.0
# 折叠方向：-1 表示折向 +z（纸的正面）。
#
# 刀版坐标是「y 向下」（页面约定），而折叠把 (x, y) 当 3D 平面、z 向上立起来。
# 这个映射本身是左手系，所以绕压痕按 +θ 旋转时，面板会折向 -z —— 也就是折到
# 纸的背面去。从 +z 俯视时看到的全是内壁，贴上去的客户图案自然左右镜像、
# 文字倒置（2026-12-07 用户报的那个 bug）。
#
# 取 -1 后 z 范围变成 0..H，看到的是印刷面。纸盒每条压痕仍然同向折（手性统一
# 这件事没变），只是统一到「正面」这一侧。
FOLD_SIGN = -1.0
MIN_PART = 0.05            # 占刀版总面积 ≥5% 的连通块才算独立纸件（更小的是废料）


# ── 二维小工具 ────────────────────────────────────────
def _area(poly):
    """有向面积（逆时针为正）。"""
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s * 0.5


def _centroid(poly):
    a = _area(poly)
    n = len(poly)
    if abs(a) < 1e-12:
        return (sum(p[0] for p in poly) / n, sum(p[1] for p in poly) / n)
    cx = cy = 0.0
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        cr = x1 * y2 - x2 * y1
        cx += (x1 + x2) * cr
        cy += (y1 + y2) * cr
    return (cx / (6.0 * a), cy / (6.0 * a))


# ── 三维小工具 ────────────────────────────────────────
def _mat_vec(m, v):
    return (m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
            m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
            m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2])


def _mat_mul(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))
                 for i in range(3))


def _rot_axis(axis, ang):
    """罗德里格公式：绕单位轴 axis（过原点）转 ang 弧度。"""
    x, y, z = axis
    c, s = math.cos(ang), math.sin(ang)
    t = 1.0 - c
    return ((t * x * x + c, t * x * y - s * z, t * x * z + s * y),
            (t * x * y + s * z, t * y * y + c, t * y * z - s * x),
            (t * x * z - s * y, t * y * z + s * x, t * z * z + c))


def _norm3(v):
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return (v[0] / l, v[1] / l, v[2] / l)


IDENT = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


# ── 平面整理：切开交点、去重 ───────────────────────────
def _key(x, y):
    return (int(round(x * _Q)), int(round(y * _Q)))


def _cross(o, a, b):
    """整数叉积（0.01mm 单位，Python 整数精确）。"""
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _between(a, b, p):
    """p 是否落在线段 ab 的包围盒内（配合 _cross==0 判共线内点）。"""
    return (min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and
            min(a[1], b[1]) <= p[1] <= max(a[1], b[1]))


def _bbox_hit(a, b, c, d, pad=1):
    return (min(a[0], b[0]) - pad <= max(c[0], d[0]) and
            min(c[0], d[0]) - pad <= max(a[0], b[0]) and
            min(a[1], b[1]) - pad <= max(c[1], d[1]) and
            min(c[1], d[1]) - pad <= max(a[1], b[1]))


def arrange(segments):
    """把线段整理成平面图：返回 [(ka, kb, kind)]，已切开交点、已去重。

    刀版里三类接点都会出现：
    - 压痕端点落在另一条刀线中间（托盘角上的斜压痕就是这样）→ T 型接点；
    - 两条线十字交叉；
    - 共线重叠（同一段被画了两次 / 画长了一点）。
    不切开的话半边绕行会把这些线当成"死胡同"，整张刀版就切不出面板。
    """
    raw = []
    for s in segments:
        if getattr(s, 'kind', 'cut') == LINE_GLUE:
            continue
        ka, kb = _key(s.x1, s.y1), _key(s.x2, s.y2)
        if ka == kb:
            continue
        raw.append((ka, kb, getattr(s, 'kind', 'cut')))
    if not raw:
        return []

    # 网格分桶，避免 O(n²)
    cell = 5000                             # 5cm 一格（单位 0.01mm）
    grid = {}
    for i, (a, b, _k) in enumerate(raw):
        x0, x1 = sorted((a[0], b[0]))
        y0, y1 = sorted((a[1], b[1]))
        for cx in range(x0 // cell, x1 // cell + 1):
            for cy in range(y0 // cell, y1 // cell + 1):
                grid.setdefault((cx, cy), []).append(i)

    cuts = [set() for _ in raw]
    seen_pairs = set()
    for bucket in grid.values():
        n = len(bucket)
        for ii in range(n):
            i = bucket[ii]
            for jj in range(ii + 1, n):
                j = bucket[jj]
                if (i, j) in seen_pairs:
                    continue
                seen_pairs.add((i, j))
                a, b, _ = raw[i]
                c, d, _ = raw[j]
                if not _bbox_hit(a, b, c, d):
                    continue
                d1, d2 = _cross(a, b, c), _cross(a, b, d)
                d3, d4 = _cross(c, d, a), _cross(c, d, b)
                if d1 == 0 and d2 == 0:
                    # 共线：互相切开落在对方内部/端点的点
                    for p in (c, d):
                        if _between(a, b, p):
                            cuts[i].add(p)
                    for p in (a, b):
                        if _between(c, d, p):
                            cuts[j].add(p)
                    continue
                if d1 * d2 < 0 and d3 * d4 < 0:
                    # 真交叉：算出交点，两边都切
                    t = d3 / float(d3 - d4)
                    p = (int(round(a[0] + (b[0] - a[0]) * t)),
                         int(round(a[1] + (b[1] - a[1]) * t)))
                    if p != a and p != b:
                        cuts[i].add(p)
                    if p != c and p != d:
                        cuts[j].add(p)
                    continue
                # T 型接点：一条线的端点落在另一条线内部
                if d1 == 0 and _between(a, b, c) and c != a and c != b:
                    cuts[i].add(c)
                if d2 == 0 and _between(a, b, d) and d != a and d != b:
                    cuts[i].add(d)
                if d3 == 0 and _between(c, d, a) and a != c and a != d:
                    cuts[j].add(a)
                if d4 == 0 and _between(c, d, b) and b != c and b != d:
                    cuts[j].add(b)

    out = {}
    for i, (a, b, kind) in enumerate(raw):
        pts = [a, b] + [p for p in cuts[i] if p != a and p != b]
        if cuts[i]:
            dx, dy = b[0] - a[0], b[1] - a[1]
            L2 = float(dx * dx + dy * dy) or 1.0
            pts.sort(key=lambda p: ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2)
        for k in range(len(pts) - 1):
            u, v = pts[k], pts[k + 1]
            if u == v:
                continue
            e = (u, v) if u < v else (v, u)
            old = out.get(e)
            if old is None or kind == GLUE_CREASE or (old == LINE_GLUE and kind != LINE_GLUE):
                out[e] = kind
            elif old == 'crease' and kind == 'cut':
                out[e] = 'cut'              # 同一段既是刀又是压痕：按刀算
    return [(u, v, k) for (u, v), k in out.items()]


# ── 平面图 → 面板 ─────────────────────────────────────
class Panels(object):
    """刀版切出来的面板与压痕铰链。"""

    def __init__(self, polys, keys, creases, glue_creases=None):
        self.polys = polys                 # [[(x, y), ...], ...] 逆时针
        self.keys = keys                   # [[节点键, ...], ...] 与 polys 一一对应
        self.creases = creases             # [((ka, kb), 面i, 面j), ...]
        self.glue_creases = glue_creases or set()
        self.area = [abs(_area(p)) for p in polys]
        self.centroid = [_centroid(p) for p in polys]

    def __len__(self):
        return len(self.polys)


GAP_TOL = 1.5          # 压痕端点离别的端点不到这么远，就当它本来就画到那儿


def _close_crease_gaps(segments, tol=GAP_TOL):
    """把「差一点点没接上」的压痕端点补到近邻端点上，返回 (线段表, 补了几处)。

    为什么需要
    ----------
    刀版画压痕时会留让位：`_auto_bottom` 的主翼根部压痕从 `x0 + 0.5×纸厚 + 0.5`
    起笔（≈0.75mm），端点没顶到墙角。半边绕行要求边在节点处闭合，差这 0.75mm
    就切不开面板 —— 侧壁和锁底主翼合成一块 200×185 的刚性板一起折起来，
    自动锁底盒 140 的进深变成 186（2026-12-14 的 crashlock 缺陷，就是这一条）。

    只沿压痕自身方向延长、且近邻点与压痕的垂距 ≤0.35mm、距离 ≤tol，
    所以不会把无关的两条线粘到一起。延长是「把线补到墙角」，不改变刀版走向。
    """
    verts = set()
    for s in segments or ():
        verts.add((round(s.x1 * _Q), round(s.y1 * _Q)))
        verts.add((round(s.x2 * _Q), round(s.y2 * _Q)))
    out, moved = [], 0
    for s in segments or ():
        if getattr(s, 'kind', '') != 'crease':
            out.append(s)
            continue
        pt = [(s.x1, s.y1), (s.x2, s.y2)]
        for which in (0, 1):
            x, y = pt[which]
            ox, oy = pt[1 - which]
            dx, dy = x - ox, y - oy
            ln = math.hypot(dx, dy)
            if ln < 1e-9:
                continue
            ux, uy = dx / ln, dy / ln
            best = None
            for (vx, vy) in verts:
                px, py = vx / _Q, vy / _Q
                d = math.hypot(px - x, py - y)
                if d < 1e-6 or d > tol:
                    continue
                t = (px - ox) * ux + (py - oy) * uy
                perp = abs((px - ox) * -uy + (py - oy) * ux)
                if perp > 0.35 or t <= ln:       # 必须在延长线方向上，不能改走向
                    continue
                if best is None or d < best[0]:
                    best = (d, px, py)
            if best is not None:
                pt[which] = (best[1], best[2])
                moved += 1
        out.append(type(s)(pt[0][0], pt[0][1], pt[1][0], pt[1][1], s.kind))
    return out, moved


def build_panels(segments, min_area=0.4):
    """把刀版线段切成面板。segments 需有 x1/y1/x2/y2/kind 属性。"""
    segments, _moved = _close_crease_gaps(segments)
    edges = arrange(segments)
    if not edges:
        return Panels([], [], [])

    pts = {}
    adj = {}
    for a, b, _k in edges:
        pts[a] = (a[0] / _Q, a[1] / _Q)
        pts[b] = (b[0] / _Q, b[1] / _Q)
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    for k, lst in adj.items():
        kx, ky = pts[k]
        lst.sort(key=lambda t: math.atan2(pts[t][1] - ky, pts[t][0] - kx))

    # 半边绕行：在每个节点沿「顺时针的下一条」继续，得到该边走左侧的那张面
    seen = set()
    faces, fkeys = [], []
    for a, b, _k in edges:
        for u, v in ((a, b), (b, a)):
            if (u, v) in seen:
                continue
            loop, ku, kv = [], u, v
            while (ku, kv) not in seen:
                seen.add((ku, kv))
                loop.append(ku)
                nbrs = adj[kv]
                i = nbrs.index(ku)
                ku, kv = kv, nbrs[i - 1]
            if len(loop) >= 3 and _area([pts[p] for p in loop]) > min_area:
                faces.append([pts[p] for p in loop])
                fkeys.append(loop)

    pan = Panels(faces, fkeys, [])
    if not faces:
        return pan

    owner = {}
    for fi, ks in enumerate(fkeys):
        n = len(ks)
        for i in range(n):
            owner[(ks[i], ks[(i + 1) % n])] = fi
    for a, b, kind in edges:
        if kind not in ('crease', GLUE_CREASE):
            continue
        fi, fj = owner.get((a, b)), owner.get((b, a))
        if fi is not None and fj is not None and fi != fj:
            pan.creases.append(((a, b), fi, fj))
            if kind == GLUE_CREASE:
                pan.glue_creases.add((a, b) if a < b else (b, a))
    pan.owner = owner
    return pan


def _poly_edges(poly):
    for i, a in enumerate(poly):
        yield a, poly[(i + 1) % len(poly)]


def _edge_overlap(a, b, c, d):
    vx, vy = b[0] - a[0], b[1] - a[1]
    wx, wy = d[0] - c[0], d[1] - c[1]
    lv = math.hypot(vx, vy) or 1.0
    lw = math.hypot(wx, wy) or 1.0
    if abs(vx * wy - vy * wx) / (lv * lw) > math.sin(math.radians(3.0)):
        return None
    if max(abs((c[0] - a[0]) * vy - (c[1] - a[1]) * vx),
           abs((d[0] - a[0]) * vy - (d[1] - a[1]) * vx)) / lv > GLUE_GAP:
        return None
    tc = [((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / (lv * lv) for p in (c, d)]
    td = [((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / (lv * lv) for p in (a, b)]
    lo = max(0.0, min(tc), min(td))
    hi = min(1.0, max(tc), max(td))
    overlap = max(0.0, hi - lo) * lv
    if overlap < 0.8 * min(lv, lw):
        return None
    return overlap / min(lv, lw)


def _find_glue_flap(panels):
    comps = components(panels, min_part=0.0)
    if len(comps) < 2:
        return None
    main = max(comps, key=lambda g: sum(panels.area[i] for i in g))
    total = sum(panels.area) or 1.0
    best = None
    for comp in comps:
        if comp == main or len(comp) != 1:
            continue
        i = comp[0]
        if panels.area[i] / total >= MIN_PART:
            continue
        poly = panels.polys[i]
        xs, ys = [p[0] for p in poly], [p[1] for p in poly]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if min(w, h) < 5.0 or max(w, h) < 2.5 * min(w, h):
            continue
        if any(_pt_in_poly(panels.centroid[i], panels.polys[j]) for j in main):
            continue
        for ca, cb in _poly_edges(poly):
            clen = math.hypot(cb[0] - ca[0], cb[1] - ca[1])
            if clen < 0.8 * max(w, h):
                continue
            for j in main:
                for ba, bb in _poly_edges(panels.polys[j]):
                    overlap = _edge_overlap(ca, cb, ba, bb)
                    if overlap is None:
                        continue
                    blen = math.hypot(bb[0] - ba[0], bb[1] - ba[1]) or 1.0
                    gap = max(abs((ca[0] - ba[0]) * (bb[1] - ba[1]) -
                                  (ca[1] - ba[1]) * (bb[0] - ba[0])),
                              abs((cb[0] - ba[0]) * (bb[1] - ba[1]) -
                                  (cb[1] - ba[1]) * (bb[0] - ba[0]))) / blen
                    score = gap + (1.0 - overlap)
                    if best is None or score < best[0]:
                        best = (score, i, j, ca, cb, ba, bb)
    return best


def _snap_glue_edge(segments, ca, cb, ba, bb):
    vx, vy = cb[0] - ca[0], cb[1] - ca[1]
    l2 = vx * vx + vy * vy
    if l2 < 1e-9:
        return segments, False
    wx, wy = bb[0] - ba[0], bb[1] - ba[1]
    w2 = wx * wx + wy * wy
    bak = (int(round(ba[0] * _Q)), int(round(ba[1] * _Q)))
    bbk = (int(round(bb[0] * _Q)), int(round(bb[1] * _Q)))
    dx, dy = bbk[0] - bak[0], bbk[1] - bak[1]
    steps = math.gcd(abs(dx), abs(dy)) or 1
    sx, sy = dx // steps, dy // steps

    def project(p):
        t = ((p[0] - ba[0]) * wx + (p[1] - ba[1]) * wy) / w2
        k = max(0, min(steps, int(round(t * steps))))
        return ((bak[0] + k * sx) / _Q, (bak[1] + k * sy) / _Q)

    na, nb = project(ca), project(cb)
    out, template = [], None
    for s in segments:
        if getattr(s, 'kind', 'cut') != 'cut':
            out.append(s)
            continue
        p, q = (s.x1, s.y1), (s.x2, s.y2)
        t1 = ((p[0] - ca[0]) * vx + (p[1] - ca[1]) * vy) / l2
        t2 = ((q[0] - ca[0]) * vx + (q[1] - ca[1]) * vy) / l2
        perp = max(abs((p[0] - ca[0]) * vy - (p[1] - ca[1]) * vx),
                   abs((q[0] - ca[0]) * vy - (q[1] - ca[1]) * vx)) / math.sqrt(l2)
        lo, hi = max(0.0, min(t1, t2)), min(1.0, max(t1, t2))
        if perp > 0.05 or hi <= lo:
            moved = None
            p1, q1 = p, q
            if math.hypot(p[0] - ca[0], p[1] - ca[1]) <= 0.02:
                p1 = na
            elif math.hypot(p[0] - cb[0], p[1] - cb[1]) <= 0.02:
                p1 = nb
            if math.hypot(q[0] - ca[0], q[1] - ca[1]) <= 0.02:
                q1 = na
            elif math.hypot(q[0] - cb[0], q[1] - cb[1]) <= 0.02:
                q1 = nb
            if p1 != p or q1 != q:
                moved = copy.copy(s)
                moved.x1, moved.y1 = p1
                moved.x2, moved.y2 = q1
            out.append(moved if moved is not None else s)
            continue
        template = template or s
        if lo > 1e-6:
            part = copy.copy(s)
            part.x1, part.y1 = ca
            part.x2, part.y2 = (ca[0] + lo * vx, ca[1] + lo * vy)
            out.append(part)
        if hi < 1.0 - 1e-6:
            part = copy.copy(s)
            part.x1, part.y1 = (ca[0] + hi * vx, ca[1] + hi * vy)
            part.x2, part.y2 = cb
            out.append(part)
    if template is None:
        return segments, False
    glue = copy.copy(template)
    glue.x1, glue.y1 = na
    glue.x2, glue.y2 = nb
    glue.kind = GLUE_CREASE
    out.append(glue)
    return out, True


def attach_glue_flaps(segments):
    """把盒外独立粘口吸附到盒身，并改成 180° 内折铰链。"""
    segs = list(segments or [])
    added = 0
    for _ in range(8):
        hit = _find_glue_flap(build_panels(segs))
        if hit is None:
            break
        _score, _i, _j, ca, cb, ba, bb = hit
        segs, changed = _snap_glue_edge(segs, ca, cb, ba, bb)
        if not changed:
            break
        added += 1
    return segs, added


# ── 折叠 ──────────────────────────────────────────────
def _depths(panels, root):
    """每块面板离底面隔几层压痕（错开折叠动画用）。"""
    links = {}
    for (ka, kb), i, j in panels.creases:
        links.setdefault(i, []).append(j)
        links.setdefault(j, []).append(i)
    depth = {root: 0}
    queue = [root]
    while queue:
        cur = queue.pop(0)
        for nb in links.get(cur, ()):
            if nb not in depth:
                depth[nb] = depth[cur] + 1
                queue.append(nb)
    return depth


def _fold_from(panels, root, th, mult=None):
    """以 root 为底折一次，返回 (faces, lines, 折到的面板数)。

    mult(depth) 给「第 depth 层面板」的折叠进度（0..1）；不给就全体一起折。
    错开折叠是为了动画好看：面板成串一起转时，链尾的面板会甩到盒子外面老远。
    """
    links = {}
    glue_creases = getattr(panels, 'glue_creases', set())
    for (ka, kb), i, j in panels.creases:
        glue = (ka, kb) in glue_creases or (kb, ka) in glue_creases
        links.setdefault(i, []).append((j, ka, kb, glue))
        links.setdefault(j, []).append((i, ka, kb, glue))

    xf = {root: (IDENT, (0.0, 0.0, 0.0))}
    depth = {root: 0}
    order, queue = [root], [root]
    while queue:
        cur = queue.pop(0)
        m, t = xf[cur]
        for nb, ka, kb, glue in links.get(cur, ()):
            if nb in xf:
                continue
            # 压痕在父级边界上的方向（半边归属就是父级看到的朝向）
            d = (ka, kb) if getattr(panels, 'owner', {}).get((ka, kb)) == cur else (kb, ka)
            p = []
            for k in d:
                q = _mat_vec(m, (k[0] / _Q, k[1] / _Q, 0.0))
                p.append((q[0] + t[0], q[1] + t[1], q[2] + t[2]))
            axis = _norm3((p[1][0] - p[0][0], p[1][1] - p[0][1], p[1][2] - p[0][2]))
            if axis == (0.0, 0.0, 0.0):
                continue
            d = depth[cur] + 1
            f = 1.0 if mult is None else mult(d)
            turn = math.pi if glue else th
            rm = _rot_axis(axis, FOLD_SIGN * turn * f)
            a3 = p[0]
            rel = (t[0] - a3[0], t[1] - a3[1], t[2] - a3[2])
            rv = _mat_vec(rm, rel)
            xf[nb] = (_mat_mul(rm, m), (a3[0] + rv[0], a3[1] + rv[1], a3[2] + rv[2]))
            depth[nb] = d
            order.append(nb)
            queue.append(nb)

    faces = []
    for i in order:
        m, t = xf[i]
        poly = []
        for x, y in panels.polys[i]:
            q = _mat_vec(m, (x, y, 0.0))
            poly.append((q[0] + t[0], q[1] + t[1], q[2] + t[2]))
        faces.append(poly)

    hinges = []
    for i in order:
        m, t = xf[i]
        for nb, ka, kb, _glue in links.get(i, ()):
            if nb not in xf:
                continue
            for k in (ka, kb):
                q = _mat_vec(m, (k[0] / _Q, k[1] / _Q, 0.0))
                hinges.append((q[0] + t[0], q[1] + t[1], q[2] + t[2]))
    lines = [(hinges[i], hinges[i + 1]) for i in range(0, len(hinges) - 1, 2)]
    # order：faces[k] 对应 panels.polys[order[k]]。顶点顺序也一一对应（都是刚体变换），
    # 贴图案时必须靠它把「展开图的第 k 块」和「折起来后第 k 块」对上。
    return faces, lines, len(order), order


def _pick_root(panels, stand=None):
    """底面不能取"面积最大"：托盘那圈墙板连成一张、面积比底大，取它整盘就立起来了。

    真正该当底的是「折完最像个盒子」的那块：把候选底各折一遍，取包围盒体积最小的。
    纸盒的底一定让成品最紧凑——折错（墙连成一张被折起来）体积会明显变大。

    stand 给出盒高：体积一样紧凑时，优先取「折完竖直方向正好是盒高」的那块当底，
    盒子才是立着的。锁底盒这类盒型，墙面比底面大，不给这个提示就会拿墙当底，
    整个盒子躺倒，图案也跟着倒 90°。
    """
    if stand is None:
        stand = getattr(panels, 'stand', None)
    cached = getattr(panels, '_root', None)
    if cached is not None and getattr(panels, '_root_stand', None) == stand:
        return cached
    n = len(panels)
    cands = sorted(range(n), key=lambda i: panels.area[i], reverse=True)[:8]
    best, best_score = cands[0], None
    for r in cands:
        faces, _lines, got, _order = _fold_from(panels, r, math.radians(90.0))
        xs = [p[0] for f in faces for p in f]
        ys = [p[1] for f in faces for p in f]
        zs = [p[2] for f in faces for p in f]
        dx, dy, dz = max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)
        vol = dx * dy * dz
        # 一级：体积越小越对（折错的话面板会互相穿插、体积明显变大）；
        # 二级：给定了盒高就优先立着（竖直方向 ≈ 盒高）；
        # 三级：底面越大越自然（同一个盒子从不同面板折起体积一样，取"坐着最稳"那个朝向）。
        # 体积量化到 1cm³ 级，避免浮点噪声把同分的判成不同分。
        upright = round(abs(dz - stand), 1) if stand else 0.0
        score = (round(vol / 1000.0, 1), upright, -round(dx * dy, 1), -got)
        if best_score is None or score < best_score:
            best, best_score = r, score
    panels._root = best
    panels._root_stand = stand
    return best


def components(panels, min_part=MIN_PART):
    """按压痕把面板分成若干连通块，每块在物理上是一张独立的纸。

    抽屉盒的盒身与抽屉、天地盖的盖与底，刀版都画在同一张图上，但中间没有压痕
    相连——它们是两件纸。以前只从 root 折一棵树，其余整块被丢掉（抽屉盒 13 块
    只画出 5 块，丢了 59.7% 的纸面），界面上还标着「精确」。

    占比小于 min_part 的块不算纸件：开窗盒窗口里那块废料、几毫米的加强小翼，
    单独折出来会凭空浮一块纸在盒子中间。
    """
    n = len(panels)
    if not n:
        return []
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for (_ka, _kb), i, j in panels.creases:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    total = sum(panels.area) or 1.0
    out = [g for g in groups.values() if sum(panels.area[i] for i in g) / total >= min_part]
    out.sort(key=lambda g: -sum(panels.area[i] for i in g))
    return out


def _sub_panels(panels, idx):
    """取面板子集，构一张独立的 Panels（索引重排，压痕与 owner 同步重映射）。"""
    pos = {g: k for k, g in enumerate(idx)}
    sub = Panels([panels.polys[i] for i in idx],
                 [panels.keys[i] for i in idx],
                 [((ka, kb), pos[i], pos[j]) for (ka, kb), i, j in panels.creases
                  if i in pos and j in pos],
                 set(getattr(panels, 'glue_creases', set())))
    owner = getattr(panels, 'owner', {})
    sub.owner = {(ka, kb): pos[v] for (ka, kb), v in owner.items() if v in pos}
    sub.stand = getattr(panels, 'stand', None)
    return sub


def fold(panels, angle=90.0, stagger=0.0, with_index=False):
    """沿压痕折起。angle 为折叠角（度），0=平摊，90=成型。

    方向规则：取「父级面板边界上那条压痕的方向」，所有面板一律向同一侧折。
    纸盒的每条压痕都是同向折（从纸的同一面折起来），所以这个统一手性是对的；
    早期版本按「离底面更近」判方向，结果 rsc 折成一条平带——那条路走不通。

    多个连通块各自折叠：刀版上它们本来画在同一张纸的不同位置，折起来后自然
    并排摆着，不需要额外排版；每块有自己的底面（各自 _pick_root）。

    返回 (faces, hinges)；with_index=True 时多返回 order，
    faces[k] 对应 panels.polys[order[k]]（贴图案要用）。
    """
    if not len(panels):
        return ([], [], []) if with_index else ([], [])

    th = math.radians(max(0.0, min(90.0, angle)))
    comps = components(panels)
    faces, lines, order = [], [], []
    for comp in comps:
        # 永远走 _sub_panels：只有一块纸件时也可能有被 components() 丢掉的小碎屑
        # （开窗废料、刀线重描出的窄条），直接在原 panels 上折会让 order 的下标
        # 超出这块纸件的范围。
        sub = _sub_panels(panels, comp)
        root = _pick_root(sub)
        mult = None
        if stagger > 0 and th < math.radians(90.0):
            # 层级越深越晚开始折：0% 全平摊 → 100% 全到位，中间像真的在"折"
            ratio = th / math.radians(90.0)
            depth = _depths(sub, root)
            dmax = max(depth.values()) or 1

            def mult(d, _r=ratio, _D=dmax, _s=stagger):
                return max(0.0, min(1.0, _r * (1.0 + _s * _D) - _s * d))

        f, l, _got, o = _fold_from(sub, root, th, mult)
        faces += f
        lines += l
        order += [comp[k] for k in o]

    if with_index:
        return faces, lines, order
    return faces, lines


def _pt_in_poly(pt, poly):
    x, y = pt
    c = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            if x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
                c = not c
    return c


def panel_lines(panels, segments):
    """把刀版的每一段分派到它所在的面板上 → {面板序号: [((x1,y1),(x2,y2),类型)]}。

    3D 预览要把刀线画在折起来的面上，所以得知道每条线属于哪块面板。面板是沿压痕
    切出来的，裁切线和压痕线本来就是面板的边：先查半边归属表（owner）——一条边
    归哪块面板走；两边都查不到（画在面板中间、不构成任何面的线，比如糊口上胶区、
    撕拉线）就按中点落在哪块面板里算。

    用 arrange() 整理过的边而不是原始线段：一条压痕常常横跨好几块面板，原始线段
    不切开就整条挂到一块面板上，折起来会戳出盒外。
    """
    out = {}
    owner = getattr(panels, 'owner', {})
    for ka, kb, kind in arrange(segments):
        a = (ka[0] / _Q, ka[1] / _Q)
        b = (kb[0] / _Q, kb[1] / _Q)
        pids = {owner.get((ka, kb)), owner.get((kb, ka))}
        pids.discard(None)
        if not pids:
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            pids = {i for i, poly in enumerate(panels.polys) if _pt_in_poly(mid, poly)}
        for pid in pids:
            out.setdefault(pid, []).append((a, b, 'crease' if kind == GLUE_CREASE else kind))
    for s in segments or []:
        if getattr(s, 'kind', 'cut') != LINE_GLUE:
            continue
        a, b = (s.x1, s.y1), (s.x2, s.y2)
        mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        for pid, poly in enumerate(panels.polys):
            if _pt_in_poly(mid, poly):
                out.setdefault(pid, []).append((a, b, LINE_GLUE))
                break
    return out


def fold_dieline(dieline, angle=90.0):
    """从 Dieline 直接折：返回 (faces, hinges)。"""
    return fold(build_panels(dieline.segments), angle)
