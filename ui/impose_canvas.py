# -*- coding: utf-8 -*-
"""拼版大版画板：显示纸张/叼口/出血/每个盒位。

设计能力与制版画板同步（操作习惯一致）：
  - 点选 / Ctrl 点选多选 / Ctrl+拖拽框选，整组拖动
  - 拖动吸附：网格、辅助线、其他盒位的边与中线、可印刷区边界
  - 辅助线：右键空白处添加，拖拽移动，Del 删除
  - 方向键微调（Shift ×10 / Alt ×0.1）
  - 旋转单个盒位：R 顺时针 90° / Shift+R 逆时针 90° / F 调头 180°，四档（0/90/180/270）连续可转
  - 旋转自动避让：转后压到邻位/超出可印刷区就就近挪到空位；实在放不下整体回滚并提示
  - 右键菜单：锁定、删除、顺/逆时针旋转、调头、对齐、分布
  - Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y 撤销重做
  - 拖空白平移保留；空格按住拖盒位也平移（不移动盒位）
"""
import math

from PySide6.QtWidgets import QWidget, QMenu
from PySide6.QtCore import Qt, QRectF, QPointF, QLineF, QTimer
from PySide6.QtGui import QPainter, QPen, QColor, QBrush, QFont, QPainterPath, QPolygonF

from ui.canvas import (InteractiveCanvas, COLORS, SEL_COLOR, GUIDE_COLOR, RULER)
from core.dieline import LINE_CUT, LINE_CREASE, LINE_GLUE
from core.impose import placed_segments, printable_rect, overlap_pairs, segment_collision_pairs


def _sheet_rect(c, x0, y0, x1, y1):
    """大版毫米坐标（左上原点）转成屏幕矩形。"""
    a = c.world_to_screen(x0, y0)
    b = c.world_to_screen(x1, y1)
    return QRectF(a[0], a[1], b[0] - a[0], b[1] - a[1]).normalized()


# 单盒位旋转的四档：(rotated, flip) 对应 0° / 90° / 180° / 270°（顺时针）。
# 与 core.impose.placed_segments 的变换顺序一致：先按 rotated 转 90°，再按 flip 在格位内转 180°。
ROT_STATES = ((False, False), (True, False), (False, True), (True, True))
ROT_DEGREES = (0, 90, 180, 270)
ROT_INDEX = {st: i for i, st in enumerate(ROT_STATES)}

# 自动避让判定重叠的容差（mm）：盒位相贴（差 < 0.05mm）算排得下，不算压住
ROT_GAP = 0.05


def rot_angle(p):
    """盒位当前旋转角度（0/90/180/270）。"""
    st = (bool(getattr(p, 'rotated', False)), bool(getattr(p, 'flip', False)))
    return ROT_DEGREES[ROT_STATES.index(st)] if st in ROT_STATES else 0


def _pt_seg_dist(px, py, x1, y1, x2, y2):
    """点到线段的最短距离（mm）。"""
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = ((px - x1) * dx + (py - y1) * dy) / L2
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


class ImposeCanvas(InteractiveCanvas):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = None
        self.segments = None          # 单个展开图的线段（相对坐标）
        self.selected = None          # 主选中 placement 索引（属性显示它）
        self.selection = []           # 多选集合（placement 索引）
        self.guides = []              # [('v'|'h', pos_mm), ...] 辅助线
        self.selected_guide = None
        self.snap_enabled = True
        self.snap_grid = 1.0
        self.on_select = None         # 回调(index, placement)
        self.on_move = None           # 回调(index, dx, dy)，拖动结束时
        self.on_change = None         # 任何盒位/辅助线变动后（撤销、对齐、旋转…）
        self._move_drag = None
        self._guide_drag = None
        self._marquee_start = None
        self._marquee_end = None
        self._blank_press = None      # 空白左键按下点：松手时才判「点一下 / 拖画布」
        self._undo = []
        self._redo = []
        self._dragging_view = False    # 拖动中简化绘制，避免全量刀线重绘
        self._toast_text = ''          # 顶部浮层短提示（旋转避让结果）
        self._toast_seq = 0
        # 画笔缓存：避免每盒位每线段 new QPen
        self._pens = {kind: QPen(col, 0.8) for kind, col in COLORS.items()}
        for kind in (LINE_CREASE, LINE_GLUE):
            self._pens[kind].setStyle(Qt.DashLine if kind == LINE_CREASE else Qt.DotLine)

    def setLayout(self, result, segments, fit=True, origin=(0.0, 0.0)):
        self.result = result
        self.segments = segments
        self._origin = origin        # 刀版最小角点：手工编辑过的刀版不一定从 0,0 开始
        self.selected = None
        self.selection = []
        self.selected_guide = None
        self._move_drag = None
        self._guide_drag = None
        self._marquee_start = None
        self._marquee_end = None
        self._blank_press = None      # 空白左键按下点：松手时才判「点一下 / 拖画布」
        # 新排布 = 新的盒位对象列表，旧撤销记录指向旧位置，已失去意义
        self._undo = []
        self._redo = []
        if fit and result:
            self.fit(0, 0, result.sheet_w, result.sheet_h, pad=28)
        self.update()

    # ── 撤销 / 重做 ──────────────────────────────
    def _state(self):
        if not self.result:
            return None
        return {
            'pl': [(p.dx, p.dy, p.locked, p.removed, p.rotated, p.w, p.h, p.flip)
                   for p in self.result.placements],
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
        if not self.result or st is None:
            return
        if len(st['pl']) != len(self.result.placements):
            return                       # 盒位数量变了（重新排过版），这份记录已失效
        for p, (dx, dy, locked, removed, rotated, w, h, flip) in zip(self.result.placements, st['pl']):
            p.dx, p.dy, p.locked, p.removed, p.rotated, p.w, p.h, p.flip = \
                dx, dy, locked, removed, rotated, w, h, flip
        self.guides = list(st.get('guides', []))
        self.selected = None
        self.selection = []
        self.selected_guide = None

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

    def _changed(self):
        self.update()
        if self.on_change:
            self.on_change()

    def _blocked_by_neighbours(self, idxs):
        """这些盒位此刻压住了谁：返回被压的盒位下标（组内互压不算）。"""
        if not self.result:
            return []
        want = set(idxs)
        out = []
        if self.result.params.get('nest'):
            pairs = segment_collision_pairs(
                self.result, self.segments, getattr(self, '_origin', (0.0, 0.0)),
                clearance=self.result.params.get('gutter', 0.0), only=idxs)
        else:
            pairs = overlap_pairs(self.result, only=idxs)
        for i, j in pairs:
            if i in want and j in want:
                continue                     # 整组一起拖，组内重叠是用户自己的事
            out.append(j if i in want else i)
        return sorted(set(out))

    # ── 命中测试 ─────────────────────────────────
    def _place_segs(self, i):
        """单个盒位的刀线段（世界坐标），几何只来自 placed_segments。"""
        if not self.segments or not self.result:
            return []
        try:
            return list(placed_segments(self.result, self.segments, i,
                                        getattr(self, '_origin', (0.0, 0.0))))
        except Exception:
            return []

    @staticmethod
    def _cut_rings(segs):
        """把刀线段串成闭合环（含内孔环）。压痕/糊口不参与。"""
        edges = []
        for x1, y1, x2, y2, kind in segs:
            if kind != LINE_CUT:
                continue
            a = (round(x1, 2), round(y1, 2))
            b = (round(x2, 2), round(y2, 2))
            if a != b:
                edges.append((a, b))
        if not edges:
            return []
        adj = {}
        for idx, (a, b) in enumerate(edges):
            adj.setdefault(a, []).append((b, idx))
            adj.setdefault(b, []).append((a, idx))
        used = set()
        rings = []
        for start in range(len(edges)):
            if start in used:
                continue
            a, b = edges[start]
            used.add(start)
            ring = [a]
            cur = b
            while cur != ring[0] and len(ring) <= len(edges):
                ring.append(cur)
                nxt = None
                for nb, ei in adj.get(cur, ()):
                    if ei not in used:
                        nxt = (nb, ei)
                        break
                if nxt is None:
                    break
                used.add(nxt[1])
                cur = nxt[0]
            if cur == ring[0] and len(ring) >= 3:
                rings.append(ring)
        return rings

    def _outline_path(self, segs, to_screen):
        """刀线轮廓路径（外环填充、内孔挖空）。to_screen=True 时返回屏幕坐标。"""
        rings = self._cut_rings(segs)
        if not rings:
            return None
        path = QPainterPath()
        for ring in rings:
            if to_screen:
                pts = [QPointF(*self.world_to_screen(x, y)) for x, y in ring]
            else:
                pts = [QPointF(x, y) for x, y in ring]
            path.addPolygon(QPolygonF(pts))
            path.closeSubpath()
        path.setFillRule(Qt.OddEvenFill)
        return path

    def _hit(self, wx, wy):
        """命中分三级：图形内 > 贴着刀线 > 格位矩形内。

        只按轮廓判会漏掉出血边、提手孔、两片之间的缺口——这些地方看着还是盒子，
        点上去却当空白（清空选择 + 启动平移），所以第三级必须退回格位矩形。
        """
        if not self.result:
            return None
        tol = max(2.0, 3.0 / max(self.scale, 1e-6))
        pt = QPointF(wx, wy)
        best, best_score = None, -1
        for i in range(len(self.result.placements) - 1, -1, -1):   # 后画的在上层
            p = self.result.placements[i]
            if p.removed:
                continue
            if not (p.rx - tol <= wx <= p.rx + p.w + tol and
                    p.ry - tol <= wy <= p.ry + p.h + tol):
                continue
            if best_score >= 2:            # 上层已精确命中图形，不必再看下层
                break
            segs = self._place_segs(i)
            path = self._outline_path(segs, to_screen=False)
            if path is None:
                score = 0                  # 没有刀线可供判定：按格位矩形算
            elif path.contains(pt):
                score = 2
            elif any(k == LINE_CUT and _pt_seg_dist(wx, wy, x1, y1, x2, y2) <= tol
                     for x1, y1, x2, y2, k in segs):
                score = 1
            else:
                score = 0                  # 格位矩形内的空白（出血边 / 孔洞 / 缺口）
            if score > best_score:
                best, best_score = i, score
        return best

    def _pick_guide(self, wx, wy):
        tol = 5 / self.scale
        for i, (axis, pos) in enumerate(self.guides):
            if axis == 'v' and abs(wx - pos) <= tol:
                return i
            if axis == 'h' and abs(wy - pos) <= tol:
                return i
        return None

    # ── 吸附 ────────────────────────────────────
    def _snap_box(self, idx, nx, ny):
        """拖动盒位到 (nx, ny)（即新的 rx, ry）时吸附：网格/辅助线/其他盒位边与中线/可印刷区。"""
        if not self.snap_enabled or not self.result:
            return nx, ny
        tol = 7 / self.scale
        p = self.result.placements[idx]
        xs, ys = [], []
        if self.snap_grid > 0:
            g = self.snap_grid
            xs.extend((round(nx / g) * g, round((nx + p.w) / g) * g, round((nx + p.w / 2) / g) * g))
            ys.extend((round(ny / g) * g, round((ny + p.h) / g) * g, round((ny + p.h / 2) / g) * g))
        for axis, pos in self.guides:
            (xs if axis == 'v' else ys).append(pos)
        for j, q in enumerate(self.result.placements):
            if j == idx or q.removed:
                continue
            xs.extend((q.rx, q.rx + q.w, q.rx + q.w / 2))
            ys.extend((q.ry, q.ry + q.h, q.ry + q.h / 2))
        prm = self.result.params
        px0, py0, px1, py1 = printable_rect(self.result.sheet_w, self.result.sheet_h,
                                            prm.get('margin', 8), prm.get('gripper', 12),
                                            prm.get('gripper_edge', 'bottom'))
        xs.extend((px0, px1))
        ys.extend((py0, py1))
        bdx, bdy = tol, tol
        for c in xs:                          # 盒位的左/中/右三条参考线去贴候选
            for a in (nx, nx + p.w / 2, nx + p.w):
                d = abs(c - a)
                if d < bdx:
                    nx, bdx = nx + (c - a), d
        for c in ys:
            for a in (ny, ny + p.h / 2, ny + p.h):
                d = abs(c - a)
                if d < bdy:
                    ny, bdy = ny + (c - a), d
        return nx, ny

    # ── 选择集操作（右键菜单 / 快捷键共用）────────
    def _selected_indices(self, include_primary=True):
        idxs = list(self.selection)
        if include_primary and self.selected is not None and self.selected not in idxs:
            idxs.append(self.selected)
        return [i for i in idxs if self.result and i < len(self.result.placements)]

    def delete_selected(self):
        idxs = self._selected_indices()
        guide_deleted = self.selected_guide is not None and 0 <= self.selected_guide < len(self.guides)
        if not idxs and not guide_deleted:
            return
        self._snapshot()
        for i in idxs:
            self.result.placements[i].removed = not self.result.placements[i].removed
        if guide_deleted:
            del self.guides[self.selected_guide]
        self.selected = None
        self.selection = []
        self.selected_guide = None
        self._changed()

    # ── 旋转（自动避让）──────────────────────────
    def _printable_bounds(self):
        """可印刷区（mm）：与画板虚线框、PDF 导出用同一个 printable_rect。"""
        r = self.result
        if not r:
            return 0.0, 0.0, 0.0, 0.0
        prm = r.params
        return printable_rect(r.sheet_w, r.sheet_h,
                              prm.get('margin', 0), prm.get('gripper', 0),
                              prm.get('gripper_edge', 'bottom'))

    @staticmethod
    def _rect_free(x, y, w, h, taken, bounds, check_bounds=True):
        """(x,y,w,h) 是否不压别的盒位；check_bounds 为真时还必须在可印刷区内。"""
        bx0, by0, bx1, by1 = bounds
        if check_bounds and (x < bx0 - 1e-6 or y < by0 - 1e-6 or
                             x + w > bx1 + 1e-6 or y + h > by1 + 1e-6):
            return False
        for qx, qy, qw, qh in taken:
            if x < qx + qw - ROT_GAP and qx < x + w - ROT_GAP and \
                    y < qy + qh - ROT_GAP and qy < y + h - ROT_GAP:
                return False
        return True

    def _free_slot(self, w, h, x, y, taken, bounds):
        """给 w×h 的格子找离 (x,y) 最近的空位；找不到返回 None。

        候选优先取「与邻位边线/可印刷区对齐」的位置（印刷厂习惯贴边排），
        全部落不下再退回粗扫，防止零散空当被漏掉。
        """
        bx0, by0, bx1, by1 = bounds
        if w > bx1 - bx0 + 1e-6 or h > by1 - by0 + 1e-6:
            return None
        tx, ty = x + w / 2, y + h / 2
        xs = {round(x, 2), round(bx0, 2), round(bx1 - w, 2), round(bx0 + (bx1 - bx0 - w) / 2, 2)}
        ys = {round(y, 2), round(by0, 2), round(by1 - h, 2), round(by0 + (by1 - by0 - h) / 2, 2)}
        near = sorted(taken, key=lambda q: abs(q[0] + q[2] / 2 - tx) + abs(q[1] + q[3] / 2 - ty))[:10]
        for qx, qy, qw, qh in near:
            xs.update((round(qx - w, 2), round(qx + qw, 2), round(qx, 2), round(qx + qw - w, 2)))
            ys.update((round(qy - h, 2), round(qy + qh, 2), round(qy, 2), round(qy + qh - h, 2)))
        cands = [(cx, cy) for cx in xs for cy in ys]
        cands.sort(key=lambda c: (abs(c[0] + w / 2 - tx) + abs(c[1] + h / 2 - ty), c[0], c[1]))
        for cx, cy in cands[:600]:
            if self._rect_free(cx, cy, w, h, taken, bounds):
                return cx, cy
        step = max(10.0, min(w, h) / 3.0)          # 兜底粗扫：零散空当不与邻位对齐
        scan, gx = [], bx0
        while gx + w <= bx1 + 1e-6:
            gy = by0
            while gy + h <= by1 + 1e-6:
                scan.append((round(gx, 2), round(gy, 2)))
                gy += step
            gx += step
        scan.sort(key=lambda c: (abs(c[0] + w / 2 - tx) + abs(c[1] + h / 2 - ty), c[0], c[1]))
        for cx, cy in scan[:400]:
            if self._rect_free(cx, cy, w, h, taken, bounds):
                return cx, cy
        return None

    def rotate_selected(self, step=1, avoid=True):
        """选中盒位绕各自中心旋转 90°：step=+1 顺时针，-1 逆时针。

        四档连续转（0→90→180→270→0）。转后格子宽高互换、中心不动；
        avoid=True 时若新格子压到邻位或出了可印刷区，就就近挪到空位并提示；
       已在可印刷区外的盒位只检查邻位碰撞，原地旋转不再被边界拦住；
       实在放不下则一个都不转（整体回滚）并提示——绝不允许悄悄叠在一起。
        """
        if not self.result:
            return 0
        idxs = [i for i in self._selected_indices() if not self.result.placements[i].locked]
        if not idxs:
            return 0
        pls = self.result.placements
        nest = bool(self.result.params.get('nest'))
        d = 1 if step >= 0 else -1
        bounds = self._printable_bounds()
        taken = [(p.rx, p.ry, p.w, p.h) for j, p in enumerate(pls)
                 if not p.removed and j not in idxs]
        plans, moves = [], []
        for i in idxs:
            p = pls[i]
            k = (ROT_INDEX.get((bool(p.rotated), bool(p.flip)), -d) + d) % 4
            nw, nh = p.h, p.w                    # 每转 90° 宽高互换
            cx, cy = p.rx + p.w / 2, p.ry + p.h / 2
            x, y = cx - nw / 2, cy - nh / 2      # 原地转：中心不动
            # 插拼版式相邻行本来就咬合，格位矩形必然重叠；这种版不做避让，原地转后由用户核对
            bx0, by0, bx1, by1 = bounds
            already_outside = (p.rx < bx0 - 1e-6 or p.ry < by0 - 1e-6 or
                               p.rx + p.w > bx1 + 1e-6 or p.ry + p.h > by1 + 1e-6)
            if avoid and not nest and not self._rect_free(
                    x, y, nw, nh, taken, bounds, check_bounds=not already_outside):
                slot = self._free_slot(nw, nh, x, y, taken, bounds)
                if slot is None:
                    self._toast('旋转放不下：%d 号盒位转成 %gx%gmm 后四周没有空位，已保持原样'
                                % (i + 1, nw, nh))
                    return 0
                moves.append((i, slot[0] - x, slot[1] - y))
                x, y = slot
            plans.append((i, k, nw, nh, x, y))
            taken.append((x, y, nw, nh))         # 多选时后面的盒位要避开前面刚挪过去的
        self._snapshot()
        for i, k, nw, nh, x, y in plans:
            p = pls[i]
            p.w, p.h = nw, nh
            p.rotated, p.flip = ROT_STATES[k]
            p.dx = round(x - p.x, 2)
            p.dy = round(y - p.y, 2)
        if moves:
            parts = []
            mx, my = moves[0][1], moves[0][2]
            if abs(mx) >= 0.05:
                parts.append('%s %.1fmm' % ('右移' if mx > 0 else '左移', abs(mx)))
            if abs(my) >= 0.05:
                parts.append('%s %.1fmm' % ('下移' if my > 0 else '上移', abs(my)))
            self._toast('已自动移位避让：' + '、'.join(parts)
                        + ('' if len(moves) == 1 else '（共 %d 个盒位挪位）' % len(moves)))
        elif nest:
            self._toast('插拼版式：按格位原地转 90°，请核对与相邻行的咬合')
        self._changed()
        self._notify_select()
        return len(idxs)

    def _toast(self, text, ms=2800):
        """画板顶部浮一条短提示（旋转避让/放不下），过一会儿自动消失。"""
        self._toast_text = text
        self._toast_seq += 1
        seq = self._toast_seq
        self.update()
        QTimer.singleShot(ms, lambda: self._clear_toast(seq))

    def _clear_toast(self, seq=None):
        if seq is not None and seq != self._toast_seq:
            return                                # 已被新提示替换，别把新提示清掉
        if self._toast_text:
            self._toast_text = ''
            try:
                self.update()
            except RuntimeError:
                pass                              # 画板已被销毁（切页/关窗），定时器晚到不用管

    def _notify_select(self):
        """旋转/调头后把新状态（角度、宽高）回传给页面，底部信息栏立即更新。"""
        if self.on_select and self.selected is not None and self.result \
                and self.selected < len(self.result.placements):
            self.on_select(self.selected, self.result.placements[self.selected])

    def flip_selected(self):
        """选中的盒位原地调头 180°（绕中心，不变宽高）——插拼混排的手工调头。"""
        idxs = [i for i in self._selected_indices() if not self.result.placements[i].locked]
        if not idxs:
            return 0
        self._snapshot()
        for i in idxs:
            self.result.placements[i].flip = not self.result.placements[i].flip
        self._changed()
        self._notify_select()
        return len(idxs)

    def align_selected(self, mode):
        """多选对齐：left/right/top/bottom/hcenter/vcenter。"""
        idxs = [i for i in self._selected_indices() if not self.result.placements[i].locked]
        if len(idxs) < 2:
            return 0
        ps = [self.result.placements[i] for i in idxs]
        self._snapshot()
        if mode == 'left':
            t = min(p.rx for p in ps)
            for p in ps:
                p.dx = round(t - p.x, 2)
        elif mode == 'right':
            t = max(p.rx + p.w for p in ps)
            for p in ps:
                p.dx = round(t - p.w - p.x, 2)
        elif mode == 'hcenter':
            t = sum(p.rx + p.w / 2 for p in ps) / len(ps)
            for p in ps:
                p.dx = round(t - p.w / 2 - p.x, 2)
        elif mode == 'top':
            t = min(p.ry for p in ps)
            for p in ps:
                p.dy = round(t - p.y, 2)
        elif mode == 'bottom':
            t = max(p.ry + p.h for p in ps)
            for p in ps:
                p.dy = round(t - p.h - p.y, 2)
        elif mode == 'vcenter':
            t = sum(p.ry + p.h / 2 for p in ps) / len(ps)
            for p in ps:
                p.dy = round(t - p.h / 2 - p.y, 2)
        self._changed()
        return len(idxs)

    def distribute_selected(self, axis):
        """多选等距分布：'h' 水平 / 'v' 垂直，首尾不动，中间均分。"""
        idxs = [i for i in self._selected_indices() if not self.result.placements[i].locked]
        if len(idxs) < 3:
            return 0
        self._snapshot()
        ps = [self.result.placements[i] for i in idxs]
        if axis == 'h':
            ps.sort(key=lambda p: p.rx + p.w / 2)
            first, last = ps[0].rx + ps[0].w / 2, ps[-1].rx + ps[-1].w / 2
            step = (last - first) / (len(ps) - 1)
            for k, p in enumerate(ps):
                p.dx = round(first + k * step - p.w / 2 - p.x, 2)
        else:
            ps.sort(key=lambda p: p.ry + p.h / 2)
            first, last = ps[0].ry + ps[0].h / 2, ps[-1].ry + ps[-1].h / 2
            step = (last - first) / (len(ps) - 1)
            for k, p in enumerate(ps):
                p.dy = round(first + k * step - p.h / 2 - p.y, 2)
        self._changed()
        return len(idxs)

    def nudge_selected(self, dx, dy):
        idxs = [i for i in self._selected_indices() if not self.result.placements[i].locked]
        if not idxs:
            return 0
        self._snapshot()
        for i in idxs:
            p = self.result.placements[i]
            p.dx = round(p.dx + dx, 2)
            p.dy = round(p.dy + dy, 2)
        self._changed()
        if self.on_move and self.selected is not None:
            p = self.result.placements[self.selected]
            self.on_move(self.selected, p.dx, p.dy)
        return len(idxs)

    # ── 鼠标 ────────────────────────────────────
    def mousePressEvent(self, e):
        # 上一轮的「松开」可能没送到（拖到窗口外、右键菜单抢走焦点、系统卡顿丢事件），
        # 拖动状态会一直挂着。新的按下说明上一轮已经结束，先把它复位，
        # 否则画板会停在「拖动简化」状态里再也回不来（1210 回归）。
        if self._move_drag is not None or self._blank_press is not None:
            self._move_drag = None
            self._blank_press = None
            self._dragging_view = False
            self.setCursor(Qt.OpenHandCursor)
        # 按住空格：左键拖拽 = 平移画布（交给基类），即使点在盒位上也不移动盒位
        if e.button() == Qt.LeftButton and self._space_pan:
            super().mousePressEvent(e)
            return
        if e.button() == Qt.LeftButton and self.result:
            wx, wy = self.screen_to_world(e.position().x(), e.position().y())
            gi = self._pick_guide(wx, wy)
            if gi is not None:
                self.selected_guide = gi
                self.selected = None
                self.selection = []
                self._guide_drag = {'index': gi, 'moved': False}
                self.update()
                return
            self.selected_guide = None
            idx = self._hit(wx, wy)
            if idx is not None:
                p = self.result.placements[idx]
                ctrl = bool(e.modifiers() & Qt.ControlModifier)
                if ctrl:
                    if idx in self.selection:
                        self.selection.remove(idx)
                    else:
                        self.selection.append(idx)
                    self.selected = idx
                    self.update()
                    if self.on_select:
                        self.on_select(idx, p)
                    return
                if idx not in self.selection:
                    self.selection = [idx]
                self.selected = idx
                items = [(i, self.result.placements[i].dx, self.result.placements[i].dy)
                         for i in self.selection if not self.result.placements[i].locked]
                if items:
                    self._move_drag = {'items': items, 'start': (wx, wy), 'moved': False}
                self.setCursor(Qt.SizeAllCursor)
                if self.on_select:
                    self.on_select(idx, p)
                self.update()
                return
            # 空白处：Ctrl+拖拽 = 框选；直接拖拽 = 平移（保持原有习惯）
            if e.modifiers() & Qt.ControlModifier:
                self.selection = []
                self.selected = None
                self._marquee_start = (wx, wy)
                self._marquee_end = (wx, wy)
                self.update()
                return
            # 不在这里清空选择：按下多半是想平移看版，等松手确认「只是点了一下」再清空。
            # 否则一拖画板，先前的选中目标就没了。
            self._blank_press = (e.position().x(), e.position().y())
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        wx, wy = self.screen_to_world(e.position().x(), e.position().y())
        if self._guide_drag:
            gi = self._guide_drag['index']
            axis, _ = self.guides[gi]
            pos = round((wx if axis == 'v' else wy) / 0.5) * 0.5   # 辅助线吸到 0.5mm
            if self.guides[gi] != (axis, pos):
                if not self._guide_drag['moved']:
                    self._snapshot()            # 第一次改动前留底，拖动可撤销
                    self._guide_drag['moved'] = True
                self.guides[gi] = (axis, pos)
                self.update()
            return
        if self._move_drag:
            d = self._move_drag
            sx, sy = d['start']
            # 手抖容差：8 个屏幕像素。设太小的话，只是「点一下选中」也会把盒位挪走
            # （吸附还会放大成十几毫米的跳位），用户看到的就是「选中的目标丢了」。
            if not d['moved'] and math.hypot(wx - sx, wy - sy) * self.scale < 8:
                return
            if not d['moved']:
                self._snapshot()
                d['moved'] = True
            idx0 = d['items'][0][0]
            p0 = self.result.placements[idx0]
            nx, ny = p0.x + d['items'][0][1] + (wx - sx), p0.y + d['items'][0][2] + (wy - sy)
            nx, ny = self._snap_box(idx0, nx, ny)     # 以抓取的盒位为吸附基准，整组跟随
            ddx, ddy = nx - (p0.x + d['items'][0][1]), ny - (p0.y + d['items'][0][2])
            for i, dx0, dy0 in d['items']:
                p = self.result.placements[i]
                p.dx = round(dx0 + ddx, 2)
                p.dy = round(dy0 + ddy, 2)
            # 拖动中只画简化视图，不重绘全部刀线线段
            self._dragging_view = True
            self.update()
            return
        if self._marquee_start:
            self._marquee_end = (wx, wy)
            self.update()
            return
        super().mouseMoveEvent(e)
        if self._drag:
            self._clamp_offset()      # 平移时兜住：纸张不能被拖出视口（否则满屏空白、找不到版）

    def _clamp_offset(self):
        """平移限位：纸张不能被拖出视口（否则满屏空白、找不到版）。

        - 纸张比视口小：整块留在视口内；
        - 纸张比视口大（放大了看局部）：至少留 60px 可见，避免一次拖到天边。
        """
        r = self.result
        if not r or not self.scale:
            return
        keep = 60.0
        a = self.world_to_screen(0, 0)
        b = self.world_to_screen(r.sheet_w, r.sheet_h)
        w, h = self.width(), self.height()
        sw, sh = b[0] - a[0], b[1] - a[1]
        dx = dy = 0.0
        if sw <= w:
            if a[0] < 0:
                dx = -a[0]
            elif b[0] > w:
                dx = w - b[0]
        elif b[0] < keep:
            dx = keep - b[0]
        elif a[0] > w - keep:
            dx = (w - keep) - a[0]
        if sh <= h:
            if a[1] < 0:
                dy = -a[1]
            elif b[1] > h:
                dy = h - b[1]
        elif b[1] < keep:
            dy = keep - b[1]
        elif a[1] > h - keep:
            dy = (h - keep) - a[1]
        if dx or dy:
            self.offset = QPointF(self.offset.x() + dx / self.scale,
                                  self.offset.y() + dy / self.scale)

    def mouseReleaseEvent(self, e):
        if self._blank_press is not None:
            px, py = self._blank_press
            self._blank_press = None
            moved = math.hypot(e.position().x() - px, e.position().y() - py) > 3
            super().mouseReleaseEvent(e)          # 复位平移状态与光标
            if not moved:                         # 只是点了一下空白：清空选择
                self.selection = []
                self.selected = None
                self.update()
            return
        if self._guide_drag:
            moved = self._guide_drag['moved']
            self._guide_drag = None
            if moved:
                # 拖动中已实时改了位置：补一条「拖动前」的撤销记录
                self._changed()
            self.update()
            return
        if self._move_drag:
            d = self._move_drag
            self._move_drag = None
            self._dragging_view = False
            self.setCursor(Qt.OpenHandCursor)
            self.update()   # 松手后完整重绘
            if d['moved']:
                # 压住邻位不拦（拼版时常要先拖到别处腾位），但必须当场说清楚：
                # 两套刀线叠在一起是废版，摘要会转红、导出前还会再拦一次。
                bad = self._blocked_by_neighbours([i for i, _dx, _dy in d['items']])
                if bad:
                    self._toast('注意：这个位置压住了 %d 号盒位，出片前要挪开' % (bad[0] + 1))
            if d['moved'] and self.on_move and self.selected is not None:
                p = self.result.placements[self.selected]
                self.on_move(self.selected, p.dx, p.dy)
            return
        if self._marquee_start:
            x1, y1 = self._marquee_start
            x2, y2 = self._marquee_end
            rx0, rx1 = sorted((x1, x2))
            ry0, ry1 = sorted((y1, y2))
            if self.result and (rx1 - rx0) * self.scale > 3 and (ry1 - ry0) * self.scale > 3:
                for i, p in enumerate(self.result.placements):
                    if p.removed:
                        continue
                    if p.rx < rx1 and p.rx + p.w > rx0 and p.ry < ry1 and p.ry + p.h > ry0:
                        if i not in self.selection:
                            self.selection.append(i)
                self.selected = self.selection[-1] if self.selection else None
                if self.selected is not None and self.on_select:
                    self.on_select(self.selected, self.result.placements[self.selected])
            self._marquee_start = None
            self._marquee_end = None
            self.update()
            return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        mods = e.modifiers()
        if mods & Qt.ControlModifier and e.key() == Qt.Key_Z:
            self.redo() if mods & Qt.ShiftModifier else self.undo()
            return
        if mods & Qt.ControlModifier and e.key() == Qt.Key_Y:
            self.redo()
            return
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selected()
            return
        if e.key() == Qt.Key_Escape:
            self.selected = None
            self.selection = []
            self.selected_guide = None
            self._marquee_start = None
            self._guide_drag = None
            self.update()
            return
        if e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self._selected_indices():
            step = 10.0 if mods & Qt.ShiftModifier else (0.1 if mods & Qt.AltModifier else 1.0)
            dx = step if e.key() == Qt.Key_Right else (-step if e.key() == Qt.Key_Left else 0)
            dy = step if e.key() == Qt.Key_Down else (-step if e.key() == Qt.Key_Up else 0)
            self.nudge_selected(dx, dy)
            return
        if e.key() == Qt.Key_R and self._selected_indices():
            # 顺时针 R；逆时针 Shift+R
            self.rotate_selected(-1 if mods & Qt.ShiftModifier else 1)
            return
        if e.key() == Qt.Key_F and self._selected_indices():
            self.flip_selected()
            return
        super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        if not self.result:
            return
        wx, wy = self.screen_to_world(e.position().x(), e.position().y())
        idx = self._hit(wx, wy)
        if idx is None:
            # 空白处：加辅助线 / 清空辅助线
            menu = QMenu(self)
            act_v = menu.addAction('在此添加垂直辅助线 (X=%.1f)' % wx)
            act_h = menu.addAction('在此添加水平辅助线 (Y=%.1f)' % wy)
            act_clear = menu.addAction('清除全部辅助线 (%d)' % len(self.guides)) if self.guides else None
            chosen = menu.exec(e.globalPos())
            if chosen in (act_v, act_h):
                self._snapshot()
                self.guides.append(('v' if chosen == act_v else 'h',
                                    round((wx if chosen == act_v else wy) / 0.5) * 0.5))
                self._changed()
            elif act_clear is not None and chosen == act_clear:
                self._snapshot()
                self.guides = []
                self.selected_guide = None
                self._changed()
            return
        # 点到盒位上：若不在多选里则改选它
        if idx not in self.selection:
            self.selection = [idx]
            self.selected = idx
        p = self.result.placements[idx]
        multi = len(self._selected_indices())
        menu = QMenu(self)
        act_lock = menu.addAction('解锁' if p.locked else '锁定位置')
        act_rot = menu.addAction('顺时针旋转 90°（R）%s' % ('' if multi <= 1 else ' · 共 %d 个' % multi))
        act_rot_ccw = menu.addAction('逆时针旋转 90°（Shift+R）%s' % ('' if multi <= 1 else ' · 共 %d 个' % multi))
        act_flip = menu.addAction('调头 180°（F）%s' % ('' if multi <= 1 else ' · 共 %d 个' % multi))
        act_del = menu.addAction('恢复此盒位' if p.removed else '删除此盒位（Del）')
        act_zero = menu.addAction('清除微调归位')
        align_acts = []
        if multi >= 2:
            menu.addSeparator()
            for mode, text in (('left', '左对齐'), ('hcenter', '水平居中'), ('right', '右对齐'),
                               ('top', '顶对齐'), ('vcenter', '垂直居中'), ('bottom', '底对齐')):
                align_acts.append((menu.addAction('对齐：' + text), mode))
            dist_h = menu.addAction('水平等距分布')
            dist_v = menu.addAction('垂直等距分布')
        chosen = menu.exec(e.globalPos())
        if chosen is None:
            return
        if chosen == act_lock:
            self._snapshot()
            p.locked = not p.locked
            self._changed()
        elif chosen == act_rot:
            self.rotate_selected(1)
        elif chosen == act_rot_ccw:
            self.rotate_selected(-1)
        elif chosen == act_flip:
            self.flip_selected()
        elif chosen == act_del:
            self.delete_selected()
        elif chosen == act_zero:
            self._snapshot()
            for i in self._selected_indices():
                q = self.result.placements[i]
                q.dx = q.dy = 0.0
            self._changed()
        else:
            for act, mode in align_acts:
                if chosen == act:
                    self.align_selected(mode)
                    break
            else:
                if multi >= 2 and chosen == dist_h:
                    self.distribute_selected('h')
                elif multi >= 2 and chosen == dist_v:
                    self.distribute_selected('v')
        self.update()

    # ── 绘制 ────────────────────────────────────
    def draw_hud(self, p):
        rect = QRectF(RULER + 8, RULER + 3,
                      max(80, self.width() - RULER - 16), 16)
        p.fillRect(rect, QBrush(QColor(255, 255, 255, 205)))
        p.setPen(QColor('#555555'))
        p.setFont(QFont('Microsoft YaHei', 9))
        sel = len(self._selected_indices())
        p.drawText(rect, Qt.AlignLeft,
                   '滚轮缩放 · 空格平移 · Ctrl+拖框选 · R 顺转/Shift+R 逆转 · F 调头 · Ctrl+Z 撤销'
                   + ('　｜　已选 %d 个盒位' % sel if sel else ''))
        if self._toast_text:
            tr = QRectF(rect.left(), rect.bottom() + 4, rect.width(), 18)
            p.fillRect(tr, QBrush(QColor(255, 243, 232, 245)))
            p.setPen(QPen(QColor('#e08a3c'), 1))
            p.drawRect(tr)
            p.setPen(QColor('#a35400'))
            p.setFont(QFont('Microsoft YaHei', 9))
            p.drawText(tr.adjusted(6, 0, -6, 0), Qt.AlignLeft | Qt.AlignVCenter, self._toast_text)

    def _draw_guides(self, p):
        if not self.guides:
            return
        pen = QPen(GUIDE_COLOR, 1, Qt.DashLine)
        p.setPen(pen)
        p.setFont(QFont('Microsoft YaHei', 8))
        for i, (axis, pos) in enumerate(self.guides):
            if axis == 'v':
                sx, _ = self.world_to_screen(pos, 0)
                p.drawLine(sx, RULER, sx, self.height())
                p.drawText(QRectF(sx + 2, RULER + 2, 60, 14), Qt.AlignLeft, 'X %.1f' % pos)
            else:
                _, sy = self.world_to_screen(0, pos)
                p.drawLine(RULER, sy, self.width(), sy)
                p.drawText(QRectF(RULER + 2, sy - 15, 60, 14), Qt.AlignLeft, 'Y %.1f' % pos)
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
        r = self.result
        if not r:
            p.setPen(QColor('#aaa'))
            f = QFont('Microsoft YaHei', 12); p.setFont(f)
            p.drawText(self.rect(), Qt.AlignCenter, '点「重新拼版」生成大版画板')
            return
        # 纸张
        a = self.world_to_screen(0, 0)
        b = self.world_to_screen(r.sheet_w, r.sheet_h)
        p.fillRect(QRectF(a[0], a[1], b[0] - a[0], b[1] - a[1]), QBrush(QColor('#ffffff')))
        p.setPen(QPen(QColor('#333'), 2))
        p.drawRect(QRectF(a[0], a[1], b[0] - a[0], b[1] - a[1]))
        # 可印刷区（点线框）+ 叼口带（淡黄）：与 PDF 导出取同一个 printable_rect
        prm = r.params
        margin = prm.get('margin', 8)
        gripper = prm.get('gripper', 12)
        bleed = prm.get('bleed', 3)
        edge = prm.get('gripper_edge', 'bottom')
        px0, py0, px1, py1 = printable_rect(r.sheet_w, r.sheet_h, margin, gripper, edge)
        if gripper > 0:
            band = {
                'top': (margin, margin, r.sheet_w - margin, py0),
                'bottom': (margin, py1, r.sheet_w - margin, r.sheet_h - margin),
                'left': (margin, margin, px0, r.sheet_h - margin),
                'right': (px1, margin, r.sheet_w - margin, r.sheet_h - margin),
            }.get(edge, (margin, py1, r.sheet_w - margin, r.sheet_h - margin))
            p.setPen(QPen(QColor('#c8a000'), 1, Qt.DashLine))
            p.setBrush(QBrush(QColor(255, 240, 190, 110)))
            p.drawRect(_sheet_rect(self, *band))
            p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor('#b0b0b0'), 1, Qt.DotLine))
        p.drawRect(_sheet_rect(self, px0, py0, px1, py1))
        # 盒位（批量绘制刀线：收集所有可见线段，按线型一次画出）
        vx0, vy0 = self.screen_to_world(0, 0)
        vx1, vy1 = self.screen_to_world(self.width(), self.height())
        batches = {k: [] for k in COLORS}
        sel_set = set(self._selected_indices())
        self._sel_paths = []
        for i, pl in enumerate(r.placements):
            try:
                self._draw_placement(p, i, pl, bleed, batches, (vx0, vy0, vx1, vy1), i in sel_set)
            except Exception:
                # 单个盒位画不出来（脏刀线/异常命中）也不许拖垮整块画板：
                # 刀线是循环结束后统一画的，这里让它继续收集其余盒位。
                continue
        # 刀线永远全量画：以前「拖动中跳过刀线」会省 0（实测 159ms→137ms），
        # 却让「松手事件丢失」的拖动状态把整块画板永久留白（1210 回归）。
        for kind, lines in batches.items():
            if lines:
                p.setPen(self._pens[kind])
                p.drawLines(lines)
        # 选中高亮描边最后画：沿刀线轮廓，不被刀线盖住
        if self._sel_paths:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor('#2f7fd1'), 1.6))
            for path in self._sel_paths:
                p.drawPath(path)
        # 辅助线画在盒位之上：对位时要看得见
        self._draw_guides(p)
        # 框选矩形
        if self._marquee_start and self._marquee_end:
            a2 = self.world_to_screen(*self._marquee_start)
            b2 = self.world_to_screen(*self._marquee_end)
            p.setPen(QPen(SEL_COLOR, 1, Qt.DashLine))
            p.setBrush(QBrush(QColor(224, 145, 42, 28)))
            p.drawRect(QRectF(QPointF(*a2), QPointF(*b2)).normalized())
            p.setBrush(Qt.NoBrush)
        # 叼口文字
        p.setPen(QColor('#c8a000'))
        f = QFont('Microsoft YaHei', 9); p.setFont(f)
        p.drawText(QRectF(a[0], a[1] - 16, b[0] - a[0], 16), Qt.AlignLeft,
                   '纸张 %gx%gmm　叼口 %g（%s）　出血 %g　边距 %g'
                   % (r.sheet_w, r.sheet_h, gripper,
                      {'top': '上', 'bottom': '下', 'left': '左', 'right': '右'}.get(edge, '下'),
                      bleed, margin))

    def _draw_placement(self, p, i, pl, bleed, batches, view, sel):
        x, y, w, h = pl.rx, pl.ry, pl.w, pl.h
        a = self.world_to_screen(x, y)
        b = self.world_to_screen(x + w, y + h)
        rect = QRectF(a[0], a[1], b[0] - a[0], b[1] - a[1])
        if pl.removed:
            p.setPen(QPen(QColor('#ddd'), 1, Qt.DashLine))
            p.drawRect(rect)
            p.drawLine(a[0], a[1], b[0], b[1])
            p.drawLine(b[0], a[1], a[0], b[1])
            return
        vx0, vy0, vx1, vy1 = view
        # 盒位自身不在视口则跳过其全部线段
        visible = not (pl.rx > vx1 or pl.rx + pl.w < vx0 or pl.ry > vy1 or pl.ry + pl.h < vy0)
        segs = self._place_segs(i) if visible and self.segments else []
        # 选中：按刀线轮廓整体铺一层淡蓝（不是外接方块），描边在 draw() 里最后统一画
        if sel:
            path = self._outline_path(segs, to_screen=True)
            if path is not None:
                p.fillPath(path, QBrush(QColor(232, 242, 255, 120)))
                self._sel_paths.append(path)
            else:
                p.fillRect(rect, QBrush(QColor(232, 242, 255, 90)))
        # 内部刀版线段：几何位置只从 core.impose.placed_segments 取（PDF 导出用的是同一个函数）
        for x1, y1, x2, y2, kind in segs:
            sx1, sy1 = self.world_to_screen(x1, y1)
            sx2, sy2 = self.world_to_screen(x2, y2)
            batches[kind].append(QLineF(QPointF(sx1, sy1), QPointF(sx2, sy2)))
        # 序号 + 锁定/旋转角度标记（角度按 0/90/180/270 显示，方便确认转到了哪一档）
        p.setPen(QColor('#2f7fd1') if sel else QColor('#999'))
        f = QFont('Microsoft YaHei', 8); p.setFont(f)
        marks = []
        if pl.locked:
            marks.append('锁')
        if rot_angle(pl):
            marks.append('%d°' % rot_angle(pl))
        p.drawText(QRectF(a[0], a[1], min(56, rect.width()), 14), Qt.AlignLeft,
                   '%d' % (i + 1) + (' [' + ' '.join(marks) + ']' if marks else ''))
