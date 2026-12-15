# -*- coding: utf-8 -*-
"""
拼版引擎：把盒型展开图排到大纸上。
自动排布支持旋转 90° 比选；手动模式下可覆盖 列/行/间距/旋转，
并对单个盒位做偏移微调、锁定、删除。

约定：大版坐标一律「左上角原点、y 向下、单位 mm」，与画板预览一致；
只有写 PDF 时才翻成 PDF 的左下角原点。盒位上的线段位置只有 placed_segments 一个来源，
预览画板和 PDF 导出都从这里取，避免「屏幕显示一件事、输出文件是另一件」。

本模块不依赖 Qt，可脱离界面单独测试。
"""
import math
from dataclasses import dataclass, field

GRIPPER_EDGES = ('bottom', 'top', 'left', 'right')


@dataclass
class Placement:
    x: float
    y: float
    w: float
    h: float
    rotated: bool
    dx: float = 0.0          # 手动微调偏移
    dy: float = 0.0
    locked: bool = False
    removed: bool = False
    flip: bool = False       # 在 rotated 基础上再转 180°（插拼调头）：rotated+flip 组合出 0/90/180/270

    @property
    def rx(self):
        return round(self.x + self.dx, 2)

    @property
    def ry(self):
        return round(self.y + self.dy, 2)


@dataclass
class ImposeResult:
    sheet_w: float
    sheet_h: float
    item_w: float
    item_h: float
    cols: int
    rows: int
    count: int
    rotated: bool
    utilization: float
    placements: list = field(default_factory=list)
    params: dict = field(default_factory=dict)
    manual: bool = False

    def active(self):
        return [p for p in self.placements if not p.removed]


def printable_rect(sheet_w, sheet_h, margin, gripper, gripper_edge='bottom'):
    """可印刷区域（左上原点 mm）：四边去掉边距，叼口所在边再让出叼口宽度。返回 (x0, y0, x1, y1)。"""
    x0, y0 = margin, margin
    x1, y1 = sheet_w - margin, sheet_h - margin
    g = max(0.0, float(gripper or 0))
    edge = gripper_edge if gripper_edge in GRIPPER_EDGES else 'bottom'
    if edge == 'top':
        y0 += g
    elif edge == 'bottom':
        y1 -= g
    elif edge == 'left':
        x0 += g
    else:
        x1 -= g
    return x0, y0, x1, y1


def layout(item_w, item_h, sheet_w, sheet_h, bleed=3, gutter=3,
           margin=8, gripper=12, gripper_edge='bottom', allow_rotate=True,
           cols=None, rows=None, rotate=False):
    """返回 ImposeResult；产品放不下时返回 None。

    cols/rows/rotate 任一给定即手动模式：按给定行列排（不做自适应），rotate=True 时格位宽高互换。
    负的出血/刀缝/边距/叼口按 0 处理：负数会让格位尺寸趋近 0，行列数爆炸成天文数字，
    界面线程会卡在生成盒位上（假死）。
    """
    bleed = max(0.0, bleed)
    gutter = max(0.0, gutter)
    margin = max(0.0, margin)
    gripper = max(0.0, gripper)
    iw, ih = item_w + 2 * bleed, item_h + 2 * bleed
    x0, y0, x1, y1 = printable_rect(sheet_w, sheet_h, margin, gripper, gripper_edge)
    avail_w, avail_h = x1 - x0, y1 - y0
    params = dict(bleed=bleed, gutter=gutter, margin=margin,
                  gripper=gripper, gripper_edge=gripper_edge)

    manual = cols is not None or rows is not None or rotate
    if manual:
        # 旋转后占的格位是「高 × 宽」
        cw, ch = (ih, iw) if rotate else (iw, ih)
        variants = [(cw, ch, bool(rotate), int(cols or 0), int(rows or 0))]
    else:
        variants = [(iw, ih, False, 0, 0)]
        if allow_rotate:
            variants.append((ih, iw, True, 0, 0))

    best = None
    best_util = 0.0
    for w, h, rot, fc, fr in variants:
        if w <= 0 or h <= 0:
            continue
        if fc > 0 and fr > 0:
            cols_n, rows_n = fc, fr
        else:
            cols_n = int((avail_w + gutter) // (w + gutter)) if w + gutter > 0 else 0
            rows_n = int((avail_h + gutter) // (h + gutter)) if h + gutter > 0 else 0
            if fc > 0:
                cols_n = fc
            if fr > 0:
                rows_n = fr
        if cols_n <= 0 or rows_n <= 0:
            continue
        if cols_n * rows_n > 50000:
            # 盒位多到这个量级没有任何实际意义，画板和 PDF 都画不动，只能让界面假死
            continue
        count = cols_n * rows_n
        util = count * w * h / (sheet_w * sheet_h)
        r = ImposeResult(sheet_w, sheet_h, w, h, cols_n, rows_n, count, rot, round(util, 5),
                         params=dict(params), manual=manual)
        ox = x0 + max(0, (avail_w - (cols_n * w + (cols_n - 1) * gutter)) / 2)
        oy = y0 + max(0, (avail_h - (rows_n * h + (rows_n - 1) * gutter)) / 2)
        for rr in range(rows_n):
            for cc in range(cols_n):
                r.placements.append(Placement(
                    round(ox + cc * (w + gutter), 2),
                    round(oy + rr * (h + gutter), 2),
                    round(w, 2), round(h, 2), rot))
        # 并列规则：先比个数，再比利用率（都用未取整的值比，避免取整方向左右结果）；
        # 完全并列时保留先出现的方案 = 正放，不做无谓的旋转。
        if best is None or count > best.count or (count == best.count and util > best_util + 1e-9):
            best, best_util = r, util
    return best


def placed_segments(result, segments, index, origin=(0.0, 0.0)):
    """第 index 个盒位在大版上的线段：[(x1, y1, x2, y2, kind)]，左上原点 mm。

    预览画板与 PDF 导出共用的唯一几何来源。格位四周各留一个出血；
    origin 为刀版自身的最小角点（手工编辑过的刀版不一定从 0,0 开始）。已删除的盒位返回空。
    """
    if result is None or not result.placements:
        return []
    p = result.placements[index]
    if p.removed:
        return []
    b = result.params.get('bleed', 0.0)
    uw = p.w - 2 * b            # 旋转 90° 后，刀版原来的「高」落在格位的宽度方向上
    uh = p.h - 2 * b
    ox, oy = origin
    x, y = p.rx + b, p.ry + b
    out = []
    for s in segments:
        sx1, sy1, sx2, sy2 = s.x1 - ox, s.y1 - oy, s.x2 - ox, s.y2 - oy
        if p.rotated:           # 顺时针 90°：(x, y) -> (刀版高 - y, x)
            cx1, cy1, cx2, cy2 = uw - sy1, sx1, uw - sy2, sx2
        else:
            cx1, cy1, cx2, cy2 = sx1, sy1, sx2, sy2
        if p.flip:              # 再转 180°（在格位内）：(cx, cy) -> (格宽 - cx, 格高 - cy)
            cx1, cy1, cx2, cy2 = uw - cx1, uh - cy1, uw - cx2, uh - cy2
        out.append((x + cx1, y + cy1, x + cx2, y + cy2, s.kind))
    return out


def sheets_needed(qty, per_sheet, waste=0.0):
    """需用纸张张数：数量×(1+放数) 除以每版个数，向上取整。整除时不多算一张。"""
    per_sheet = int(per_sheet or 0)
    if per_sheet <= 0 or qty <= 0:
        return 0
    return int(math.ceil(float(qty) * (1.0 + float(waste or 0)) / per_sheet - 1e-9))


# ── 插拼（交错嵌套）──────────────────────────────
_NEST_STEP = 0.5      # 轮廓采样步长 mm
_NEST_SAFE = 0.5      # 嵌套行距安全余量 mm（采样量化误差补偿，刀线绝不能相撞）


def _norm_segments(segments):
    """把刀版线段平移到最小角点为 (0,0)，返回 (segs, W, H)。segs 为 (x1,y1,x2,y2) 元组。"""
    xs = [v for s in segments for v in (s.x1, s.x2)]
    ys = [v for s in segments for v in (s.y1, s.y2)]
    x0, y0 = min(xs), min(ys)
    segs = [(s.x1 - x0, s.y1 - y0, s.x2 - x0, s.y2 - y0) for s in segments]
    return segs, max(xs) - x0, max(ys) - y0


def _rot90_segments(segs, W, H):
    """坐标顺时针转 90°：(x,y)->(H-y, x)，新宽高 (H, W)。"""
    return [(H - y1, x1, H - y2, x2) for x1, y1, x2, y2 in segs]


def _profile(segs, W, step=_NEST_STEP):
    """一行刀版的上下轮廓采样。返回 (top, bot)：top[i]=第 i 列最小 y，bot[i]=最大 y，无刀线列为 None。

    两行嵌套的碰撞只取决于这两个轮廓；轮廓之间视为实心（保守方向安全——宁可少嵌，
    绝不让刀线相撞）。
    """
    n = max(1, int(math.ceil(W / step)))
    top = [None] * n
    bot = [None] * n
    for x1, y1, x2, y2 in segs:
        length = math.hypot(x2 - x1, y2 - y1)
        k = max(1, int(length / (step / 2)))
        for j in range(k + 1):
            t = j / k
            x, y = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
            i = min(n - 1, max(0, int(x / step)))
            top[i] = y if top[i] is None else min(top[i], y)
            bot[i] = y if bot[i] is None else max(bot[i], y)
    return top, bot


def _pitch_between(bot_a, top_b, gutter, step=_NEST_STEP):
    """上排底轮廓 bot_a 与下排顶轮廓 top_b 的安全行距（不含自身排高）。

    逐列比较，并按 ±gutter 窗口取最劣（防止斜对角刀线间距小于刀缝）；
    结果再加刀缝与采样安全余量。返回 None 表示两排刀线在任何列都不重叠（理论上不会）。
    """
    n = len(bot_a)
    kw = max(1, int(math.ceil(gutter / step)))
    need = None
    for i in range(n):
        b, t = None, None
        for j in range(max(0, i - kw), min(n, i + kw + 1)):
            if bot_a[j] is not None:
                b = bot_a[j] if b is None else max(b, bot_a[j])
            if top_b[j] is not None:
                t = top_b[j] if t is None else min(t, top_b[j])
        if b is None or t is None:
            continue
        v = b - t
        need = v if need is None else max(need, v)
    if need is None:
        return None
    return max(0.0, need) + gutter + _NEST_SAFE


def _row_segs(cell_segs, cell_pitch, n_cells, x_off):
    """把单元刀版按行平铺成整行线段（x 绝对坐标）。"""
    out = []
    for c in range(n_cells):
        ox = x_off + c * cell_pitch
        out.extend((x1 + ox, y1, x2 + ox, y2) for x1, y1, x2, y2 in cell_segs)
    return out


def _nest_rows(segs, dw, dh, rotated, sheet_w, sheet_h, bleed, gutter, avail,
               margin=8, gripper=12, gripper_edge='bottom'):
    """行插拼候选：相邻两行 180° 调头嵌套。返回 [(shift, ImposeResult)]。

    行序为 调头/正放/调头/正放…，两段行距 p1（调头底↔正放顶）、p2（正放底↔调头顶）
    分别按整行轮廓计算；shift 为调头行的水平错移（半格错移让插舌对准缺口）。
    """
    x0, y0, avail_w, avail_h = avail
    w, h = dw + 2 * bleed, dh + 2 * bleed
    cell_p = w + gutter
    cols = int((avail_w + gutter) // cell_p) if cell_p > 0 else 0
    if cols < 1:
        return []
    ox0 = x0 + max(0.0, (avail_w - (cols * cell_p - gutter)) / 2)
    flip_segs = [(dw - x1, dh - y1, dw - x2, dh - y2) for x1, y1, x2, y2 in segs]
    prof_n = _profile(_row_segs(segs, cell_p, cols, ox0), sheet_w)
    out = []
    for shift in (0.0, cell_p / 2):
        ox_f = ox0 - shift
        if ox_f < x0 - 1e-9:
            continue                        # 错移后超出可印刷区左界
        cols_f = cols
        if ox_f + (cols - 1) * cell_p + w > x0 + avail_w + 1e-9:
            cols_f = cols - 1               # 错移后最右一格出界，少放一个
        if cols_f < 1:
            continue
        prof_f = _profile(_row_segs(flip_segs, cell_p, cols_f, ox_f), sheet_w)
        p1 = _pitch_between(prof_f[1], prof_n[0], gutter)   # 调头行在上，正放行在下
        p2 = _pitch_between(prof_n[1], prof_f[0], gutter)   # 正放行在上，调头行在下
        if p1 is None or p2 is None:
            continue
        # 逐行累加，直到放不下：行 0 调头，行 1 正放，…
        ys, yy, flip_row = [], y0, True
        while yy + h <= y0 + avail_h + 1e-9:
            ys.append((round(yy, 2), flip_row))
            yy += p1 if flip_row else p2
            flip_row = not flip_row
            if len(ys) >= 50000:
                break
        if not ys:
            continue
        r = ImposeResult(sheet_w, sheet_h, w, h, cols, len(ys), 0, rotated, 0.0,
                         params=dict(bleed=bleed, gutter=gutter, margin=margin,
                                     gripper=gripper, gripper_edge=gripper_edge,
                                     nest='rows', nest_pitch=round(min(p1, p2), 2),
                                     nest_shift=round(shift, 2)))
        for yy2, fl in ys:
            row_cols, row_ox = (cols_f, ox_f) if fl else (cols, ox0)
            for cc in range(row_cols):
                r.placements.append(Placement(round(row_ox + cc * cell_p, 2), yy2,
                                              round(w, 2), round(h, 2), rotated, flip=fl))
        r.count = len(r.placements)
        r.cols = cols
        # 嵌套时格位互相咬合，名义格位面积会虚高甚至超 100%；改用占位块覆盖率更诚实
        bx0 = min(p.rx for p in r.placements)
        by0 = min(p.ry for p in r.placements)
        bx1 = max(p.rx + p.w for p in r.placements)
        by1 = max(p.ry + p.h for p in r.placements)
        r.utilization = round((bx1 - bx0) * (by1 - by0) / (sheet_w * sheet_h), 5)
        out.append((shift, r))
    return out


def nested_layout(segments, sheet_w, sheet_h, bleed=3, gutter=3,
                  margin=8, gripper=12, gripper_edge='bottom'):
    """插拼（自动调头嵌套）候选列表：正放/横放 × 不错移/半格错移，最多 4 个。

    与 layout() 的普通网格比较后取盒位多者。左右对称且顶部平整的盒型嵌套行距≈普通行距，
    候选盒位数不会更多，自然落选——插拼永远不会比普通排法更差。
    """
    bleed = max(0.0, bleed)
    gutter = max(0.0, gutter)
    margin = max(0.0, margin)
    gripper = max(0.0, gripper)
    segs, dw, dh = _norm_segments(segments)
    if dw <= 0 or dh <= 0:
        return []
    x0, y0, x1, y1 = printable_rect(sheet_w, sheet_h, margin, gripper, gripper_edge)
    avail = (x0, y0, x1 - x0, y1 - y0)
    out = []
    for s2, w2, h2, rot in ((segs, dw, dh, False),
                            (_rot90_segments(segs, dw, dh), dh, dw, True)):
        out.extend(r for _s, r in _nest_rows(s2, w2, h2, rot, sheet_w, sheet_h,
                                             bleed, gutter, avail,
                                             margin=margin, gripper=gripper,
                                             gripper_edge=gripper_edge))
    return out


def overlap_pairs(result, tol=0.05, only=None):
    """互相压住的盒位对 [(i, j)]（只比格位矩形，相贴不算压）。

    插拼相邻行的格位矩形按设计会咬合，不能用这项判断插拼碰撞。
    only 给定时只查这些下标与其他盒位（拖动落点校验用）。
    """
    if result is None:
        return []
    act = [(i, p) for i, p in enumerate(result.placements) if not p.removed]
    want = set(only) if only is not None else None
    out = []
    for a in range(len(act)):
        i, p = act[a]
        for b in range(a + 1, len(act)):
            j, q = act[b]
            if want is not None and i not in want and j not in want:
                continue          # 只关心「摊上 only 的那些」，两头都不在里面就跳过
            if p.rx < q.rx + q.w - tol and q.rx < p.rx + p.w - tol and \
                    p.ry < q.ry + q.h - tol and q.ry < p.ry + p.h - tol:
                out.append((i, j))
    return out


def _point_seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    length2 = dx * dx + dy * dy
    if length2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = ((px - x1) * dx + (py - y1) * dy) / length2
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _seg_dist(a, b):
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b

    def orient(px, py, qx, qy, rx, ry):
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)

    def on_segment(px, py, qx, qy, rx, ry):
        return min(px, qx) - 1e-9 <= rx <= max(px, qx) + 1e-9 and \
            min(py, qy) - 1e-9 <= ry <= max(py, qy) + 1e-9

    o1 = orient(ax1, ay1, ax2, ay2, bx1, by1)
    o2 = orient(ax1, ay1, ax2, ay2, bx2, by2)
    o3 = orient(bx1, by1, bx2, by2, ax1, ay1)
    o4 = orient(bx1, by1, bx2, by2, ax2, ay2)
    eps = 1e-9
    if abs(o1) <= eps and on_segment(ax1, ay1, ax2, ay2, bx1, by1):
        return 0.0
    if abs(o2) <= eps and on_segment(ax1, ay1, ax2, ay2, bx2, by2):
        return 0.0
    if abs(o3) <= eps and on_segment(bx1, by1, bx2, by2, ax1, ay1):
        return 0.0
    if abs(o4) <= eps and on_segment(bx1, by1, bx2, by2, ax2, ay2):
        return 0.0
    if ((o1 > eps) != (o2 > eps)) and ((o3 > eps) != (o4 > eps)):
        return 0.0
    return min(_point_seg_dist(ax1, ay1, bx1, by1, bx2, by2),
               _point_seg_dist(ax2, ay2, bx1, by1, bx2, by2),
               _point_seg_dist(bx1, by1, ax1, ay1, ax2, ay2),
               _point_seg_dist(bx2, by2, ax1, ay1, ax2, ay2))


def segment_collision_pairs(result, segments, origin=(0.0, 0.0), clearance=None,
                            only=None, tol=0.01):
    """按实际刀线间距返回碰撞盒位对 [(i, j)]。

    插拼格位矩形会重叠，只有刀线间距小于 clearance 才算碰撞；零距离相叠始终算碰撞。
    only 给定时只查这些下标与其他盒位（拖动落点校验用）。
    """
    if result is None or not segments:
        return []
    if clearance is None:
        clearance = result.params.get('gutter', 0.0)
    clearance = max(0.0, float(clearance or 0.0))
    act = [(i, p) for i, p in enumerate(result.placements) if not p.removed]
    want = set(only) if only is not None else None
    cache = {}

    def placed(i):
        if i not in cache:
            cache[i] = placed_segments(result, segments, i, origin)
        return cache[i]

    out = []
    for a in range(len(act)):
        i, p = act[a]
        for b in range(a + 1, len(act)):
            j, q = act[b]
            if want is not None and i not in want and j not in want:
                continue
            if p.rx > q.rx + q.w + clearance + tol or q.rx > p.rx + p.w + clearance + tol or \
                    p.ry > q.ry + q.h + clearance + tol or q.ry > p.ry + p.h + clearance + tol:
                continue
            hit = False
            for sa in placed(i):
                for sb in placed(j):
                    dist = _seg_dist(sa[:4], sb[:4])
                    if dist <= tol or dist + tol < clearance:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                out.append((i, j))
    return out


def preflight(result, segments=None, origin=(0.0, 0.0)):
    """出片前检查。返回 (errors, notes)。

    errors：会出废品的——盒位超出可印刷区（进叼口、出边距、手动行列过多、微调出纸）、
            盒位互相压住（两套刀线叠在一起，模切必废）、没有有效盒位。
    segments/origin：插拼必须传当前刀线和最小角点，才能区分自动咬合与手工压位。
    notes ：提醒——利用率偏低等。导出前应把 errors 给用户看。
    """
    if result is None:
        return ['产品放不进这张纸（加上出血后超过可印刷区域），请换纸张或减小出血。'], []
    prm = result.params
    margin = prm.get('margin', 0)
    gripper = prm.get('gripper', 0)
    edge = prm.get('gripper_edge', 'bottom')
    x0, y0, x1, y1 = printable_rect(result.sheet_w, result.sheet_h, margin, gripper, edge)
    errors, notes = [], []

    active = result.active()
    if not active:
        errors.append('没有有效盒位（全部被删除）。')

    out_ids, gripper_ids = [], []
    for i, p in enumerate(result.placements):
        if p.removed:
            continue
        l, t, r_, b = p.rx, p.ry, p.rx + p.w, p.ry + p.h
        if l < x0 - 1e-6 or t < y0 - 1e-6 or r_ > x1 + 1e-6 or b > y1 + 1e-6:
            out_ids.append(i + 1)
            g = max(0.0, float(gripper or 0))
            in_g = (edge == 'top' and t < y0 - 1e-6 and g > 0) or (edge == 'bottom' and b > y1 + 1e-6 and g > 0) \
                or (edge == 'left' and l < x0 - 1e-6 and g > 0) or (edge == 'right' and r_ > x1 + 1e-6 and g > 0)
            if in_g:
                gripper_ids.append(i + 1)
    if out_ids:
        why = '手动行列数过多' if result.manual else '盒位被移出'
        msg = '共 %d 个盒位超出可印刷区域（%s），如盒位 %s' % (
            len(out_ids), why, '、'.join(str(n) for n in out_ids[:5]) + ('…' if len(out_ids) > 5 else ''))
        if gripper_ids:
            msg += '；其中 %d 个进入叼口区（叼口在%s，%gmm），叼口内的内容印不出来' % (
                len(gripper_ids), {'top': '上', 'bottom': '下', 'left': '左', 'right': '右'}.get(edge, '下'), gripper)
        errors.append(msg)

    # 盒位互相压住：两套刀线叠在一处，模切和印刷都会废。插拼按实际刀线间距判断，避免把自动咬合误报为压位。
    if prm.get('nest'):
        pairs = segment_collision_pairs(result, segments, origin, clearance=prm.get('gutter', 0.0)) \
            if segments else []
    else:
        pairs = overlap_pairs(result)
    if pairs:
        head = '、'.join('%d↔%d' % (i + 1, j + 1) for i, j in pairs[:4])
        errors.append('共 %d 对盒位互相压住（%s%s），两套刀线叠在一起，请挪开或点「清除所有手动微调」。'
                      % (len(pairs), head, '…' if len(pairs) > 4 else ''))

    used = sum(p.w * p.h for p in active)
    if result.sheet_w * result.sheet_h > 0:
        util = used / (result.sheet_w * result.sheet_h)
        if active and util < 0.5:
            notes.append('纸张利用率仅 %.0f%%，可换纸张或调整行列数。' % (util * 100))
    return errors, notes


PAPERS = {
    '大度全张': (889, 1194),
    '正度全张': (787, 1092),
    '大度对开': (889, 597),
    '正度对开': (787, 546),
    '大度四开': (444, 597),
    '正度四开': (393, 546),
    'A3': (297, 420),
    'A4': (210, 297),
}

# 印刷机上机档案。数据来源：海德堡官方规格表（Speedmaster CD 102 / SM 74）。
# max_sheet/min_sheet：机器允许进纸的最大/最小纸张；gripper：叼口（牙口）默认宽度。
# CD102：最大 720×1020、最小 340×480、最大印刷 710×1020、叼口 10~12（厚纸取 12）。
# SM74 ：最大 530×740、最小 210×280、最大印刷 520×740、叼口 8~10（取 10）。
PRESSES = {
    '海德堡 CD102-6+L': dict(max_sheet=(720.0, 1020.0), min_sheet=(340.0, 480.0), gripper=12.0),
    '海德堡 SM74': dict(max_sheet=(530.0, 740.0), min_sheet=(210.0, 280.0), gripper=10.0),
}


def paper_fits_press(sheet_w, sheet_h, press_name):
    """纸张能否上这台印刷机：正放或横放进纸，只要有一种落在最小~最大纸张范围内即可。

    未选印刷机（press_name 不在 PRESSES）时一律返回 True，不做限制。
    """
    press = PRESSES.get(press_name)
    if not press:
        return True
    (mw, mh), (nw, nh) = press['max_sheet'], press['min_sheet']
    for w, h in ((sheet_w, sheet_h), (sheet_h, sheet_w)):
        if nw - 1e-9 <= w <= mw + 1e-9 and nh - 1e-9 <= h <= mh + 1e-9:
            return True
    return False


def recommend(item_w, item_h, qty, waste=0.03, **kw):
    """比选各种纸张，返回按所需张数排序的建议列表（张数含放数 waste）。"""
    out = []
    for name, (sw, sh) in PAPERS.items():
        r = layout(item_w, item_h, sw, sh, **kw)
        if not r:
            continue
        out.append({
            'paper': name, 'sheet': (sw, sh), 'count': r.count,
            'rotated': r.rotated, 'util': r.utilization,
            'sheets': sheets_needed(qty, r.count, waste),
            'result': r,
        })
    out.sort(key=lambda x: (x['sheets'], -x['util']))
    return out
