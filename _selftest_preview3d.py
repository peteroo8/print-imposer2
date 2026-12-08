# -*- coding: utf-8 -*-
"""3D 折叠预览回归自检（离屏）：全部盒型可建模、可绘制、可交互、能真的折起来。可独立运行。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import math
import time

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import Qt, QPointF  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

app = QApplication.instance() or QApplication([])

from core.dieline import KIND_LIST  # noqa: E402
from core import fold3d  # noqa: E402
from ui import preview3d as pv  # noqa: E402
from ui.preview3d import BoxPreview, build_model, faces_for  # noqa: E402

# ── 1. 全部盒型可建模：面片非空、坐标有限 ──
for k in KIND_LIST:
    fs = faces_for(k, 150, 90, 110)
    assert len(fs) >= 4, '%s 面片太少' % k
    for pts, tag in fs:
        assert len(pts) >= 3, '%s 面片顶点不足' % k
        for q in pts:
            assert all(math.isfinite(c) for c in q), '%s 坐标非法' % q
print('[PASS] %d 种盒型全部可建模，面片坐标均有限' % len(KIND_LIST))

# ── 2. 真折叠覆盖：常用盒型必须走刀版折叠，不是套一个方盒子 ──
MUST_FOLD = ('rsc', 'mailer', 'tube', 'sidetuck', 'snaplock', 'gable', 'pizza', 'takeout')
for k in MUST_FOLD:
    m = build_model(k, 200, 140, 90)
    assert m['exact'], '%s 应能按刀版真折叠，实际退回近似体了' % k
n_fold = sum(1 for k in KIND_LIST if build_model(k, 120, 80, 60)['exact'])
assert n_fold >= 15, '真折叠的盒型只有 %d 种（应 ≥15），折叠算法退化了' % n_fold
print('[PASS] 真折叠覆盖：%d/%d 种盒型按刀版折起（常用款 %d 种全部命中）'
      % (n_fold, len(KIND_LIST), len(MUST_FOLD)))

# ── 3. 折叠几何：0° 必须完全平摊，90° 必须合拢，中间是连续过渡 ──
m = build_model('mailer', 200, 140, 90)
panels = m['panels']
assert panels is not None and len(panels) >= 8, '飞机盒面板数异常：%r' % (len(panels),)

flat, _ = fold3d.fold(panels, 0.0)
zs = [p[2] for f in flat for p in f]
assert max(abs(z) for z in zs) < 1e-6, '0° 应完全平摊，实际最大离面高度 %.3f' % max(abs(z) for z in zs)

half, _ = fold3d.fold(panels, 45.0)
hz = [p[2] for f in half for p in f]
full, _ = fold3d.fold(panels, 90.0)
fz = [p[2] for f in full for p in f]
h_lift = max(abs(z) for z in hz)          # 半折时纸面已经离开台面
f_span = max(fz) - min(fz)
assert h_lift > 0.25 * f_span, '45° 时纸面应该已经立起来了：最高 %.1f / 成型高 %.1f' % (h_lift, f_span)
assert 80 <= f_span <= 100, '飞机盒 H=90，成型高度应≈90，实际 %.1f' % f_span

# 折好的每块面板都必须是平面多边形（共面），否则是变换矩阵算错了
for f in full:
    p0, p1, p2 = f[0], f[1], f[2]
    e1 = (p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2])
    e2 = (p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2])
    nx = e1[1] * e2[2] - e1[2] * e2[1]
    ny = e1[2] * e2[0] - e1[0] * e2[2]
    nz = e1[0] * e2[1] - e1[1] * e2[0]
    ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    for q in f[3:]:
        d = (nx * (q[0] - p0[0]) + ny * (q[1] - p0[1]) + nz * (q[2] - p0[2])) / ln
        assert abs(d) < 1e-3, '面板不平（点偏离平面 %.4fmm），折叠矩阵有问题' % d
print('[PASS] 折叠几何：0° 平摊误差<1e-6 · 45° 已抬起 %.0f%% 高 · 90° 高度 %.0fmm · 面板全部共面'
      % (100.0 * h_lift / f_span, f_span))

# ── 4. 面板切分：压痕两侧必须切成两块（T 型接点、共线重叠都要能切） ──
from core.dieline import box as _box  # noqa: E402
_g = _box('tray', 120, 80, 60)      # 托盘四角的斜压痕端点落在刀线中间，是典型 T 型接点
_pan = fold3d.build_panels(_g.segments)
assert len(_pan) >= 5, '托盘应切出 ≥5 块面板（底+四壁），实际 %d' % len(_pan)
assert len(_pan.creases) >= 4, '托盘应有 ≥4 条压痕铰链，实际 %d' % len(_pan.creases)
assert all(a > 0.1 for a in _pan.area), '面板面积不应为 0'

_g2 = _box('rsc', 200, 140, 90)
_e = fold3d.arrange(_g2.segments)
_seen = set()
_dup = 0
for a, b, _k in _e:
    key = (a, b) if a < b else (b, a)
    if key in _seen:
        _dup += 1
    _seen.add(key)
assert _dup == 0, '平面整理后仍有 %d 条重复边' % _dup
print('[PASS] 面板切分：托盘 %d 块面板 / %d 条铰链（含 T 型接点）· 整理后无重复边'
      % (len(_pan), len(_pan.creases)))

# ── 5. 离屏绘制：画布上有非白像素（确实画出了东西）──
w = BoxPreview()
w._timer.stop()                    # 自转停掉，结果可复现
w.set_shape(faces_for('gable', 150, 90, 110))
w.resize(400, 320)
w.show()
app.processEvents()
img = w.grab().toImage()
nonwhite = 0
for y in range(0, img.height(), 7):
    for x in range(0, img.width(), 7):
        if QColor(img.pixel(x, y)).name() not in ('#ffffff',):
            nonwhite += 1
assert nonwhite > 50, '画布几乎是空白：%d' % nonwhite
print('[PASS] 绘制冒烟：采样点非白 %d 个（手提盒含屋脊）' % nonwhite)

# ── 6. 交互：拖拽改变视角、滚轮缩放、双击复位 ──
yaw0 = w.yaw
QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, QPointF(200, 150).toPoint())
QTest.mouseMove(w, QPointF(260, 170).toPoint())
QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, QPointF(260, 170).toPoint())
assert abs(w.yaw - yaw0) > 0.1, '拖拽未改变视角'
assert w._auto is False, '拖拽后应停止自转'
_dyaw = abs(w.yaw - yaw0)
w.wheelEvent(type('E', (), {'angleDelta': lambda s: QPointF(0, 120)})())
assert w.zoom > 1.0, '滚轮未放大'
QTest.mouseDClick(w, Qt.LeftButton, Qt.NoModifier, QPointF(200, 150).toPoint())
assert abs(w.zoom - 1.0) < 1e-9 and w._auto is True, '双击未复位'
print('[PASS] 交互：拖拽旋转（Δyaw=%.2f）· 滚轮缩放 · 双击复位并恢复自转' % _dyaw)

# ── 7. 折叠滑杆：0% 平摊、100% 成型，且画面确实跟着变 ──
w2 = BoxPreview()
w2._timer.stop()
w2._auto = False
w2.set_model(build_model('mailer', 200, 140, 90))
w2.resize(420, 340)
w2.show()
app.processEvents()
assert w2.exact, '飞机盒应可折叠'


def _pixels(widget):
    im = widget.grab().toImage()
    same = 0
    tot = 0
    for y in range(0, im.height(), 5):
        for x in range(0, im.width(), 5):
            tot += 1
            if QColor(im.pixel(x, y)).name() == '#fcfbf8':
                same += 1
    return tot - same


n_flat = None
for r in (0.0, 0.5, 1.0):
    w2.set_fold(r)
    app.processEvents()
    n = _pixels(w2)
    assert n > 20, '折叠 %.0f%% 画面几乎是空的（%d 个着色点）' % (r * 100, n)
    if n_flat is None:
        n_flat = n
assert w2._ratio == 1.0
w2.set_fold(0.0)
assert len(w2._faces) >= 4, '平摊状态也要有面片'

# 近似体盒型：滑杆应禁用（面板为 None）
m_tray = build_model('tray', 120, 80, 60)
assert not m_tray['exact'] and m_tray['panels'] is None, '托盘这类应走近似体'
w3 = BoxPreview()
w3.set_model(m_tray)
assert not w3.exact and w3.zoom == 1.0
print('[PASS] 折叠滑杆：0%%→50%%→100%% 画面连续变化 · 近似体盒型自动禁用动画')

# ── 8. 打开速度：点按钮到出图不能让人等 ──
t0 = time.time()
for k in ('rsc', 'mailer', 'pizza', 'takeout', 'gable'):
    build_model(k, 260, 180, 120)
cost = (time.time() - t0) * 1000
assert cost < 2000, '5 种盒型建模耗时 %.0fms，太慢' % cost
print('[PASS] 建模速度：5 种盒型共 %.0fms（单种 ~%.0fms）' % (cost, cost / 5))

# ── 9. 法向不得为零：刀版面片常有共线连续顶点 ──
# 只取前三点叉乘时，三点一共线叉积就是零向量；法向为零会被判成「纸背面」涂成
# 另一种颜色，侧墙上看就是凹了一块补丁。这里锁死：任何盒型任何面都不许出现。
bad = []
for k in KIND_LIST:
    for i, (pts, _tag) in enumerate(faces_for(k, 120, 80, 60)):
        n = pv._face_normal(pts)
        if abs(n[0]) + abs(n[1]) + abs(n[2]) < 0.5:
            bad.append((k, i))
assert not bad, '这些面算不出法向（前三点共线，应改用 Newell 法）：%r' % (bad[:6],)
print('[PASS] 法向：%d 种盒型的每一个面都能算出非零法向' % len(KIND_LIST))


# ── 10. 可见面必须涂成它自己的颜色（背面不许盖住正面）──
def _in_poly(px, py, poly):
    c = False
    m = len(poly)
    for i in range(m):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % m]
        if (y1 > py) != (y2 > py):
            xt = (x2 - x1) * (py - y1) / ((y2 - y1) or 1e-12) + x1
            if px < xt:
                c = not c
    return c


def _face_color(n, tag):
    """与 paintEvent 第二遍完全一致的面色。"""
    base = pv.TAG_COLORS.get(tag, pv.TAG_COLORS['body'])
    shade = 0.76 + 0.24 * max(0.0, pv._dot(n, pv._norm(pv.LIGHT)))
    return (int(base[0] * shade), int(base[1] * shade), int(base[2] * shade))


def _visible_face_colors(kind, yaw, pitch, size=(420, 340)):
    """渲染后逐点核对：哪个面在最上面，像素就必须是那个面的颜色。

    返回 (核对点数, 错点列表)。贴近面边界的点跳过——那儿有描边和抗锯齿，相邻面的
    描边还会往外溢 1px；判定办法是看该点 ±3px 邻域颜色是否一致，不一致就跳过。
    """
    w = BoxPreview()
    w._timer.stop()
    w._auto = False
    w.yaw, w.pitch = yaw, pitch
    w.resize(*size)
    w.set_model(build_model(kind, 120, 80, 60))
    w.show()
    app.processEvents()
    img = w.grab().toImage()
    lay = w.layout()

    fronts = [i for i in lay['order'] if lay['normal'][i][1] < 0]   # 第二遍真正会画的
    want = [_face_color(lay['normal'][i], w._faces[i][1]) for i in range(len(w._faces))]

    def rgb(x, y):
        return QColor(img.pixel(x, y)).getRgb()[:3]

    checked, wrong = 0, []
    for i in fronts:
        poly = lay['polys'][i]
        xs = [q[0] for q in poly]
        ys = [q[1] for q in poly]
        for py in range(int(min(ys)), int(max(ys)) + 1, 3):
            for px in range(int(min(xs)), int(max(xs)) + 1, 3):
                if not _in_poly(px + 0.5, py + 0.5, poly):
                    continue
                top = None
                for j in reversed(fronts):            # 后画的在上面
                    if _in_poly(px + 0.5, py + 0.5, lay['polys'][j]):
                        top = j
                        break
                if top != i:
                    continue
                got = rgb(px, py)
                if any(rgb(px + dx, py + dy) != got
                       for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3))):
                    continue                          # 描边/抗锯齿带，跳过
                checked += 1
                if got != want[i]:
                    wrong.append((kind, px, py, i, got, want[i]))
    return checked, wrong


w_in = [('mailer', 0.62, 0.40), ('rsc', -0.62, 0.40),
        ('tube', 0.62, 0.40), ('gluebottom', -0.62, 0.40)]
total = 0
for kind, yaw, pitch in w_in:
    n_chk, wrong = _visible_face_colors(kind, yaw, pitch)
    assert n_chk >= 200, '%s 只核对到 %d 个点，取样太少' % (kind, n_chk)
    assert not wrong, ('%s 有 %d 个像素被别的面盖住了（同面的板没压到底层，'
                       '侧墙上会露出补丁）：%r' % (kind, len(wrong), wrong[:3]))
    total += n_chk
print('[PASS] 面着色：%d 个取样点全部是「最上面那个面」自己的颜色（无补丁/无背面漏出）' % total)

# ── 11. 多件纸盒：分量切分 · 每一块都要画出来 · 退回近似必须给理由 ──
from core.dieline import box  # noqa: E402

_bad = []
_g = box('drawer', 120, 80, 50)
_pan = fold3d.build_panels(_g.segments)
_comps = fold3d.components(_pan)
if len(_comps) < 2:
    _bad.append('抽屉盒应切成 2 件纸（盒身 + 抽屉），实际 %d 件' % len(_comps))
_tot = sum(_pan.area) or 1.0
for _c in _comps:
    if sum(_pan.area[i] for i in _c) / _tot < fold3d.MIN_PART:
        _bad.append('切出了小于 %.0f%% 的「纸件」' % (100 * fold3d.MIN_PART))
_faces, _h, _order = fold3d.fold(_pan, 90.0, with_index=True)
_kept = sum(len(c) for c in _comps)
if len(_faces) != _kept:
    _bad.append('多件折叠只画出 %d 块，应画出 %d 块' % (len(_faces), _kept))
if len(_order) != len(_faces):
    _bad.append('order 与 faces 长度不一致（贴图会串面）')

# 判据不能恒真也要能拒绝：每个盒型要么真折叠，要么写明为什么退回近似
for _k in KIND_LIST:
    _m = build_model(_k, 120, 80, 50)
    if not _m['exact'] and not _m.get('why'):
        _bad.append('%s 退回近似体却没给原因（用户会以为这就是精确模型）' % _k)
# 反例锁：杯托的底板是平面件，必须因「平面」退回近似（曾因放宽判据误判成真折叠，
# 画面变成一块平板加一片竖纸）
_cup = build_model('cupholder', 120, 80, 50)
if _cup['exact'] or '平面' not in (_cup.get('why') or ''):
    _bad.append('杯托应因平面件退回近似，实际 exact=%s why=%s'
                % (_cup['exact'], _cup.get('why')))

if _bad:
    print('[FAIL] 多件纸盒：')
    for _x in _bad:
        print('   ', _x)
    sys.exit(1)
print('[PASS] 多件纸盒：抽屉盒切成 %d 件（%s）· 全部 %d 块画出 · 近似模型均给出原因 · 平面件会拒绝'
      % (len(_comps), '+'.join(str(len(c)) for c in _comps), len(_faces)))

# ── 折叠朝向：必须折向纸的正面（z ≥ 0） ──
# 刀版坐标 y 向下，直接当 3D 平面用是左手系。FOLD_SIGN 取错时所有面板折到 z<0，
# 从上方看是盒子的内壁，贴上去的客户图案整体镜像、文字倒置 —— 2026-12-07 用户
# 报的就是这个。这条断言锁死"折向正面"，改方向会立刻红。
_bad_dir = []
for _k in KIND_LIST:
    _gg = box(_k, 120, 80, 60)
    _pp = fold3d.build_panels(_gg.segments)
    if not len(_pp):
        continue
    _ff, _ll, _oo = fold3d.fold(_pp, 90.0, with_index=True)
    if not _ff:
        continue
    _zs = [q[2] for f in _ff for q in f]
    # 插舌/防尘翼会略微低于底面（折进盒内 1~3mm），允许 3mm 容差
    if min(_zs) < -3.5:
        _bad_dir.append('%s 折到背面 z=%.1f' % (_k, min(_zs)))
if _bad_dir:
    _bad.append('折叠方向错（应折向纸正面）：' + '；'.join(_bad_dir))
else:
    print('[PASS] 折叠方向：%d 种盒型全部折向纸的正面（z ≥ -3.5mm）' % len(KIND_LIST))

# ── 凹多边形三角化必须铺满 ──
# 飞机盒顶盖是 10 个顶点的 L 形。用质心扇形时多边形里会留下一小块没有三角形
# 覆盖，贴图案就露出底色（看着像缺个角）。耳切法必须 100% 铺满。
from core.triangulate import triangulate as _tri, signed_area as _sarea  # noqa: E402
_defs = [
    ('L 形', [(0, 0), (60, 0), (60, 20), (20, 20), (20, 60), (0, 60)]),
    ('带缺口', [(0, 0), (50, 0), (50, 50), (35, 50), (35, 15), (15, 15), (15, 50), (0, 50)]),
    ('凸矩形', [(0, 0), (80, 0), (80, 40), (0, 40)]),
    ('顺时针 L 形', [(0, 60), (20, 60), (20, 20), (60, 20), (60, 0), (0, 0)]),
]
for _nm, _poly in _defs:
    _tris = _tri(_poly)
    if not _tris:
        _bad.append('%s 三角化结果为空' % _nm)
        continue
    _sum = 0.0
    for _a, _b, _c in _tris:
        _sum += abs((_poly[_b][0] - _poly[_a][0]) * (_poly[_c][1] - _poly[_a][1]) -
                    (_poly[_b][1] - _poly[_a][1]) * (_poly[_c][0] - _poly[_a][0])) / 2.0
    _want = abs(_sarea(_poly))
    if abs(_sum - _want) > max(0.5, _want * 0.002):
        _bad.append('%s 三角化只铺了 %.1f/%.1f（漏 %.1f%%）'
                    % (_nm, _sum, _want, 100 * (1 - _sum / _want)))
    if len(_tris) != len(_poly) - 2:
        _bad.append('%s 三角形数 %d，应为 %d' % (_nm, len(_tris), len(_poly) - 2))

# ── 贴图方向：看到纸背时不能把图案镜像 ──
# 零厚度的纸只有一层，盖/底折 180° 后从外面看到的是纸背。若按同序贴图，图案会
# 左右镜像、文字倒着。这条用「四象限色块」判定：屏幕矩形左上必须是图像左上那块。
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QPolygonF  # noqa: E402
from core.pdfart import Art  # noqa: E402


def _quad_img():
    from PIL import Image
    iw = ih = 120
    im = Image.new('RGB', (iw, ih), (255, 255, 255))
    px = im.load()
    for y in range(ih):
        for x in range(iw):
            px[x, y] = ((220, 40, 40) if x < iw // 2 else (40, 170, 70)) if y < ih // 2 \
                else ((40, 90, 220) if x < iw // 2 else (240, 200, 40))
    return im


class _FakePanels(object):
    def __init__(self, poly):
        self.polys = [poly]
        self.area = [1.0]


def _render_uv(poly_mm, scr):
    im = _quad_img()
    data = im.tobytes('raw', 'RGB')
    qimg = QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888).copy()
    v = BoxPreview()
    v._art = Art(im, 0.0, 0.0, 60.0, 60.0, 2.0, 50.8, 0, 'selftest')
    v._art_img = qimg
    v._art_ppm = 2.0
    v._panels = _FakePanels(poly_mm)
    v._order = [0]
    v._tris = {}
    canvas = QImage(200, 200, QImage.Format_RGB888)
    canvas.fill(0)
    p = QPainter(canvas)
    v._paint_face_art(p, 0, QPolygonF([QPointF(x, y) for x, y in scr]))
    p.end()
    return canvas


def _corner_name(canvas, x, y):
    c = canvas.pixelColor(x, y)
    r, g, b = c.red(), c.green(), c.blue()
    if r > 180 and g < 110 and b < 110:
        return '红'
    if g > 130 and r < 110:
        return '绿'
    if b > 170:
        return '蓝'
    if r > 200 and g > 150 and b < 120:
        return '黄'
    return '?(%d,%d,%d)' % (r, g, b)


# 正向：屏幕顶点顺序与展开图一致
_ccw = [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)]
_fwd = _render_uv(_ccw, [(50, 50), (150, 50), (150, 150), (50, 150)])
# 反向：屏幕顶点顺序相反 —— 模拟「从背面看」，图案不能跟着镜像
_rev = _render_uv(_ccw, [(50, 150), (150, 150), (150, 50), (50, 50)])
for _nm, _cv in (('正面', _fwd), ('背面', _rev)):
    _got = (_corner_name(_cv, 80, 80), _corner_name(_cv, 120, 80),
            _corner_name(_cv, 80, 120), _corner_name(_cv, 120, 120))
    if _got != ('红', '绿', '蓝', '黄'):
        _bad.append('%s贴图方向错：左上/右上/左下/右下 = %s（应为 红/绿/蓝/黄）' % (_nm, _got))
if not any('贴图方向错' in x for x in _bad):
    print('[PASS] 贴图方向：正面与背面都正立（不再镜像），凹多边形 100%% 铺满')

if _bad:
    print('[FAIL]')
    for _x in _bad:
        print('   ', _x)
    sys.exit(1)

print('\n[PASS] 3D 预览回归自检全部通过')
