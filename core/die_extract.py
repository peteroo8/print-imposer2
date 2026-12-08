# -*- coding: utf-8 -*-
"""从彩稿里自动找出刀线。

为什么需要它
------------
厂里收到的稿子有三种，前两种以前都吃不下来：

1. **有 dao / Die cut 专色层** —— core.ai_import 直接读，最理想；
2. **没有专色层，但设计师把刀线当普通描边画在图案上**（12-08 的「桃酥」稿就是这样：
   纯 RGB 蓝 2pt 一条闭合轮廓 + 另一组颜色画的糊口 + 两条 45° 锁底压痕）。
   按专色名找永远找不到——这就是「识别不出我的刀线」的原因；
3. **什么都没有**，只有一个满版色块拼出来的展开图——这时只能按「有墨轮廓」反推。

所以这里做两条路：

* **矢量路（准）**：把 PDF 里所有描边路径读出来，按端点连通聚簇，挑出「与有墨
  轮廓贴得最紧」的那一簇。簇里贴着轮廓的段记刀线，落在里面的段记压痕，
  内部闭合小环（开窗）也记刀线。几何是原文件的，误差 0。
* **栅格路（兜底）**：整页渲染 → 二值化 → 从页面外 flood fill 找出「纸」→
  剩下的墨区边界用 Moore 邻域描边取出 → Douglas-Peucker 化简 → 近水平/垂直段
  吸附成直角。精度约 1 个像素（≈0.4mm），够拼版和示意，不够交刀模厂精修。

两条路都只用 PIL / pypdf，不引入 numpy、opencv。
"""
import math

from PIL import Image, ImageChops, ImageDraw

from core.consts import LINE_CUT, LINE_CREASE
from core.dieline import Dieline, Seg

PAPER = 244          # 亮度阈值：≥ 这个当纸白
SAT = 14             # 色差阈值：max-min 大于它算彩色墨（浅底纹也算有墨）
MAX_EDGE = 1800      # 分析分辨率（长边像素）；1800 对 1000mm 稿约 1.8px/mm
BOUND_TOL = 2.5      # 判定「贴着轮廓」的容差（mm）
JOIN_TOL = 1.2       # 端点相连的容差（mm）
SNAP_TOL = 2.0       # 悬空端点吸附到刀线上的容差（mm）


# ── 栅格：有墨轮廓 ────────────────────────────────────
def ink_mask(art, max_edge=MAX_EDGE):
    """整页 Art → (墨区二值图(带 1px 白边), 每毫米像素数)。

    「墨」= 比纸白暗，或有色彩。用 ImageChops 做通道比较（C 实现），
    逐像素 Python 循环在 200 万像素上要好几秒。
    """
    im = art.image.convert('RGB')
    k = min(1.0, max_edge / float(max(im.width, im.height)))
    if k < 1.0:
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))),
                       Image.LANCZOS)
    mmpp = im.width / float(art.w) if art.w else 1.0
    r, g, b = im.split()
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    dark = mn.point(lambda v: 255 if v < PAPER else 0)
    sat = ImageChops.subtract(mx, mn).point(lambda v: 255 if v > SAT else 0)
    mask = ImageChops.lighter(dark, sat)
    # 外扩 1px：保证页面外的空白一定连成一片，flood fill 才有起点
    pad = Image.new('L', (mask.width + 2, mask.height + 2), 0)
    pad.paste(mask, (1, 1))
    return pad, mmpp


def _cut_background(mask):
    """把「连到页面外的白」标成 128，留下的白色就是有墨区（可能多块）。"""
    im = mask.copy()
    ImageDraw.floodfill(im, (0, 0), 128, thresh=0)
    return im


def trace_outline(im, limit=None):
    """Moore 邻域描边：取最大那块墨区的外轮廓（像素坐标，顺时针）。"""
    w, h = im.size
    data = im.tobytes()
    limit = limit or 8 * w * h
    if 255 not in data:
        return []
    # 最上一行里最长的一段连续墨：从它开始描，得到的就是外轮廓
    y0 = data.index(255) // w
    row = data[y0 * w:(y0 + 1) * w]
    x0 = row.index(255)
    sx, sy = x0, y0
    dirs = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
    pts = [(sx, sy)]
    cx, cy, d = sx, sy, 6          # 起手朝左
    for _ in range(limit):
        for i in range(8):
            nd = (d + 6 + i) % 8       # 先右转（顺时针），找不到再继续转
            nx, ny = cx + dirs[nd][0], cy + dirs[nd][1]
            if 0 <= nx < w and 0 <= ny < h and data[ny * w + nx] == 255:
                pts.append((nx, ny))
                cx, cy, d = nx, ny, nd
                break
        else:
            break
        if (cx, cy) == (sx, sy) and len(pts) > 8:
            break
    return pts


def _dp(pts, tol):
    """Douglas-Peucker 化简（先闭合，避免首尾被当成一条直线）。"""
    if len(pts) < 3:
        return list(pts)

    def segd(p, a, b):
        ax, ay = a
        bx, by = b
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        if L2 <= 0:
            return math.hypot(p[0] - ax, p[1] - ay)
        t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
        return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))

    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        dmax, kmax = -1.0, i
        for k in range(i + 1, j):
            d = segd(pts[k], pts[i], pts[j])
            if d > dmax:
                dmax, kmax = d, k
        if dmax > tol:
            keep[kmax] = True
            stack.append((i, kmax))
            stack.append((kmax, j))
    return [p for p, k in zip(pts, keep) if k]


def _ortho(poly, tol_mm, min_len):
    """近水平/垂直段吸附成直角，去掉共线中间点和过短的碎段。

    刀版几乎全是正交直线（+少量圆角/45°），吸附之后才像刀版而不是「描边锯齿」。
    """
    pts = [list(p) for p in poly]
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        dx, dy = pts[j][0] - pts[i][0], pts[j][1] - pts[i][1]
        if abs(dy) <= tol_mm and abs(dx) > tol_mm:
            y = (pts[i][1] + pts[j][1]) / 2.0
            pts[i][1] = pts[j][1] = y
        elif abs(dx) <= tol_mm and abs(dy) > tol_mm:
            x = (pts[i][0] + pts[j][0]) / 2.0
            pts[i][0] = pts[j][0] = x
    # 去重复点 + 去共线点
    out = []
    for p in pts:
        if out and abs(p[0] - out[-1][0]) < 0.05 and abs(p[1] - out[-1][1]) < 0.05:
            continue
        out.append(p)
    changed = True
    while changed and len(out) > 4:
        changed = False
        res = []
        m = len(out)
        for i in range(m):
            a, b, c = out[i - 1], out[i], out[(i + 1) % m]
            cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
            short = math.hypot(c[0] - b[0], c[1] - b[1]) < min_len
            if abs(cross) < 0.02 or short:
                changed = True
                continue
            res.append(b)
        if len(res) < 4:
            break
        out = res
    if out and abs(out[0][0] - out[-1][0]) < 0.05 and abs(out[0][1] - out[-1][1]) < 0.05:
        out.pop()
    return [tuple(p) for p in out]


def silhouette(art, max_edge=MAX_EDGE):
    """彩稿 → 有墨轮廓多边形（mm，页面左上原点、y 向下）。取面积最大的那块。"""
    mask, mmpp = ink_mask(art, max_edge)
    filled = _cut_background(mask)
    pts = trace_outline(filled)
    if len(pts) < 8:
        return None, mmpp
    simp = _dp(pts, 1.6)
    poly = [((x - 1) / mmpp, (y - 1) / mmpp) for x, y in simp]
    poly = _ortho(poly, 1.4, 2.5)
    return (poly if len(poly) >= 4 else None), mmpp


# ── 矢量：描边路径 ────────────────────────────────────
def stroke_paths(path, page=0):
    """PDF 里所有「描边」路径：[(颜色键, 线宽pt, 虚线, [(x1,y1,x2,y2)...]), ...]。

    坐标已翻成「页面左上原点、mm、y 向下」，和刀版/图案同一套。
    """
    from pypdf import PdfReader
    from core.ai_import import _Extractor, page_box, MM

    reader = PdfReader(path)
    pages = reader.pages
    if not len(pages):
        return [], 0
    idx = max(0, min(int(page), len(pages) - 1))
    pg = pages[idx]
    mb = page_box(pg)[0]
    top, left = mb[3], mb[0]

    ex = _Extractor(reader, keep_all=True)
    res = pg.get('/Resources', {})
    cont = pg.get_contents()
    if cont is None:
        return [], 0
    if not isinstance(cont, list):
        cont = [cont]
    from pypdf.generic import ContentStream
    for c in cont:
        co = c.get_object()
        try:
            st = ContentStream(co, reader)
        except Exception:
            st = co
        ex.extract(st, res, 0)

    out = []
    for key, w, dash, segs in getattr(ex, 'all', []):
        mm = [((x1 - left) * MM, (top - y1) * MM,
               (x2 - left) * MM, (top - y2) * MM) for x1, y1, x2, y2 in segs]
        if mm:
            out.append((key, w, dash, mm))
    return out, idx


def _dist_to_poly(px, py, poly):
    best = 1e18
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        if L2 <= 0:
            d = math.hypot(px - ax, py - ay)
        else:
            t = ((px - ax) * dx + (py - ay) * dy) / L2
            t = 0.0 if t < 0 else (1.0 if t > 1 else t)
            d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
        if d < best:
            best = d
    return best


def _seg_len(s):
    return math.hypot(s[2] - s[0], s[3] - s[1])


def _boundary_ratio(segs, poly, tol=BOUND_TOL):
    """这组线有多长比例是「贴着有墨轮廓」的。刀模的那一组必然接近 1。"""
    tot = sum(_seg_len(s) for s in segs)
    if tot <= 0:
        return 0.0
    on = 0.0
    for x1, y1, x2, y2 in segs:
        if _dist_to_poly((x1 + x2) / 2.0, (y1 + y2) / 2.0, poly) <= tol:
            on += _seg_len((x1, y1, x2, y2))
    return on / tot


def _clusters(paths, tol=JOIN_TOL):
    """按端点连通把描边段聚簇（一对一的并查集，端点量化到 tol 网格）。"""
    segs, owner = [], []
    for gi, (key, w, dash, mm) in enumerate(paths):
        for s in mm:
            segs.append((s, gi))
            owner.append(gi)
    if not segs:
        return []
    par = list(range(len(segs)))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i

    slots = {}
    for i, (s, _gi) in enumerate(segs):
        for (px, py) in ((s[0], s[1]), (s[2], s[3])):
            k = (int(round(px / tol)), int(round(py / tol)))
            j = slots.get(k)
            if j is None:
                slots[k] = i
            else:
                a, b = find(i), find(j)
                if a != b:
                    par[a] = b
    groups = {}
    for i in range(len(segs)):
        groups.setdefault(find(i), []).append(segs[i][0])
    out = list(groups.values())
    out.sort(key=lambda g: -sum(_seg_len(s) for s in g))
    return out


def _weld(segs, tol=0.8):
    """把相邻端点归并成同一个点，顺手扔掉退化的零长段。

    真实刀线是把圆角细分出来的：一条轮廓里 40 多段只有 0.1~0.3mm 长。直接按
    「短段过滤」会把这些点删掉——轮廓立刻断开，闭合环再也串不起来（实测：128 段
    的轮廓变成一条开链，平摊图一个环都取不到）。归并端点才是对的：几何不变，
    只是把「同一个点」认成同一个点。
    """
    pts = []
    for s in segs:
        pts.append((s[0], s[1]))
        pts.append((s[2], s[3]))
    n = len(pts)
    if not n:
        return []
    par = list(range(n))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i

    for i in range(n):
        xi, yi = pts[i]
        for j in range(i + 1, n):
            xj, yj = pts[j]
            if abs(xi - xj) <= tol and abs(yi - yj) <= tol:
                a, b = find(i), find(j)
                if a != b:
                    par[a] = b
    acc = {}
    for i in range(n):
        r = find(i)
        s = acc.setdefault(r, [0.0, 0.0, 0])
        s[0] += pts[i][0]
        s[1] += pts[i][1]
        s[2] += 1
    rep = {r: (v[0] / v[2], v[1] / v[2]) for r, v in acc.items()}
    out = []
    for k, s in enumerate(segs):
        a = rep[find(2 * k)]
        b = rep[find(2 * k + 1)]
        if abs(a[0] - b[0]) < 0.05 and abs(a[1] - b[1]) < 0.05:
            continue
        out.append((a[0], a[1], b[0], b[1]))
    return out


def _poly_area(poly):
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def _closed(segs, tol=JOIN_TOL):
    return abs(segs[0][0] - segs[-1][2]) <= tol and abs(segs[0][1] - segs[-1][3]) <= tol


def _chains(segs, tol=JOIN_TOL):
    """把线段按端点相连串成链。返回 [(segs, 自由端列表)]。

    自由端 = 只出现一次的端点。闭合环没有自由端 —— 它不可能是压痕。
    """
    n = len(segs)
    if not n:
        return []
    par = list(range(n))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i

    slots = {}
    for i, s in enumerate(segs):
        for k in ((int(round(s[0] / tol)), int(round(s[1] / tol))),
                  (int(round(s[2] / tol)), int(round(s[3] / tol)))):
            j = slots.get(k)
            if j is None:
                slots[k] = i
            else:
                a, b = find(i), find(j)
                if a != b:
                    par[a] = b
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(segs[i])
    out = []
    for g in groups.values():
        cnt = {}
        for s in g:
            for p in ((round(s[0], 1), round(s[1], 1)), (round(s[2], 1), round(s[3], 1))):
                cnt[p] = cnt.get(p, 0) + 1
        free = [p for p, c in cnt.items() if c == 1]
        out.append((g, free))
    return out


def _project(px, py, segs, tol):
    """点投影到最近的线段上；返回 ((qx,qy), 段号, t) 或 None。"""
    best = None
    for i, f in enumerate(segs):
        dx, dy = f[2] - f[0], f[3] - f[1]
        L2 = dx * dx + dy * dy
        if L2 <= 1e-9:
            continue
        t = ((px - f[0]) * dx + (py - f[1]) * dy) / L2
        tc = 0.0 if t < 0 else (1.0 if t > 1 else t)
        qx, qy = f[0] + tc * dx, f[1] + tc * dy
        d = math.hypot(px - qx, py - qy)
        if d <= tol and (best is None or d < best[0]):
            best = (d, i, tc, qx, qy)
    if best is None:
        return None
    return (best[3], best[4]), best[1], best[2]


def _join_chain(chain, free, cuts, tol=SNAP_TOL):
    """把一条压痕链的自由端接到刀线上，并把那条刀线切开。

    真实稿子里压痕端点常常差零点几毫米没接上；不接上，折面板那一步会把这些线
    当「死胡同」，整张刀版就切不出一块块面板（实测：171 段刀线只折出 2 块面）。
    两端都接上的才算压痕——接不上的孤线更可能是版面装饰（细边框、分隔线）。
    """
    segs = [list(s) for s in chain]
    hits = 0
    extra = []
    for p in free:
        got = _project(p[0], p[1], cuts, tol)
        if got is None:
            continue
        (qx, qy), i, t = got
        hits += 1
        if 0.02 < t < 0.98:
            f = cuts[i]
            cuts[i] = (f[0], f[1], qx, qy)
            extra.append((qx, qy, f[2], f[3]))
        for s in segs:
            if abs(s[0] - p[0]) < 0.3 and abs(s[1] - p[1]) < 0.3:
                s[0], s[1] = qx, qy
                break
            if abs(s[2] - p[0]) < 0.3 and abs(s[3] - p[1]) < 0.3:
                s[2], s[3] = qx, qy
                break
    return [tuple(s) for s in segs], extra, hits >= len(free)


# ── 主入口 ────────────────────────────────────────────
def extract(path, page=0, art=None, max_edge=MAX_EDGE):
    """彩稿 → 刀线。返回 dict：

        ok      —— 有没有拿出刀线
        die     —— Dieline（kind='extracted'）或 None
        source  —— 'vector'（原文件描边，精确）/ 'raster'（按图案轮廓反推）
        notes   —— 给人看的说明
        why     —— 失败原因
    """
    from core import pdfart

    out = {'ok': False, 'die': None, 'source': '', 'notes': [], 'why': ''}
    if art is None:
        try:
            art = pdfart.render_page(path, page=page, dpi=150)
        except Exception as e:
            out['why'] = '这一页渲染不出来（%s）' % e
            return out
    if art is None:
        out['why'] = '这一页没有可用的彩稿（空白页或渲染库缺失）'
        return out

    poly, mmpp = silhouette(art, max_edge)
    if poly is None:
        out['why'] = '这页找不到有墨的区域（整页空白？）'
        return out
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    bb = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    # ── 矢量路 ──
    try:
        paths, idx = stroke_paths(path, page)
    except Exception as e:
        paths, idx = [], page
        out['notes'].append('描边路径读不出来（%s），改用图案轮廓。' % e)

    best = None
    for grp in _clusters(paths):
        if len(grp) < 6:
            continue
        r = _boundary_ratio(grp, poly)
        score = r * math.sqrt(sum(_seg_len(s) for s in grp))
        if r >= 0.5 and (best is None or score > best[0]):
            best = (score, r, grp)
    if best is not None:
        _score, ratio, grp = best
        grp = _weld(grp, 0.8)
        cuts = []
        inner = []
        for s in grp:
            if _dist_to_poly((s[0] + s[2]) / 2.0, (s[1] + s[3]) / 2.0, poly) <= BOUND_TOL:
                cuts.append(s)
            else:
                inner.append(s)
        # 压痕：链的两端都要接到刀线上（真刀版的压痕一定从一条刀线走到另一条）
        creases, orphans = [], 0
        for chain, free in _chains(inner):
            if not free:                    # 闭合环 → 开窗或版面框，先不当压痕
                orphans += len(chain)
                continue
            segs2, extra, ok = _join_chain(chain, free, cuts)
            if ok:
                cuts.extend(extra)
                creases.extend(segs2)
            else:
                orphans += len(chain)
        if len(cuts) >= 6:
            die = _make_die(cuts, creases, bb, path, idx, 'vector')
            if die is not None:
                die.notes.insert(0, '刀线：读的是稿件里画好的描边（原文件几何，误差 0）')
                die.notes.append('压痕 %d 段（按「两端都接在刀线上」判定，不看颜色）'
                                 % len(creases))
                if orphans:
                    die.notes.append('另有 %d 段细线落在图案内部、两端没接到刀线，'
                                     '按版面装饰处理（若其中有开窗，请手工补）' % orphans)
                out.update(ok=True, die=die, source='vector')
                return out

    # ── 栅格路 ──
    segs = []
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if math.hypot(x2 - x1, y2 - y1) < 0.6:
            continue
        segs.append(Seg(round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2), LINE_CUT))
    if len(segs) < 6:
        out['why'] = '按图案轮廓只找到 %d 段，不成形' % len(segs)
        return out
    die = Dieline(name='识别刀线', kind='extracted', width=0, height=0, segments=segs)
    x0, y0, w, h = die.bounds
    die.width, die.height = round(w, 2), round(h, 2)
    die.params = {'source': path, 'page': idx, 'extract': 'raster',
                  'origin': (round(x0, 2), round(y0, 2)),
                  'page_mm': (round(art.w, 2), round(art.h, 2))}
    die.notes = [
        '刀线：按「有墨区域的外轮廓」反推（稿子里没有任何刀线描边）',
        '精度约 %.1f mm，够拼版/示意，交刀模厂前请按成品尺寸核对' % (1.0 / mmpp),
        '只有外轮廓、没有压痕线：能看、能拼版、能导出，但折不出立体',
    ]
    die.issues = []
    out.update(ok=True, die=die, source='raster')
    return out


def _make_die(cuts, creases, bb, path, page, source):
    segs = [Seg(round(s[0], 2), round(s[1], 2), round(s[2], 2), round(s[3], 2), LINE_CUT)
            for s in cuts]
    segs += [Seg(round(s[0], 2), round(s[1], 2), round(s[2], 2), round(s[3], 2), LINE_CREASE)
             for s in creases]
    if not segs:
        return None
    die = Dieline(name='识别刀线', kind='extracted', width=0, height=0, segments=segs)
    x0, y0, w, h = die.bounds
    die.width, die.height = round(w, 2), round(h, 2)
    die.params = {'source': path, 'page': page, 'extract': source,
                  'origin': (round(x0, 2), round(y0, 2)), 'bbox': bb}
    die.notes = []
    die.issues = []
    return die
