# -*- coding: utf-8 -*-
"""制版 3D 成型预览：纯 QPainter 软件投影，无 OpenGL 依赖。

两条路子
--------
1. **真折叠**（首选）：拿当前盒型的刀版，沿压痕把面板折 90°——盒体、盖子、侧翼都来自
   刀版本身，所以任何盒型都自动成立（详见 core/fold3d.py）。折叠角可从 0 连续到 90，
   界面上用一条「折叠」滑杆看盒子慢慢立起来。
2. **结构近似**（兜底）：托盘、天地盖、枕头盒这类「整体折起来会变形」的盒型（多件套、
   曲面压痕、锥台身），改用分段拼出的近似体，只求比例正确、一眼认得出是哪种盒型。

折叠后若包围盒和实际长宽高差太多（说明这个盒型不适合整体机械折叠），自动退回近似体，
不会出现「折歪了还硬画」的情况。

交互：拖拽旋转、滚轮缩放、双击复位；无操作时缓慢自转，拖动后停。
"""

import math

from PySide6.QtCore import Qt, QPointF, QTimer, QRectF
from PySide6.QtGui import (QBrush, QColor, QPainter, QPen, QPolygonF, QRadialGradient,
                           QImage, QPainterPath, QTransform)
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton,
                               QSlider, QVBoxLayout, QWidget)

from core import fold3d
from core.dieline import box as build_dieline
from core.triangulate import triangulate

# 面片标签 → 基准色（浅色主题，纸张色系）
TAG_COLORS = {
    'body': (250, 248, 241),
    'lid': (241, 234, 221),
    'roof': (245, 238, 226),
    'inner': (223, 216, 202),
}
LIGHT = (-0.38, -0.52, 0.76)      # 光方向（未归一化，使用时归一）

_CACHE = {}                       # (kind, L, W, H) → 模型 dict


# ── 三维小工具 ────────────────────────────────────────
def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a):
    l = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / l, a[1] / l, a[2] / l)


def _face_normal(pts):
    """多边形法向（Newell 法）。

    不能只取前三点叉乘：刀版切出来的面板常有共线的连续顶点（比如一段墙的中间
    有个折点），前三点一共线，叉积就是零向量——法向为零会被判成「纸背面」而涂成
    另一种颜色，肉眼就是侧墙上凹了一块补丁。
    """
    nx = ny = nz = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1, z1 = pts[i]
        x2, y2, z2 = pts[(i + 1) % n]
        nx += (y1 - y2) * (z1 + z2)
        ny += (z1 - z2) * (x1 + x2)
        nz += (x1 - x2) * (y1 + y2)
    return _norm((nx, ny, nz))


def _cuboid(x, y, z, L, W, H, tag='body', drop=()):
    """轴对齐盒体六个面（外向逆时针）。drop 列出不画的面。"""
    faces = []
    v = [(x, y, z), (x + L, y, z), (x + L, y + W, z), (x, y + W, z),
         (x, y, z + H), (x + L, y, z + H), (x + L, y + W, z + H), (x, y + W, z + H)]
    spec = {
        'bottom': (v[0], v[3], v[2], v[1]),
        'top': (v[4], v[5], v[6], v[7]),
        'front': (v[0], v[1], v[5], v[4]),
        'back': (v[2], v[3], v[7], v[6]),
        'left': (v[3], v[0], v[4], v[7]),
        'right': (v[1], v[2], v[6], v[5]),
    }
    for name, pts in spec.items():
        if name not in drop:
            faces.append((list(pts), tag))
    return faces


def _prism_roof(x, y, z, L, W, ga, tag='roof'):
    """屋脊三棱柱：底在 z，脊线沿 x 居中，高 ga。两端三角 + 两坡面。"""
    xm, ym = x + L / 2, y + W / 2
    return [
        ([(x, y, z), (x, y + W, z), (x, ym, z + ga)], 'lid'),
        ([(x + L, y + W, z), (x + L, y, z), (x + L, ym, z + ga)], 'lid'),
        ([(x, y, z), (x, ym, z + ga), (x + L, ym, z + ga), (x + L, y, z)], tag),
        ([(x + L, y + W, z), (x + L, ym, z + ga), (x, ym, z + ga), (x, y + W, z)], tag),
    ]


def _loft_pillow(L, W, H, tag='body'):
    """枕头盒近似：沿 H 的变截面鼓形（两端捏扁，中央鼓起）。"""
    rings = [(0.0, 0.30), (0.10, 0.82), (0.24, 1.0), (0.76, 1.0), (0.90, 0.82), (1.0, 0.30)]
    n = 12
    ring_pts = []
    for t, k in rings:
        z = t * H
        pts = []
        for i in range(n):
            a = 2 * math.pi * i / n
            pts.append((L / 2 + (L / 2) * math.cos(a),
                        W / 2 + (W / 2) * 0.55 * k * math.sin(a), z))
        ring_pts.append(pts)
    faces = []
    for r in range(len(ring_pts) - 1):
        for i in range(n):
            a, b = ring_pts[r][i], ring_pts[r][(i + 1) % n]
            c, d = ring_pts[r + 1][(i + 1) % n], ring_pts[r + 1][i]
            faces.append(([a, b, c, d], tag))
    for r in (0, len(ring_pts) - 1):
        faces.append((list(reversed(ring_pts[r])) if r == 0 else ring_pts[r], 'inner'))
    return faces


def _frustum(x, y, z, wb, wt, h, tag='body'):
    """四棱台：底 wb×wb、顶 wt×wt、高 h（外向逆时针）。锥台形盒（薯条盒）。"""
    dx = (wb - wt) / 2.0
    b = [(x, y, z), (x + wb, y, z), (x + wb, y + wb, z), (x, y + wb, z)]
    t = [(x + dx, y + dx, z + h), (x + dx + wt, y + dx, z + h),
         (x + dx + wt, y + dx + wt, z + h), (x + dx, y + dx + wt, z + h)]
    return [
        ((b[0], b[3], b[2], b[1]), tag),
        ((t[0], t[1], t[2], t[3]), tag),
        ((b[0], b[1], t[1], t[0]), tag),
        ((b[2], b[3], t[3], t[2]), tag),
        ((b[3], b[0], t[0], t[3]), tag),
        ((b[1], b[2], t[2], t[1]), tag),
    ]


def _approx_faces(kind, L, W, H):
    """结构近似：只给「整体机械折叠会变形」的盒型兜底，求比例对、认得出。"""
    if kind == 'lidbase':                       # 天地盖：盒身 + 上盖罩住上部
        f = _cuboid(0, 0, 0, L, W, H * 0.72, 'body', drop=('top',))
        f += _cuboid(-1.5, -1.5, H * 0.62, L + 3, W + 3, H * 0.38, 'lid')
        return f
    if kind == 'drawer':                        # 抽屉盒：外筒 + 半抽出的内盒
        f = _cuboid(0, 0, 0, L, W, H, 'body', drop=('right',))
        f += _cuboid(L * 0.55, 1.5, 1.5, L * 0.95, W - 3, H - 3, 'lid')
        return f
    if kind in ('tray', 'openbox', 'insert'):   # 无盖浅盒
        return _cuboid(0, 0, 0, L, W, H, 'body', drop=('top',))
    if kind == 'display':                       # 展示盒：无顶 + 前壁半高
        f = _cuboid(0, 0, 0, L, W, H, 'body', drop=('top', 'front'))
        f += _cuboid(0, 0, 0, L, W * 0.98, H * 0.45, 'lid', drop=('top', 'back', 'left', 'right'))
        return f
    if kind == 'shelf':                         # 展示架
        f = _cuboid(0, 0, 0, L, W, H, 'body', drop=('top', 'front'))
        f += _cuboid(0, 0, 0, L, W * 0.98, H * 0.45, 'lid', drop=('top', 'back', 'left', 'right'))
        return f
    if kind == 'sleeve':                        # 套筒：两端通
        return _cuboid(0, 0, 0, L, W, H, 'body', drop=('top', 'bottom'))
    if kind == 'pillow':                        # 枕头盒：鼓形
        return _loft_pillow(L, W, H)
    if kind == 'fries':                         # 薯条盒：四棱台（底小口大）
        return _frustum(0, 0, 0, min(W, L), max(W, L), H)
    if kind == 'cupholder':                     # 杯托：薄底板 + 中央立起提手片
        f = _cuboid(0, 0, 0, L, W, 2.0, 'body')
        hw = min(30.0, L * 0.3)
        f += _cuboid((L - hw) / 2.0, W - 1.0, 0, hw, 2.0, H, 'lid')
        return f
    if kind == 'burger':                        # 汉堡盒：下盒 + 略大的盖
        f = _cuboid(0, 0, 0, L, W, H * 0.5, 'body', drop=('top',))
        f += _cuboid(-1.0, -1.0, H * 0.5, L + 2, W + 2, H * 0.5 - 1.0, 'lid')
        return f
    if kind == 'cakebox':                       # 蛋糕盒：深底 + 浅盖
        f = _cuboid(0, 0, 0, L, W, H * 0.62, 'body', drop=('top',))
        f += _cuboid(-1.0, -1.0, H * 0.62, L + 2, W + 2, H * 0.38, 'lid')
        return f
    if kind == 'takeout':                       # 外卖手提盒：盒身 + 顶部两片提手
        f = _cuboid(0, 0, 0, L, W, H, 'body', drop=('top',))
        hp = W * 0.5 + 12
        f += _cuboid(L * 0.25, W * 0.5 - 1.5, H, L * 0.5, 3.0, hp, 'lid')
        return f
    return _cuboid(0, 0, 0, L, W, H, 'body')    # 其余一律长方体


def _bbox_of(faces):
    if not faces:
        return (0.0, 0.0, 0.0)
    xs = [p[0] for f in faces for p in f[0]]
    ys = [p[1] for f in faces for p in f[0]]
    zs = [p[2] for f in faces for p in f[0]]
    return (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))


def _fold_matches(dim, L, W, H):
    """折出来的包围盒是否对得上实际尺寸（差太多说明这个盒型不适合整体机械折叠）。"""
    a, b = sorted(dim), sorted((L, W, H))
    return all(abs(x - y) <= max(3.0, 0.12 * y) for x, y in zip(a, b))


def _plane_of(pts):
    """面的单位法向 + 平面常数 d（n·p = d）。"""
    n = _face_normal(pts)
    return n, _dot(n, pts[0])


def _inside_2d(pt, poly, n):
    """点是否在三维多边形内（把多边形投影到它自己的平面上判断）。"""
    ax = 0 if abs(n[0]) < 0.9 else 1
    u = (1.0, 0.0, 0.0) if ax == 0 else (0.0, 1.0, 0.0)
    e1 = _norm(_cross(n, u))
    e2 = _cross(n, e1)
    q = [(p[0] - poly[0][0], p[1] - poly[0][1], p[2] - poly[0][2]) for p in poly]
    poly2 = [(_dot(v, e1), _dot(v, e2)) for v in q]
    pv = (pt[0] - poly[0][0], pt[1] - poly[0][1], pt[2] - poly[0][2])
    x, y = _dot(pv, e1), _dot(pv, e2)
    c = False
    m = len(poly2)
    for i in range(m):
        x1, y1 = poly2[i]
        x2, y2 = poly2[(i + 1) % m]
        if (y1 > y) != (y2 > y):
            xt = (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1
            if x < xt:
                c = not c
    return c


def _poly_area(pts):
    n = _face_normal(pts)
    s = [0.0, 0.0, 0.0]
    m = len(pts)
    for i in range(m):
        p, q = pts[i], pts[(i + 1) % m]
        s[0] += p[1] * q[2] - q[1] * p[2]
        s[1] += p[2] * q[0] - q[2] * p[0]
        s[2] += p[0] * q[1] - q[0] * p[1]
    return abs(_dot(s, n)) / 2.0


def _poly_area2(pts):
    """多边形的有向面积（正负即绕行方向），用来判断贴图要不要镜像。"""
    s = 0.0
    n = len(pts)
    for k in range(n):
        x1, y1 = pts[k]
        x2, y2 = pts[(k + 1) % n]
        s += x1 * y2 - x2 * y1
    return s * 0.5


def _glued_flags(faces):
    """标出「整块贴在另一块面板上」的小板（糊口板、粘合的侧翼）。

    真实纸盒里糊口板是粘在相邻墙板内表面上的，从外面看不到。零厚度模型里它和
    墙板严格共面，谁先画谁后画全靠深度排序的偶然结果——排到墙板后面，就在侧墙
    上露出一块颜色不同的矩形（看起来像凹了一块，也就是「形变」）。

    这里只做「标记」，不改几何也不删面：绘制时把这些小板压到排序前面，让墙板
    后画、自然盖住它们。这样外观干净，又不会像删面那样把该露的面也一起删掉。
    """
    if len(faces) < 2:
        return faces
    xs = [q[0] for f, _t in faces for q in f]
    ys = [q[1] for f, _t in faces for q in f]
    zs = [q[2] for f, _t in faces for q in f]
    c0 = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2, (max(zs) + min(zs)) / 2)

    info = []
    for pts, _tag in faces:
        n, d = _plane_of(pts)
        info.append((n, d, _poly_area(pts),
                     (sum(p[0] for p in pts) / len(pts),
                      sum(p[1] for p in pts) / len(pts),
                      sum(p[2] for p in pts) / len(pts))))

    flags = [False] * len(faces)
    for i, (ni, di, ai, ci) in enumerate(info):
        for j, (nj, dj, aj, cj) in enumerate(info):
            if i == j or aj <= ai * 1.02:
                continue
            if abs(abs(_dot(ni, nj)) - 1.0) > 0.004 or abs(abs(di) - abs(dj)) > 0.3:
                continue
            if _inside_2d(ci, faces[j][0], nj):
                flags[i] = True
                break
    return flags


def build_model(kind, L, W, H):
    """盒型 → 3D 模型。返回 dict：
         faces  —— [(顶点列表, 标签)]，折叠到位时的面片（近似体直接给结果）
         panels —— 可折叠的面板（近似体为 None，界面据此禁用折叠滑杆）
         exact  —— True=按刀版真折叠，False=结构近似
    """
    key = (kind, round(float(L), 2), round(float(W), 2), round(float(H), 2))
    hit = _CACHE.get(key)
    if hit is not None:
        return hit

    model = {'faces': [], 'panels': None, 'exact': False, 'H': float(H),
             'parts': 1, 'why': '', 'dropped': 0}
    try:
        g = build_dieline(kind, L, W, H)
        panels = fold3d.build_panels(g.segments)
        if len(panels) < 4:
            model['why'] = '刀版只切出 %d 块面板' % len(panels)
        else:
            comps = fold3d.components(panels)
            total = sum(panels.area) or 1.0
            kept = sum(panels.area[i] for grp in comps for i in grp)
            faces, _hinges, order = fold3d.fold(panels, 90.0, with_index=True)
            picked = [(list(f), 'body') for f in faces]
            # 多件纸盒（抽屉盒 = 盒身 + 抽屉）逐件判：
            #   主体 —— 必须有一件的包围盒等于整盒尺寸；
            #   配件 —— 其余件只要装得下就行（抽屉比盒身小是正常的），
            #            拿合起来的包围盒去比会永远不合格（宽出一截）。
            dims = sorted((L, W, H))
            boxes = []
            for grp in comps:
                gset = set(grp)
                boxes.append(_bbox_of([p for k, p in enumerate(picked) if order[k] in gset]))
            has_main = any(_fold_matches(bb, L, W, H) for bb in boxes)
            # 平面件（某一维≈0）折不出立体：杯托那种是「底板 + 十字隔片」靠插接成型，
            # 压痕只有底板与隔片之间那条，硬折出来是一块平板加一片立起来的纸。
            flat = [bb for bb in boxes if min(bb) < 5.0]
            bad = [bb for bb in boxes
                   if not all(x <= y + max(3.0, 0.12 * y) for x, y in zip(sorted(bb), dims))]
            # kept/total 把「被当成废料丢掉的碎块」算进账：丢多了不能叫精确
            if kept / total < 0.90:
                model['why'] = '有 %.0f%% 的纸面归不到任何纸件' % (100 * (1 - kept / total))
            elif flat:
                model['why'] = ('有一件展开是平面（厚 %.0f mm），这类盒型要靠插接成型'
                                % min(flat[0]))
            elif not has_main:
                model['why'] = '折叠后主体尺寸对不上 %g×%g×%g' % (L, W, H)
            elif bad:
                model['why'] = '有配件折出界（%g×%g×%g）' % bad[0]
            elif faces:
                shown, rev = orient_out(picked)
                model.update(faces=shown, rev=rev, panels=panels, exact=True,
                             parts=max(1, len(comps)),
                             dropped=len(panels) - sum(len(g) for g in comps))
            else:
                model['why'] = '折叠结果为空'
    except Exception as e:
        model['why'] = '建模型出错：%s' % e
        model.update(faces=[], panels=None, exact=False)

    if not model['exact']:
        model['faces'] = [(list(pts), tag) for pts, tag in _approx_faces(kind, L, W, H)]
        model['panels'] = None
        model['exact'] = False

    _CACHE[key] = model
    return model


def faces_for(kind, L, W, H):
    """按盒型给出成型后的面片：[(顶点列表, 标签)]。"""
    L, W, H = max(float(L), 1.0), max(float(W), 1.0), max(float(H), 1.0)
    return build_model(kind, L, W, H)['faces']


def build_model_from_dieline(g):
    """从现成刀版（含导入的客户稿刀版）构建可折叠模型。

    build_model 走的是「盒型参数 → 重新生成刀版」那条路，导入的客户刀版没有
    参数可还原，只能直接从 segments 切面板。切不出足够面板时返回 exact=False，
    界面会自动禁用折叠滑杆。
    """
    try:
        panels = fold3d.build_panels(g.segments)
    except Exception:
        panels = None
    if panels is None or len(panels) < 4:
        return {'faces': [], 'panels': None, 'exact': False, 'H': float(g.height or 1),
                'parts': 1}
    try:
        comps = fold3d.components(panels)
        total = sum(panels.area) or 1.0
        kept = sum(panels.area[i] for grp in comps for i in grp)
        if not comps or kept / total < 0.90:
            # 一半以上的纸面都归不到任何纸件里：与其画个残缺模型，不如交给近似体/提示
            return {'faces': [], 'panels': None, 'exact': False, 'H': float(g.height or 1),
                    'parts': 1}
        faces, _h = fold3d.fold(panels, 90.0)
    except Exception:
        return {'faces': [], 'panels': None, 'exact': False, 'H': float(g.height or 1),
                'parts': 1}
    shown, rev = orient_out([(list(f), 'body') for f in faces])
    return {'faces': shown, 'rev': rev,
            'panels': panels, 'exact': True, 'H': float(g.height or 1),
            'parts': max(1, len(comps))}


def _rect_like(tex, tol=1.5):
    """四个纹理坐标是否构成「从原点开始的轴对齐矩形」（平摊图的走法）。"""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = tex
    return (abs(x0) < tol and abs(y0) < tol and
            abs(y1 - y0) < tol and abs(x1 - x2) < tol and
            abs(x3 - x0) < tol and abs(y3 - y2) < tol and
            abs(x2) > tol and abs(y2) > tol)


def _signed_volume(faces):
    """闭合壳的有向体积（散度定理）。正 = 法向朝外，负 = 整只盒子被折反了。"""
    v = 0.0
    for pts, _tag in faces:
        p = list(pts)
        for i in range(1, len(p) - 1):
            a, b, c = p[0], p[i], p[i + 1]
            cx = b[1] * c[2] - b[2] * c[1]
            cy = b[2] * c[0] - b[0] * c[2]
            cz = b[0] * c[1] - b[1] * c[0]
            v += (a[0] * cx + a[1] * cy + a[2] * cz) / 6.0
    return v


def orient_out(faces):
    """把整壳的多边形绕向统一成「法向朝外」。返回 (faces, 是否翻过)。

    刀版的面在 2D 里是按坐标绕的，映射成 3D 之后整只盒子的法向全指向里面（有向
    体积为负）。渲染要按法向挑「朝镜头的外表面」，法向朝里就等于把外表面全判成
    内壁——盒子看着像个敞口托盘、图案也只在看进去的地方露出来（用户 12-08 报的
    「折叠逻辑不对」就是这个）。这里按体积一次性翻正，绕向之间的相对关系不变。

    折叠动画每换一个角度都会重算面片，所以「要不要翻」只算一次，由调用方记住。
    """
    if not faces:
        return faces, False
    if _signed_volume(faces) < 0:
        return [(list(reversed(p)), t) for p, t in faces], True
    return faces, False


def build_flat_model(g, art=None):
    """把刀版平铺（不折）做成模型：一张纸 + 刀线。

    只识别出外轮廓、没有压痕的稿子折不成盒子；这时硬折出来的东西肯定是错的。
    平摊图则一定对——图案和刀版本来就是同一套坐标。所以这里不做三角化、不切面板：
    直接铺一张「图案大小的纸」，刀线画在纸上面。少一层几何，就少一层出错的地方。

    返回的 faces/polys 是同一块矩形（图案范围），lines 是刀线（三维段）。
    """
    segs = [(s.x1, s.y1, 0.0, s.x2, s.y2, 0.0)
            for s in (getattr(g, 'segments', None) or [])]
    if art is not None:
        x0, y0 = float(art.x), float(art.y)
        x1, y1 = x0 + float(art.w), y0 + float(art.h)
    elif getattr(g, 'segments', None):
        bx, by, bw, bh = g.bounds
        x0, y0, x1, y1 = bx, by, bx + bw, by + bh
    else:
        x0, y0, x1, y1 = 0.0, 0.0, 1.0, 1.0
    quad = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return {'faces': [(list((x, y, 0.0) for x, y in quad), 'body')],
            'panels': None, 'polys': [quad], 'lines': segs,
            'exact': False, 'flat': True, 'fixed_fold': 0.0,
            'H': float(y1 - y0), 'parts': 1,
            'why': '刀版缺压痕线，只能平摊看'}


class BoxPreview(QWidget):
    """可拖拽旋转的 3D 预览控件；有可折叠面板时还能按角度折叠。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._faces = []
        self._panels = None
        self._ratio = 1.0         # 折叠比例 0..1
        self._art = None          # core.pdfart.Art：客户稿图案
        self._art_img = None      # 缩到 1600px 内的纹理
        self._art_ppm = 1.0
        self._order = []          # faces[k] ↔ panels.polys[order[k]]
        self._tris = {}           # 面板索引 → 三角化结果（耳切只需算一次）
        self._fixed = None        # 固定折叠比例（平摊模型锁死 0，滑杆不起作用）
        self._flat = False        # 平摊模型：直接铺面板，不折叠
        self._polys = []          # 平摊模型的面板多边形（mm）
        self._lines = []          # 平摊模型上要画的刀线（三维段）
        self._rev = False         # 模型是否整体翻过面（法向朝外）
        self.yaw = math.radians(28)
        self.pitch = math.radians(18)
        self.zoom = 1.0
        self._drag = None
        self._auto = True
        self.setMinimumSize(360, 300)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(50)

    # ── 数据 ─────────────────────────────────────
    def set_shape(self, faces):
        """直接给面片（近似体 / 老接口）：[(顶点列表, 标签)]。"""
        self._faces = list(faces)
        self._panels = None
        self._flat = False
        self._polys = []
        self._lines = []
        self.update()

    def set_model(self, model):
        was_flat = getattr(self, '_flat', False)
        self._panels = model.get('panels')
        self._fixed = model.get('fixed_fold')
        self._rev = bool(model.get('rev'))
        self._flat = bool(model.get('flat'))
        self._tris = {}
        if self._flat and model.get('polys'):
            # 平摊图：一张纸 + 刀线，1:1 贴图案
            self._polys = [list(lp) for lp in model['polys']]
            self._lines = list(model.get('lines') or [])
            self._order = []
            self._panels = None
            self._faces = [(list((x, y, 0.0) for x, y in lp), 'body')
                           for lp in self._polys]
            if not was_flat:
                # 平的纸片只有在俯视角度才看得出形状；沿用盒子的斜视角会压成一条缝
                self.yaw, self.pitch = 0.0, 1.42
        elif self._panels is not None:
            self._polys = []
            self._lines = []
            self._set_ratio(self._ratio)
        else:
            self._polys = []
            self._lines = []
            self.set_shape(model['faces'])
        self.update()

    def _set_ratio(self, r):
        self._ratio = max(0.0, min(1.0, r))
        if self._panels is None or getattr(self, '_flat', False):
            return
        r = self._ratio if self._fixed is None else float(self._fixed)
        # 逐层错开折：一起折的话链路末端的侧翼会同时甩出去，看着像炸开
        faces, _h, order = fold3d.fold(self._panels, 90.0 * r,
                                       stagger=0.35, with_index=True)
        if getattr(self, '_rev', False):
            faces = [list(reversed(f)) for f in faces]
        self._order = order
        self._faces = [(list(f), 'body') for f in faces]
        self.update()

    def setArt(self, art):
        """贴客户稿图案：每个面板按它在展开图里的位置取纹理。

        纹理缩到 1600px 以内——3D 窗口最大也就千把像素，用 150dpi 原图
        每帧做几十次仿射采样会明显拖慢拖动。
        """
        self._art = art
        self._art_img = None
        if art is not None:
            try:
                from PIL import Image as _PILImage
                im = art.image.convert('RGB')
                maxpx = 1600
                if max(im.width, im.height) > maxpx:
                    k = maxpx / float(max(im.width, im.height))
                    im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))),
                                   _PILImage.LANCZOS)
                data = im.tobytes('raw', 'RGB')
                self._art_img = QImage(data, im.width, im.height,
                                       im.width * 3, QImage.Format_RGB888).copy()
                self._art_ppm = im.width / max(1e-6, art.w)
            except Exception:
                self._art_img = None
        if self._panels is not None:
            self._set_ratio(self._ratio)     # 重算 order，顺带重绘
        self.update()

    def set_fold(self, r):
        self._set_ratio(r)

    @staticmethod
    def _affine(src, dst):
        """三点定仿射：源三角形 → 目标三角形（QTransform 的 m11..dy）。"""
        (x0, y0), (x1, y1), (x2, y2) = src
        (X0, Y0), (X1, Y1), (X2, Y2) = dst
        den = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(den) < 1e-9:
            return None
        m11 = ((X1 - X0) * (y2 - y0) - (X2 - X0) * (y1 - y0)) / den
        m21 = ((X2 - X0) * (x1 - x0) - (X1 - X0) * (x2 - x0)) / den
        m12 = ((Y1 - Y0) * (y2 - y0) - (Y2 - Y0) * (y1 - y0)) / den
        m22 = ((Y2 - Y0) * (x1 - x0) - (Y1 - Y0) * (x2 - x0)) / den
        return QTransform(m11, m12, m21, m22,
                          X0 - m11 * x0 - m21 * y0,
                          Y0 - m12 * x0 - m22 * y0)

    def _paint_face_art(self, p, i, qpoly):
        """给第 i 个面贴图案。

        折叠是刚体变换，所以「展开多边形的第 j 个顶点」和「3D 面的第 j 个顶点」
        是同一个点，投影后顺序不变。用**耳切法**把面板拆成三角形，每片用三点仿射
        把对应那块纹理贴上去。

        以前用「质心扇形」：凸面板没问题，但飞机盒顶盖是 10 个顶点的 L 形，质心
        到各顶点的扇形会跨过凹口，多边形里留下一小块没有三角形覆盖 —— 贴图案时
        那块就露出底色，看着像缺了个角（用户截图里顶面左半那块白）。耳切法对凹
        多边形也能铺满。
        """
        if self._art_img is None or self._art is None:
            return
        rev = getattr(self, '_rev', False)
        if self._polys:
            if i >= len(self._polys):
                return
            poly_mm, pid = self._polys[i], -1 - i
        else:
            if self._panels is None or i >= len(self._order):
                return
            try:
                pid = self._order[i]
                poly_mm = self._panels.polys[pid]
            except Exception:
                return
        # 模型整体翻过面（法向朝外）时，面片顶点是倒着排的；贴图的多边形要跟着
        # 倒，否则「第 j 个顶点」两边指的不是同一个点，图案会左右反。
        if rev and not self._polys:
            poly_mm = list(reversed(poly_mm))
        n = qpoly.count()
        if n < 3 or len(poly_mm) != n:
            return
        ppm = self._art_ppm
        ax, ay = self._art.x, self._art.y
        tex = [((x - ax) * ppm, (y - ay) * ppm) for x, y in poly_mm]
        scr = [(qpoly[j].x(), qpoly[j].y()) for j in range(n)]
        if max(q[0] for q in scr) - min(q[0] for q in scr) < 4:
            return                      # 屏幕上一两个像素，贴了也看不见
        # 零厚度的纸只有一层，而纸盒的盖 / 底要折 180°，从外面看过去必然是「纸背」。
        # 这时屏幕上的绕行方向与展开图相反，按同序贴图等于把图案镜像一遍——文字
        # 左右反、上下倒（用户报的就是这个）。检测到定向相反就把屏幕顶点顺序倒过来，
        # 让「展开图的第 j 个顶点」仍然落在屏幕上同一处，图案就正了。
        # 纯色测试图看不出这个错，只有带字的内容才露馅。
        if _poly_area2(tex) * _poly_area2(scr) < 0:
            scr = scr[::-1]
        tris = self._tris.get(pid)
        if not tris:
            tris = triangulate(poly_mm)
            self._tris[pid] = tris
        iw, ih = self._art_img.width(), self._art_img.height()

        # 平摊图是「一张矩形纸贴整张图」：一次仿射画完，比切成两个三角形更准，
        # 也不会在中间那条对角线上留一道缝。
        if len(tex) == 4 and _rect_like(tex):
            tr = self._affine([tex[0], tex[1], tex[3]], [scr[0], scr[1], scr[3]])
            if tr is not None:
                p.save()
                p.setTransform(tr)
                p.drawImage(QRectF(0, 0, iw, ih), self._art_img,
                            QRectF(0, 0, iw, ih))
                p.restore()
                return
        for a, b, c in tris:
            tr = self._affine([tex[a], tex[b], tex[c]], [scr[a], scr[b], scr[c]])
            if tr is None:
                continue
            xs = (tex[a][0], tex[b][0], tex[c][0])
            ys = (tex[a][1], tex[b][1], tex[c][1])
            # dst 是三角形在「纹理像素坐标系」里的外接矩形，必须是没裁过的原矩形：
            # 它经 tr 映射成屏幕位置。src 才是取样区域，越界要裁。
            # 以前两者共用同一个裁过的 rect——边缘面板的图案会整体内缩错位。
            dst = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
            if dst.width() < 0.5 or dst.height() < 0.5:
                continue
            src = dst.intersected(QRectF(0, 0, iw, ih))
            if src.isEmpty():
                continue
            # clip 与 dst 放在同一个坐标系（tex 纹理像素）里，由 tr 一起映射到屏幕。
            # 用屏幕坐标建 clip 其实也能画对（Qt 把 clip 存在设备空间），但那样依赖
            # Qt 的内部处理细节；统一到 tex 坐标系后，clip / dst / tr 三者自洽。
            clip = QPainterPath()
            clip.moveTo(tex[a][0], tex[a][1])
            clip.lineTo(tex[b][0], tex[b][1])
            clip.lineTo(tex[c][0], tex[c][1])
            clip.closeSubpath()
            p.save()
            p.setTransform(tr)
            p.setClipPath(clip)
            p.drawImage(dst, self._art_img, src)
            p.restore()

    @property
    def exact(self):
        return self._panels is not None

    def reset_view(self):
        self.yaw, self.pitch, self.zoom = math.radians(28), math.radians(18), 1.0
        self._auto = True
        self.update()

    def _tick(self):
        if self._auto and self.isVisible():
            self.yaw += math.radians(0.8)
            self.update()

    # ── 交互 ─────────────────────────────────────
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = (e.position().x(), e.position().y())
            self._auto = False

    def mouseMoveEvent(self, e):
        if self._drag:
            x, y = self._drag
            self.yaw += (e.position().x() - x) * 0.012
            self.pitch = max(-1.5, min(1.5, self.pitch + (e.position().y() - y) * 0.012))
            self._drag = (e.position().x(), e.position().y())
            self.update()

    def mouseReleaseEvent(self, e):
        self._drag = None

    def mouseDoubleClickEvent(self, e):
        self.reset_view()

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        self.zoom = max(0.35, min(4.0, self.zoom * (1.12 if d > 0 else 1 / 1.12)))
        self.update()

    # ── 投影 ─────────────────────────────────────
    def layout(self):
        """当前视角下的投影结果（绘制与自检共用，避免两处各算一套）。

        返回 dict：
            pts3d  —— 视空间顶点（y 即深度，越小越靠近镜头）
            polys  —— 每个面的屏幕多边形 [(x, y), ...]
            order  —— 由远到近的绘制顺序
            normal —— 每个面在视空间的单位法向
            glued  —— 每个面是否「贴在同色墙板上」
            proj   —— 三维点 → QPointF 的投影函数
            ground —— 落地阴影的最低点 z
        """
        cy_, sy_ = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)

        def rot(q):
            x, y, z = q
            x, y = x * cy_ - y * sy_, x * sy_ + y * cy_      # 绕 z 偏航
            y, z = y * cp - z * sp, y * sp + z * cp          # 绕 x 俯仰
            return (x, y, z)

        pts3d = [[rot(q) for q in f[0]] for f in self._faces]
        allx = [q[0] for f in pts3d for q in f]
        ally = [q[1] for f in pts3d for q in f]
        allz = [q[2] for f in pts3d for q in f]
        cx = (max(allx) + min(allx)) / 2
        cz = (min(allz) + max(allz)) / 2
        span = max(max(allx) - min(allx), max(allz) - min(allz), max(ally) - min(ally), 1.0)
        sc = min(self.width(), self.height()) * 0.70 / span * self.zoom
        ox, oy = self.width() / 2, self.height() / 2

        def proj(q):
            return QPointF(ox + (q[0] - cx) * sc, oy - (q[2] - cz) * sc)

        glued = _glued_flags(self._faces)
        normal = [_face_normal(f) for f in pts3d]

        # 排序：先画远的。同在墙壁平面上的糊口板/内衬排在墙板之前，让墙板后画盖住它。
        def _depth(i):
            return sum(q[1] for q in pts3d[i]) / len(pts3d[i])

        order = sorted(range(len(pts3d)), key=lambda i: (-_depth(i), 0 if glued[i] else 1))
        return {
            'pts3d': pts3d,
            'polys': [[(q.x(), q.y()) for q in (proj(v) for v in f)] for f in pts3d],
            'order': order,
            'normal': normal,
            'glued': glued,
            'proj': proj,
            'rot': rot,
            'ground': min(allz),
        }

    # ── 绘制 ─────────────────────────────────────
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(252, 251, 248))
        if not self._faces:
            p.setPen(QColor(150, 150, 150))
            p.drawText(self.rect(), Qt.AlignCenter, '无数据')
            p.end()
            return

        lay = self.layout()
        pts3d, proj, ground = lay['pts3d'], lay['proj'], lay['ground']

        # 落地阴影：极淡的椭圆，东西才像"放"在台面上
        spts = [proj((q[0], q[1], ground)) for f in pts3d for q in f]
        if spts:
            sx0 = min(q.x() for q in spts)
            sx1 = max(q.x() for q in spts)
            sy0 = min(q.y() for q in spts)
            sy1 = max(q.y() for q in spts)
            mx, my = (sx0 + sx1) / 2, (sy0 + sy1) / 2 + 4
            grad = QRadialGradient(QPointF(mx, my), max(sx1 - sx0, sy1 - sy0) * 0.60)
            grad.setColorAt(0.0, QColor(120, 112, 96, 44))
            grad.setColorAt(1.0, QColor(120, 112, 96, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(grad))
            p.drawEllipse(QPointF(mx, my), max(sx1 - sx0, 26) * 0.54, max(sy1 - sy0, 12) * 0.52)

        light = _norm(LIGHT)
        glued, order = lay['glued'], lay['order']
        normal = lay['normal']
        polys = [QPolygonF([QPointF(x, y) for x, y in poly]) for poly in lay['polys']]

        # ── 第一遍：实心体 ────────────────────────────────
        # 纸盒是闭合壳体：从外面看，背朝镜头的面（远墙、内衬、糊口板的反面）本来就
        # 看不见，但它照样参与深度排序——排错了就盖在近侧外墙上，露出一块颜色不同
        # 的矩形，看着像凹进去了。零厚度模型里共面的板（x=0 的墙 + x=3 的内衬 +
        # 粘在墙上的侧翼）尤其容易翻车：谁在上面全凭平均深度的偶然结果。
        #
        # 所以先不分正反，用纸背色把所有面铺一遍当"实心体"，保证任何角度都不会看穿
        # 盒子；形状的立体感交给第二遍。内壁的转折靠略深的描边交代。
        solid_pen = QPen(QColor(212, 204, 190), 0.9)
        solid_pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(solid_pen)
        p.setBrush(QColor(*TAG_COLORS['inner']))
        for i in order:
            p.drawPolygon(polys[i])

        # ── 第二遍：外表面 ────────────────────────────────
        # 只画朝向镜头的面，所以共面的糊口板/内衬永远不会逆向盖到外墙上；闭合盒型
        # 的近侧三面正好盖满轮廓，纸背色只在敞口盒型的内部露出来，语义也对。
        for i in order:
            n = normal[i]
            if n[1] >= 0:                                      # 背朝镜头 → 属于内壁
                # 有客户稿时内壁也铺图案（压暗一档）：折叠拖到一半时，朝上的全是
                # 纸背面，整盒会突然变白纸，看着像贴图失效。预览工具优先让人
                # 看清「图案在盒子上长什么样」，不追求严格的正反面物理。
                #
                # glued 的板（贴在同色墙面上的内衬、飞机盒卷边条）以前不贴图案，
                # 结果顶盖一旦被判成内壁就露出一块纸背色的"缺口"——用户截图里
                # 顶面左半那块白。现在一律贴：宁可多贴一块，也不要看起来缺一面。
                if self._art_img is not None:
                    p.setPen(QPen(QColor(206, 198, 184), 0.8))
                    p.setBrush(QColor(*TAG_COLORS['inner']))
                    p.drawPolygon(polys[i])
                    p.save()
                    p.setOpacity(0.72)
                    self._paint_face_art(p, i, polys[i])
                    p.restore()
                continue
            tag = self._faces[i][1] if i < len(self._faces) else 'body'
            # 纸张是漫反射：环境光占大头，背光面只是略暗，压黑了会像破洞
            base = TAG_COLORS.get(tag, TAG_COLORS['body'])
            shade = 0.76 + 0.24 * max(0.0, _dot(n, light))
            col = QColor(*[int(c * shade) for c in base])
            # 贴在同色墙面上的糊口板/内衬，轮廓不能画：同色的填充分不开，但一圈描边
            # 会在平的端面上勾出一个矩形，看着就像贴了块补丁（用户说的「形变」）。
            pen = QPen(col if glued[i] else QColor(196, 186, 169), 1.0)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(col)
            p.drawPolygon(polys[i])
            if self._art_img is not None:
                # 先铺底色再贴图：三角形之间抗锯齿会留发丝缝，底色正好兜住
                self._paint_face_art(p, i, polys[i])
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawPolygon(polys[i])      # 贴图后补描边，否则整盒糊成一片

        # ── 平摊图上的刀线 ────────────────────────────────
        # 平摊模型只铺一张纸，刀线单独画：刀线是矢量，画在贴图上比切面板再贴准得多
        if self._lines:
            rot, proj = lay['rot'], lay['proj']
            for x1, y1, z1, x2, y2, z2 in self._lines:
                a = proj(rot((x1, y1, z1)))
                b = proj(rot((x2, y2, z2)))
                p.setPen(QPen(QColor(29, 33, 41, 210), 1.0))
                p.drawLine(a, b)
        p.end()


def show_preview(parent, kind, kind_name, L, W, H=0, model=None, title=None, note=None):
    """弹出非模态 3D 预览窗（父窗口负责保留引用）。

    model 可直接传入（导入的客户刀版走 build_model_from_dieline）。
    客户稿图案不从这里贴：贴图的入口只在「客户稿 3D」页（那个页面自己用
    BoxPreview + setArt），制版的 3D 就是看结构。
    """
    if model is None:
        model = build_model(kind, L, W, H)
    dlg = QDialog(parent)
    dlg.setWindowTitle(title or '3D 成型预览 · %s %.0f×%.0f×%.0f mm' % (kind_name, L, W, H))
    dlg.resize(560, 500)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(10, 10, 10, 10)
    lay.setSpacing(8)

    view = BoxPreview(dlg)
    view.set_model(model)
    lay.addWidget(view, 1)

    row = QHBoxLayout()
    row.setSpacing(6)
    rb = QPushButton('复位视角', dlg)
    chk = QCheckBox('自转', dlg)
    chk.setChecked(True)
    lab = QLabel('折叠 100%', dlg)
    lab.setMinimumWidth(66)
    slider = QSlider(Qt.Horizontal, dlg)
    slider.setRange(0, 100)
    slider.setValue(100)
    slider.setToolTip('从平摊（0%）拖到成型（100%），看盒子怎么立起来')

    rb.clicked.connect(lambda: (view.reset_view(), slider.setValue(slider.maximum())))
    chk.toggled.connect(lambda on: setattr(view, '_auto', on))
    slider.valueChanged.connect(lambda v: (view.set_fold(v / 100.0),
                                           lab.setText('折叠 %d%%' % v)))
    if not model['exact']:
        slider.setEnabled(False)
        slider.setToolTip('这种盒型用结构近似表示，不能展开折叠动画')
    row.addWidget(rb)
    row.addWidget(chk)
    row.addSpacing(6)
    row.addWidget(slider, 1)
    row.addWidget(lab)
    lay.addLayout(row)

    tip = QLabel('拖拽旋转 · 滚轮缩放 · 双击复位　｜　' +
                 ('按刀版实际折起，比例与刀版一致' if model['exact']
                  else '按盒型结构示意（这类盒型整体折起会变形，用近似体表示）') +
                 '；细节以下方刀版为准' + (('\n' + note) if note else ''), dlg)
    tip.setProperty('Sub', True)
    tip.setWordWrap(True)
    tip.setWordWrap(True)
    lay.addWidget(tip)
    dlg.setAttribute(Qt.WA_DeleteOnClose)
    dlg.show()
    return dlg
