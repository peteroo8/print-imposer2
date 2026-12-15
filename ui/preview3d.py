# -*- coding: utf-8 -*-
"""制版 3D 成型预览：纯 QPainter 软件投影，无 OpenGL 依赖。

画的是什么
----------
**白盒 + 刀线**，有彩稿时再按面贴上彩稿。盒子按刀版折起来，面上画刀版的线：
裁切实线、压痕虚线、糊口点线。

贴图为什么以前会错、现在不会：贴图要求「彩稿的展开图」和「这个盒型的展开图」
是同一套排法，以前是拿整页稿硬压进刀版范围，每个面都取到别人的图。现在图案按
识别盒型时的对齐关系（外框对外框）先落进刀版坐标，面与图的对应再由折叠几何
（`_plane_map`）保证——面板在展开图上的位置映射到折好的三维位置，图案跟着同一
套坐标走，所以每个面取到的永远是它自己那一块。矢量线同理，永远不会错位。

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
from PySide6.QtGui import (QBrush, QColor, QImage, QPainter, QPainterPath, QPen,
                           QPolygonF, QRadialGradient, QFont, QTransform)
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton,
                               QSlider, QVBoxLayout, QWidget)

from core import fold3d
from core.dieline import box as build_dieline
from core.dieline import Seg
from core.consts import LINE_CREASE


def _fold_segments(g):
    """喂给折叠器的线段：盘类盒型额外补上角部肩线。

    盘类展开图（_tray_panel）的侧壁是一条连通的纸带：壁高 + 两端各一块 45° 三角。
    三角与侧壁在轮廓上连续、中间没有压痕，所以折叠器把整条当一块刚性面折起，
    两端三角直接竖到盒外（托盘 200×140×80 折成 200×260.8×80），主体尺寸对不上，
    只能退回近似体。实物是靠 45° 线把三角折进去的，可展开图上这里确实不该有折痕，
    于是补这条线的责任落到 3D 侧：只在内存里的线段副本上加，导出刀版一个字节不改。
    """
    sh = getattr(g, 'shoulders', None)
    if not sh:
        return g.segments
    return list(g.segments) + [Seg(x1, y1, x2, y2, LINE_CREASE)
                               for x1, y1, x2, y2 in sh]

# 面片标签 → 基准色（浅色主题，纸张色系）
TAG_COLORS = {
    'body': (250, 248, 241),
    'lid': (241, 234, 221),
    'roof': (245, 238, 226),
    'inner': (223, 216, 202),
}
LIGHT = (-0.38, -0.52, 0.76)      # 光方向（未归一化，使用时归一）
LEGEND = (('cut', '裁切'), ('crease', '压痕'), ('glue', '糊口'))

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
    if kind in ('tray', 'openbox'):              # 无盖浅盒
        return _cuboid(0, 0, 0, L, W, H, 'body', drop=('top',))
    if kind == 'insert':                        # 内托插卡：两片十字插接（装配后的样子）
        ih = max(3.0, H * 0.5)
        t = 1.5
        f = [([(0.0, W / 2 - t, 0.0), (L, W / 2 - t, 0.0), (L, W / 2 - t, ih), (0.0, W / 2 - t, ih)],
              'body'),
             ([(0.0, W / 2 + t, 0.0), (L, W / 2 + t, 0.0), (L, W / 2 + t, ih), (0.0, W / 2 + t, ih)],
              'body'),
             ([(L / 2 - t, 0.0, 0.0), (L / 2 - t, W, 0.0), (L / 2 - t, W, ih), (L / 2 - t, 0.0, ih)],
              'body'),
             ([(L / 2 + t, 0.0, 0.0), (L / 2 + t, W, 0.0), (L / 2 + t, W, ih), (L / 2 + t, 0.0, ih)],
              'body')]
        return f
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


def _plane_map(poly2d, poly3d):
    """面板在展开图上的顶点 → 折起来后的三维顶点，求「展开图坐标 → 三维坐标」的映射。

    折叠是刚体变换，所以这个映射就是仿射的，取三对不共线的顶点就能定死。返回
    f(x, y) → (X, Y, Z)；顶点对不上或全共线时返回 None。
    """
    n = min(len(poly2d), len(poly3d))
    if n < 3:
        return None
    u0 = poly2d[0]
    for j in range(1, n - 1):
        for k in range(j + 1, n):
            d1 = (poly2d[j][0] - u0[0], poly2d[j][1] - u0[1])
            d2 = (poly2d[k][0] - u0[0], poly2d[k][1] - u0[1])
            det = d1[0] * d2[1] - d1[1] * d2[0]
            if abs(det) < 1e-6:
                continue
            p0, p1, p2 = poly3d[0], poly3d[j], poly3d[k]

            def f(x, y, u0=u0, d1=d1, d2=d2, det=det, p0=p0, p1=p1, p2=p2):
                dx, dy = x - u0[0], y - u0[1]
                s1 = (dx * d2[1] - dy * d2[0]) / det
                s2 = (d1[0] * dy - d1[1] * dx) / det
                return (p0[0] + s1 * (p1[0] - p0[0]) + s2 * (p2[0] - p0[0]),
                        p0[1] + s1 * (p1[1] - p0[1]) + s2 * (p2[1] - p0[1]),
                        p0[2] + s1 * (p1[2] - p0[2]) + s2 * (p2[2] - p0[2]))
            return f
    return None


def _flip_faces(faces):
    """整只盒子绕 x 轴翻 180°（刚体旋转，法向朝外不变）。faces 是点列表的列表。"""
    return [[(x, -y, -z) for x, y, z in f] for f in faces]


def _upside_down(panels):
    """折好的盒子是不是倒着立：刀版里「页面朝上」变成了三维朝下。

    刀版按「页面朝上 = 盒子朝上」画（盖在页面上方，底在下方），彩稿也是按这个
    画的——墙面上的字正向、盖板上的字倒着。折叠算法挑底面只看「折完最紧凑」，
    锁底盒这类没有整块底的盒型就会被拿盖板当底，整只盒子倒立，贴上去的图案
    跟着倒。这里按墙面面积比一下朝向，倒着就整只翻过来。
    """
    if panels is None or not len(panels):
        return False
    cached = getattr(panels, '_flip', None)
    if cached is not None:
        return cached
    faces, _lines, order = fold3d.fold(panels, 90.0, with_index=True)
    total = sum(panels.area) or 1.0
    up = down = 0.0
    for k, f in enumerate(faces):
        pid = order[k]
        if abs(_face_normal(f)[2]) > 0.5:        # 顶面 / 底面没有「上下」可言
            continue
        # 小面（角翼、防尘翼、锁舌）不参与投票：它们折起来朝哪边都可能，数量又多，
        # 面积加起来却不大，一旦让它们说话就会把整只盒子判翻。托盘补角部肩线后
        # 四个角翼成了独立竖面（各占 4.6%），曾因此把开口朝上的托盘判成倒立、
        # 渲染成一只封口的盒子——尺寸全对，形状全错。
        if panels.area[pid] < 0.08 * total:
            continue
        m = _plane_map(panels.polys[pid], f)
        if m is None:
            continue
        cx, cy = panels.centroid[pid]
        dz = m(cx, cy - 10.0)[2] - m(cx, cy)[2]  # 页面朝上走 10mm，三维往哪走
        if dz > 0.5:
            up += panels.area[pid]
        elif dz < -0.5:
            down += panels.area[pid]
    panels._flip = down > up
    return panels._flip


def _affine(src, dst):
    """三对点定一个仿射：src[i] → dst[i]。返回 QTransform（图像像素 → 屏幕）。"""
    (ax0, ay0), (ax1, ay1), (ax2, ay2) = src
    (bx0, by0), (bx1, by1), (bx2, by2) = dst
    det = (ax1 - ax0) * (ay2 - ay0) - (ax2 - ax0) * (ay1 - ay0)
    if abs(det) < 1e-9:
        return None
    a = ((bx1 - bx0) * (ay2 - ay0) - (bx2 - bx0) * (ay1 - ay0)) / det
    b = ((bx2 - bx0) * (ax1 - ax0) - (bx1 - bx0) * (ax2 - ax0)) / det
    c = ((by1 - by0) * (ay2 - ay0) - (by2 - by0) * (ay1 - ay0)) / det
    d = ((by2 - by0) * (ax1 - ax0) - (by1 - by0) * (ax2 - ax0)) / det
    return QTransform(a, c, b, d, bx0 - a * ax0 - b * ay0, by0 - c * ax0 - d * ay0)


def _glued_flags(faces, with_hosts=False):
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
    hosts = [None] * len(faces)
    for i, (ni, di, ai, ci) in enumerate(info):
        for j, (nj, dj, aj, cj) in enumerate(info):
            if i == j or aj <= ai * 1.02:
                continue
            if abs(abs(_dot(ni, nj)) - 1.0) > 0.004 or abs(abs(di) - abs(dj)) > 0.3:
                continue
            if _inside_2d(ci, faces[j][0], nj):
                flags[i] = True
                hosts[i] = j
                break
    return (flags, hosts) if with_hosts else flags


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
        segments = _fold_segments(g)
        panels = fold3d.build_panels(segments)
        # 告诉折叠算法盒高是多少：体积同样紧凑的几种折法里，优先选「立着」的那个
        panels.stand = float(H)
        if getattr(g, 'flat_part', False):
            # 平面插接件（内托十字隔片）：一条压痕都没有，按盒子折只会得到几块平板。
            # 它真正的立体形态要靠插接装配，见 _approx_faces。
            model['why'] = ('平面件：两片开槽卡纸十字插接，本身没有压痕，'
                            '3D 按装配后的样子显示')
        elif getattr(g, 'curved', False):
            # 有弧形压痕（枕头盒这类靠捏合成型的）：弧线离散成多段后各段轴向不同，
            # 折叠算法绕同一符号旋转会折成自相矛盾的碎壳。与其画错，不如说清能力边界，
            # 交给 _approx_faces 的鼓形近似体。
            # 这一支必须排在「面板太少」前面：薯条盒只有 3 块面板，但真正折不起来
            # 的原因是它要卷合，说成「面板太少」等于把原因说错。
            model['why'] = (getattr(g, 'curved_why', '')
                            or '有弧形压痕，靠捏合成型，刚性折叠表达不出弧度')
        elif len(panels) < 4:
            model['why'] = '刀版只切出 %d 块面板' % len(panels)
        else:
            comps = fold3d.components(panels)
            total = sum(panels.area) or 1.0
            kept = sum(panels.area[i] for grp in comps for i in grp)
            faces, _hinges, order = fold3d.fold(panels, 90.0, with_index=True)
            flip = _upside_down(panels)
            if flip:
                faces = _flip_faces(faces)
            picked = [(list(f), 'body') for f in faces]
            # 多件纸盒（抽屉盒 = 盒身 + 抽屉）逐件判：
            #   主体 —— 必须有一件的包围盒等于整盒尺寸；
            #   配件 —— 其余件只要装得下就行（抽屉比盒身小是正常的），
            #            拿合起来的包围盒去比会永远不合格（宽出一截）。
            # 盘类盒型的「盒高」未必是参数 H：展示架（shelf）前壁特意降到 0.6H，
            # 折对了高度就是壁高，拿 H 去判会永远判「对不上」，白吃一个近似体。
            # 只在壁高确实低于 H 时才改判据，托盘/开口盒（wall_h 默认=H）不受影响。
            h_ref = float(H)
            try:
                wh_p = float((g.params or {}).get('wall_h') or 0.0)
            except (TypeError, ValueError):
                wh_p = 0.0
            if 2.0 <= wh_p < float(H) - 1e-6:
                h_ref = wh_p
            # 对折盒（汉堡盒）的合盖高度 = 下盒高 base_h，盖只降下来罩住、不叠高。
            # 不认这个参数的话，折对了 40 也会被拿 80 去比、被判"对不上"退回近似体。
            if h_ref == float(H):
                try:
                    bh_p = float((g.params or {}).get('base_h') or 0.0)
                except (TypeError, ValueError):
                    bh_p = 0.0
                if 2.0 <= bh_p < float(H) - 1e-6:
                    h_ref = bh_p
            # 包面纸（书型盒糊面）：成品是薄片不是方盒，判据换成「封面两维对 + 够薄」。
            if getattr(g, 'wrap_sheet', False):
                h_ref = None
            dims = sorted((L, W, h_ref)) if h_ref else []
            boxes = []
            for grp in comps:
                gset = set(grp)
                boxes.append(_bbox_of([p for k, p in enumerate(picked) if order[k] in gset]))
            if h_ref is None:
                def _is_wrap(bb):
                    big2 = sorted(bb, reverse=True)[:2]
                    return (abs(big2[0] - max(L, W)) <= max(3.0, 0.03 * max(L, W)) and
                            abs(big2[1] - min(L, W)) <= max(3.0, 0.03 * min(L, W)) and
                            min(bb) <= max(5.0, 0.25 * min(L, W)))
                has_main = any(_is_wrap(bb) for bb in boxes)
            else:
                has_main = any(_fold_matches(bb, L, W, h_ref) for bb in boxes)
            # 平面件（某一维≈0）折不出立体：杯托那种是「底板 + 十字隔片」靠插接成型，
            # 压痕只有底板与隔片之间那条，硬折出来是一块平板加一片立起来的纸。
            flat = [bb for bb in boxes if min(bb) < 5.0]
            bad = [bb for bb in boxes
                   if not all(x <= y + max(3.0, 0.12 * y) for x, y in zip(sorted(bb), dims))]
            # kept/total 把「被当成废料丢掉的碎块」算进账：丢多了不能叫精确
            if kept / total < 0.90:
                model['why'] = '有 %.0f%% 的纸面归不到任何纸件' % (100 * (1 - kept / total))
            elif flat:
                # 先判平面件：杯托这类也是多件（底板 + 十字隔片），但它真正折不起来
                # 的原因是「有一件是平的」，把原因说成「多件套盒」会误导。
                model['why'] = ('有一件展开是平面（厚 %.0f mm），这类盒型要靠插接成型'
                                % min(flat[0]))
            elif len(comps) > 1:
                # 多件套盒（天地盖 = 底盘 + 盖盘、抽屉 = 套筒 + 内盘）在展开图上本来就是
                # 并排的两张纸：真折出来只能得到「两个件各自立起、相隔几百毫米」，
                # 那不是成品，是图纸。用户要看的是扣在一起/插进去的成品，
                # 所以多件一律走结构近似，装配关系留给制版图核对。
                model['why'] = ('刀版切出 %d 件（套盒 / 天地盖），3D 按装配后的结构近似显示'
                                % len(comps))
            elif not has_main:
                model['why'] = '折叠后主体尺寸对不上 %g×%g×%g' % (L, W, H)
            elif bad:
                model['why'] = '有配件折出界（%g×%g×%g）' % bad[0]
            elif faces:
                # 完整性：comps 覆盖的面板必须一块不少地折出来。fold() 的 BFS 只沿
                # 压痕走，万一某块面板跟主体既没压痕相连、又被 components() 算进同一件，
                # 它就会静默消失（不报错、面积判据也可能放过）。这里显式对数。
                covered = sum(len(grp) for grp in comps)
                if len(picked) != covered:
                    model['why'] = ('纸件共 %d 块面板，只折出 %d 块（折叠树漏了 %d 块）'
                                    % (covered, len(picked), covered - len(picked)))
                else:
                    shown, rev = orient_out(picked)
                    model.update(faces=shown, rev=rev, flip=flip, panels=panels,
                                 exact=True, parts=max(1, len(comps)),
                                 dropped=len(panels) - covered)
                    model['plines'] = fold3d.panel_lines(panels, segments)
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
        segments, glue_flaps = fold3d.attach_glue_flaps(g.segments)
        panels = fold3d.build_panels(segments)
    except Exception:
        panels = None
    if panels is None or len(panels) < 4:
        return {'faces': [], 'panels': None, 'exact': False, 'H': float(g.height or 1),
                'parts': 1}
    try:
        comps = fold3d.components(panels)
        total = sum(panels.area) or 1.0
        kept = sum(panels.area[i] for grp in comps for i in grp)
        covered = sum(len(grp) for grp in comps)
        if not comps or kept / total < 0.95:
            # 一半以上的纸面都归不到任何纸件里：与其画个残缺模型，不如交给近似体/提示
            return {'faces': [], 'panels': None, 'exact': False, 'H': float(g.height or 1),
                    'parts': 1,
                    'why': '有 %.0f%% 的纸面归不到任何纸件' % (100 * (1 - kept / total))}
        faces, _h, order = fold3d.fold(panels, 90.0, with_index=True)
        if len(faces) != covered:
            # 与 build_model 同一条不变量：覆盖的面板必须全折出来
            return {'faces': [], 'panels': None, 'exact': False, 'H': float(g.height or 1),
                    'parts': 1,
                    'why': '纸件共 %d 块面板，只折出 %d 块（折叠树漏了 %d 块）'
                           % (covered, len(faces), covered - len(faces))}
    except Exception as e:
        return {'faces': [], 'panels': None, 'exact': False, 'H': float(g.height or 1),
                'parts': 1, 'why': '折叠出错：%s' % e}
    flip = _upside_down(panels)
    if flip:
        faces = _flip_faces(faces)
    shown, rev = orient_out([(list(f), 'body') for f in faces])
    return {'faces': shown, 'rev': rev, 'flip': flip,
            'panels': panels, 'exact': True, 'H': float(g.height or 1),
            'plines': fold3d.panel_lines(panels, segments),
            'glue_flaps': glue_flaps, 'parts': max(1, len(comps)),
            'dropped': len(panels) - covered}
    flip = _upside_down(panels)
    if flip:
        faces = _flip_faces(faces)
    shown, rev = orient_out([(list(f), 'body') for f in faces])
    return {'faces': shown, 'rev': rev, 'flip': flip,
            'panels': panels, 'exact': True, 'H': float(g.height or 1),
            'plines': fold3d.panel_lines(panels, segments),
            'glue_flaps': glue_flaps, 'parts': max(1, len(comps))}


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


def build_flat_model(g):
    """把刀版平铺（不折）做成模型：一张纸 + 刀线。

    只识别出外轮廓、没有压痕的稿子折不成盒子；这时硬折出来的东西肯定是错的。
    平摊图则一定对——刀线画在它自己的坐标上。所以这里不做三角化、不切面板：
    直接铺一张「刀版大小的纸」，刀线画在纸上面。少一层几何，就少一层出错的地方。

    返回的 faces/polys 是同一块矩形（刀版范围），lines 是刀线（三维段 + 类型）。
    """
    segs = [(s.x1, s.y1, 0.0, s.x2, s.y2, 0.0, getattr(s, 'kind', 'cut'))
            for s in (getattr(g, 'segments', None) or [])]
    if getattr(g, 'segments', None):
        bx, by, bw, bh = g.bounds
        pad = max(bw, bh) * 0.03          # 留一圈白边，刀线不至于压在纸边上
        x0, y0, x1, y1 = bx - pad, by - pad, bx + bw + pad, by + bh + pad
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
        self._order = []          # faces[k] ↔ panels.polys[order[k]]
        self._plines = {}         # 面板序号 → 该面板上的刀线（展开图坐标）
        self._fixed = None        # 固定折叠比例（平摊模型锁死 0，滑杆不起作用）
        self._flat = False        # 平摊模型：直接铺面板，不折叠
        self._polys = []          # 平摊模型的面板多边形（mm）
        self._lines = []          # 平摊模型上要画的刀线（三维段 + 类型）
        self._rev = False         # 模型是否整体翻过面（法向朝外）
        self._flip = False        # 模型是否倒着立（要整只翻过来才站得正）
        self._exact = True        # False = 画的是近似体，不是这个刀版折出来的
        self._why = ''            # 为什么只能给近似体
        self._art = None          # 贴在面上的彩稿：{'image': QImage, 'rect': (x, y, w, h)}
        self._pens = {
            'cut': QPen(QColor(29, 33, 41), 1.3),
            'crease': QPen(QColor(47, 127, 209), 1.1, Qt.DashLine),
            'glue': QPen(QColor(208, 57, 43), 1.0, Qt.DotLine),
        }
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
        self._flip = False
        self._flat = False
        self._polys = []
        self._lines = []
        self._plines = {}
        self.update()

    def set_model(self, model):
        was_flat = getattr(self, '_flat', False)
        self._exact = bool(model.get('exact', True))
        self._why = model.get('why') or ''
        self._panels = model.get('panels')
        self._fixed = model.get('fixed_fold')
        self._rev = bool(model.get('rev'))
        self._flip = _upside_down(self._panels)
        self._flat = bool(model.get('flat'))
        self._plines = model.get('plines') or {}
        if self._flat and model.get('polys'):
            # 平摊图：一张纸 + 刀线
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
        if was_flat and not self._flat:
            # 刚从平摊图换成折好的盒子：俯视角度只能看到盖子，回到斜视角才看得出立体
            self.yaw, self.pitch, self.zoom = math.radians(28), math.radians(18), 1.0
        self.setToolTip(('这个盒型只能给结构近似：%s' % self._why)
                        if not self._exact else '')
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
        if self._flip:
            faces = _flip_faces(faces)
        self._order = order
        self._faces = [(list(f), 'body') for f in faces]
        self.update()

    def set_fold(self, r):
        self._set_ratio(r)

    def set_art(self, image, rect):
        """给每个面贴一张彩稿。

        image 是 QImage，rect 是这块图在「展开图坐标（mm）」里盖住的范围——
        也就是模型面板所在的那套坐标。面与图的对应靠 _plane_map：面板顶点在
        展开图上的位置映射到折好的三维位置，图案就按同一套坐标铺上去，所以
        每个面取到的永远是它在展开图里那一块，不会串到别的面上。
        """
        if image is None or image.isNull() or not rect or rect[2] <= 0 or rect[3] <= 0:
            self._art = None
        else:
            self._art = {'image': image, 'rect': tuple(float(v) for v in rect)}
        self.update()

    def _face_poly2d(self, i):
        """第 i 个面对应的展开图多边形（与 _faces[i] 的顶点一一对应）。"""
        if self._panels is not None and i < len(self._order):
            poly = self._panels.polys[self._order[i]]
        elif self._polys and i < len(self._polys):
            poly = self._polys[i]
        else:
            return None
        return list(reversed(poly)) if self._rev else poly

    def _art_transform(self, i, lay):
        """第 i 个面的「图案像素 → 屏幕」变换；没图或对不上时返回 None。"""
        art = self._art
        if not art or i >= len(self._faces):
            return None
        poly = self._face_poly2d(i)
        if not poly:
            return None
        f = _plane_map(poly, self._faces[i][0])
        if f is None:
            return None
        img = art['image']
        x, y, w, h = art['rect']
        rot, proj = lay['rot'], lay['proj']
        dst = []
        for mx, my in ((x, y), (x + w, y), (x, y + h)):
            q = proj(rot(f(mx, my)))
            dst.append((q.x(), q.y()))
        return _affine([(0.0, 0.0), (float(img.width()), 0.0),
                        (0.0, float(img.height()))], dst)

    def _paint_face_art(self, p, i, lay):
        """把彩稿按该面的展开图位置铺上去；铺完返回 True。"""
        t = self._art_transform(i, lay)
        if t is None:
            return False
        path = QPainterPath()
        path.addPolygon(QPolygonF([QPointF(x, y) for x, y in lay['polys'][i]]))
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        p.setTransform(t)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(0, 0, self._art['image'])
        p.restore()
        return True

    def _face_lines(self, i, lay):
        """第 i 个面上的刀线在屏幕上的位置：[(起点, 终点, 类型)]。

        面板在展开图上的坐标先经 _plane_map 映射到折好的三维位置，再跟着当前视角
        投影。折叠是刚体变换，所以面板边上的线折完正好落在那个面的边上。
        """
        if not self._plines or self._panels is None or i >= len(self._order):
            return []
        pid = self._order[i]
        lines = self._plines.get(pid)
        if not lines:
            return []
        poly = self._panels.polys[pid]
        if self._rev:                       # 面片顶点倒过序，配对也要跟着倒
            poly = list(reversed(poly))
        f = _plane_map(poly, self._faces[i][0])
        if f is None:
            return []
        rot, proj = lay['rot'], lay['proj']
        return [(proj(rot(f(*a))), proj(rot(f(*b))), kind) for a, b, kind in lines]

    def _paint_lines(self, p, i, lay):
        for a, b, kind in self._face_lines(i, lay):
            p.setPen(self._pens.get(kind, self._pens['cut']))
            p.drawLine(a, b)

    def _paint_legend(self, p):
        """左下角一行小图例：线型对应哪种刀线。"""
        p.setFont(QFont('Microsoft YaHei', 8))
        y = self.height() - 12 - 14 * len(LEGEND)
        for kind, name in LEGEND:
            p.setPen(self._pens[kind])
            p.drawLine(QPointF(10, y + 7), QPointF(32, y + 7))
            p.setPen(QColor(110, 110, 110))
            p.drawText(QRectF(37, y, 60, 14), Qt.AlignLeft | Qt.AlignVCenter, name)
            y += 14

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

        glued, glue_hosts = _glued_flags(self._faces, with_hosts=True)
        normal = [_face_normal(f) for f in pts3d]

        # 排序：先画远的。共面粘口与墙板的平均深度会随形状和视角变化，必须借用
        # 宿主的深度并稍微提前，否则旋转时粘口会突然盖到外墙上，看着像面片变形。
        def _depth(i):
            return sum(q[1] for q in pts3d[i]) / len(pts3d[i])

        depth = [_depth(i) for i in range(len(pts3d))]
        for i, host in enumerate(glue_hosts):
            if host is not None:
                depth[i] = max(depth[i], depth[host] + 1e-6)
        order = sorted(range(len(pts3d)), key=lambda i: (-depth[i], 0 if glued[i] else 1))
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
                # 内壁不画刀线：它要么被前面的外墙盖住（画了会从外墙上透出来），
                # 要么是敞口盒型里看到的纸背，线型对不上号反而误导。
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
            if self._paint_face_art(p, i, lay):
                # 图案铺完再压一层明暗：纸面是漫反射，背光面略暗，图案才看得出立体
                dim = int(255 * (1.0 - shade))
                if dim > 0:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(0, 0, 0, dim))
                    p.drawPolygon(polys[i])
                p.setBrush(Qt.NoBrush)       # 贴图盖掉了半圈边线，描边补回来
                p.setPen(pen)
                p.drawPolygon(polys[i])
            self._paint_lines(p, i, lay)

        # ── 平摊图上的刀线 ────────────────────────────────
        # 平摊模型只铺一张纸，刀线直接按自己的坐标画，不需要跟着面板折
        if self._lines:
            rot, proj = lay['rot'], lay['proj']
            for x1, y1, z1, x2, y2, z2, kind in self._lines:
                a = proj(rot((x1, y1, z1)))
                b = proj(rot((x2, y2, z2)))
                p.setPen(self._pens.get(kind, self._pens['cut']))
                p.drawLine(a, b)
        if self._lines or self._plines:
            self._paint_legend(p)
        if not self._exact:
            self._paint_badge(p)
        p.end()

    def _paint_badge(self, p):
        """右上角直接标明「这是结构近似」。

        exact=False 时画的是按长宽高拼的近似体——尺寸对，结构只是示意，不是这个刀版
        折出来的。以前只在下方信息区写一句「结构近似」，看 3D 区的人容易当成真结果
        （12-09 报「图明明是错的你却说对」）。标在图上，躲不过去。
        """
        f = QFont('Microsoft YaHei', 8)
        f.setBold(True)
        p.setFont(f)
        text = '结构近似'
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(text) + 18
        h = fm.height() + 7
        r = QRectF(self.width() - w - 10, 10, w, h)
        p.setPen(QPen(QColor(181, 84, 11), 1.0))
        p.setBrush(QColor(255, 243, 227))
        p.drawRoundedRect(r, 4, 4)
        p.setBrush(Qt.NoBrush)
        p.setPen(QColor(146, 64, 6))
        p.drawText(r, Qt.AlignCenter, text)


def show_preview(parent, kind, kind_name, L, W, H=0, model=None, title=None, note=None):
    """弹出非模态 3D 预览窗（父窗口负责保留引用）。

    model 可直接传入（导入的客户刀版走 build_model_from_dieline）。
    这里和「客户稿 3D」页画的是同一种东西：白盒 + 刀线；页面上有彩稿时还会贴图。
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
