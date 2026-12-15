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

from PIL import Image, ImageChops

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
    """把「连到页面外的白」标成 128，留下的白色就是有墨区（可能多块）。

    等价于 `ImageDraw.floodfill(im, (0, 0), 128, thresh=0)`，但 PIL 那个实现是
    纯 Python 逐像素、每次邻居都要调一次 `_color_diff`：1800×900 的掩膜实测 636ms，
    占了整条刀线提取的一半以上。这里换成扫描线填充，边界靠 `find/rfind` 在 C 里找
    零值游程，只有「一条游程」才进出 Python 循环，实测 9ms，且结果逐字节相同
    （真实稿子 6226 点轮廓、126 段刀线完全一致）。

    三条下标纪律（我之前在这个算法上连错三次，都只在多行图上才暴露）：
      1. 左右边界一律用**绝对**下标，右端开区间，绝不与行内列号混用；
      2. `rfind` 没命中返回 -1，不能直接 -1+1 当行首，要显式回退成行首；
      3. 切片写回时下标已是绝对的，**不能再加一次 row**。
    """
    w, h = mask.size
    src = mask.tobytes()
    if not src or w <= 0 or h <= 0:
        return mask.copy()

    # 起点像素的值才是「要填掉的色」（PIL 的 floodfill 填的是与 seed 同值的连通区），
    # 其余压成障碍 1。用 translate 查表，整幅图一次 C 循环。
    target = src[0]
    obst = bytearray(src.translate(bytes(0 if v == target else 1 for v in range(256))))

    stack = [0]                                    # 从 (0,0) 起
    while stack:
        idx = stack.pop()
        if obst[idx] != 0:                         # 已是障碍或已填
            continue
        y, x = divmod(idx, w)
        row = y * w
        p = obst.rfind(1, row, row + x)             # 纪律 2
        xl = (p + 1) if p != -1 else row
        k = obst.find(1, row + x, row + w)
        xr = k if k != -1 else row + w
        obst[xl:xr] = b'\x80' * (xr - xl)           # 纪律 1 + 3
        lo0, hi0 = xl - row, xr - row               # 换成行内列号，供上下行用
        for yy in (y - 1, y + 1):
            if not (0 <= yy < h):
                continue
            base = yy * w
            lo, hi = base + lo0, base + hi0
            i = obst.find(0, lo, hi)                # 该范围内每条零游程压一个种子
            while i != -1:
                stack.append(i)
                e = obst.find(1, i, hi)
                i = obst.find(0, e if e != -1 else hi, hi)

    filled = Image.frombytes('L', (w, h), obst.translate(
        bytes(255 if v == 0x80 else 0 for v in range(256))))
    return Image.composite(Image.new('L', (w, h), 128), mask, filled)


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
    """按端点连通把描边段聚簇。返回 [(线段列表, 样式集合)]，长的在前。

    线段列表里每一项是 (线段, 样式)：判「哪一套描边是刀线层」时要按样式分，
    簇里混着刀线层和压痕层（这份稿子蓝=刀线、黑=压痕）时不能只看几何。

    样式要一起带出来：主簇之外的闭合环（提手孔、卡槽）得靠「跟主刀线是同一套
    描边」才敢当刀线收进来，否则营养成分表那种闭合方框也会被当成开窗。
    """
    segs = []
    for key, w, dash, mm in paths:
        st = (key, round(w, 2), bool(dash))
        for s in mm:
            segs.append((s, st))
    if not segs:
        return []
    par = list(range(len(segs)))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i

    slots = {}
    for i, (s, _st) in enumerate(segs):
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
    for i, (s, st) in enumerate(segs):
        g = groups.setdefault(find(i), ([], set()))
        g[0].append((s, st))
        g[1].add(st)
    out = list(groups.values())
    out.sort(key=lambda g: -sum(_seg_len(s) for s, _st in g[0]))
    return out


def _dominant_style(pairs, poly):
    """刀线层是哪一套描边：贴着有墨轮廓最长的那一套。

    设计师常把刀线和压痕画成两种颜色（这份稿子：蓝=刀线、黑=压痕）。几何上
    「贴着有墨轮廓」的那一套就是刀线层，其余的再按几何判压痕还是开窗。
    一套描边都没有贴轮廓时返回 None——那就退回纯几何判，不做样式区分。
    """
    tot = {}
    for s, st in pairs:
        if _dist_to_poly((s[0] + s[2]) / 2.0, (s[1] + s[3]) / 2.0, poly) <= BOUND_TOL:
            tot[st] = tot.get(st, 0.0) + _seg_len(s)
    best, bl = None, 0.0
    for st, L in tot.items():
        if L > bl:
            best, bl = st, L
    return best


def _loop_points(chain, tol=0.3):
    """闭合环的顶点（去重）。"""
    pts = []
    for s in chain:
        for p in ((s[0], s[1]), (s[2], s[3])):
            if not any(abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol for q in pts):
                pts.append(p)
    return pts


def _loop_is_panel(chain, cuts, tol=SNAP_TOL):
    """这条闭合环是不是「一整块面板的折线框」。

    侧面板四周的压痕就是一条画在纸面内部的闭合环，和开窗、版面装饰框长得一模
    一样——只按「闭合环」一律丢掉，侧面板之间就一条折线都没有了。区别在角上：
    折线框的角接在刀线上（面板是从刀线上折出来的），开窗和装饰框四周都是纸，
    角接不到刀线上。再要求至少有一段落在纸面里——整条环都在纸外的是另一块纸
    （糊口那种），不是这只盒子的面板。

    cuts 要先去掉这条环自己的线段：糊口那条环本身就在刀线里，拿它自己当纸面，
    每一段都「在纸里」。
    """
    from core import fold3d
    own = set(chain)
    rest = [s for s in cuts if s not in own]
    if sum(1 for p in _loop_points(chain)
           if _project(p[0], p[1], rest, tol) is not None) < 2:
        return False
    try:
        pan = fold3d.build_panels([Seg(s[0], s[1], s[2], s[3], kind=LINE_CUT)
                                   for s in rest])
    except Exception:
        return False
    if not pan.polys:
        return False
    return any(any(fold3d._pt_in_poly(((s[0] + s[2]) / 2.0, (s[1] + s[3]) / 2.0), p)
                   for p in pan.polys) for s in chain)


def _one_sided(segs, eps=0.6):
    """纸只在单侧的线段 —— 它们在纸的边界上，必然是刀线。

    彩稿的圆角出血会让有墨轮廓和刀线错开好几毫米（这份稿子实测 9.3mm），只按
    「离有墨轮廓近不近」判，会把盖子斜角、糊口斜边这些外轮廓判成压痕，折出来就
    少一块纸。这里用折叠那一步真正用的平面图来判：把整簇当刀线切出纸面，看每条
    线两侧有没有纸。只升级不降级——两侧都有纸的线也可能是被画了两遍的边，
    降成压痕有折坏的风险。
    """
    from core import fold3d
    try:
        pan = fold3d.build_panels([Seg(s[0], s[1], s[2], s[3], kind=LINE_CUT)
                                   for s in segs])
    except Exception:
        return []
    if not pan.polys:
        return []
    out = []
    for s in segs:
        mx, my = (s[0] + s[2]) / 2.0, (s[1] + s[3]) / 2.0
        dx, dy = s[2] - s[0], s[3] - s[1]
        L = math.hypot(dx, dy)
        if L <= 1e-9:
            continue
        nx, ny = -dy / L * eps, dx / L * eps
        a = any(fold3d._pt_in_poly((mx + nx, my + ny), p) for p in pan.polys)
        b = any(fold3d._pt_in_poly((mx - nx, my - ny), p) for p in pan.polys)
        if a != b:
            out.append(s)
    return out


def _style_ok(styles, main_styles):
    """这簇的描边能不能当刀线：跟主刀线同一套，或者压根不上墨。

    零墨量（各通道全 0）的描边印不出来，只可能是工艺层；彩稿里那些闭合图形
    （营养成分表、分隔框）一定带墨，所以不会混进来。
    """
    for key, w, dash in styles:
        if (key, w, dash) in main_styles:
            return True
        col = key[1] if isinstance(key, (tuple, list)) and len(key) > 1 else ()
        if col and all(abs(float(c)) < 1e-6 for c in col):
            return True
    return False


def _inner_loops(clusters, main_i, main_styles, cuts):
    """主簇之外可以当刀线收进来的闭合环：提手孔、卡槽、开窗。返回 [(簇号, 环的线段列表)]。

    三个条件缺一不可：闭合（没有悬空端点）、整个落在纸面内、描边是主刀线那套
    （或零墨量）。少了任何一条，版面上的装饰框都会被当成开窗。
    """
    from core import fold3d
    try:
        pan = fold3d.build_panels([Seg(s[0], s[1], s[2], s[3], kind=LINE_CUT)
                                   for s in cuts])
    except Exception:
        return []
    if not pan.polys:
        return []
    out = []
    for i, (g, st) in enumerate(clusters):
        if i == main_i or len(g) < 3 or not _style_ok(st, main_styles):
            continue
        segs = [s for s, _st in g]
        if any(free for _c, free in _chains(segs)):
            continue
        if not all(any(fold3d._pt_in_poly(((s[0] + s[2]) / 2.0, (s[1] + s[3]) / 2.0), p)
                       for p in pan.polys) for s in segs):
            continue
        out.append((i, _weld(segs, 0.8)))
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
    clusters = _clusters(paths)
    for ci, (grp, styles) in enumerate(clusters):
        if len(grp) < 6:
            continue
        segs = [s for s, _st in grp]
        r = _boundary_ratio(segs, poly)
        score = r * math.sqrt(sum(_seg_len(s) for s in segs))
        if r >= 0.5 and (best is None or score > best[0]):
            best = (score, r, ci)
    if best is not None:
        _score, ratio, ci = best
        pairs, styles = clusters[ci]
        # 刀线层和压痕层常常是两种颜色画的两套描边：先按样式分开，再各自归并
        # 端点（跨样式归并会把压痕的角挪到刀线上，折线框就认不出来了）。
        main_style = _dominant_style(pairs, poly)
        main_raw = [s for s, st in pairs if st == main_style or main_style is None]
        other_raw = [s for s, st in pairs if st != main_style and main_style is not None]
        main_segs = _weld(main_raw, 0.8)
        other_segs = _weld(other_raw, 0.8)
        grp = main_segs + other_segs
        edge = set(_one_sided(grp))
        cuts = []
        inner = []
        for s in grp:
            if s in edge or _dist_to_poly((s[0] + s[2]) / 2.0,
                                          (s[1] + s[3]) / 2.0, poly) <= BOUND_TOL:
                cuts.append(s)
            else:
                inner.append(s)
        # 压痕层里的闭合环 = 一整块面板四周的折线（侧面板就是这样一条环）
        panel = []
        for chain, free in _chains(other_segs):
            if not free and _loop_is_panel(chain, cuts):
                panel.append(chain)
        if panel:
            own = set(s for chain in panel for s in chain)
            cuts = [s for s in cuts if s not in own]
            inner = [s for s in inner if s not in own]
        # 压痕：链的两端都要接到刀线上（真刀版的压痕一定从一条刀线走到另一条）
        creases = [s for chain in panel for s in chain]
        orphans = 0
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
        loops = _inner_loops(clusters, ci, styles, cuts)
        for _i, lp in loops:
            cuts.extend(lp)
        # 和刀线同一套描边、却既不成环也没接到刀线上的碎段：不能闷声丢掉——
        # 设计师画的提手折线就是这样一串虚线，用户得知道软件看见了但没敢用。
        taken = set(i for i, _lp in loops)
        skipped = sum(len(g) for i, (g, st) in enumerate(clusters)
                      if i != ci and i not in taken and _style_ok(st, styles))
        if len(cuts) >= 6:
            die = _make_die(cuts, creases, bb, path, idx, 'vector')
            if die is not None:
                die.notes.insert(0, '刀线：读的是稿件里画好的描边（原文件几何，误差 0）')
                die.notes.append('压痕 %d 段（按「两端都接在刀线上」判定，不看颜色）'
                                 % len(creases))
                if panel:
                    die.notes.append('另认出 %d 块面板的折线框（闭合环，角接在刀线上），已当压痕'
                                     % len(panel))
                if loops:
                    die.notes.append('另在纸面内认出 %d 个闭合环（提手孔/开窗/卡槽），已当刀线'
                                     % len(loops))
                if orphans:
                    die.notes.append('另有 %d 段细线落在图案内部、两端没接到刀线，'
                                     '按版面装饰处理（若其中有开窗，请手工补）' % orphans)
                if skipped:
                    die.notes.append('另有 %d 段和刀线同色的细线画在面板内部、既没连成环'
                                     '也没接到刀线上，没有纳入刀版（提手一类的虚线折线'
                                     '常是这样画的，需要的话请手工补成压痕）' % skipped)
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
