# -*- coding: utf-8 -*-
"""可交互画布：滚轮缩放、标尺网格、吸附辅助线、框选多选、精细编辑。

制版页 DielineCanvas 支持：
  - 点选 / 框选 / Ctrl 多选，整组移动或抓取单端
  - 网格、端点、中点、辅助线吸附；Shift 正交 / 45°，Ctrl 45°
  - 辅助线拖拽创建与删除
  - 复制粘贴、镜像、旋转、阵列、偏移线、打断、去重、对齐
  - 撤销 / 重做，导出与拼版联动
坐标变换集中管理，绘制函数用世界坐标(毫米)。
"""
import math

from PySide6.QtWidgets import QWidget
from PySide6.QtCore import Qt, QRectF, QPointF, QLineF
from PySide6.QtGui import QPainter, QPen, QColor, QBrush, QFont, QImage, QPixmap

from core.dieline import Dieline, Seg, LINE_CUT, LINE_CREASE, LINE_GLUE

COLORS = {
    LINE_CUT: QColor('#222222'),
    LINE_CREASE: QColor('#2f7fd1'),
    LINE_GLUE: QColor('#d0392b'),
}
SEL_COLOR = QColor('#e0912a')      # 选中元素高亮
PENDING_COLOR = QColor('#7a3fd1')  # 新增预览
GUIDE_COLOR = QColor('#168aad')    # 辅助线
RULER = 18                         # 标尺宽度(px)

ART_MAX_PX = 2600                  # 显示用位图上限边长：再大只是拖慢重绘


def qpixmap_from_pil(img, max_px=ART_MAX_PX):
    """PIL 图 → QPixmap（显示用，按上限缩一次，别每次重绘都缩放几千万像素）。"""
    if img is None:
        return None
    from PIL import Image as _PILImage
    im = img.convert('RGB')
    if max(im.width, im.height) > max_px:
        k = max_px / float(max(im.width, im.height))
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))),
                       _PILImage.LANCZOS)
    data = im.tobytes('raw', 'RGB')
    # QImage 不持有 data，必须 copy 出来，否则渲染出随机色块
    qimg = QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


class InteractiveCanvas(QWidget):
    """通用可交互画布。子类实现 draw(p) 用世界坐标绘制。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.scale = 1.0
        self.offset = QPointF(0, 0)
        self._drag = None
        self._space_pan = False      # 按住空格：左键拖拽变为平移画布
        self.setAutoFillBackground(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)   # 要收得到空格键
        self.setCursor(Qt.OpenHandCursor)

    def _idle_cursor(self):
        """不拖拽时的光标。子类按当前工具 Override。"""
        return Qt.OpenHandCursor

    def world_to_screen(self, x, y):
        return (self.width() / 2 + (x + self.offset.x()) * self.scale,
                self.height() / 2 + (y + self.offset.y()) * self.scale)

    def screen_to_world(self, sx, sy):
        return ((sx - self.width() / 2) / self.scale - self.offset.x(),
                (sy - self.height() / 2) / self.scale - self.offset.y())

    def fit(self, x, y, w, h, pad=30):
        if w <= 0 or h <= 0 or self.width() <= 0 or self.height() <= 0:
            return
        s = min((self.width() - 2 * pad) / w, (self.height() - 2 * pad) / h)
        self.scale = max(s, 0.05)
        self.offset = QPointF(-(x + w / 2), -(y + h / 2))
        self.update()

    def wheelEvent(self, e):
        try:
            delta = e.angleDelta().y()
        except Exception:
            return
        self.zoom_at(e.position().x(), e.position().y(), 1.15 if delta > 0 else 1 / 1.15)

    def zoom_at(self, sx, sy, factor):
        wx, wy = self.screen_to_world(sx, sy)
        self.scale = max(0.05, min(self.scale * factor, 80))
        nsx, nsy = self.world_to_screen(wx, wy)
        self.offset += QPointF((sx - nsx) / self.scale, (sy - nsy) / self.scale)
        self.update()

    def mousePressEvent(self, e):
        # 基类：左键或中键拖拽都是平移（子类若把左键用作编辑，会自行拦截不再调用这里）
        if e.button() in (Qt.LeftButton, Qt.MiddleButton):
            self._drag = (e.position().x(), e.position().y(),
                          self.offset.x(), self.offset.y())
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._drag:
            px, py, ox, oy = self._drag
            self.offset = QPointF(ox + (e.position().x() - px) / self.scale,
                                  oy + (e.position().y() - py) / self.scale)
            self.update()
        else:
            self.on_hover(e.position().x(), e.position().y())

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = None
            self.setCursor(Qt.OpenHandCursor if self._space_pan else self._idle_cursor())

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space_pan = True
            if not self._drag:
                self.setCursor(Qt.OpenHandCursor)
            e.accept()
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space_pan = False
            if not self._drag:
                self.setCursor(self._idle_cursor())
            e.accept()
            return
        super().keyReleaseEvent(e)

    def on_hover(self, sx, sy):
        pass

    def draw(self, p):
        pass

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(0, 0, self.width(), self.height(), QBrush(QColor('#f7f8fa')))
        self._draw_grid(p)
        self.draw(p)
        self._draw_rulers(p)
        self.draw_hud(p)

    def _nice_step(self):
        for s in (1, 2, 5, 10, 20, 50, 100, 200, 500):
            if s * self.scale >= 10:
                return s
        return 1000

    def _draw_grid(self, p):
        x0, y0 = self.screen_to_world(0, 0)
        x1, y1 = self.screen_to_world(self.width(), self.height())
        step = self._nice_step()
        major = step * 5
        if (x1 - x0) / step > 2000 or (y1 - y0) / step > 2000:
            return
        p.setPen(QPen(QColor('#eceff3'), 1))
        gx = int(x0 // step) * step
        while gx <= x1:
            sx, _ = self.world_to_screen(gx, 0)
            p.drawLine(sx, 0, sx, self.height())
            gx += step
        gy = int(y0 // step) * step
        while gy <= y1:
            _, sy = self.world_to_screen(0, gy)
            p.drawLine(0, sy, self.width(), sy)
            gy += step
        p.setPen(QPen(QColor('#dde3ea'), 1))
        gx = int(x0 // major) * major
        while gx <= x1:
            sx, _ = self.world_to_screen(gx, 0)
            p.drawLine(sx, 0, sx, self.height())
            gx += major
        gy = int(y0 // major) * major
        while gy <= y1:
            _, sy = self.world_to_screen(0, gy)
            p.drawLine(0, sy, self.width(), sy)
            gy += major

    def _draw_rulers(self, p):
        step = self._nice_step() * 2
        x0, y0 = self.screen_to_world(0, 0)
        x1, y1 = self.screen_to_world(self.width(), self.height())
        p.fillRect(0, 0, self.width(), RULER, QBrush(QColor('#eef1f5')))
        p.fillRect(0, 0, RULER, self.height(), QBrush(QColor('#eef1f5')))
        p.setPen(QPen(QColor('#c9d0d8'), 1))
        p.drawLine(0, RULER, self.width(), RULER)
        p.drawLine(RULER, 0, RULER, self.height())
        p.setFont(QFont('Microsoft YaHei', 8))
        p.setPen(QColor('#333333'))
        gx = int(x0 // step) * step
        while gx <= x1:
            sx, _ = self.world_to_screen(gx, 0)
            if sx >= RULER:
                p.drawLine(sx, RULER - 5, sx, RULER)
                p.drawText(QRectF(sx + 2, 0, 46, RULER - 5), Qt.AlignLeft | Qt.AlignVCenter,
                           '%g' % gx)
            gx += step
        gy = int(y0 // step) * step
        while gy <= y1:
            _, sy = self.world_to_screen(0, gy)
            if sy >= RULER:
                p.drawLine(RULER - 5, sy, RULER, sy)
                p.save()
                p.translate(RULER - 6, sy + 2)
                p.rotate(-90)
                p.drawText(QRectF(-40, -8, 40, 12), Qt.AlignLeft | Qt.AlignVCenter,
                           '%g' % gy)
                p.restore()
            gy += step

    def draw_hud(self, p):
        # 标尺占据左上角，提示放到标尺下方并垫浅色底，避免文字压在刻度上
        rect = QRectF(RULER + 8, RULER + 3,
                      max(80, self.width() - RULER - 16), 16)
        p.fillRect(rect, QBrush(QColor(255, 255, 255, 205)))
        p.setPen(QColor('#555555'))
        p.setFont(QFont('Microsoft YaHei', 9))
        p.drawText(rect, Qt.AlignLeft,
                   '滚轮缩放 · 空格/中键拖拽平移 · %.2f px/mm · Shift 正交 · Ctrl 45°' % self.scale)


class DielineCanvas(InteractiveCanvas):
    """制版页：可精细编辑的展开刀版。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.dieline = None
        self.hover_seg = None
        self.callback = None
        self.on_edit = None          # 编辑后回调（刷新信息/拼版）

        self.tool = 'select'
        self.new_kind = LINE_CUT
        self.selected = None         # 主选中段（属性面板显示它）
        self.selection = []          # 多选集合（框选 / Ctrl 点选）
        self.selected_guide = None   # 选中的辅助线索引

        self.guides = []             # [('v'|'h', pos_mm), ...]
        self.snap_enabled = True
        self.snap_grid = 1.0
        self.ruler_visible = True
        self.customized = False      # 手工作过修改，参数重算需提示

        self._pending = None
        self._pending_start = None
        self._grab = None
        self._guide_drag = None
        self._marquee_start = None
        self._marquee_end = None
        self._undo = []
        self._redo = []
        self._copy_buffer = []
        self._dragging_view = False
        self.setFocusPolicy(Qt.StrongFocus)

    def _idle_cursor(self):
        return Qt.OpenHandCursor if self.tool in ('select', 'pan') else Qt.CrossCursor

    # ── 数据 / 撤销 ──────────────────────────────
    def setDieline(self, g, fit=True, keep_guides=True):
        self.dieline = g
        self.hover_seg = None
        self.selected = None
        self.selection = []
        self.selected_guide = None
        if not keep_guides:
            self.guides = []
        self._undo = []
        self._redo = []
        self._pending = None
        self._pending_start = None
        self._grab = None
        self._marquee_start = None
        self.customized = False
        if fit and g and g.segments:
            x, y, w, h = g.bounds
            self.fit(x, y, w, h)
        self.update()

    def _state(self):
        if not self.dieline:
            return None
        return {
            'segments': [Seg(s.x1, s.y1, s.x2, s.y2, s.kind) for s in self.dieline.segments],
            'guides': list(self.guides),
        }

    def _snapshot(self):
        st = self._state()
        if st is None:
            return
        self._undo.append(st)
        if len(self._undo) > 60:
            self._undo.pop(0)
        self._redo = []

    def _restore(self, st):
        if not self.dieline or st is None:
            return
        self.dieline.segments = st['segments']
        self.guides = list(st.get('guides', []))
        self.selected = None
        self.selection = []
        self.selected_guide = None

    def _changed(self):
        self.customized = True
        if self.dieline:
            self.dieline.invalidate_bounds()
            x, y, w, h = self.dieline.bounds
            self.dieline.width, self.dieline.height = round(w, 2), round(h, 2)
        self.update()
        if self.on_edit:
            self.on_edit()

    def undo(self):
        if not self._undo:
            return
        cur = self._state()
        self._restore(self._undo.pop())
        if cur:
            self._redo.append(cur)
        self._changed()

    def redo(self):
        if not self._redo:
            return
        cur = self._state()
        self._restore(self._redo.pop())
        if cur:
            self._undo.append(cur)
        self._changed()

    # ── 选择 / 编辑操作 ──────────────────────────
    def delete_selected(self):
        if not self.dieline:
            return
        targets = [s for s in self.selection if s in self.dieline.segments]
        guide_deleted = self.selected_guide is not None and 0 <= self.selected_guide < len(self.guides)
        if not targets and self.selected and self.selected in self.dieline.segments:
            targets = [self.selected]
        if not targets and not guide_deleted:
            return
        self._snapshot()
        for s in targets:
            self.dieline.segments.remove(s)
        if guide_deleted:
            del self.guides[self.selected_guide]
        self.selected = None
        self.selection = []
        self.selected_guide = None
        self._changed()

    def clear_all(self):
        if not self.dieline or not self.dieline.segments:
            return
        self._snapshot()
        self.dieline.segments = []
        self.selected = None
        self.selection = []
        self._changed()

    def select_all(self):
        if not self.dieline:
            return
        self.selection = list(self.dieline.segments)
        self.selected = self.selection[-1] if self.selection else None
        self.update()

    def copy_selection(self):
        items = self.selection or ([self.selected] if self.selected else [])
        self._copy_buffer = [Seg(s.x1, s.y1, s.x2, s.y2, s.kind) for s in items]
        return len(self._copy_buffer)

    def paste(self, dx=10.0, dy=10.0):
        if not self.dieline or not self._copy_buffer:
            return 0
        self._snapshot()
        segs = [Seg(s.x1 + dx, s.y1 + dy, s.x2 + dx, s.y2 + dy, s.kind)
                for s in self._copy_buffer]
        self.dieline.segments.extend(segs)
        self.selection = segs
        self.selected = segs[-1]
        self._changed()
        return len(segs)

    def duplicate(self):
        if self.copy_selection():
            return self.paste()
        return 0

    def _sel_bbox(self):
        items = self.selection or ([self.selected] if self.selected else [])
        if not items:
            return None
        xs = [p for s in items for p in (s.x1, s.x2)]
        ys = [p for s in items for p in (s.y1, s.y2)]
        return min(xs), min(ys), max(xs), max(ys)

    def mirror_selection(self, axis='v'):
        bb = self._sel_bbox()
        if not bb or not self.dieline:
            return 0
        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        items = list(self.selection) if self.selection else [self.selected]
        self._snapshot()
        out = []
        for s in items:
            if axis == 'v':
                out.append(Seg(self.r(2 * cx - s.x1), s.y1, self.r(2 * cx - s.x2), s.y2, s.kind))
            else:
                out.append(Seg(s.x1, self.r(2 * cy - s.y1), s.x2, self.r(2 * cy - s.y2), s.kind))
        self.dieline.segments.extend(out)
        self.selection = out
        self.selected = out[-1]
        self._changed()
        return len(out)

    def rotate_selection(self, angle_deg):
        bb = self._sel_bbox()
        if not bb or not self.dieline:
            return 0
        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        a = math.radians(float(angle_deg))
        ca, sa = math.cos(a), math.sin(a)
        items = list(self.selection) if self.selection else [self.selected]
        self._snapshot()
        out = []
        for s in items:
            def rot(x, y):
                return (self.r(cx + (x - cx) * ca - (y - cy) * sa),
                        self.r(cy + (x - cx) * sa + (y - cy) * ca))
            p1, p2 = rot(s.x1, s.y1), rot(s.x2, s.y2)
            out.append(Seg(p1[0], p1[1], p2[0], p2[1], s.kind))
        self.dieline.segments.extend(out)
        self.selection = out
        self.selected = out[-1]
        self._changed()
        return len(out)

    def array_selection(self, cols, rows, dx, dy):
        if not self.dieline:
            return 0
        items = list(self.selection) if self.selection else ([self.selected] if self.selected else [])
        if not items or (cols <= 1 and rows <= 1):
            return 0
        self._snapshot()
        out = []
        for i in range(cols):
            for j in range(rows):
                if i == 0 and j == 0:
                    continue
                ox, oy = i * dx, j * dy
                out.extend(Seg(s.x1 + ox, s.y1 + oy, s.x2 + ox, s.y2 + oy, s.kind)
                           for s in items)
        self.dieline.segments.extend(out)
        self.selection = out
        self.selected = out[-1] if out else None
        self._changed()
        return len(out)

    def offset_selected(self, dist):
        if not self.dieline:
            return 0
        items = list(self.selection) if self.selection else ([self.selected] if self.selected else [])
        self._snapshot()
        out = []
        for s in items:
            dx, dy = s.x2 - s.x1, s.y2 - s.y1
            L = math.hypot(dx, dy)
            if L < 1e-6:
                continue
            nx, ny = -dy / L * dist, dx / L * dist
            out.append(Seg(self.r(s.x1 + nx), self.r(s.y1 + ny),
                           self.r(s.x2 + nx), self.r(s.y2 + ny), s.kind))
        if not out:
            self._undo.pop()
            return 0
        self.dieline.segments.extend(out)
        self.selection = out
        self.selected = out[-1]
        self._changed()
        return len(out)

    def break_selected(self):
        if not self.dieline:
            return 0
        items = list(self.selection) if self.selection else ([self.selected] if self.selected else [])
        self._snapshot()
        out = []
        for s in items:
            if s not in self.dieline.segments:
                continue
            mx, my = (s.x1 + s.x2) / 2, (s.y1 + s.y2) / 2
            self.dieline.segments.remove(s)
            out.extend([Seg(s.x1, s.y1, self.r(mx), self.r(my), s.kind),
                        Seg(self.r(mx), self.r(my), s.x2, s.y2, s.kind)])
        if not out:
            self._undo.pop()
            return 0
        self.dieline.segments.extend(out)
        self.selection = out
        self.selected = out[-1]
        self._changed()
        return len(out)

    def remove_duplicates(self):
        if not self.dieline:
            return 0
        self._snapshot()
        seen, keep = set(), []
        removed = 0
        for s in self.dieline.segments:
            if math.hypot(s.x2 - s.x1, s.y2 - s.y1) < 1e-6:
                removed += 1
                continue
            key = (s.kind,) + tuple(sorted(((round(s.x1, 3), round(s.y1, 3)),
                                            (round(s.x2, 3), round(s.y2, 3)))))
            if key in seen:
                removed += 1
                continue
            seen.add(key)
            keep.append(s)
        if not removed:
            self._undo.pop()
            return 0
        self.dieline.segments = keep
        self.selection = [s for s in self.selection if s in keep]
        self.selected = self.selection[-1] if self.selection else None
        self._changed()
        return removed

    def align_selection(self, mode):
        bb = self._sel_bbox()
        if not bb or not self.dieline:
            return
        items = list(self.selection) if self.selection else [self.selected]
        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        self._snapshot()
        for s in items:
            if mode == 'left':
                dx = bb[0] - min(s.x1, s.x2)
            elif mode == 'right':
                dx = bb[2] - max(s.x1, s.x2)
            elif mode == 'hcenter':
                dx = cx - (s.x1 + s.x2) / 2
            else:
                dx = 0
            if mode == 'top':
                dy = bb[1] - min(s.y1, s.y2)
            elif mode == 'bottom':
                dy = bb[3] - max(s.y1, s.y2)
            elif mode == 'vcenter':
                dy = cy - (s.y1 + s.y2) / 2
            else:
                dy = 0
            s.x1, s.x2 = s.x1 + dx, s.x2 + dx
            s.y1, s.y2 = s.y1 + dy, s.y2 + dy
        self._changed()

    def apply_kind(self, kind):
        items = list(self.selection) if self.selection else ([self.selected] if self.selected else [])
        if not items or not self.dieline:
            return
        self._snapshot()
        for s in items:
            s.kind = kind
        self._changed()

    # ── 吸附 / 约束 ──────────────────────────────
    @staticmethod
    def _dist_to_seg(px, py, s):
        dx, dy = s.x2 - s.x1, s.y2 - s.y1
        L2 = dx * dx + dy * dy
        if L2 == 0:
            return math.hypot(px - s.x1, py - s.y1)
        t = max(0, min(1, ((px - s.x1) * dx + (py - s.y1) * dy) / L2))
        return math.hypot(px - (s.x1 + t * dx), py - (s.y1 + t * dy))

    def _snap_point(self, wx, wy, exclude=None, grid=True):
        if not self.snap_enabled or not self.dieline:
            return wx, wy
        tol = 7 / self.scale
        best, bd = None, tol
        for s in self.dieline.segments:
            if s is exclude:
                continue
            if (max(s.x1, s.x2) < wx - tol or min(s.x1, s.x2) > wx + tol or
                    max(s.y1, s.y2) < wy - tol or min(s.y1, s.y2) > wy + tol):
                continue
            for px, py in ((s.x1, s.y1), (s.x2, s.y2),
                           ((s.x1 + s.x2) / 2, (s.y1 + s.y2) / 2)):
                d = math.hypot(wx - px, wy - py)
                if d < bd:
                    best, bd = (px, py), d
        for axis, pos in self.guides:
            if axis == 'v' and abs(wx - pos) < bd:
                best, bd = (pos, wy), abs(wx - pos)
            elif axis == 'h' and abs(wy - pos) < bd:
                best, bd = (wx, pos), abs(wy - pos)
        if best:
            return best
        if grid and self.snap_grid > 0:
            g = self.snap_grid
            return round(wx / g) * g, round(wy / g) * g
        return wx, wy

    def _constrain_point(self, ax, ay, bx, by, modifiers=None, tool=None):
        bx, by = self._snap_point(bx, by)
        mods = modifiers or Qt.NoModifier
        if tool == 'circle' and mods & Qt.ShiftModifier:
            r = max(abs(bx - ax), abs(by - ay))
            return ax + (r if bx >= ax else -r), ay + (r if by >= ay else -r)
        if mods & Qt.ShiftModifier:
            if abs(bx - ax) >= abs(by - ay):
                return bx, ay
            return ax, by
        if mods & Qt.ControlModifier:
            dx, dy = bx - ax, by - ay
            L = math.hypot(dx, dy)
            if L > 1e-6:
                ang = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
                return ax + L * math.cos(ang), ay + L * math.sin(ang)
        return bx, by

    @staticmethod
    def r(v, n=2):
        return round(float(v), n)

    # ── 命中测试 ────────────────────────────────
    def _pick(self, wx, wy):
        if not self.dieline:
            return None, None
        tol = 7 / self.scale
        best, bd, which = None, tol, None
        vx0, vy0 = self.screen_to_world(0, 0)
        vx1, vy1 = self.screen_to_world(self.width(), self.height())
        for s in self.dieline.segments:
            if (max(s.x1, s.x2) < wx - tol or min(s.x1, s.x2) > wx + tol or
                    max(s.y1, s.y2) < wy - tol or min(s.y1, s.y2) > wy + tol):
                continue
            if (max(s.x1, s.x2) < vx0 or min(s.x1, s.x2) > vx1 or
                    max(s.y1, s.y2) < vy0 or min(s.y1, s.y2) > vy1):
                continue
            d = self._dist_to_seg(wx, wy, s)
            if d < bd:
                best, bd = s, d
                et = 9 / self.scale
                which = (1 if math.hypot(wx - s.x1, wy - s.y1) <= et else
                         (2 if math.hypot(wx - s.x2, wy - s.y2) <= et else None))
        return best, which

    def _pick_guide(self, wx, wy):
        tol = 5 / self.scale
        for i, (axis, pos) in enumerate(self.guides):
            if axis == 'v' and abs(wx - pos) <= tol:
                return i
            if axis == 'h' and abs(wy - pos) <= tol:
                return i
        return None

    # ── 鼠标 ────────────────────────────────────
    def mousePressEvent(self, e):
        wx, wy = self.screen_to_world(e.position().x(), e.position().y())
        if e.button() == Qt.MiddleButton:
            self._drag = (e.position().x(), e.position().y(), self.offset.x(), self.offset.y())
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton:
            return
        # 抓手工具或按住空格：左键拖拽 = 平移画布（中键在任何工具下都可平移）
        if self.tool == 'pan' or self._space_pan:
            self._drag = (e.position().x(), e.position().y(), self.offset.x(), self.offset.y())
            self.setCursor(Qt.ClosedHandCursor)
            return

        if self.tool == 'guide':
            sx, sy = self._snap_point(wx, wy)
            self._guide_drag = {'start': (sx, sy), 'pos': (sx, sy), 'index': None}
            self.update()
            return

        gi = self._pick_guide(wx, wy)
        if gi is not None:
            if self.tool == 'erase':
                self._snapshot()
                del self.guides[gi]
                self.selected_guide = None
                self._changed()
            else:
                self.selected_guide = gi
                self.selected = None
                self.selection = []
                self._guide_drag = {'start': (wx, wy),
                                    'pos': (wx, wy), 'index': gi}
            self.update()
            return
        self.selected_guide = None

        if self.tool == 'select':
            seg, which = self._pick(wx, wy)
            if seg:
                ctrl = bool(e.modifiers() & Qt.ControlModifier)
                if ctrl:
                    if seg in self.selection:
                        self.selection.remove(seg)
                    else:
                        self.selection.append(seg)
                elif seg not in self.selection:
                    self.selection = [seg]
                self.selected = seg
                items = [(s, which if s is seg else None,
                          (s.x1, s.y1, s.x2, s.y2)) for s in self.selection]
                self._grab = {'items': items, 'start': (wx, wy), 'moved': False}
                self.setCursor(Qt.ClosedHandCursor if which else Qt.SizeAllCursor)
            else:
                if not (e.modifiers() & Qt.ControlModifier):
                    self.selection = []
                    self.selected = None
                self._marquee_start = (wx, wy)
                self._marquee_end = (wx, wy)
            self.update()
        elif self.tool == 'erase':
            seg, _ = self._pick(wx, wy)
            if seg:
                self.selected = seg
                self.selection = [seg]
                self.delete_selected()
        else:
            self._pending_start = self._snap_point(wx, wy)
            self._pending = []
            self.update()

    def mouseMoveEvent(self, e):
        wx, wy = self.screen_to_world(e.position().x(), e.position().y())

        if self._guide_drag:
            sx, sy = self._guide_drag['start']
            gx, gy = self._snap_point(wx, wy, grid=True)
            if abs(wx - sx) >= abs(wy - sy):
                self._guide_drag['pos'] = (gx, sy)
            else:
                self._guide_drag['pos'] = (sx, gy)
            self.update()
            return

        if self._grab:
            g = self._grab
            sx, sy = g['start']
            if not g['moved'] and math.hypot(wx - sx, wy - sy) * self.scale < 2:
                return
            if not g['moved']:
                self._snapshot()
                g['moved'] = True
            dx, dy = wx - sx, wy - sy
            if self.snap_enabled and self.snap_grid > 0 and not g['items'][0][1]:
                dx = round(dx / self.snap_grid) * self.snap_grid
                dy = round(dy / self.snap_grid) * self.snap_grid
            for seg, which, orig in g['items']:
                if which is None:
                    seg.x1, seg.y1 = orig[0] + dx, orig[1] + dy
                    seg.x2, seg.y2 = orig[2] + dx, orig[3] + dy
                else:
                    nx, ny = self._snap_point(orig[2] + dx, orig[3] + dy, exclude=seg) \
                        if which == 1 else self._snap_point(orig[0] + dx, orig[1] + dy, exclude=seg)
                    ox, oy = (orig[2], orig[3]) if which == 1 else (orig[0], orig[1])
                    if e.modifiers() & Qt.ShiftModifier:
                        if abs(nx - ox) >= abs(ny - oy):
                            ny = oy
                        else:
                            nx = ox
                    elif e.modifiers() & Qt.ControlModifier:
                        ddx, ddy = nx - ox, ny - oy
                        L = math.hypot(ddx, ddy)
                        if L > 1e-6:
                            ang = round(math.atan2(ddy, ddx) / (math.pi / 4)) * (math.pi / 4)
                            nx, ny = ox + L * math.cos(ang), oy + L * math.sin(ang)
                    if which == 1:
                        seg.x1, seg.y1 = nx, ny
                    else:
                        seg.x2, seg.y2 = nx, ny
            self._dragging_view = True
            self.update()
            return

        if self._pending_start:
            ax, ay = self._pending_start
            bx, by = self._constrain_point(ax, ay, wx, wy, e.modifiers(), self.tool)
            self._pending = self._make_shape(ax, ay, bx, by)
            self.update()
            return

        if self._marquee_start:
            self._marquee_end = (wx, wy)
            self.update()
            return

        if self._drag:
            px, py, ox, oy = self._drag
            self.offset = QPointF(ox + (e.position().x() - px) / self.scale,
                                  oy + (e.position().y() - py) / self.scale)
            self.update()
        else:
            self.on_hover(e.position().x(), e.position().y())

    def mouseReleaseEvent(self, e):
        wx, wy = self.screen_to_world(e.position().x(), e.position().y())

        if self._guide_drag:
            gd = self._guide_drag
            if gd['index'] is None:
                sx, sy = gd['start']
                if math.hypot(wx - sx, wy - sy) * self.scale >= 3:
                    px, py = gd['pos']
                    axis = 'h' if abs(wx - sx) >= abs(wy - sy) else 'v'
                    self._snapshot()
                    self.guides.append((axis, py if axis == 'h' else px))
                    self._changed()
            else:
                px, py = gd['pos']
                axis, _ = self.guides[gd['index']]
                if self.guides[gd['index']] != (axis, py if axis == 'h' else px):
                    self._snapshot()
                    self.guides[gd['index']] = (axis, py if axis == 'h' else px)
                    self._changed()
            self._guide_drag = None
            self.update()
            return

        if self._grab:
            moved = self._grab['moved']
            self._grab = None
            self._dragging_view = False
            self.setCursor(self._idle_cursor())
            if moved:
                self._changed()
            else:
                self.update()
            return

        if self._pending_start:
            ax, ay = self._pending_start
            bx, by = self._constrain_point(ax, ay, wx, wy, e.modifiers(), self.tool)
            segs = self._pending or self._make_shape(ax, ay, bx, by)
            if self.dieline and segs:
                self._snapshot()
                self.dieline.segments.extend(segs)
                self.selection = segs
                self.selected = segs[-1] if self.tool == 'line' else None
                self._changed()
            self._pending_start = None
            self._pending = None
            self.update()
            return

        if self._marquee_start:
            x1, y1 = self._marquee_start
            x2, y2 = wx, wy
            rx0, rx1 = sorted((x1, x2))
            ry0, ry1 = sorted((y1, y2))
            self.selection = []
            if self.dieline and (rx1 - rx0) * self.scale > 3 and (ry1 - ry0) * self.scale > 3:
                for s in self.dieline.segments:
                    if (max(s.x1, s.x2) >= rx0 and min(s.x1, s.x2) <= rx1 and
                            max(s.y1, s.y2) >= ry0 and min(s.y1, s.y2) <= ry1):
                        self.selection.append(s)
            self.selected = self.selection[-1] if self.selection else None
            self._marquee_start = None
            self._marquee_end = None
            self.update()
            return

        if self._drag:
            self._drag = None
            self.setCursor(self._idle_cursor())

    def _make_shape(self, ax, ay, bx, by):
        k = self.new_kind
        if math.hypot(bx - ax, by - ay) < 0.5:
            return []
        if self.tool == 'line':
            return [Seg(self.r(ax), self.r(ay), self.r(bx), self.r(by), k)]
        if self.tool == 'rect':
            x1, x2 = sorted((ax, bx)); y1, y2 = sorted((ay, by))
            pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
            return [Seg(self.r(pts[i][0]), self.r(pts[i][1]),
                        self.r(pts[(i + 1) % 4][0]), self.r(pts[(i + 1) % 4][1]), k)
                    for i in range(4)]
        if self.tool == 'circle':
            cx, cy = (ax + bx) / 2, (ay + by) / 2
            rx, ry = abs(bx - ax) / 2, abs(by - ay) / 2
            n, out = 32, []
            for i in range(n):
                t1, t2 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
                out.append(Seg(self.r(cx + rx * math.cos(t1)), self.r(cy + ry * math.sin(t1)),
                               self.r(cx + rx * math.cos(t2)), self.r(cy + ry * math.sin(t2)), k))
            return out
        return []

    def keyPressEvent(self, e):
        mods = e.modifiers()
        if mods & Qt.ControlModifier and e.key() == Qt.Key_C:
            n = self.copy_selection()
            if self.callback:
                self.callback(self.selected, 0, 0, copied=n)
        elif mods & Qt.ControlModifier and e.key() == Qt.Key_V:
            self.paste()
        elif mods & Qt.ControlModifier and e.key() == Qt.Key_D:
            self.duplicate()
        elif mods & Qt.ControlModifier and e.key() == Qt.Key_A:
            self.select_all()
        elif mods & Qt.ControlModifier and e.key() == Qt.Key_Y:
            self.redo()
        elif e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selected()
        elif e.key() == Qt.Key_Escape:
            self.selected = None
            self.selection = []
            self.selected_guide = None
            self._pending = None
            self._pending_start = None
            self._marquee_start = None
            self._guide_drag = None
            self.update()
        elif mods & Qt.ControlModifier and e.key() == Qt.Key_Z:
            self.redo() if mods & Qt.ShiftModifier else self.undo()
        else:
            super().keyPressEvent(e)

    # ── 绘制 ────────────────────────────────────
    def on_hover(self, sx, sy):
        if not self.dieline:
            return
        wx, wy = self.screen_to_world(sx, sy)
        found, _ = self._pick(wx, wy)
        if found is not self.hover_seg:
            self.hover_seg = found
            self.update()
        if self.callback:
            self.callback(found, wx, wy)

    def _draw_guides(self, p):
        if not self.guides:
            return
        pen = QPen(GUIDE_COLOR, 1, Qt.DashLine)
        p.setPen(pen)
        for i, (axis, pos) in enumerate(self.guides):
            if axis == 'v':
                sx, _ = self.world_to_screen(pos, 0)
                p.drawLine(sx, RULER, sx, self.height())
                p.drawText(QRectF(sx + 2, RULER + 2, 60, 14), Qt.AlignLeft, 'X %.2f' % pos)
            else:
                _, sy = self.world_to_screen(0, pos)
                p.drawLine(RULER, sy, self.width(), sy)
                p.drawText(QRectF(RULER + 2, sy - 15, 60, 14), Qt.AlignLeft, 'Y %.2f' % pos)
            if i == self.selected_guide:
                p.setPen(QPen(SEL_COLOR, 2))
                if axis == 'v':
                    sx, _ = self.world_to_screen(pos, 0)
                    p.drawLine(sx, RULER, sx, self.height())
                else:
                    _, sy = self.world_to_screen(0, pos)
                    p.drawLine(RULER, sy, self.width(), sy)
                p.setPen(pen)

    def draw(self, p):
        self._draw_guides(p)
        if not self.dieline or not self.dieline.segments:
            p.setPen(QColor('#aaaaaa'))
            p.setFont(QFont('Microsoft YaHei', 12))
            p.drawText(self.rect(), Qt.AlignCenter, '从左侧选择盒型，或用上方工具在画板上绘制刀线')
            return
        vx0, vy0 = self.screen_to_world(0, 0)
        vx1, vy1 = self.screen_to_world(self.width(), self.height())
        pens = {}
        for kind, color in COLORS.items():
            pen = QPen(color, 1.6 if kind == LINE_CUT else 1.2)
            if kind == LINE_CREASE:
                pen.setStyle(Qt.DashLine)
            elif kind == LINE_GLUE:
                pen.setStyle(Qt.DotLine)
            pens[kind] = pen
        pen_hover = QPen(COLORS[LINE_CUT], 2.0)
        pen_sel = QPen(SEL_COLOR, 3.0)
        batches = {k: [] for k in COLORS}
        special = []
        sel = {id(s) for s in self.selection}
        for seg in self.dieline.segments:
            if (max(seg.x1, seg.x2) < vx0 or min(seg.x1, seg.x2) > vx1 or
                    max(seg.y1, seg.y2) < vy0 or min(seg.y1, seg.y2) > vy1):
                continue
            a = self.world_to_screen(seg.x1, seg.y1)
            b = self.world_to_screen(seg.x2, seg.y2)
            line = QLineF(QPointF(*a), QPointF(*b))
            if id(seg) in sel:
                special.append((pen_sel, line))
            elif seg is self.hover_seg:
                special.append((pen_hover, line))
            else:
                batches[seg.kind].append(line)
        # 拖动中也全量画：跳过绘制省不了时间，反而会因状态没复位把画板留白
        for kind, lines in batches.items():
            if lines:
                p.setPen(pens[kind])
                p.drawLines(lines)
        for pen, line in special:
            p.setPen(pen)
            p.drawLine(line)

        if self.selection:
            p.setPen(QPen(SEL_COLOR, 1.5))
            p.setBrush(QBrush(SEL_COLOR))
            if len(self.selection) <= 1:
                s = self.selection[0]
                for (x, y) in ((s.x1, s.y1), (s.x2, s.y2)):
                    sx, sy = self.world_to_screen(x, y)
                    p.drawRect(QRectF(sx - 4, sy - 4, 8, 8))
            else:
                bb = self._sel_bbox()
                if bb:
                    a = self.world_to_screen(bb[0], bb[1])
                    b = self.world_to_screen(bb[2], bb[3])
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(SEL_COLOR, 1, Qt.DashLine))
                    p.drawRect(QRectF(QPointF(*a), QPointF(*b)))
            p.setBrush(Qt.NoBrush)

        if self._guide_drag and self._guide_drag['index'] is None:
            px, py = self._guide_drag['pos']
            p.setPen(QPen(PENDING_COLOR, 1.2, Qt.DashLine))
            sx, sy = self._guide_drag['start']
            if abs(px - sx) >= abs(py - sy):
                a = self.world_to_screen(sx, py); b = self.world_to_screen(px, py)
            else:
                a = self.world_to_screen(px, sy); b = self.world_to_screen(px, py)
            p.drawLine(QPointF(*a), QPointF(*b))

        if self._pending:
            p.setPen(QPen(PENDING_COLOR, 2, Qt.DashLine))
            for s in self._pending:
                p.drawLine(QPointF(*self.world_to_screen(s.x1, s.y1)),
                           QPointF(*self.world_to_screen(s.x2, s.y2)))

        if self._marquee_start and self._marquee_end:
            a = self.world_to_screen(*self._marquee_start)
            b = self.world_to_screen(*self._marquee_end)
            p.setPen(QPen(SEL_COLOR, 1, Qt.DashLine))
            p.setBrush(QBrush(QColor(224, 145, 42, 28)))
            p.drawRect(QRectF(QPointF(*a), QPointF(*b)).normalized())
            p.setBrush(Qt.NoBrush)

        self._draw_dimensions(p)

    def _draw_dimensions(self, p):
        x, y, w, h = self.dieline.bounds
        p.setPen(QPen(QColor('#b35900'), 1))
        p.setFont(QFont('Microsoft YaHei', 9))
        yb = self.world_to_screen(0, y + h)[1] + 18
        a = self.world_to_screen(x, 0)[0]
        b = self.world_to_screen(x + w, 0)[0]
        p.drawLine(a, yb, b, yb)
        p.drawLine(a, yb - 4, a, yb + 4)
        p.drawLine(b, yb - 4, b, yb + 4)
        p.drawText(QRectF(a, yb + 3, b - a, 16), Qt.AlignCenter, '%.0f mm' % w)
        xr = self.world_to_screen(x + w, 0)[0] + 18
        t = self.world_to_screen(0, y)[1]
        bt = self.world_to_screen(0, y + h)[1]
        p.drawLine(xr, t, xr, bt)
        p.drawLine(xr - 4, t, xr + 4, t)
        p.drawLine(xr - 4, bt, xr + 4, bt)
        p.save()
        p.translate(xr + 4, (t + bt) / 2)
        p.rotate(90)
        p.drawText(QRectF(-30, -8, 60, 16), Qt.AlignCenter, '%.0f mm' % h)
        p.restore()
