# -*- coding: utf-8 -*-
"""
盒型展开刀版几何引擎（参数化）
确定算法：盒型 + 尺寸 + 结构参数 -> 刀线 / 压痕 / 糊口 / 开窗。
底层逻辑：盒型存在库里，尺寸与结构参数是变量，改一个全图联动重算，
并保证重算后仍是"折得上"的合法盒型。

坐标系：毫米，原点取展开图左上包围盒，x 向右 y 向下。
参数定义与行业依据见 core/params.py。

刀版规则（2026-11 审查后重写）：
  - 外轮廓一律是刀线并闭合成环；翻片与面板的连接边是压痕线，绝不是刀线。
  - 糊口外缘是刀线，LINE_GLUE 只用于标示上胶区域（非裁切线）。
  - 管式盒面板顺序：糊口 | 前 L | 侧 W | 后 L | 侧 W（面板号 0/1/2/3）。

结构依据（FEFCO / ECMA 目录 + pacxio 结构库中经实物打样确认的取值）：
  RTE 反插 ECMA A20.20  顶盖挂后板、底盖挂前板；插舌 min(0.2W+6, 25, H/2) 满宽圆角；
      防尘翼深 min(0.4L, W) 且 ≤ L/2-1；糊口 10~20 且 ≤ W-2，插舌端外沿低 5 斜切。
  STE 正插 ECMA A15.20  上下盖同挂后板。
  1-2-3 锁底 FEFCO 0215 两片主翼深 0.75W；缺口翼在糊口侧，缺口宽 0.45L、深 0.3×主翼深；
      锁舌翼 V 形，锁舌宽 0.42L、长 0.32×主翼深，与缺口对位；侧翼斜边朝缺口翼、带倒钩。
  自动锁底 FEFCO 0713   主翼深 0.75W，外侧 45° 角平分线压痕分出糊胶三角，中央斜肩 + 台阶互锁；
      需 L ≥ W；工厂糊盒机预糊"侧缝 + 底部两处"。
  飞机盒 FEFCO 0427     一体免胶：前后壁角舌折入，侧壁经卷边条内折成双层夹住角舌；
      后壁铰链盖带两侧插耳与插舌；卷边宽 3t+0.5。
  披萨盒（0427 族）     侧壁角舌折入，前壁在角舌外侧折起并经卷边条内折夹住角舌。
  RSC 0201              8 片摇盖等深 W/2，外摇盖在长面板，内摇盖留缝 L-W，槽宽 max(3, 2t)。
  未做：纸厚补偿、插舌根部摩擦锁扣钩刀、飞机盒底板锁槽。
"""
from dataclasses import dataclass, field
import math

from core.params import resolve, param_label
from core.consts import LINE_CUT, LINE_CREASE, LINE_GLUE


@dataclass
class Seg:
    x1: float
    y1: float
    x2: float
    y2: float
    kind: str = LINE_CUT


@dataclass
class Dieline:
    name: str
    kind: str
    width: float
    height: float
    segments: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    params: dict = field(default_factory=dict)   # 本次解析使用的完整参数
    narrowed: list = field(default_factory=list)  # 被结构上限收窄的参数（构建器记录）
    issues: list = field(default_factory=list)    # 生成后自检结果，见 core.selfcheck
    curved: bool = False                          # 含弧形压痕：刚性折叠表达不出弧度
    curved_why: str = ''                          # 上面那条的具体原因（给界面显示）
    flat_part: bool = False                       # 平面件：本身没有折线，靠插接装配
    wrap_sheet: bool = False                      # 包面纸：不是盒子，合盖后是薄薄一片
    shoulders: list = field(default_factory=list)  # 盘类角部肩线：只给 3D 折叠切片用，不进刀版

    @property
    def bounds(self):
        # 缓存：bounds 在绘制/命中中每帧多次调用，线段数可达上千，
        # 每次全量 min/max 会拖慢绘制。缓存后仅在 segments 列表变动时重算。
        cached = getattr(self, '_bounds_cache', None)
        if cached is not None and cached[0] == len(self.segments):
            return cached[1]
        xs, ys = [], []
        for s in self.segments:
            xs.append(s.x1); xs.append(s.x2)
            ys.append(s.y1); ys.append(s.y2)
        if not xs:
            out = (0, 0, 0, 0)
        else:
            xmin, xmax = min(xs), max(xs)
            ymin, ymax = min(ys), max(ys)
            out = (xmin, ymin, xmax - xmin, ymax - ymin)
        self._bounds_cache = (len(self.segments), out)
        return out

    def invalidate_bounds(self):
        """线段坐标或数量变化后调用，使 bounds 缓存失效。"""
        self._bounds_cache = None


def r(v, n=2):
    return round(float(v), n)


def _seg_len(s):
    return math.hypot(s.x2 - s.x1, s.y2 - s.y1)


def _collinear(s, t, cos_lim=0.99):
    """t 是否与 s 共线（同向或反向）——共线邻段延长吞并碎线时不改变走向。"""
    ls, lt = _seg_len(s), _seg_len(t)
    if ls < 1e-9 or lt < 1e-9:
        return False
    cos = ((s.x2 - s.x1) * (t.x2 - t.x1) + (s.y2 - s.y1) * (t.y2 - t.y1)) / (ls * lt)
    return abs(cos) >= cos_lim


def _weld_fragments(segs, min_len=0.5):
    """吸收 <min_len 的链内碎线（45° 倒角/台阶接缝的亚毫米残留台阶段）。

    只动"链内碎线"：至少一端与其他线段相接。齿刀牙等孤立短线（两端无邻段）不动。
    做法是顶点焊接——碎线一端点并到另一端点，退化后删除；所有贴在被移顶点上的线段
    端点一起挪，轮廓连通性不变。位移 <min_len，远低于刀模精度。
    移动端选择：悬空端优先（残根直接收掉）→ 共线邻段一端（精确延长）→
    短邻段一端（短链吸收后变长，防止圆弧弦链被逐段吃掉）。
    """
    merged = 0
    while True:
        ends = {}
        for i, s in enumerate(segs):
            ends.setdefault((s.x1, s.y1), []).append(i)
            ends.setdefault((s.x2, s.y2), []).append(i)
        pick = None
        deleted = False
        for i, s in enumerate(segs):
            ln = _seg_len(s)
            if ln >= min_len - 1e-9:
                continue
            if ln <= 1e-9:
                pick = (i, None, None)
                break
            A, B = (s.x1, s.y1), (s.x2, s.y2)
            nA = [j for j in ends.get(A, ()) if j != i]
            nB = [j for j in ends.get(B, ()) if j != i]
            if not nA and not nB:
                continue                       # 孤立齿刀牙，不动
            stub = (not nA) or (not nB)
            long_ok = any(_seg_len(segs[j]) >= 1.0 for j in nA + nB)
            collA = any(_collinear(s, segs[j]) for j in nA)
            collB = any(_collinear(s, segs[j]) for j in nB)
            if not (stub or long_ok or collA or collB):
                continue                       # 短链（圆弧弦等），不动
            # 护栏：顶点合并后刀线度数不得 >2，否则轮廓两角并点=三岔
            cA = sum(1 for j in nA if segs[j].kind == LINE_CUT) + (1 if s.kind == LINE_CUT else 0)
            cB = sum(1 for j in nB if segs[j].kind == LINE_CUT) + (1 if s.kind == LINE_CUT else 0)
            if cA + cB - (2 if s.kind == LINE_CUT else 0) > 2:
                sameA = any(segs[j].kind == s.kind for j in nA)
                sameB = any(segs[j].kind == s.kind for j in nB)
                if s.kind != LINE_CUT and not sameA and not sameB:
                    # 非刀线孤立小桥（连两个轮廓角的退化压痕/标记）：合并会造三岔，
                    # 这段 <0.5mm 短线本身也无用途，直接删掉
                    del segs[i]
                    merged += 1
                    deleted = True
                    break
                continue
            pick = (i, (A, nA, collA), (B, nB, collB))
            break
        if deleted:
            continue
        if pick is None:
            break
        i, sideA, sideB = pick
        if sideA is None:                      # 零长残段直接删
            del segs[i]
            merged += 1
            continue
        if not sideA[1]:
            move, stay = sideA[0], sideB[0]    # A 悬空：残根收掉
        elif not sideB[1]:
            move, stay = sideB[0], sideA[0]    # B 悬空
        elif sideB[2] and not sideA[2]:
            move, stay = sideB[0], sideA[0]    # B 侧邻段共线：精确延长它
        elif sideA[2] and not sideB[2]:
            move, stay = sideA[0], sideB[0]
        else:
            la = sum(_seg_len(segs[j]) for j in sideA[1])
            lb = sum(_seg_len(segs[j]) for j in sideB[1])
            move, stay = (sideA[0], sideB[0]) if la <= lb else (sideB[0], sideA[0])
        for j, t in enumerate(segs):
            if j == i:
                continue
            if (t.x1, t.y1) == move:
                t.x1, t.y1 = stay
            if (t.x2, t.y2) == move:
                t.x2, t.y2 = stay
        del segs[i]
        merged += 1
    k = 0
    while k < len(segs):                       # 焊接可能造出零长段，清掉
        if _seg_len(segs[k]) <= 1e-9:
            del segs[k]
        else:
            k += 1
    return merged


def box(kind, L, W, H, glue=15, flap=0, tuck=0, overrides=None, **opts):
    """L/W/H=内径(mm)。overrides 为结构参数字典（糊口宽/飞机耳/插舌...）。

    兼容旧接口：glue>0 覆盖糊口宽；tuck>0 覆盖插舌高。
    """
    ov = dict(overrides or {})
    ov.update(opts)
    if glue and float(glue) != 15:
        ov.setdefault('glue_w', float(glue))
    if tuck and float(tuck) > 0:
        ov.setdefault('tuck_h', float(tuck))
    v = resolve(kind, L, W, H, ov)
    g = Dieline(name=KIND_NAMES.get(kind, kind), kind=kind, width=0, height=0, params=v)
    fn = _BUILDERS.get(kind)
    if not fn:
        g.notes.append('未知盒型：' + str(kind))
        return g
    fn(g, v)
    _weld_fragments(g.segments)                # 吸收倒角接缝的亚毫米碎线
    g.invalidate_bounds()
    x, y, w, h = g.bounds
    g.width, g.height = r(w), r(h)
    self_check(g, ov)
    return g


def self_check(g, requested=None):
    """生成即体检。

    以前 core.validate 只在「刀版自检」按钮里跑：改个参数，刀线重排，没人再清
    一次。自交的刀版割样机走错路径，一张版纸就废了。这里把校验挂到生成出口，
    结果落 g.issues / g.notes，界面标红；不弹窗、不阻断，判断留给用户。

    局部导入：selfcheck 依赖 validate，validate 依赖 consts，顶层互相导入会
    在模块加载期成环。
    """
    from core import selfcheck
    # 提示里要给用户"我填了多少"：v 里的值已被 schema 上下限收过一道，
    # 真正的原值只留在 requested 里
    for n in g.narrowed:
        raw = (requested or {}).get(n.get('key'))
        if raw not in (None, ''):
            try:
                n['want'] = round(float(raw), 2)
            except (TypeError, ValueError):
                pass
    g.issues = selfcheck.check(g)
    for line in reversed(selfcheck.lines(g.issues)):
        g.notes.insert(0, line)
    return g.issues


# ── 绘图原语 ──────────────────────────────────────────────

def _clamp(x, lo, hi):
    if hi < lo:
        return lo
    return max(lo, min(hi, x))


def _num(v, key, default):
    x = v.get(key, None)
    if x is None or x == '':
        return float(default)
    return float(x)


def _pk(g, v, key, default, lo, hi, why=''):
    """取结构参数并按 [lo, hi] 钳制；被收窄时记进 g.narrowed，界面会提示。

    单参数落在 schema 范围内合法，不代表这个组合做得出来：防尘翼填 200，
    两翼必然对穿，只能取 长/2-1。以前这里静默 _clamp，用户以为刀版就是他
    填的尺寸，上机才发现差一大截。上限公式就地保留，只多记一笔。
    """
    want = _num(v, key, default)
    got = _clamp(want, lo, hi)
    if abs(got - want) > 0.05:
        g.narrowed.append({'key': key, 'label': param_label(key),
                           'want': round(want, 2), 'got': round(got, 3), 'why': why})
    return got


def _add(g, x1, y1, x2, y2, kind=LINE_CUT):
    g.segments.append(Seg(r(x1), r(y1), r(x2), r(y2), kind))


def _poly(g, pts, kind=LINE_CUT, close=True):
    """按顶点顺序连线；自动跳过重合的退化顶点。"""
    clean = []
    for p in pts:
        p = (r(p[0]), r(p[1]))
        if not clean or clean[-1] != p:
            clean.append(p)
    if close and len(clean) > 1 and clean[0] == clean[-1]:
        clean.pop()
    n = len(clean)
    if n < 2:
        return
    for i in range(n - 1 + (1 if close else 0)):
        a, b = clean[i], clean[(i + 1) % n]
        _add(g, a[0], a[1], b[0], b[1], kind)


def _creases(g, lines):
    for x1, y1, x2, y2 in lines:
        _add(g, x1, y1, x2, y2, LINE_CREASE)


def _arc_pts(p0, p1, sag, n=16):
    """圆弧采样：p0 → p1，矢高 sag（>0 向行进方向左侧鼓，<0 向右）。返回含端点的点列。"""
    if sag == 0 or _dist(p0, p1) < 1e-9:
        return [p0, p1]
    s = abs(sag)
    c = _dist(p0, p1)
    R = (s * s + (c / 2) ** 2) / (2 * s)
    nx, ny = -(p1[1] - p0[1]) / c, (p1[0] - p0[0]) / c
    if sag < 0:
        nx, ny = -nx, -ny
    mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
    cx, cy = mx - nx * (R - s), my - ny * (R - s)
    a0 = math.atan2(p0[1] - cy, p0[0] - cx)
    a1 = math.atan2(p1[1] - cy, p1[0] - cx)
    am = math.atan2(my + ny * s - cy, mx + nx * s - cx)
    if ((am - a0) % (2 * math.pi)) <= ((a1 - a0) % (2 * math.pi)) + 1e-9:
        sweep = (a1 - a0) % (2 * math.pi)          # 逆时针经过鼓点
    else:
        sweep = -((a0 - a1) % (2 * math.pi))       # 顺时针
    return [(cx + R * math.cos(a0 + sweep * k / n),
             cy + R * math.sin(a0 + sweep * k / n)) for k in range(n + 1)]


def _circle(g, cx, cy, rad, kind=LINE_CUT, n=16):
    if rad <= 0:
        return
    # 小圆自适应分段：弦长≈2π·rad/n 保持 ≥0.7mm，避免碎线
    n = max(8, min(n, int(2 * math.pi * rad / 0.7)))
    pts = [(cx + rad * math.cos(2 * math.pi * k / n),
            cy + rad * math.sin(2 * math.pi * k / n)) for k in range(n)]
    _poly(g, pts, kind, close=True)


def _round_rect(g, x, y, w, h, radius, kind):
    rr = max(0, min(radius, w / 2, h / 2))
    pts = []
    corners = [(x + w - rr, y + rr, -90, 0), (x + w - rr, y + h - rr, 0, 90),
               (x + rr, y + h - rr, 90, 180), (x + rr, y + rr, 180, 270)]
    for cx, cy, a0, a1 in corners:
        for k in range(5):
            a = math.radians(a0 + (a1 - a0) * k / 4)
            pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    _poly(g, pts, kind, close=True)


def _dist(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _rounded(pts, rads):
    """多边形拐角倒圆：rads[i] 为第 i 个顶点的圆角半径（0=尖角），用二次贝塞尔逼近圆弧。"""
    out = []
    m = len(pts)
    for i, p in enumerate(pts):
        rad = rads[i] if i < len(rads) else 0.0
        if rad <= 0 or i == 0 or i == m - 1:
            out.append(p)
            continue
        a, b, c = pts[i - 1], p, pts[i + 1]
        d1, d2 = _dist(a, b), _dist(b, c)
        if d1 < 1e-9 or d2 < 1e-9:
            out.append(b)
            continue
        rr = min(rad, d1 * 0.45, d2 * 0.45)
        t1 = (b[0] + (a[0] - b[0]) / d1 * rr, b[1] + (a[1] - b[1]) / d1 * rr)
        t2 = (b[0] + (c[0] - b[0]) / d2 * rr, b[1] + (c[1] - b[1]) / d2 * rr)
        out.append(t1)
        n = max(1, min(4, int(rr / 1.5)))
        for k in range(1, n):
            t, u = k / n, 1 - k / n
            out.append((u * u * t1[0] + 2 * u * t * b[0] + t * t * t2[0],
                        u * u * t1[1] + 2 * u * t * b[1] + t * t * t2[1]))
        out.append(t2)
    return out


def _perf(g, x1, x2, y, dash=2.0, gap=2.0):
    """齿刀/撕拉线：用短线段示意（首尾对齐到 x1/x2）。尾段不足 0.5 并入前齿，避免碎线。"""
    x = x1
    while x < x2 - 0.5:
        e = min(x + dash, x2)
        if x2 - e < 0.5:
            e = x2
        _add(g, x, y, e, y)
        x = e + gap


# ── 管式盒通用件：盒身 / 端部封口 ───────────────────────────
_DUST_OFF = 1.0     # 防尘翼压线相对盖压线的内移量（侧板该端缩短这么多）
_LOCK_RELIEF = 0.5  # 锁底主翼根部让位 = 0.5×纸厚 + 0.5


def _body(g, v, lock_bottom=False):
    """管式盒身：糊口 + 四面板（前 L / 侧 W / 后 L / 侧 W）+ 右侧刀线。返回面板分界 x 列表。

    糊口不缩进、两端到压线角：插舌端外沿低 5 直线斜切；锁底端外沿高 20 圆弧到压线角。
    """
    L, W, H = v['L'], v['W'], v['H']
    gw = _pk(g, v, 'glue_w', 15, 0.0, max(0.0, W - 2), '≤宽-2')
    bev = min(5.0, H * 0.15)
    xs = [gw, gw + L, gw + L + W, gw + 2 * L + W, gw + 2 * L + 2 * W]
    if gw > 0:
        _add(g, 0.0, bev, gw, 0.0)
        _add(g, 0.0, bev, 0.0, H - (min(20.0, max(2.0, H - bev - 10.0)) if lock_bottom else bev))
        if lock_bottom:
            gh = min(20.0, max(2.0, H - bev - 10.0))
            rad = (gw * gw + gh * gh) / (2 * gw)
            a0, a1 = math.pi, math.atan2(gh, gw - rad)
            arc = [(rad + rad * math.cos(a0 + (a1 - a0) * k / 6),
                    H - gh + rad * math.sin(a0 + (a1 - a0) * k / 6)) for k in range(7)]
            _poly(g, arc, close=False)
        else:
            _add(g, 0.0, H - bev, gw, H)
        _add(g, gw, 0.0, gw, H, LINE_CREASE)
        ix, iy = max(1.0, gw * 0.12), bev + max(1.0, (H - 2 * bev) * 0.04)
        if gw - 2 * ix > 1 and H - 2 * iy > 1:
            _poly(g, [(ix, iy), (gw - ix, iy), (gw - ix, H - iy), (ix, H - iy)], LINE_GLUE)
    else:
        _add(g, 0.0, 0.0, 0.0, H)
    _creases(g, [(xx, 0.0, xx, H) for xx in xs[1:-1]])
    _add(g, xs[-1], 0.0, xs[-1], H)
    return xs


_PLAIN = ('plain',)


def _dust_pts(ws, dep, L, lock=True):
    """防尘翼外轮廓（标准刀版形状）。局部坐标：u 沿压线、从靠盖一侧量起；v 向外。

    靠盖一侧根部 45° 小让位后几乎直着到顶；靠插舌一侧顶角收进 0.1944×宽并倒圆，
    斜下到根部前的卡口再竖直回到压线（lock=False 时斜边直接到根部）。
    """
    e, a = 1.0, 2.12
    h, k = max(2.0, L / 30.0), 2.83
    if lock and dep < h + k + 3.0:
        lock = False
    corner = (ws * 0.8056, dep)
    foot = ([(ws - e - k, h + k), (ws - e, h), (ws - e, 0.0)] if lock else [(ws - e, 0.0)])
    sl = math.hypot(foot[0][0] - corner[0], foot[0][1] - corner[1])
    c = min(5.0, 0.4 * sl, 0.4 * (corner[0] - 5.0))
    pts = [(e, 0.0), (e + a, a), (max(5.0, e + a), dep), corner] + foot
    return _rounded(pts, [0, 0, 0, max(0.0, c)] + [0] * len(foot))


def _end(g, xs, ye, s, spec, L=0.0):
    """沿盒身一条横边（y=ye，s=-1 向上 / +1 向下）画端部封口，相邻翻片之间自动补刀线。

    spec 每面板一项：
      ('plain',)                        平直刀线
      ('lid', depth, tuck, radius)      盖板 + 满宽圆角插舌（tuck=0 则无插舌）
      ('dust', depth, lid_right, lock)  防尘翼；lid_right=盖在该面板右侧
      ('tab', off, width, height, bev)  居中吊耳
      ('notch', r)                      半圆拇指缺口
      ('rect', depth, inset)            矩形翻片，两侧内缩 inset
      ('seal', depth, band)             糊底翻片 + 近自由边上胶带
    """
    cur = xs[0]
    off = _DUST_OFF

    def run(t):
        nonlocal cur
        if t - cur > 1e-6:
            _add(g, cur, ye, t, ye)
        cur = t

    for i, sp in enumerate(spec):
        a, b = xs[i], xs[i + 1]
        k = sp[0]
        if k == 'plain':
            continue
        if k == 'lid':
            dep, tf, tr = max(1.0, sp[1]), max(0.0, sp[2]), max(0.0, sp[3])
            run(a)
            d = ye + s * dep
            if tf > 0:
                t = ye + s * (dep + tf)
                pts = [(a, ye), (a, d), (a, t), (b, t), (b, d), (b, ye)]
                _poly(g, _rounded(pts, [0, 0, tr, tr, 0, 0]), close=False)
                _add(g, a, d, b, d, LINE_CREASE)
            else:
                _poly(g, [(a, ye), (a, d), (b, d), (b, ye)], close=False)
            _add(g, a, ye, b, ye, LINE_CREASE)
            cur = b
        elif k == 'dust':
            dep, side, lock = sp[1], sp[2], sp[3]
            if dep < 4.0 or (b - a) < 8.0:
                continue
            run(a)
            loc = _dust_pts(b - a, dep, L, lock)
            y0 = ye + s * off
            if side > 0:
                pts = [(b - u, y0 + s * w) for u, w in reversed(loc)]
            else:
                pts = [(a + u, y0 + s * w) for u, w in loc]
            _add(g, a, ye, a, y0)
            _add(g, a, y0, pts[0][0], y0)
            _poly(g, pts, close=False)
            _add(g, pts[-1][0], y0, b, y0)
            _add(g, b, y0, b, ye)
            _add(g, a + 1.0, y0, b - 1.0, y0, LINE_CREASE)
            cur = b
        elif k == 'tab':
            wid, hgt = min(sp[2], (b - a) * 0.8), sp[3]
            if hgt <= 0.5:
                continue
            bev = min(sp[4], wid * 0.3, hgt * 0.8)
            x1, x2 = a + sp[1] - wid / 2, a + sp[1] + wid / 2
            run(x1)
            _poly(g, [(x1, ye), (x1 + bev, ye + s * hgt), (x2 - bev, ye + s * hgt), (x2, ye)],
                  close=False)
            _add(g, x1, ye, x2, ye, LINE_CREASE)
            cur = x2
        elif k == 'notch':
            rad = _clamp(sp[1], 0.0, (b - a) * 0.2)
            cx = (a + b) / 2
            if rad > 0.2:
                run(cx - rad)
                # 半圆拇指缺口 = 从壁边往里切掉的半圆（切口向内）。
                # 原实现是 + s*rad*sin，弧线凸到纸边外侧 = 长出一个 8mm 半圆舌片，
                # 而且没有压痕、折不动 —— 套筒壁高因此从 80 变成 96，折出来是
                # 200×96×140 的怪盒（2026-12-14 的 sleeve 缺陷）。
                _poly(g, [(cx + rad * math.cos(math.pi - math.pi * j / 8),
                           ye - s * rad * math.sin(math.pi - math.pi * j / 8))
                          for j in range(9)],
                      close=False)
                cur = cx + rad
        elif k == 'rect':
            dep, ins = max(0.5, sp[1]), max(0.0, min(sp[2], (b - a) / 2 - 0.5))
            run(a + ins)
            d = ye + s * dep
            _poly(g, [(a + ins, ye), (a + ins, d), (b - ins, d), (b - ins, ye)], close=False)
            _add(g, a + ins, ye, b - ins, ye, LINE_CREASE)
            cur = b - ins
        elif k == 'seal':
            dep, band = max(1.0, sp[1]), max(0.0, sp[2])
            ins, m = 1.0, 1.5
            run(a + ins)
            d = ye + s * dep
            _poly(g, [(a + ins, ye), (a + ins, d), (b - ins, d), (b - ins, ye)], close=False)
            _add(g, a + ins, ye, b - ins, ye, LINE_CREASE)
            if band - 2 * m > 1 and (b - a) - 2 * (ins + m) > 1:
                _poly(g, [(a + ins + m, d - s * m), (b - ins - m, d - s * m),
                          (b - ins - m, d - s * (band - m)), (a + ins + m, d - s * (band - m))],
                      LINE_GLUE)
            cur = b - ins
    run(xs[-1])


def _tuck_vals(g, v):
    """插舌 / 防尘翼 / 盖深（经实物打样确认的取值，含越界保护）。"""
    L, W, H = v['L'], v['W'], v['H']
    tf = _pk(g, v, 'tuck_h', min(0.2 * W + 6, 25, 0.5 * H), 0.0, max(0.0, H - 2), '≤高-2')
    tr = _clamp(_num(v, 'tuck_r', min(5.0, tf / 2)), 0.0, tf / 2)
    dh = _pk(g, v, 'dust_h', min(0.4 * L, W), 0.0, max(0.0, L / 2 - 1), '≤长/2-1，两翼不相碰')
    return tf, tr, dh, W


def _tube_core(g, v, top_lid=2, bottom_lid=0, top_tab=None, bottom=None):
    """管式盒通用骨架：盖板所在面板号 top_lid / bottom_lid（-1=该端无盖）。

    bottom：None=插舌底；'glue'=糊底；'snaplock'=1-2-3 锁底；'autolock'=自动锁底。
    """
    L, W, H = v['L'], v['W'], v['H']
    xs = _body(g, v, bottom in ('snaplock', 'autolock'))
    tf, tr, dh, lid_d = _tuck_vals(g, v)
    lid = ('lid', lid_d, tf, tr)

    def spec(lid_at, extra, lock):
        out = []
        for i in range(4):
            if extra is not None and extra[0] == i:
                out.append(extra[1])
            elif i == lid_at:
                out.append(lid)
            elif i in (1, 3):
                side = 1 if (lid_at == i + 1 or (lid_at < 0 and i == 3)) else -1
                out.append(('dust', dh, side, lock))
            else:
                out.append(_PLAIN)
        return out

    _end(g, xs, 0.0, -1, spec(top_lid, top_tab, top_lid >= 0), L)
    if bottom == 'snaplock':
        _snap_bottom(g, xs, H, v)
    elif bottom == 'autolock':
        _auto_bottom(g, xs, H, v)
    elif bottom == 'glue':
        sp = spec(-1, None, False)
        dep = max(2.0, W - 2.0)
        sp[0] = ('seal', dep, _clamp(_num(v, 'glue_band', 12), 0, dep / 2))
        sp[2] = ('rect', dep, 1.0)
        for i in (1, 3):
            sp[i] = ('rect', max(1.0, W / 2 - 1), 0.5)
        _end(g, xs, H, 1, sp, L)
    else:
        _end(g, xs, H, 1, spec(bottom_lid, None, bottom_lid >= 0), L)
    return xs, (tf, tr, dh, lid_d)


def _snap_bottom(g, xs, H, v):
    """1-2-3 锁底（FEFCO 0215，免胶）。底部压线在 y=H，各翼向下伸。

    ① 先折糊口侧（面板 0）带矩形缺口的翼；② 两片侧翼折进它下面（斜边朝缺口翼，末端倒钩）；
    ③ 最后折面板 2 的 V 形锁舌翼，锁舌与缺口精确对位、塞进缺口翼卡住。
    """
    L, W, T = v['L'], v['W'], v.get('T', 0.5)
    r0, off = 0.5 * T + _LOCK_RELIEF, _DUST_OFF
    major = _clamp(_num(v, 'major_depth', 0.75 * W), max(3.0, 0.5 * W), max(3.5, 0.95 * W))
    nw = min(_num(v, 'notch_w', 0.45 * L), max(4.0, L - 2 * r0 - 10)) / 2
    nd = _clamp(_num(v, 'notch_d', 0.3 * major), 1.5, max(1.5, major - 2))
    minor = _clamp(_num(v, 'minor_depth', min(0.5 * W, 0.5 * L - 1)), 3.0, max(3.0, 0.5 * L - 1))
    slant, hook, kk = 0.45 * W, min(3.0, 0.06 * W), 0.75
    hw = min(_num(v, 'tongue_w', 0.42 * L), max(3.0, 2 * nw - 1)) / 2
    tl = _clamp(_num(v, 'tongue_len', 0.32 * major), 3.0, max(3.0, major - 2))
    tr = min(3.0, tl / 3, hw * 0.8)
    xb0, xb1, xa1, xf1, xs1 = xs
    cb, cf = (xb0 + xb1) / 2, (xa1 + xf1) / 2
    Y = lambda d: H + d
    pts = [(xb0, H), (xb0 + r0, H), (xb0 + r0, Y(major)), (cb - nw, Y(major)),
           (cb - nw, Y(major - nd)), (cb + nw, Y(major - nd)), (cb + nw, Y(major)),
           (xb1 - r0, Y(major)), (xb1 - r0, H), (xb1, H), (xb1, Y(off)),
           (xb1 + slant, Y(kk * minor)), (xb1 + slant - hook, Y(minor)),
           (xa1 - r0, Y(minor)), (xa1 - r0, Y(off)), (xa1, Y(off)), (xa1, H)]
    tongue = _rounded([(xa1 + r0, H), (cf - hw, Y(major - tl)), (cf - hw, Y(major)),
                       (cf + hw, Y(major)), (cf + hw, Y(major - tl)), (xf1 - r0, H)],
                      [0, 0, tr, tr, 0, 0])
    pts += tongue
    pts += [(xf1, H), (xf1, Y(off)), (xf1 + r0, Y(off)), (xf1 + r0, Y(minor)),
            (xs1 - slant + hook, Y(minor)), (xs1 - slant, Y(kk * minor)), (xs1, Y(off)), (xs1, H)]
    _poly(g, pts, close=False)
    _creases(g, [(xb0 + r0, H, xb1 - r0, H), (xb1, Y(off), xa1 - r0, Y(off)),
                 (xa1 + r0, H, xf1 - r0, H), (xf1, Y(off), xs1, Y(off))])
    g.notes.append('锁底(1-2-3)：主翼深 %.1f(0.75宽) · 缺口 %.1f×%.1f · 锁舌 %.1f×%.1f · 侧翼 %.1f '
                   '· 成型：缺口翼→侧翼→锁舌翼' % (major, 2 * nw, nd, 2 * hw, tl, minor))


def _auto_bottom(g, xs, H, v):
    """自动锁底（FEFCO 0713）。工厂糊盒时预粘，撑开成筒即自动成型。

    两片主翼深 0.75×跨越方向尺寸，外侧端各有一条 45° 角平分线压痕分出糊胶三角
    （内面粘到相邻侧翼外面）；主翼自由边：一段全深齿 → 正中 45° 斜肩 + 竖直台阶，
    两片主翼在台阶处互锁。糊胶三角的直角边 = 跨越方向/2，必须放进主翼所在面板内，
    故主翼恒放在较宽的一对板上（宽 > 长时自动换向，避免刀线回折自交）。
    """
    L, W, T = v['L'], v['W'], v.get('T', 0.5)
    r0, off = 0.5 * T + _LOCK_RELIEF, _DUST_OFF
    xb0, xb1, xa1, xf1, xs1 = xs
    bounds = ((xb0, xb1), (xb1, xa1), (xa1, xf1), (xf1, xs1))
    swap = L < W                       # 宽 > 长：主翼改挂宽面板（面板 1、3）
    major_idx = (1, 3) if swap else (0, 2)
    Q = min(L, W)                      # 主翼折叠跨越的底边方向
    P = max(L, W)                      # 主翼所在面板宽度
    R = Q / 2
    D = _clamp(_num(v, 'major_depth', 0.75 * Q), R + 3, max(R + 4, Q - 3))
    step = _clamp(_num(v, 'lock_step', max(0.0, min(4.0, 0.32 * (D - R)))), 0.0, max(0.0, D - R))
    inset = max(0.0, 0.2 * Q - 2)
    gl = 2.0
    room = P / 2 - inset - 5.0
    if D - R - step > room:
        step, D = 0.0, max(R + 1.0, R + room)
        if D - R > room:
            g.notes.append('自动锁底：面板过窄，底部结构仅供参考')
    # 锁钩深 2c−gl 不得探出翼上沿（D 兜底收窄后 c 必须跟着收），且不越过台阶高 R；
    # 45° 肩线到达翼顶的 x1−2R+D 不得越过锁钩竖段 x1−gl（否则顶边回折穿线）→ D ≤ 2R−gl
    D = min(D, 2 * R - gl)
    # step 原先按未压缩的 D 取的（上限 D0−R），D 被上面这行压小后必须跟着收，
    # 否则台阶顶点 y=H+R+step 冲出翼顶 y=H+D，与翼顶线交叉成自交。
    step = min(step, max(0.0, D - R))
    c = max(0.8, min(5.0, (D + gl) / 2 - 0.25, R))
    Y = lambda d: H + d

    def major(x0, x1):
        xm = 0.5 * (x0 + x1)
        return [(x0 + r0, H), (x0 + inset, Y(D)), (xm - (D - R - step), Y(D)), (xm, Y(R + step)),
                (xm, Y(R)), (x1 - R, Y(R)), (x1 - 2 * R + D, Y(D)), (x1 - gl, Y(D)),
                (x1 - gl, Y(2 * c - gl)), (x1 - c, Y(c)), (x1, H)]

    def side(x0, x1):
        return [(x0, Y(off)), (x0 + R / 3, Y(R)), (x1 - R, Y(R)), (x1, Y(off))]

    # 拼装下沿线：到主翼面板时从压线角 (x, H) 进，到侧翼面板时从让位高度 (x, Y(off)) 进。
    # 起点恒与糊口刀线终点 (xb0, H) 相接；首面板是侧翼时显式补 (xb0, H)→(xb0, Y(off)) 竖段，
    # 否则宽>长换向后糊口与下沿线之间留 off 宽断口（刀路断开）。
    if 0 in major_idx:
        pts = [(xb0, H)]
    else:
        pts = [(xb0, H), (xb0, Y(off))]
    for i, (x0, x1) in enumerate(bounds):
        pts += (major if i in major_idx else side)(x0, x1)[1:]
        if i < 3:
            pts.append((bounds[i + 1][0], H) if (i + 1) in major_idx else (bounds[i + 1][0], Y(off)))
        else:
            pts.append((xs1, H))
    _poly(g, pts, close=False)
    cre = []
    for i, (x0, x1) in enumerate(bounds):
        if i in major_idx:
            cre.append((x0 + r0, H, x1, H))
        else:
            cre.append((x0, Y(off), x1, Y(off)))
    for i in major_idx:                # 主翼外端 45° 角平分线压痕
        x0, x1 = bounds[i]
        cre.append((x1 - c, Y(c), x1 - R, Y(R)))
    _creases(g, cre)
    for i in ((0, 2) if swap else (1, 3)):   # 侧翼面板上的涂胶区：糊胶三角折过来压在这里
        x0 = bounds[i][0]
        _poly(g, [(x0 + c, Y(c - off)), (x0 + R, Y(R - off)), (x0 + D, Y(2 * R - off - D)),
                  (x0 + D, Y(gl - off)), (x0 + 2 * c - gl, Y(gl - off))], LINE_GLUE)
    g.notes.append('自动锁底：主翼深 %.1f · 台阶 %.1f · 糊胶三角 45° 角平分线%s'
                   ' · 需糊盒机做侧缝 + 底部两处涂胶(红点线)'
                   % (D, step, ' · 宽>长已换向（主翼在宽面板）' if swap else ''))


# ── 各盒型构建器：全部从参数字典 v 取值 ─────────────────────

def _tube_box(g, v, top_lid, bottom_lid, bottom=None, top_tab=None, text=''):
    xs, (tf, tr, dh, lid_d) = _tube_core(g, v, top_lid, bottom_lid, top_tab, bottom)
    g.notes.append('%s插舌 %.1f(圆角%.1f) · 盖深 %.1f · 防尘翼 %.1f' % (text, tf, tr, lid_d, dh))
    return xs


def _tube(g, v):
    """双插盒（反插 RTE）：上盖铰链在后板、下盖铰链在前板。"""
    _tube_box(g, v, 2, 0, text='反插：')


def _rsc(g, v):
    """平口箱 RSC（FEFCO 0201）：8 片摇盖等深 W/2；外摇盖在中线碰头，内摇盖留缝。"""
    L, W, H, T = v['L'], v['W'], v['H'], v.get('T', 0.5)
    fh = _clamp(_num(v, 'flap_h', W / 2), 2, W / 2)
    slot = _clamp(_num(v, 'flap_gap', max(3, 2 * T)), 1, 12)
    xs = _body(g, v)
    spec = [('rect', fh, slot / 2)] * 4
    _end(g, xs, 0.0, -1, spec, L)
    _end(g, xs, H, 1, spec, L)
    g.notes.append('平口箱(0201)：摇盖 %.1f=W/2，外摇盖(长面板)碰头、内摇盖留缝 %.1f · 槽宽 %.1f'
                   % (fh, max(0.0, L - W), slot))


def _hanger(g, v):
    """挂耳盒：正插盒身 + 前板上方吊耳与吊孔。"""
    L = v['L']
    ear = _clamp(_num(v, 'ear_h', min(L * 0.3, 25)), 3, 80)
    wid = min(L * 0.5, 34)
    hr = _clamp(_num(v, 'hole_r', min(6, ear * 0.3)), 0, min(ear * 0.3, wid * 0.3))
    xs, _ = _tube_core(g, v, 2, 2, top_tab=(0, ('tab', L / 2, wid, ear, 3.0)))
    if hr > 0:
        _circle(g, xs[0] + L / 2, -ear * 0.5, hr)
    g.notes.append('挂耳盒(正插)：吊耳 %.1f×%.1f · 吊孔 r%.1f' % (wid, ear, hr))


def _windowbox(g, v):
    """开窗盒：反插盒身 + 前面板圆角开窗（距压线 ≥6）。"""
    L, H = v['L'], v['H']
    xs, _ = _tube_core(g, v, 2, 0)
    ww = _pk(g, v, 'win_w', L * 0.5, 3, max(3.0, L - 12), '离压线≥6')
    hh = _pk(g, v, 'win_h', H * 0.35, 3, max(3.0, H - 12), '离压线≥6')
    rr = _num(v, 'win_r', 3)
    cx = _clamp(_num(v, 'win_cx', L / 2), ww / 2 + 6, max(ww / 2 + 6, L - ww / 2 - 6))
    cy = _clamp(_num(v, 'win_cy', H / 2), hh / 2 + 6, max(hh / 2 + 6, H - hh / 2 - 6))
    _round_rect(g, xs[0] + cx - ww / 2, cy - hh / 2, ww, hh, rr, LINE_CUT)
    g.notes.append('开窗盒：窗口 %.1f×%.1f 圆角%.1f（距折线≥6）' % (ww, hh, rr))


def _zip(g, v):
    """拉链撕拉盒：反插盒身 + 三面齿刀撕拉线（后板不断，撕开即成铰链翻盖）。"""
    xs, (tf, tr, dh, lid_d) = _tube_core(g, v, 2, 0)
    zp = _clamp(_num(v, 'zip_pos', v['H'] * 0.25), 3, v['H'] - 3)
    for i in (0, 1, 3):
        _perf(g, xs[i], xs[i + 1], zp)
    g.notes.append('拉链撕拉盒：撕拉线距顶 %.1f（齿刀短线示意，后板不断）· 插舌 %.1f' % (zp, tf))


def _sidetuck(g, v):
    """侧插盒（正插 STE）：上下盖板同铰链于后板，插舌同侧插入。"""
    _tube_core(g, v, 2, 2)
    g.notes.append('正插：上下盖同铰链于后板')


def _crashlock(g, v):
    """自动锁底盒：反插盖 + 自动锁底（工厂预粘，撑开即成型）。"""
    _tube_box(g, v, 2, -1, bottom='autolock', text='')


def _snaplock(g, v):
    """1-2-3 锁底盒：反插盖 + 手工三步锁合底，免胶。"""
    _tube_box(g, v, 2, -1, bottom='snaplock', text='')


def _hinge(g, v):
    """翻盖盒：反插盖 + 糊底（两片近满宽底片叠合，上胶带压合）。"""
    W = v['W']
    _tube_core(g, v, 2, -1, bottom='glue')
    g.notes.append('糊底：两片底片深 %.1f 叠合，上胶带压合(红点线)' % max(2.0, W - 2.0))


def _mailer(g, v):
    """飞机盒（FEFCO 0427，一体免胶）。底板居中，前 / 后壁两端带角舌，

    左右侧壁为双层（外壁 → 卷边条 → 内折层）：角舌折入后被内折层压住，
    后壁铰链盖板带两侧插耳与插舌，合盖时插耳滑入侧壁内层、插舌插入前壁内侧。
    """
    L, W, H, T = v['L'], v['W'], v['H'], v.get('T', 0.5)
    rs = _clamp(_num(v, 'roll_w', 3 * T + 0.5), 3.0, 8.0)
    tk = _pk(g, v, 'tuck_h', max(H - 5, 8), 0.0, max(0.0, W - 2), '≤宽-2')
    tr = _clamp(_num(v, 'tuck_r', min(5.0, tk / 2)), 0.0, tk / 2)
    ti = _clamp(_num(v, 'tuck_inset', max(2.0, 2 * T)), 0.0, L * 0.2)
    le = _clamp(_num(v, 'tab_h', max(H - max(T, 0.5), 3)), 0.0, max(0.0, W - tk - 2))
    ct = _clamp(_num(v, 'corner_tab', max(H - 2 * T, 3)), 0.0, max(0.0, W / 2 - 1))
    ins, hi = 1.0, H
    bv, bev = min(3.0, ct * 0.25), min(3.0, le * 0.2)
    yt = -H - W
    pts = []
    if tk > 0:
        pts += _rounded([(0.0, yt), (ti, yt - tk), (L - ti, yt - tk), (L, yt)], [0, tr, tr, 0])[1:]
    else:
        pts += [(L, yt)]
    if le > 0:
        pts += [(L + le, yt + bev), (L + le, -H - bev)]
    pts += [(L, -H)]
    if ct > 0:
        pts += [(L + ct, -H + bv), (L + ct, -bv)]
    pts += [(L, 0.0), (L + H, 0.0), (L + H, ins), (L + H + rs + hi, ins),
            (L + H + rs + hi, W - ins), (L + H + rs, W - ins), (L + H, W - ins), (L + H, W), (L, W)]
    if ct > 0:
        pts += [(L + ct, W + bv), (L + ct, W + H - bv)]
    pts += [(L, W + H), (0.0, W + H)]
    if ct > 0:
        pts += [(-ct, W + H - bv), (-ct, W + bv)]
    pts += [(0.0, W), (-H, W), (-H, W - ins), (-H - rs - hi, W - ins), (-H - rs - hi, ins),
            (-H - rs, ins), (-H, ins), (-H, 0.0), (0.0, 0.0)]
    if ct > 0:
        pts += [(-ct, -bv), (-ct, -H + bv)]
    pts += [(0.0, -H)]
    if le > 0:
        pts += [(-le, -H - bev), (-le, yt + bev)]
    pts += [(0.0, yt)]
    _poly(g, pts, close=True)
    cre = [(0.0, 0.0, L, 0.0), (0.0, W, L, W), (0.0, 0.0, 0.0, W), (L, 0.0, L, W),
           (0.0, -H, L, -H), (L, 0.0, L + H, 0.0), (L, W, L + H, W),
           (-H, 0.0, 0.0, 0.0), (-H, W, 0.0, W),
           (L + H, ins, L + H, W - ins), (L + H + rs, ins, L + H + rs, W - ins),
           (-H - rs, ins, -H - rs, W - ins), (-H, ins, -H, W - ins)]
    if ct > 0:
        cre += [(L, -H, L, 0.0), (L, W, L, W + H), (0.0, -H, 0.0, 0.0), (0.0, W, 0.0, W + H)]
    if le > 0:
        cre += [(L, yt, L, -H), (0.0, yt, 0.0, -H)]
    if tk > 0:
        cre.append((0.0, yt, L, yt))
    _creases(g, cre)
    g.notes.append('飞机盒(0427 免胶)：盖深 %g · 插舌 %.1f · 盖侧插耳 %.1f · 前后壁角舌 %.1f '
                   '· 侧壁双层 卷边%.1f+内折层%g' % (W, tk, le, ct, rs, H))


def _pizza(g, v):
    """披萨盒（瓦楞一体，FEFCO 0427 族，免胶）。托盘底 + 左右侧壁两端角舌，

    前壁在角舌外侧折起，再经卷边条内折成双层压住角舌；后壁铰链盖板带两侧插耳与插舌。
    """
    L, W, H, T = v['L'], v['W'], v['H'], v.get('T', 0.5)
    rs = _clamp(_num(v, 'roll_w', 3 * T + 0.5), 3.0, 8.0)
    tk = _pk(g, v, 'tuck_h', max(H - 5, 8), 0.0, max(0.0, W - 2), '≤宽-2')
    tr = _clamp(_num(v, 'tuck_r', min(5.0, tk / 2)), 0.0, tk / 2)
    ti = _clamp(_num(v, 'tuck_inset', max(2.0, 2 * T)), 0.0, L * 0.2)
    lf = _clamp(_num(v, 'tab_h', max(H - max(T, 0.5), 3)), 0.0, max(0.0, W - tk - 2))
    ct = _clamp(_num(v, 'corner_tab', max(H - 2 * T, 3)), 0.0, max(0.0, min(H - 2, W / 2 - 2)))
    hi, ins = _clamp(H - 1.0, ct + 0.5, max(H - 1.0, ct + 0.5)), 1.0
    k, bev = min(3.0, ct * 0.25), min(3.0, lf * 0.2)
    yt = -H - W
    pts = []
    if tk > 0:
        pts += _rounded([(0.0, yt), (ti, yt - tk), (L - ti, yt - tk), (L, yt)], [0, tr, tr, 0])[1:]
    else:
        pts += [(L, yt)]
    if lf > 0:
        pts += [(L + lf, yt + bev), (L + lf, -H - bev)]
    pts += [(L, -H), (L, 0.0)]
    if ct > 0:
        pts += [(L + k, -ct), (L + H - k, -ct)]
    pts += [(L + H, 0.0), (L + H, W)]
    if ct > 0:
        pts += [(L + H - k, W + ct), (L + k, W + ct)]
    pts += [(L, W), (L, W + H), (L - ins, W + H + rs), (L - ins, W + H + rs + hi),
            (ins, W + H + rs + hi), (ins, W + H + rs), (0.0, W + H), (0.0, W)]
    if ct > 0:
        pts += [(-k, W + ct), (-H + k, W + ct)]
    pts += [(-H, W), (-H, 0.0)]
    if ct > 0:
        pts += [(-H + k, -ct), (-k, -ct)]
    pts += [(0.0, 0.0), (0.0, -H)]
    if lf > 0:
        pts += [(-lf, -H - bev), (-lf, yt + bev)]
    pts += [(0.0, yt)]
    _poly(g, pts, close=True)
    cre = [(0.0, 0.0, L, 0.0), (0.0, W, L, W), (0.0, 0.0, 0.0, W), (L, 0.0, L, W),
           (0.0, -H, L, -H), (0.0, W + H, L, W + H), (ins, W + H + rs, L - ins, W + H + rs),
           (L, 0.0, L + H, 0.0), (L, W, L + H, W), (-H, 0.0, 0.0, 0.0), (-H, W, 0.0, W)]
    if lf > 0:
        cre += [(L, yt, L, -H), (0.0, yt, 0.0, -H)]
    if tk > 0:
        cre.append((0.0, yt, L, yt))
    _creases(g, cre)
    vent = _num(v, 'vent', 4)
    if vent > 0:
        _circle(g, L / 2, -H - W / 2, min(vent, min(L, W) * 0.15))
    g.notes.append('披萨盒(免胶)：盖深 %g · 插舌 %.1f · 盖侧插耳 %.1f · 侧壁角舌 %.1f '
                   '· 前壁双层 卷边%.1f+内折层%.1f · 透气孔 r%.1f' % (W, tk, lf, ct, rs, hi, vent))


def _cigarette(g, v):
    """烟盒（铰链盖硬盒）：内舌-盖前板-盖顶-后板-底-前板纵向排列；
    后板/前板两侧糊舌叠合成侧壁，盖顶两侧梯形侧盖。"""
    L, W, H = v['L'], v['W'], v['H']
    it = _clamp(_num(v, 'inner_tab', min(H * 0.22, 14)), 0, max(0.0, H - 2))
    ls = _clamp(_num(v, 'lid_side_h', H - 1), 0, H)
    tw = _clamp(_num(v, 'side_tab', min(W * 0.5 - 1, 22)), 0, max(0.0, W - 1))
    tbe = min(2.0, tw * 0.2)
    be = min(4.0, ls * 0.3)
    ib = min(3.0, it * 0.3)
    y1, y2 = it, it + H            # 盖前板
    y3, y4 = y2 + W, y2 + W + H    # 后板
    y5, y6 = y4 + W, y4 + W + H    # 前板
    pts = []
    if it > 0:
        pts += [(ib, 0.0), (L - ib, 0.0)]
    pts += [(L, y1), (L, y2)]
    if ls > 0:
        pts += [(L + ls, y2 + be), (L + ls, y3)]
    if tw > 0:
        pts += [(L, y3), (L + tw, y3 + tbe), (L + tw, y4 - tbe), (L, y4)]
    pts += [(L, y5)]
    if tw > 0:
        pts += [(L + tw, y5 + tbe), (L + tw, y6 - tbe)]
    pts += [(L, y6), (0.0, y6)]
    if tw > 0:
        pts += [(-tw, y6 - tbe), (-tw, y5 + tbe)]
    pts += [(0.0, y5), (0.0, y4)]
    if tw > 0:
        pts += [(-tw, y4 - tbe), (-tw, y3 + tbe)]
    pts += [(0.0, y3)]
    if ls > 0:
        pts += [(-ls, y3), (-ls, y2 + be)]
    pts += [(0.0, y2), (0.0, y1)]
    _poly(g, pts, close=True)
    cre = [(0.0, y, L, y) for y in (y1, y2, y3, y4, y5)]
    if ls > 0:
        cre += [(L, y2, L, y3), (0.0, y2, 0.0, y3)]
    if tw > 0:
        cre += [(L, y3, L, y4), (0.0, y3, 0.0, y4), (L, y5, L, y6), (0.0, y5, 0.0, y6)]
    _creases(g, cre)
    g.notes.append('烟盒(铰链盖)：内舌 %.1f · 盖侧 %.1f · 侧糊舌 %.1f（叠合糊盒，另配内框）'
                   % (it, ls, tw))

def _display(g, v):
    """展示盒（台面展示盘）：底板 + 高后板 + 低前板 + 梯形侧板（高随后、前壁变化），四角糊舌粘合。"""
    L, W, H = v['L'], v['W'], v['H']
    hf = max(2.0, H * _clamp(_num(v, 'front_ratio', 0.35), 0.15, 1.0))
    ct = _clamp(_num(v, 'glue_tab', 12), 0.0, max(0.0, hf - 3))
    bv = min(2.0, ct * 0.25)
    m = 1.5

    pts = [(0.0, -H), (L, -H)]
    if ct > 0:
        pts += [(L + ct, -H + bv), (L + ct, -bv)]
    pts += [(L, 0.0), (L + H, 0.0), (L + hf, W), (L, W)]
    if ct > 0:
        pts += [(L + ct, W + bv), (L + ct, W + hf - bv)]
    pts += [(L, W + hf), (0.0, W + hf)]
    if ct > 0:
        pts += [(-ct, W + hf - bv), (-ct, W + bv)]
    pts += [(0.0, W), (-hf, W), (-H, 0.0), (0.0, 0.0)]
    if ct > 0:
        pts += [(-ct, -bv), (-ct, -H + bv)]
    _poly(g, pts, close=True)
    _creases(g, [(0.0, 0.0, L, 0.0), (0.0, W, L, W), (0.0, 0.0, 0.0, W), (L, 0.0, L, W),
                 (0.0, -H, L, -H), (0.0, W + hf, L, W + hf)])
    if ct > 0:
        _creases(g, [(L, -H, L, 0.0), (L, W, L, W + hf), (0.0, -H, 0.0, 0.0), (0.0, W, 0.0, W + hf)])
        if ct - m > 1 and H - 2 * (bv + m) > 1 and hf - 2 * (bv + m) > 1:
            for x0, y0, y1 in ((L, -H, 0.0), (L, W, W + hf), (0.0, -H, 0.0), (0.0, W, W + hf)):
                sx = 1.0 if x0 >= L - 0.001 else -1.0
                xa, xb = sorted((x0 + sx * m, x0 + sx * (ct - m)))
                _poly(g, [(xa, y0 + bv + m), (xb, y0 + bv + m), (xb, y1 - bv - m), (xa, y1 - bv - m)],
                      LINE_GLUE)
    g.notes.append('展示盒：后板高 %g · 前板高 %.1f(%.0f%%) · 梯形侧板 · 四角糊舌 %.1f(红点线)'
                   % (H, hf, hf / H * 100, ct))


def _tray_panel(g, ox, oy, L, W, wh, cw, front_ratio=1.0):
    """盘类通用展开：底板 L×W + 四壁（后/侧壁高 wh，前壁 wh×front_ratio）+ 四角斜切角翼。

    每个角沿"底板角→斜切边中点"对折，角翼在盒外折合成双层加固耳；前壁降低时侧板为梯形。
    """
    wf = max(1.0, wh * front_ratio)
    lim = min(wh, wf) * 0.9
    cw = _clamp(cw if cw > 0.5 else lim * 0.35, 1.0, max(1.0, lim))
    cwf = min(cw, wf * 0.9)
    c2, c2f, yf = cw / 2, cwf / 2, W + wf
    # 四个角必须都是 45° 斜切。原来右下角是直角：从 (L+wf, yf) 直接水平退回
    # (L+wf-cwf, yf)，缺 (L+wf, yf-cwf) 这个点。后果是轮廓左右不对称，右下角翼
    # 无法与侧壁分开（被并进同一块面板），折起来侧壁多出一截——实测托盘盒
    # 200×140×80 折成 200×280×80。
    _poly(g, [(ox - wh + cw, oy - wh), (ox + L + wh - cw, oy - wh),
              (ox + L + wh, oy - wh + cw), (ox + L + wh, oy),
              (ox + L + wf, oy + W), (ox + L + wf, oy + yf - cwf),
              (ox + L + wf - cwf, oy + yf), (ox - wf + cwf, oy + yf),
              (ox - wf, oy + yf - cwf), (ox - wf, oy + W),
              (ox - wh, oy), (ox - wh, oy - wh + cw)], close=True)
    _creases(g, [
        (ox, oy, ox + L, oy), (ox, oy + W, ox + L, oy + W),
        (ox, oy, ox, oy + W), (ox + L, oy, ox + L, oy + W),
        (ox, oy - wh, ox, oy), (ox + L, oy - wh, ox + L, oy),
        (ox, oy + W, ox, oy + yf), (ox + L, oy + W, ox + L, oy + yf),
        (ox, oy, ox - wh + c2, oy - wh + c2), (ox + L, oy, ox + L + wh - c2, oy - wh + c2),
        (ox, oy + W, ox - wf + c2f, oy + yf - c2f), (ox + L, oy + W, ox + L + wf - c2f, oy + yf - c2f),
    ])
    # 角部肩线：侧壁两端各连一块 45° 三角，三角与侧壁在轮廓上连续、中间没有压痕，
    # 折叠器就把整条纸带当成一块刚性面折起来，两端三角竖到盒外——托盘 200×140×80
    # 实测折出 200×260.8×80（=壁高140 + 两端三角各60.4）。
    # 实物上这里不该有压痕（三角是沿 45° 线折的），所以只记在 g.shoulders 里，
    # 由 3D 预览补进喂给折叠器的线段副本；导出刀版保持原样，车间核过的图不动。
    g.shoulders += [
        (ox - wh, oy, ox, oy), (ox + L, oy, ox + L + wh, oy),
        (ox - wf, oy + W, ox, oy + W), (ox + L, oy + W, ox + L + wf, oy + W),
    ]
    return wf, cw


def _lidbase(g, v):
    """天地盖：盒底与盒盖两个盘；盖内径按纸厚放大以套住底，盖壁加深。"""
    L, W, T = v['L'], v['W'], v.get('T', 0.5)
    gap = _num(v, 'lid_gap', max(T * 3, 1.5))
    wall = max(2.0, _num(v, 'wall_h', v['H']))
    cw = _num(v, 'corner_w', min(W, L) * 0.28)
    _tray_panel(g, 0.0, 0.0, L, W, wall, cw)
    gx = L + 2 * wall + 30
    _tray_panel(g, gx, 0.0, L + gap, W + gap, wall + 2 * T, cw)
    g.notes.append('天地盖：底 %gx%g / 盖 %g×%g，配合间隙 %.1f（纸厚补偿）· 侧壁 %.1f'
                   % (L, W, L + gap, W + gap, gap, wall))


def _drawer(g, v):
    """抽屉盒：外套筒（四面围管两端通）+ 可抽出内盘。"""
    L, W, H = v['L'], v['W'], v['H']
    sh = max(2.0, _num(v, 'sleeve_h', H))
    ratio = _clamp(_num(v, 'inner_ratio', 0.8), 0.2, 1.0)
    vv = dict(v)
    vv['H'] = sh
    xs = _body(g, vv)
    _end(g, xs, 0.0, -1, [_PLAIN] * 4)
    _end(g, xs, sh, 1, [_PLAIN] * 4)
    inner_h = max(2.0, sh * ratio)
    iy = sh + inner_h + 25
    _tray_panel(g, xs[0], iy, max(2.0, L - 2), max(2.0, W - 2), inner_h,
                _num(v, 'corner_w', min(W, L) * 0.25))
    g.notes.append('抽屉盒：外套高 %.1f（四面围管）· 内盘高 %.1f（高比 %.2f）'
                   % (sh, inner_h, ratio))


def _openbox(g, v):
    """开口盒（无盖盘）：底板 + 四壁 + 四角对折角翼。"""
    L, W, H = v['L'], v['W'], v['H']
    wh = max(2.0, _num(v, 'wall_h', H))
    _tray_panel(g, 0.0, 0.0, L, W, wh, _num(v, 'corner_w', min(W, L) * 0.28))
    g.notes.append('开口盒：无盖，底 %gx%g · 四壁高 %.1f · 角部对折锁角' % (L, W, wh))


def _tray(g, v):
    """托盘盒：底板 + 四壁 + 四角对折角翼。"""
    L, W, H = v['L'], v['W'], v['H']
    wh = max(2.0, _num(v, 'wall_h', H))
    _tray_panel(g, 0.0, 0.0, L, W, wh, _num(v, 'corner_w', min(W, L) * 0.28))
    g.notes.append('托盘盒：壁高 %.1f · 四角对折锁角' % wh)


def _shelf(g, v):
    """展示架（斜口展示盘）：前壁降低，方便展示商品。"""
    L, W, H = v['L'], v['W'], v['H']
    wh = max(2.0, _num(v, 'wall_h', H * 0.6))
    fl = _clamp(_num(v, 'front_low', 0.5), 0.1, 1.0)
    wf, _ = _tray_panel(g, 0.0, 0.0, L, W, wh, _num(v, 'corner_w', min(W, L) * 0.25), fl)
    g.notes.append('展示架：后壁 %.1f · 前壁 %.1f' % (wh, wf))


def _insert(g, v):
    """内托插卡（十字隔板）：两片开槽卡，交叉插成十字用于盒内分隔。"""
    L, W, T = v['L'], v['W'], v.get('T', 0.5)
    ih = max(3.0, _num(v, 'wall_h', max(v['H'] * 0.5, 20)))
    slot = _pk(g, v, 'notch_w', max(T + 0.3, 0.5), 0.3, max(0.3, min(L, W) * 0.2), '≤板宽 20%')
    gap = 8
    cx = L / 2
    _poly(g, [(0.0, 0.0), (cx - slot / 2, 0.0), (cx - slot / 2, ih / 2), (cx + slot / 2, ih / 2),
              (cx + slot / 2, 0.0), (L, 0.0), (L, ih), (0.0, ih)], close=True)
    y0 = ih + gap
    c2 = W / 2
    _poly(g, [(0.0, y0), (W, y0), (W, y0 + ih), (c2 + slot / 2, y0 + ih),
              (c2 + slot / 2, y0 + ih / 2), (c2 - slot / 2, y0 + ih / 2),
              (c2 - slot / 2, y0 + ih), (0.0, y0 + ih)], close=True)
    g.notes.append('内托插卡：两片 %.1f 高 · 卡槽 %.1fmm(按纸厚) · 十字交叉装配' % (ih, slot))
    # 两片都是平板、一条压痕都没有：它不是"盒"，是插接件。3D 不能按盒子折，
    # 否则会显示成一个 200×140×80 的方盒（2026-12-14 的 insert 缺陷）。
    g.flat_part = True


def _book(g, v):
    """书型盒外糊面：封底 + 书脊 + 封面连成一条带，四边外扩包灰板（四角裁切，包边不叠厚）。

    可选封面插舌（做成可插合的书套式）。书脊两侧的上/下包边折回后需在书脊缝处断开。
    """
    L, W = v['L'], v['W']
    T = v.get('T', 0.5)
    sp = max(1.0, _num(v, 'spine_w', max(T * 6, 8)))
    E = max(0.0, _num(v, 'cover_ext', 12))
    tab = _clamp(_num(v, 'lid_tab', 0), 0, W * 0.5 - 1)
    x1, x2, x3 = L, L + sp, 2 * L + sp
    cy0, cy1 = W / 2 - tab / 2, W / 2 + tab / 2
    pts = [(0.0, -E), (x3, -E), (x3, 0.0), (x3 + E, 0.0)]
    if tab > 0:
        pts += [(x3 + E, cy0), (x3 + E + tab, cy0), (x3 + E + tab, cy1), (x3 + E, cy1)]
    pts += [(x3 + E, W), (x3, W), (x3, W + E), (0.0, W + E), (0.0, W), (-E, W), (-E, 0.0), (0.0, 0.0)]
    _poly(g, pts, close=True)
    cre = [(x1, 0.0, x1, W), (x2, 0.0, x2, W),
           (0.0, 0.0, x3, 0.0), (0.0, W, x3, W), (0.0, 0.0, 0.0, W), (x3, 0.0, x3, W)]
    if tab > 0:
        cre.append((x3 + E, cy0, x3 + E, cy1))
    _creases(g, cre)
    # 上下包边条在书脊缝处断开（本函数注释里写着「需在书脊缝处断开」，但原来画成
    # 一整条 408 长的连续条）。不断开的后果有两个，都是硬伤：
    #   1) 车间糊盒时这条包边跨过书脊，封面根本合不上（纸要拉伸）;
    #   2) 3D 折叠把包边条当成封面 B 的父级，绕过了书脊压痕，整张纸摊开成 408 长的
    #      一张平板（2026-12-14 的 book 缺陷，折后 408×12×140）。
    # 只在包边区（y<0 / y>W）下刀，书脊本身的压痕不动。
    if sp > 0.5:
        for xx in (x1, x2):
            _add(g, xx, -E, xx, 0.0)
            _add(g, xx, W, xx, W + E)
    g.notes.append('书型盒糊面：书脊 %.1f · 包边 %.1f（四角裁切、书脊缝断开）%s'
                   % (sp, E, ' · 插舌 %.1f' % tab if tab > 0 else ''))
    # 这是「包面纸」不是盒子：合盖后是薄薄一本（封面 L×W、书脊厚 sp），参数 H 与它无关。
    # 3D 判据不能拿 (L,W,H) 去比，否则折对了也会被当成"尺寸对不上"退回近似体方盒。
    g.wrap_sheet = True


def _sleeve(self_g, v):
    """套筒（FEFCO 0501）：四面围管两端通，端面拇指缺口便于抽取内盒。"""
    L, H = v['L'], v['H']
    tr = _clamp(_num(v, 'thumb_r', 8), 0, L * 0.2)
    xs = _body(self_g, v)
    spec = [('notch', tr)] + [_PLAIN] * 3
    _end(self_g, xs, 0.0, -1, spec)
    _end(self_g, xs, H, 1, spec)
    self_g.notes.append('套筒(0501)：四面围管两端通 · 拇指缺口 r%.1f（0=不开）' % tr)


def _gluebottom(g, v):
    """糊底盒：反插盖 + 糊底（工厂机糊底，装盒免折底，承重好于插舌底）。"""
    _tube_box(g, v, 2, -1, bottom='glue', text='糊底：')


def _pillow(g, v):
    """枕头盒：单糊口扁管，两端弧形压线 + 弧形封口翼，捏合两端鼓起成型（喜糖/小件礼赠）。

    两端对称：外翼（面板0，带拇指缺口）盖住内翼（面板2），两侧折翼收进。
    W 为侧折宽度，约等于成品鼓起厚度 × 1.57。
    """
    L, W, H = v['L'], v['W'], v['H']
    xs = _body(g, v)
    xb0, xb1, xa1, xf1, xs1 = xs
    fd = _clamp(_num(v, 'flap_d', 0.8 * W), 6.0, max(6.0, 1.6 * W))   # 外封口翼深
    sa = min(0.5 * W, 0.55 * fd)                                       # 弧压痕矢高
    fd2 = _clamp(0.55 * fd, sa + 2.0, fd)                              # 内封口翼深（短于外翼）
    # 缺口深 0.9×tr 必须留在封口翼内（fd 内留 2mm），否则两端缺口会扎进盒身互交
    tr = _clamp(_num(v, 'thumb_r', 8.0), 0.0,
                max(0.0, min(0.2 * L, (fd - 2.0) / 0.9)))
    si, sd = 0.12 * W, max(4.0, 0.55 * fd)                             # 侧折翼斜度/深度

    def end(ye, s):
        Y = lambda d: ye + s * d
        # 外封口翼（面板 0）：侧直边 + 弧形刀口，中央开拇指缺口
        pts = _arc_pts((xb0, Y(fd)), (xb1, Y(fd)), s * 0.35 * fd, 20)
        if tr > 0:
            cx = (xb0 + xb1) / 2
            head = [p for p in pts if p[0] <= cx - tr]
            tail = [p for p in pts if p[0] >= cx + tr]
            dip = _arc_pts((cx - tr, Y(fd)), (cx + tr, Y(fd)), -s * 0.9 * tr, 8)
            pts = (head or [pts[0]]) + dip[1:-1] + (tail or [pts[-1]])
        _poly(g, [(xb0, ye), (xb0, Y(fd))] + pts[1:-1] + [(xb1, Y(fd)), (xb1, ye)], close=False)
        # 侧折翼（面板 1、3）：梯形
        for a, b in ((xb1, xa1), (xf1, xs1)):
            _poly(g, [(a, ye), (a + si, Y(sd)), (b - si, Y(sd)), (b, ye)], close=False)
        # 内封口翼（面板 2）：短一截、无缺口
        pts2 = _arc_pts((xa1, Y(fd2)), (xf1, Y(fd2)), s * 0.35 * fd2, 16)
        _poly(g, [(xa1, ye), (xa1, Y(fd2))] + pts2[1:-1] + [(xf1, Y(fd2)), (xf1, ye)], close=False)
        # 压痕：面板 0/2 弧压线 + 侧翼直压线
        # 弧压线登记为「曲压痕」：折叠算法把每条压痕当直线轴绕转，弧线离散后每段
        # 轴向都不同，绕同一符号旋转会折成自相矛盾的碎壳（实测 200×140×80 折成
        # 484×427×200）。枕头盒本来就靠捏弧成型，刚性折叠表达不了，直说。
        g.curved = True
        _poly(g, _arc_pts((xb0, ye), (xb1, ye), s * sa, 16), LINE_CREASE, close=False)
        _poly(g, _arc_pts((xa1, ye), (xf1, ye), s * sa, 16), LINE_CREASE, close=False)
        _creases(g, [(xb1, ye, xa1, ye), (xf1, ye, xs1, ye)])

    end(0.0, -1)
    end(H, 1)
    g.notes.append('枕头盒：封口翼深 %.1f/%.1f · 弧压线矢高 %.1f · 拇指缺口 r%.1f（0=不开）'
                   % (fd, fd2, sa, tr))
    g.notes.append('注意：这个盒型的「宽」是侧折宽度，约等于成品鼓起厚度的 1.57 倍，'
                   '不等于成品厚度')


def _gable(g, v):
    """手提盒（山墙顶）：管身 + 屋顶式顶盖，前后坡面带提手孔，前坡外延盖片互锁；插舌底。

    前后面板（L）向上延伸出坡面（斜长 rs），侧面板收成山墙三角（顶点到檐口高 ga，
    由几何关系 ga = √(rs² - (W/2)²) 决定）；前坡过屋脊外延盖片，中央锁舌凸出。
    """
    L, W, H = v['L'], v['W'], v['H']
    xs = _body(g, v)
    xb0, xb1, xa1, xf1, xs1 = xs
    rs = _clamp(_num(v, 'roof_slope', 0.6 * W), 0.55 * W, max(0.55 * W, 1.5 * W))
    ol = _clamp(_num(v, 'roof_flap', 0.3 * W), 4.0, max(4.0, W))
    ga = math.sqrt(max(rs * rs - (W / 2) ** 2, (0.15 * W) ** 2))
    hl = _clamp(_num(v, 'handle_l', min(0.35 * L, 90.0)), 0.0,
                max(0.0, min(max(16.0, 0.6 * L), L - 8.0)))
    hh = _clamp(_num(v, 'handle_h', 12.0), 5.0, 24.0)
    tap = min(4.0, 0.04 * L)
    tw, td = 0.3 * L, min(6.0, 0.35 * ol)
    Y = lambda d: -d      # 顶在 y=0，向上为负

    # 底：标准插舌底（与双插盒底同规格）
    tf, tr, dh, lid_d = _tuck_vals(g, v)
    _end(g, xs, H, 1, [('lid', lid_d, tf, tr), ('dust', dh, -1, True),
                       _PLAIN, ('dust', dh, -1, True)], L)

    # 檐口压线（y=0 四面板）
    _creases(g, [(xs[i], 0.0, xs[i + 1], 0.0) for i in range(4)])

    # 前面板（0）：坡面 + 过脊盖片（中央锁舌凸出，两端收窄）
    cf = (xb0 + xb1) / 2
    pts = [(xb0, 0.0), (xb0, Y(rs)), (xb0 + tap, Y(rs + ol)),
           (cf - tw / 2, Y(rs + ol)), (cf - tw / 2, Y(rs + ol + td)),
           (cf + tw / 2, Y(rs + ol + td)), (cf + tw / 2, Y(rs + ol)),
           (xb1 - tap, Y(rs + ol)), (xb1, Y(rs)), (xb1, 0.0)]
    _poly(g, pts, close=False)
    _creases(g, [(xb0, Y(rs), xb1, Y(rs))])                       # 屋脊压线

    # 后面板（2）：坡面到屋脊
    _poly(g, [(xa1, 0.0), (xa1, Y(rs)), (xf1, Y(rs)), (xf1, 0.0)], close=False)

    # 侧面板（1、3）：山墙三角 + 竖中折压线 + 斜压线（内偏 2mm，太矮则不画）
    for a, b in ((xb1, xa1), (xf1, xs1)):
        mx = (a + b) / 2
        _poly(g, [(a, 0.0), (mx, Y(ga)), (b, 0.0)], close=False)
        _creases(g, [(mx, 0.0, mx, Y(ga))])
        if ga > 10:
            for p0 in ((a, 0.0), (b, 0.0)):
                p1 = (mx, Y(ga))
                dx, dy = p1[0] - p0[0], p1[1] - p0[1]
                ln = math.hypot(dx, dy)
                nx, ny = -dy / ln, dx / ln
                if nx * (mx - p0[0]) + ny * (-ga / 3 - p0[1]) < 0:   # 法线朝三角内
                    nx, ny = -nx, -ny
                _add(g, p0[0] + nx * 2, p0[1] + ny * 2,
                     p1[0] + nx * 2, p1[1] + ny * 2, LINE_CREASE)

    # 提手孔：前后坡面居中（孔高+间距放得下、且孔宽两侧各留 4mm 才开）
    if hl >= 8.0 and hh + 8 <= rs:
        cy = _clamp(rs * 0.55, hh / 2 + 3, rs - hh / 2 - 3)
        for a, b in ((xb0, xb1), (xa1, xf1)):
            cx = (a + b) / 2
            _round_rect(g, cx - hl / 2, Y(cy) - hh / 2, hl, hh, hh / 2, LINE_CUT)
    else:
        g.notes.append('提手孔放不下（坡面太矮或孔太宽），未开')

    g.notes.append('手提盒：坡面斜长 %.1f · 盖片外延 %.1f · 山墙高 %.1f · 提手孔 %.1f×%.1f'
                   ' · 底=插舌底（插舌 %.1f）' % (rs, ol, ga, hl, hh, tf))


def _fries(g, v):
    """薯条盒（锥台片）：梯形主体卷合成台形，一侧粘口，底部折片内折成盒底。

    参数 L=口宽（上）、W=底宽（下）、H=高。上宽小于下宽时自动互换（锥台必须上大下小）。
    与管式盒不同：它只有一片纸，卷合后靠粘口成台，底部折片折入靠侧壁压住。
    """
    L0, W0, H = v['L'], v['W'], v['H']
    L, W = max(L0, W0), min(L0, W0)
    gw = _pk(g, v, 'glue_w', min(15.0, max(6.0, L * 0.3)), 4.0, max(5.0, min(40.0, L * 0.45)),
             '≤口宽 45%')
    bd = _clamp(_num(v, 'base_d', max(4.0, 0.22 * W)), 2.0, max(3.0, W * 0.55))
    dx = (L - W) / 2.0
    x0, x1 = dx, dx + W
    pts = [(0.0, H), (L, H), (L + gw, H), (x1 + gw, 0.0),
           (x1, 0.0), (x1, -bd), (x0, -bd), (x0, 0.0)]
    _poly(g, pts, close=True)
    _creases(g, [(x0, 0.0, x1, 0.0), (x1, 0.0, L, H)])
    g.notes.append('薯条盒：口 %.1f × 底 %.1f × 高 %.1f · 粘口 %.1f · 底片 %.1f 内折（靠侧壁压住）'
                   % (L, W, H, gw, bd))
    # 这一片纸是「卷合」成型的：口 200 / 底 140 是卷起来之后的周长，不是两条直边。
    # 刚性折叠（沿压痕转 90°）表达不出卷曲，硬折会把整片立成一堵墙加一条翘边的粘口
    # （2026-12-14 的 fries 缺陷，折后 201.8×30.8×84.9）。走锥台近似体。
    g.curved = True
    g.curved_why = ('锥台单片面：整张纸卷合成型，口/底 200/140 是展开长度（卷起来变成周长），'
                    '刚性折叠折不出曲面；3D 按四棱台近似，只看比例，尺寸请以展开图为准')


def _cupholder(g, v):
    """杯托（2 杯）：平板底 + 两处圆杯孔 + 中间提手片。

    杯孔半径同时受「半格宽」与「半板深」约束，放不下时不开孔（只留平板）。
    """
    L, W, H = v['L'], v['W'], v['H']
    cap_r = max(0.0, min(L * 0.25, W * 0.5) - 2.0)
    r = _clamp(_num(v, 'cup_r', min(L * 0.18, W * 0.3)), 0.0, cap_r)
    if r < 3.0:                       # 小于 3mm 的孔没有实用意义，干脆不开
        r = 0.0
    hw = _clamp(_num(v, 'handle_w', min(30.0, L * 0.3)), 8.0, max(9.0, L * 0.6))
    hh = _clamp(_num(v, 'handle_h', H), 0.0, max(10.0, H))
    pts = [(0.0, 0.0), (L, 0.0), (L, W),
           ((L + hw) / 2.0, W), ((L + hw) / 2.0, W + hh),
           ((L - hw) / 2.0, W + hh), ((L - hw) / 2.0, W),
           (0.0, W)]
    _poly(g, pts, close=True)
    _creases(g, [((L - hw) / 2.0, W, (L + hw) / 2.0, W)])
    if r > 0:
        for cx in (L * 0.25, L * 0.75):
            _circle(g, cx, W / 2.0, r, LINE_CUT)
        g.notes.append('杯托：2 杯 · 孔半径 %.1f · 提手宽 %.1f 高 %.1f' % (r, hw, hh))
    else:
        g.notes.append('杯托：底板过小，未开杯孔（仅平板）')


def _clamshell_core(g, v, hb, hl):
    """上下对折托盘骨架（汉堡盒 / 蛋糕盒共用）：底板 + 前后壁 + 盖板 + 盖前壁。

    四角挂角舌：角舌从壁端斜出，折 90° 后贴到侧壁外侧被压住；侧壁为单层、两端不到角。
    角舌窄于 3mm 时直接退化为直角（不留无意义的碎舌，也避开碎线）。
    y 向：盖前壁顶 -hl → 盖板 [0,W] → 后壁 → 底板 → 前壁。
    返回 (ct, bv, geo)：角舌宽、让位、各条折线 y 值（供调用方在盖板上开孔）。
    """
    L, W = v['L'], v['W']
    hb, hl = max(2.0, hb), max(2.0, hl)
    ct = _clamp(_num(v, 'corner_tab', min(min(hb, hl) * 0.85, W * 0.3)),
                0.0, max(0.0, min(hb, hl) * 0.9))
    if ct < 3.0:
        ct = 0.0
    bv = min(3.0, ct * 0.3) if ct > 0 else 0.0
    y_lid, y_back = 0.0, W
    y_floor, y_front = W + hb, W + hb + W
    y_bot = y_front + hb

    pts = [(0.0, -hl), (L, -hl)]
    if ct > 0:
        pts += [(L + ct, -hl + bv), (L + ct, -bv)]
    pts += [(L, y_lid), (L + hl, y_lid), (L + hl, y_back), (L, y_back),
            (L, y_floor), (L + hb, y_floor), (L + hb, y_front), (L, y_front)]
    if ct > 0:
        pts += [(L + ct, y_front + bv), (L + ct, y_bot - bv)]
    pts += [(L, y_bot), (0.0, y_bot)]
    if ct > 0:
        pts += [(-ct, y_bot - bv), (-ct, y_front + bv)]
    pts += [(0.0, y_front), (-hb, y_front), (-hb, y_floor), (0.0, y_floor),
            (0.0, y_back), (-hl, y_back), (-hl, y_lid), (0.0, y_lid)]
    if ct > 0:
        pts += [(-ct, -bv), (-ct, -hl + bv)]
    _poly(g, pts, close=True)

    cre = [(0.0, y_lid, L, y_lid), (0.0, y_back, L, y_back),
           (0.0, y_floor, L, y_floor), (0.0, y_front, L, y_front),
           (L, y_lid, L, y_back), (0.0, y_lid, 0.0, y_back),
           (L, y_floor, L, y_front), (0.0, y_floor, 0.0, y_front)]
    if ct > 0:                      # 角舌折线 = 壁端边，穿过角舌根部
        cre += [(L, -hl, L, y_lid), (L, y_bot, L, y_front),
                (0.0, -hl, 0.0, y_lid), (0.0, y_front, 0.0, y_bot)]
    _creases(g, cre)
    return ct, bv, {'lid': y_lid, 'back': y_back, 'floor': y_floor,
                    'front': y_front, 'bot': y_bot, 'hb': hb, 'hl': hl}


def _burger(g, v):
    """汉堡盒：上下对折（clamshell），下盒 / 盖各半高，盖面开两个蒸汽孔。

    比披萨盒矮而方，四角角舌折入被侧壁压住；合盖后靠盖前折边卡住下盒前壁。
    """
    L, W, H = v['L'], v['W'], v['H']
    hb = _clamp(_num(v, 'base_h', H * 0.5), 3.0, max(3.0, H - 3.0))
    hl = max(2.0, H - hb)
    ct, _bv, _geo = _clamshell_core(g, v, hb, hl)
    vr = _clamp(_num(v, 'vent', min(3.0, W * 0.06)), 0.0,
                max(0.0, min(L * 0.1, W * 0.12)))
    if vr >= 2.0:
        for k in (0.3, 0.7):
            _circle(g, L * k, W / 2.0, vr, LINE_CUT)
    g.notes.append('汉堡盒(对折)：下盒 %.1f + 盖 %.1f · 角舌 %.1f · 蒸汽孔 %s'
                   % (hb, hl, ct, ('r%.1f ×2' % vr) if vr >= 2.0 else '未开'))


def _cakebox(g, v):
    """蛋糕盒：底深盖浅的连盖方盒，盖面中央开长圆提手孔（可穿绳手提）。"""
    L, W, H = v['L'], v['W'], v['H']
    wh = _clamp(_num(v, 'wall_h', H * 0.62), 5.0, max(5.0, H - 3.0))
    lh = max(2.0, H - wh)
    ct, _bv, geo = _clamshell_core(g, v, wh, lh)
    hl2 = _clamp(_num(v, 'handle_l', min(L * 0.45, 90.0)), 0.0, max(0.0, L - 16.0))
    hh2 = _clamp(_num(v, 'handle_w', 12.0), 0.0, max(0.0, W - 16.0))
    if hl2 >= 12.0 and hh2 >= 6.0:
        cx = L / 2.0
        cy = (geo['lid'] + geo['back']) / 2.0
        _round_rect(g, cx - hl2 / 2.0, cy - hh2 / 2.0, hl2, hh2, hh2 / 2.0, LINE_CUT)
        g.notes.append('蛋糕盒：底 %.1f + 盖 %.1f · 角舌 %.1f · 盖面提手孔 %.1f×%.1f'
                       % (wh, lh, ct, hl2, hh2))
    else:
        g.notes.append('蛋糕盒：底 %.1f + 盖 %.1f · 角舌 %.1f · 提手孔放不下，未开'
                       % (wh, lh, ct))


def _takeout(g, v):
    """外卖手提盒：管式盒身 + 顶部前后两片对合提手（同位置开长圆孔，折合对齐）。

    提手片各高「半深 + 12」保证折合后重叠；两片之间靠侧板顶边断开，
    合盖后重叠区用胶或订书钉固定。底为插舌底。
    """
    L, W, H = v['L'], v['W'], v['H']
    xs = _body(g, v)
    x0, x1, x2, x3, x4 = xs
    hp = _clamp(_num(v, 'handle_h', W * 0.5 + 12), 20.0, W + 80.0)
    tf, tr, dh, lid_d = _tuck_vals(g, v)
    _end(g, xs, H, 1, [('lid', lid_d, tf, tr), ('dust', dh, 1, True),
                       _PLAIN, ('dust', dh, -1, True)], L)
    for a, b in ((x0, x1), (x2, x3)):          # 前板 / 后板 各延伸一片提手
        _add(g, a, 0.0, a, -hp)
        _add(g, a, -hp, b, -hp)
        _add(g, b, -hp, b, 0.0)
        _add(g, a, 0.0, b, 0.0, LINE_CREASE)
    _add(g, x1, 0.0, x2, 0.0)                  # 两块侧板顶边（切断）
    _add(g, x3, 0.0, x4, 0.0)
    hl2 = _clamp(_num(v, 'handle_l', L * 0.5), 0.0, max(0.0, L - 20.0))
    hh2 = _clamp(_num(v, 'hole_w', 12.0), 0.0, max(0.0, hp - 12.0))
    if hl2 >= 10.0 and hh2 >= 4.0:
        for a, b in ((x0, x1), (x2, x3)):
            _round_rect(g, (a + b) / 2.0 - hl2 / 2.0, -hp / 2.0 - hh2 / 2.0,
                        hl2, hh2, hh2 / 2.0, LINE_CUT)
    g.notes.append('外卖手提盒：提手片高 %.1f（两片对合重叠 %.1f）· 提手孔 %s · 插舌底 %.1f'
                   % (hp, 2 * hp - W, ('%.1f×%.1f' % (hl2, hh2)) if hl2 >= 10 and hh2 >= 4 else '未开',
                      tf))


def _flattop(g, v):
    """平顶手提盒：管式盒身 + 前后两片满深平盖（后盖开提手孔、前盖开卡槽）+ 自动锁底。

    顶部不是屋顶形（那是 gable 手提盒），而是前后板各一片深「宽」的平盖，折合后
    完全重叠成平顶；两块侧板顶是短翼。底部是自动锁底：前后板各一片主翼，主翼右端
    一条 45° 压痕分出糊胶三角，两块侧板是斜边侧翼。尺寸太小做不出锁底细节时，
    底退化成平直矩形翼。
    """
    L, W, H = v['L'], v['W'], v['H']
    xs = _body(g, v, lock_bottom=True)
    x0, x1, x2, x3, x4 = xs

    lid = _pk(g, v, 'lid_depth', W, 5.0, max(5.0, W), '≤宽')
    cham = _pk(g, v, 'lid_chamfer', min(30.0, 0.1 * L), 0.0,
               max(0.0, min(lid - 2.0, 0.45 * L)), '≤盖深-2 且 ≤0.45×长')
    wing = _pk(g, v, 'wing_depth', 0.42 * W, 0.0, max(0.0, lid - 2.0), '≤盖深-2')
    hl = _pk(g, v, 'handle_l', 0.38 * L, 0.0, max(0.0, L - 20.0), '≤长-20')
    hw = _pk(g, v, 'hole_w', 0.2 * W, 0.0, max(0.0, lid - 20.0), '≤盖深-20')
    sw = _pk(g, v, 'slot_w', 6.0, 0.0, 20.0, '≤20')
    sh = _pk(g, v, 'slot_h', 20.0, 0.0, max(0.0, lid - 20.0), '≤盖深-20')
    gap = 1.0                      # 相邻翻片之间的刀缝（每侧 1mm）

    # ── 顶：两片满深平盖 + 两侧短翼，翻片之间补刀缝，外轮廓闭合成环 ──
    top = [(x0, 0.0)]
    for a, b, dep in ((x0, x1, lid), (x1, x2, wing), (x2, x3, lid), (x3, x4, wing)):
        if dep < 1.0:
            continue
        ch = min(cham, 0.3 * dep, 0.3 * (b - a - 2 * gap))
        A, B = a + gap, b - gap
        top += [(A, 0.0), (A, -dep + ch), (A + ch, -dep), (B - ch, -dep),
                (B, -dep + ch), (B, 0.0)]
        _add(g, A, 0.0, B, 0.0, LINE_CREASE)
    top.append((x4, 0.0))
    _poly(g, top, close=False)

    if hl >= 10.0 and hw >= 4.0:                    # 后盖中央提手孔
        cx, cy = (x2 + x3) / 2.0, -0.515 * lid
        _round_rect(g, cx - hl / 2.0, cy - hw / 2.0, hl, hw,
                    min(0.35 * hw, 10.0), LINE_CUT)
    if sw >= 2.5 and sh >= 6.0:                     # 前盖两个卡槽（卡住后盖提手片）
        cx, cy = (x0 + x1) / 2.0, -0.515 * lid
        for sgn in (-1.0, 1.0):
            sx = cx + sgn * 0.18 * L
            _round_rect(g, sx - sw / 2.0, cy - sh / 2.0, sw, sh, sw / 2.0, LINE_CUT)

    # ── 底：自动锁底 ──
    detailed = L >= 80.0 and W >= 50.0
    if detailed:
        d1, d2 = 0.63 * W, 0.50 * W
        bot = [(x0, H)]
        for a, b, major in ((x0, x1, True), (x1, x2, False), (x2, x3, True), (x3, x4, False)):
            P = b - a
            if major:
                pts = [(a, H), (a + 0.056 * P, H + d1), (a + 0.298 * P, H + d1),
                       (a + 0.298 * P, H + d2), (a + 0.731 * P, H + d2),
                       (a + 0.798 * P, H + d1), (b - 0.048 * P, H + d1),
                       (b - 0.015 * P, H + d1 - 0.063 * W), (b - 0.015 * P, H + 0.067 * W),
                       (b - 0.026 * P, H + 0.043 * W), (b - 0.005 * P, H)]
                _add(g, pts[4][0], pts[4][1], pts[9][0], pts[9][1], LINE_CREASE)   # 糊胶三角
            else:
                pts = [(a + 0.006 * W, H), (a + 0.17 * W, H + 0.455 * W),
                       (a + 0.229 * W, H + 0.497 * W), (b - 0.524 * W, H + 0.497 * W),
                       (b - 0.48 * W, H + 0.478 * W), (b - 0.006 * W, H)]
            _add(g, a, H, b, H, LINE_CREASE)
            bot += pts
        bot.append((x4, H))
        _poly(g, list(reversed(bot)), close=False)
    else:
        _end(g, xs, H, 1, [('rect', 0.5 * W, 1.0)] * 4, L)

    g.notes.append('平顶手提盒：盖深 %.1f · 侧翼 %.1f · 提手孔 %s · 卡槽 %s · %s'
                   % (lid, wing,
                      ('%.1f×%.1f' % (hl, hw)) if hl >= 10.0 and hw >= 4.0 else '未开',
                      ('2×%.1f×%.1f' % (sw, sh)) if sw >= 2.5 and sh >= 6.0 else '未开',
                      '自动锁底（主翼 %.1f / 侧翼 %.1f）' % (0.63 * W, 0.497 * W)
                      if detailed else '尺寸过小，底简化为平直翼'))


# 参数化盒型库（可改长宽高/纸厚/糊口/插舌等，全图联动重算）。
KIND_NAMES = {    'tube': '双插盒', 'rsc': '平口箱', 'mailer': '飞机盒',
    'hanger': '挂耳盒', 'lidbase': '天地盖盒', 'drawer': '抽屉盒',
    'window': '开窗盒', 'display': '展示盒', 'cigarette': '烟盒',
    'openbox': '开口盒', 'sidetuck': '侧插盒', 'crashlock': '自动锁底盒', 'snaplock': '1-2-3锁底盒',
    'hinge': '翻盖盒', 'tray': '托盘盒', 'insert': '内托',
    'book': '书型盒', 'pizza': '披萨盒', 'shelf': '展示架',
    'sleeve': '套盒', 'zip': '拉链盒', 'gluebottom': '糊底盒',
    'pillow': '枕头盒', 'gable': '手提盒',
    'fries': '薯条盒', 'cupholder': '杯托',
    'burger': '汉堡盒', 'cakebox': '蛋糕盒', 'takeout': '外卖手提盒',
    'flattop': '平顶手提盒',
}
KIND_LIST = list(KIND_NAMES.keys())
_BUILDERS = {
    'tube': _tube, 'rsc': _rsc, 'mailer': _mailer, 'hanger': _hanger,
    'lidbase': _lidbase, 'drawer': _drawer, 'window': _windowbox,
    'display': _display, 'cigarette': _cigarette, 'openbox': _openbox,
    'sidetuck': _sidetuck, 'crashlock': _crashlock, 'snaplock': _snaplock, 'hinge': _hinge,
    'tray': _tray, 'insert': _insert, 'book': _book, 'pizza': _pizza,
    'shelf': _shelf, 'sleeve': _sleeve, 'zip': _zip,
    'gluebottom': _gluebottom, 'pillow': _pillow, 'gable': _gable,
    'fries': _fries, 'cupholder': _cupholder,
    'burger': _burger, 'cakebox': _cakebox, 'takeout': _takeout,
    'flattop': _flattop,
}
