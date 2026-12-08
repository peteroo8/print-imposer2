# -*- coding: utf-8 -*-
"""矢量图标：全部用 QPainter 现画，不依赖外部图片素材。

- 打包不用带图标文件；高分屏按 2 倍像素绘制，缩放清晰。
- 可任意着色（导航未选中灰、选中橙），结果按参数缓存。
- 所有图形画在 24×24 的网格里，再缩放到目标尺寸。
"""
from PySide6.QtGui import QIcon, QPixmap, QPainter, QPen, QColor, QPainterPath, QPolygonF
from PySide6.QtCore import Qt, QRectF, QPointF

GRID = 24.0
DPR = 2.0
_CACHE = {}

DEFAULT = '#4e5969'


def _pen(color, w=1.8):
    pen = QPen(QColor(color), w)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def _stroke(p, color, w=1.8):
    p.setPen(_pen(color, w))
    p.setBrush(Qt.NoBrush)


def _sparkle(cx, cy, r):
    """四角星：外顶点之间用二次贝塞尔向内收，得到中间鼓、两端尖的弧线。"""
    path = QPainterPath()
    inner = r * 0.16
    pts = [(0, -r), (r, 0), (0, r), (-r, 0)]           # 上 右 下 左
    ctrl = [(inner, -inner), (inner, inner), (-inner, inner), (-inner, -inner)]
    path.moveTo(cx + pts[0][0], cy + pts[0][1])
    for i in range(4):
        c = ctrl[i]
        e = pts[(i + 1) % 4]
        path.quadTo(cx + c[0], cy + c[1], cx + e[0], cy + e[1])
    path.closeSubpath()
    return path


def _home(p, c):
    _stroke(p, c)
    path = QPainterPath()
    path.moveTo(3.5, 11.2); path.lineTo(12, 4.2); path.lineTo(20.5, 11.2)
    p.drawPath(path)
    p.drawRoundedRect(QRectF(5.8, 10.2, 12.4, 9.3), 1.6, 1.6)
    p.setPen(Qt.NoPen); p.setBrush(QColor(c))
    p.drawRoundedRect(QRectF(10.3, 14.6, 3.4, 4.9), 0.8, 0.8)


def _plate(p, c):
    """展开刀版：外框 + 十字压痕线。"""
    _stroke(p, c, 1.7)
    p.drawRoundedRect(QRectF(4, 4, 16, 16), 2, 2)
    pen = _pen(c, 1.5); pen.setStyle(Qt.DashLine)
    p.setPen(pen)
    for v in (9.3, 14.7):
        p.drawLine(QPointF(v, 4.6), QPointF(v, 19.4))
        p.drawLine(QPointF(4.6, v), QPointF(19.4, v))


def _impose(p, c):
    """大版：3×2 个盒位。"""
    _stroke(p, c, 1.6)
    for r in range(2):
        for col in range(3):
            p.drawRoundedRect(QRectF(3.5 + col * 6.1, 6 + r * 6.4, 4.9, 5.2), 1, 1)


def _quote(p, c):
    """报价：圆角方块里的 ¥。"""
    _stroke(p, c, 1.7)
    p.drawRoundedRect(QRectF(4, 4, 16, 16), 3.5, 3.5)
    _stroke(p, c, 1.6)
    path = QPainterPath()
    path.moveTo(9, 7.6); path.lineTo(12, 11.4); path.lineTo(15, 7.6)
    p.drawPath(path)
    p.drawLine(QPointF(9.4, 12.4), QPointF(14.6, 12.4))
    p.drawLine(QPointF(9.4, 14.6), QPointF(14.6, 14.6))
    p.drawLine(QPointF(12, 11.4), QPointF(12, 17))


def _ai(p, c):
    """AI：一大一小两颗四角星。"""
    p.setPen(Qt.NoPen); p.setBrush(QColor(c))
    p.drawPath(_sparkle(10.2, 10.2, 7.4))
    p.drawPath(_sparkle(17.8, 17.8, 3.6))


def _user(p, c):
    _stroke(p, c, 1.8)
    p.drawEllipse(QPointF(12, 8.4), 3.4, 3.4)
    path = QPainterPath()
    box = QRectF(4.8, 13.2, 14.4, 13.6)
    path.arcMoveTo(box, 180)
    path.arcTo(box, 180, 180)
    p.drawPath(path)


def _search(p, c):
    _stroke(p, c, 1.9)
    p.drawEllipse(QRectF(4.5, 4.5, 11.4, 11.4))
    p.setPen(_pen(c, 2.2))
    p.drawLine(QPointF(14.6, 14.6), QPointF(19.6, 19.6))


def _menu(p, c):
    _stroke(p, c, 1.9)
    for y in (7, 12, 17):
        p.drawLine(QPointF(5, y), QPointF(19, y))


def _refresh(p, c):
    _stroke(p, c, 1.9)
    p.drawArc(QRectF(5, 5, 14, 14), 40 * 16, 280 * 16)
    _stroke(p, c, 1.9)
    path = QPainterPath()
    path.moveTo(18.2, 4.2); path.lineTo(18.6, 9.4); path.lineTo(13.6, 9.0)
    p.drawPath(path)


def _bolt(p, c):
    p.setPen(Qt.NoPen); p.setBrush(QColor(c))
    p.drawPolygon(QPolygonF([
        QPointF(13.6, 3), QPointF(6, 13.6), QPointF(11, 13.6),
        QPointF(10.4, 21), QPointF(18, 10.4), QPointF(13, 10.4)]))


def _shield(p, c):
    _stroke(p, c, 1.7)
    path = QPainterPath()
    path.moveTo(12, 3.4); path.lineTo(19, 6.2); path.lineTo(19, 11.6)
    path.cubicTo(19, 16.4, 16, 19.6, 12, 21)
    path.cubicTo(8, 19.6, 5, 16.4, 5, 11.6); path.lineTo(5, 6.2); path.closeSubpath()
    p.drawPath(path)
    _stroke(p, c, 1.8)
    path = QPainterPath()
    path.moveTo(8.8, 12); path.lineTo(11, 14.2); path.lineTo(15.4, 9.8)
    p.drawPath(path)


def _check(p, c):
    _stroke(p, c, 2.2)
    path = QPainterPath()
    path.moveTo(5, 12.6); path.lineTo(9.8, 17.2); path.lineTo(19, 7.2)
    p.drawPath(path)


def _layers(p, c):
    _stroke(p, c, 1.7)
    path = QPainterPath()
    path.moveTo(12, 4); path.lineTo(20, 8.5); path.lineTo(12, 13); path.lineTo(4, 8.5); path.closeSubpath()
    p.drawPath(path)
    for y in (12.4, 16.0):
        p.drawLine(QPointF(4.6, y), QPointF(12, y + 4))
        p.drawLine(QPointF(19.4, y), QPointF(12, y + 4))


def _ruler(p, c):
    _stroke(p, c, 1.7)
    p.drawRoundedRect(QRectF(3, 9, 18, 7), 1.4, 1.4)
    p.setPen(_pen(c, 1.5))
    for x in (7.2, 12, 16.8):
        p.drawLine(QPointF(x, 9), QPointF(x, 12.2))
    for x in (9.6, 14.4):
        p.drawLine(QPointF(x, 9), QPointF(x, 11.0))


def _lines(p, c):
    """刀线 / 压痕 / 糊口三种线型。"""
    _stroke(p, c, 1.9)
    p.drawLine(QPointF(4.5, 6.5), QPointF(19.5, 6.5))
    pen = _pen(c, 1.9); pen.setStyle(Qt.DashLine); p.setPen(pen)
    p.drawLine(QPointF(4.5, 12), QPointF(19.5, 12))
    pen.setStyle(Qt.DotLine); p.setPen(pen)
    p.drawLine(QPointF(4.5, 17.5), QPointF(19.5, 17.5))


def _circles(p, c):
    """印刷色（双色套叠）。"""
    _stroke(p, c, 1.8)
    p.drawEllipse(QRectF(4, 4, 10.5, 10.5))
    p.drawEllipse(QRectF(9.5, 9.5, 10.5, 10.5))


def _key(p, c):
    _stroke(p, c, 1.7)
    p.drawEllipse(QRectF(3.8, 8.6, 7, 7))
    p.drawLine(QPointF(10.8, 12), QPointF(20, 12))
    p.drawLine(QPointF(16.6, 12), QPointF(16.6, 15))
    p.drawLine(QPointF(20, 12), QPointF(20, 14.6))


def _chevron(p, c):
    _stroke(p, c, 2.0)
    p.drawLine(QPointF(9.5, 6), QPointF(15.5, 12))
    p.drawLine(QPointF(15.5, 12), QPointF(9.5, 18))


def _chevron_down(p, c):
    _stroke(p, c, 2.0)
    p.drawLine(QPointF(6, 9.5), QPointF(12, 15.5))
    p.drawLine(QPointF(12, 15.5), QPointF(18, 9.5))


def _flow(p, c):
    _stroke(p, c, 1.6)
    p.drawLine(QPointF(7.9, 10.9), QPointF(16.1, 7.1))
    p.drawLine(QPointF(7.9, 13.1), QPointF(16.1, 16.9))
    p.setBrush(QColor('#ffffff'))
    for cx, cy in ((6, 12), (18, 6), (18, 18)):
        p.drawEllipse(QPointF(cx, cy), 2.7, 2.7)


def _plus(p, c):
    _stroke(p, c, 2.0)
    p.drawLine(QPointF(12, 5), QPointF(12, 19))
    p.drawLine(QPointF(5, 12), QPointF(19, 12))


def _arrow_up(p, c):
    _stroke(p, c, 2.2)
    p.drawLine(QPointF(12, 19), QPointF(12, 5))
    p.drawLine(QPointF(6, 11), QPointF(12, 5))
    p.drawLine(QPointF(12, 5), QPointF(18, 11))


def _edit(p, c):
    """铅笔。"""
    _stroke(p, c, 1.7)
    path = QPainterPath()
    path.moveTo(4.2, 19.8); path.lineTo(4.9, 15.9); path.lineTo(16.3, 4.5)
    path.lineTo(19.5, 7.7); path.lineTo(8.1, 19.1); path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(14.2, 6.6), QPointF(17.4, 9.8))


def _chat(p, c):
    """对话气泡。"""
    _stroke(p, c, 1.7)
    path = QPainterPath()
    path.moveTo(7, 16.6); path.lineTo(7, 20.4); path.lineTo(11.2, 16.6)
    p.drawPath(path)
    p.drawRoundedRect(QRectF(3.5, 4.5, 17, 12.1), 3.2, 3.2)


def _cube(p, c):
    """立体纸盒：顶面菱形 + 两个侧面。"""
    _stroke(p, c, 1.6)
    path = QPainterPath()
    path.moveTo(12, 3.6); path.lineTo(20, 8); path.lineTo(12, 12.4); path.lineTo(4, 8); path.closeSubpath()
    path.moveTo(4, 8); path.lineTo(4, 16); path.lineTo(12, 20.4); path.lineTo(20, 16); path.lineTo(20, 8)
    path.moveTo(12, 12.4); path.lineTo(12, 20.4)
    p.drawPath(path)


def _gear(p, c):
    """齿轮：中心圆 + 一圈粗短划线当轮齿。"""
    _stroke(p, c, 1.9)
    p.drawEllipse(QRectF(9.2, 9.2, 5.6, 5.6))
    pen = _pen(c, 3.0)
    pen.setDashPattern([1.0, 1.3])
    p.setPen(pen)
    p.drawEllipse(QRectF(5.6, 5.6, 12.8, 12.8))


def _compose(p, c):
    """新建：一张纸 + 一支笔。"""
    _stroke(p, c, 1.7)
    page = QRectF(4.5, 3.5, 15, 17)
    path = QPainterPath()
    path.moveTo(13, 3.5); path.lineTo(7, 3.5)
    path.arcTo(page, 90, -90)
    path.lineTo(4.5, 18); path.arcTo(page, 180, -90)
    path.lineTo(18, 20.5); path.arcTo(page, 270, -90)
    path.lineTo(19.5, 10)
    p.drawPath(path)
    p.drawLine(QPointF(9.5, 14.8), QPointF(17.8, 6.5))


_DRAW = {
    'home': _home, 'plate': _plate, 'impose': _impose, 'quote': _quote, 'ai': _ai,
    'user': _user, 'search': _search, 'menu': _menu, 'refresh': _refresh, 'bolt': _bolt,
    'shield': _shield, 'check': _check, 'layers': _layers, 'ruler': _ruler, 'lines': _lines,
    'circles': _circles, 'key': _key, 'chevron': _chevron, 'chevron_down': _chevron_down, 'flow': _flow,
    'plus': _plus, 'arrow_up': _arrow_up, 'edit': _edit, 'chat': _chat, 'cube': _cube,
    'gear': _gear, 'compose': _compose,
}


def names():
    return tuple(_DRAW)


def pixmap(name, color=DEFAULT, size=18, badge=None):
    """返回图标位图。

    badge 不为空时先铺一块圆角方块底色（图标徽章），图标用 color 画在上面。
    size 为逻辑像素；内部按 2 倍像素绘制。
    """
    if name not in _DRAW:
        raise KeyError('未知图标：%r（可用：%s）' % (name, ', '.join(_DRAW)))
    key = (name, color, int(size), badge)
    if key in _CACHE:
        return _CACHE[key]
    pm = QPixmap(int(size * DPR), int(size * DPR))
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(DPR)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    if badge:
        p.setPen(Qt.NoPen); p.setBrush(QColor(badge))
        p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.26, size * 0.26)
        inner = size * 0.58
    else:
        inner = float(size)
    p.save()
    p.translate((size - inner) / 2.0, (size - inner) / 2.0)
    p.scale(inner / GRID, inner / GRID)
    _DRAW[name](p, color)
    p.restore()
    p.end()
    _CACHE[key] = pm
    return pm


def icon(name, color=DEFAULT, size=18):
    return QIcon(pixmap(name, color, size))
