# -*- coding: utf-8 -*-
"""盒型刀版几何校验：对每种盒型 × 多组尺寸做可生产性必要条件检查。

规则（刀版可生产的必要条件）：
  R1 刀线外轮廓每个顶点度数必须为 2（闭合环：无开口、无三岔）。
     孤立短线（两端都不与其它刀线相连，如齿刀撕拉线）不计入轮廓。
  R2 压痕线端点必须落在刀线轮廓上或另一条压痕线上（不能悬空）。
  R3 不允许完全重合的重复刀线（重复刀线 = 模切重刀）。
  R4 不允许短于 0.5mm 的碎线（圆弧离散产生的碎线会让割样机走空刀）。
可独立运行：python _selftest_dieline_geom.py
"""
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.dieline import box, KIND_LIST, KIND_NAMES, LINE_CUT, LINE_CREASE, LINE_GLUE

TOL = 0.015          # 顶点聚类容差（坐标保留 2 位小数）
SIZES = [(100.0, 60.0, 120.0), (120.0, 80.0, 50.0), (200.0, 150.0, 50.0),
         (60.0, 40.0, 30.0), (300.0, 200.0, 150.0), (40.0, 40.0, 20.0),
         (30.0, 40.0, 20.0), (11.7, 10.1, 36.3)]   # 含 W>L 换向与极小尺寸（锁钩/开口回归）


def _clusters(points):
    """把相距 ≤ TOL 的端点归为同一顶点，返回每个端点的簇号。"""
    grid, reps, ids = {}, [], []
    for p in points:
        cx, cy = math.floor(p[0]), math.floor(p[1])
        found = -1
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for cid in grid.get((cx + dx, cy + dy), ()):
                    q = reps[cid]
                    if abs(q[0] - p[0]) <= TOL and abs(q[1] - p[1]) <= TOL:
                        found = cid
                        break
                if found >= 0:
                    break
            if found >= 0:
                break
        if found < 0:
            found = len(reps)
            reps.append(p)
            grid.setdefault((cx, cy), []).append(found)
        ids.append(found)
    return ids, len(reps)


def _pt_seg_dist(p, a, b):
    px, py = p
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _on(p, segs):
    return any(_pt_seg_dist(p, (s[0], s[1]), (s[2], s[3])) <= 0.02 for s in segs)


def audit(g, min_seg=0.5):
    issues = []
    segs = g.segments
    cuts = [(s.x1, s.y1, s.x2, s.y2) for s in segs if s.kind == LINE_CUT]
    creases = [(s.x1, s.y1, s.x2, s.y2) for s in segs if s.kind == LINE_CREASE]

    # R4 碎线
    short = sum(1 for s in segs if math.hypot(s.x2 - s.x1, s.y2 - s.y1) < min_seg - 1e-9)
    if short:
        issues.append('R4 碎线(<%.1fmm) %d 条' % (min_seg, short))

    # R5 刀线自交（真正交叉，共端点的几何相邻段跳过）
    from core.validate import _seg_intersect
    def _near(p, q):
        return (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 <= 1e-4
    x5 = 0
    for i in range(len(cuts)):
        a = cuts[i]
        ea = ((a[0], a[1]), (a[2], a[3]))
        for j in range(i + 1, len(cuts)):
            b = cuts[j]
            eb = ((b[0], b[1]), (b[2], b[3]))
            if any(_near(p, q) for p in ea for q in eb):
                continue
            if _seg_intersect(a, b):
                x5 += 1
    if x5:
        issues.append('R5 刀线自交 %d 处' % x5)

    # R3 重复刀线
    pts = []
    for c in cuts:
        pts += [(c[0], c[1]), (c[2], c[3])]
    ids, _ = _clusters(pts)
    seen, dup = {}, 0
    for i, c in enumerate(cuts):
        k = tuple(sorted((ids[2 * i], ids[2 * i + 1])))
        seen[k] = seen.get(k, 0) + 1
    dup = sum(n - 1 for n in seen.values() if n > 1)
    if dup:
        issues.append('R3 重复刀线 %d 条' % dup)

    # R1 轮廓闭合：剔除孤立短线 / 齿刀链（齿刀短线在折线处会接成短链，
    # 按连通组件识别：开放链且全段 ≤3mm 视为齿刀；孤立单段沿用旧规则）后每个顶点度数为 2
    deg = {}
    adj = {}
    for i in range(len(cuts)):
        a, b = ids[2 * i], ids[2 * i + 1]
        deg[a] = deg.get(a, 0) + 1
        deg[b] = deg.get(b, 0) + 1
        adj.setdefault(a, []).append(i)
        adj.setdefault(b, []).append(i)
    seen_seg, mark_set = set(), set()
    for s0 in range(len(cuts)):
        if s0 in seen_seg:
            continue
        comp, stack = [], [s0]
        verts = set()
        while stack:
            i = stack.pop()
            if i in seen_seg:
                continue
            seen_seg.add(i)
            comp.append(i)
            for cid in (ids[2 * i], ids[2 * i + 1]):
                verts.add(cid)
                for j in adj.get(cid, ()):
                    if j not in seen_seg:
                        stack.append(j)
        # 组件局部度数
        ldeg = {}
        for i in comp:
            for cid in (ids[2 * i], ids[2 * i + 1]):
                ldeg[cid] = ldeg.get(cid, 0) + 1
        ends = sum(1 for n in ldeg.values() if n == 1)
        is_path = ends == 2 and all(n <= 2 for n in ldeg.values())
        all_short = all(math.hypot(cuts[i][2] - cuts[i][0], cuts[i][3] - cuts[i][1]) <= 3.0 + 1e-9
                        for i in comp)
        if is_path and (len(comp) == 1 or all_short):
            mark_set.update(comp)
    body = [c for i, c in enumerate(cuts) if i not in mark_set]
    deg2 = {}
    for i, c in enumerate(cuts):
        if i in mark_set:
            continue
        for cid in (ids[2 * i], ids[2 * i + 1]):
            deg2[cid] = deg2.get(cid, 0) + 1
    open_pts = [c for c, n in deg2.items() if n == 1]
    tpts = [c for c, n in deg2.items() if n > 2]
    if open_pts:
        issues.append('R1 轮廓开口 %d 处' % len(open_pts))
    if tpts:
        issues.append('R1 三岔/交点 %d 处' % len(tpts))

    # R2 压痕悬空
    float_n = 0
    for x1, y1, x2, y2 in creases:
        for p in ((x1, y1), (x2, y2)):
            if not _on(p, body) and not _on(p, creases):
                float_n += 1
    if float_n:
        issues.append('R2 压痕端点悬空 %d 处' % float_n)
    return issues, len(mark_set)


def run(verbose=False):
    bad, total, mark_total = 0, 0, 0
    for k in KIND_LIST:
        for (L, W, H) in SIZES:
            total += 1
            g = box(k, L, W, H)
            iss, nm = audit(g)
            mark_total += nm
            if iss:
                bad += 1
                print('[FAIL] %-10s %-9s %gx%gx%g 线段%3d  %s'
                      % (k, KIND_NAMES[k], L, W, H, len(g.segments), '; '.join(iss)))
            elif verbose:
                print('[OK  ] %-10s %-9s %gx%gx%g 线段%3d' % (k, KIND_NAMES[k], L, W, H, len(g.segments)))
    print('\n%d/%d 组（%d 盒型 × %d 组尺寸）存在几何问题；孤立短线(齿刀/切口) %d 条'
          % (bad, total, len(KIND_LIST), len(SIZES), mark_total))
    bad += run_frags()
    bad += run_param_edges()
    return bad


# R4 碎线回归：倒角/台阶接缝的亚毫米残留台阶段（瓦楞厚纸 T / 极小尺寸）。
# 这些组合曾被随机扫描探针命中过 R4，焊接吸收（core/dieline._weld_fragments）后必须保持 0。
FRAG_CASES = [
    ('crashlock', 15.4, 10.3, 10.9, 4.5), ('crashlock', 52.6, 10.5, 13.2, 1.6),
    ('drawer', 16.6, 38.6, 5.7, 4.7), ('drawer', 18.7, 53.3, 5.1, 3.7),
    ('shelf', 44.3, 47.4, 5.2, 1.0), ('zip', 36.4, 226.8, 23.8, 0.6),
    ('gable', 33.0, 44.2, 11.7, 3.7), ('display', 28.6, 47.2, 15.8, 1.8),
    ('mailer', 49.7, 50.0, 53.0, 3.0), ('zip', 26.5, 56.3, 8.9, 0.2),
]


def run_frags():
    """碎线吸收回归：链内 <0.5mm 碎线必须为 0（孤立齿刀牙允许保留）。"""
    bad = 0
    for k, L, W, H, T in FRAG_CASES:
        g = box(k, L, W, H, overrides={'T': T})
        ends = {}
        for i, s in enumerate(g.segments):
            ends.setdefault((s.x1, s.y1), []).append(i)
            ends.setdefault((s.x2, s.y2), []).append(i)
        for i, s in enumerate(g.segments):
            ln = math.hypot(s.x2 - s.x1, s.y2 - s.y1)
            if ln >= 0.5 - 1e-9:
                continue
            nA = [j for j in ends.get((s.x1, s.y1), ()) if j != i]
            nB = [j for j in ends.get((s.x2, s.y2), ()) if j != i]
            if nA or nB:
                bad += 1
                print('[FAIL] R4 链内碎线 %s %gx%gx%g T%g seg#%d len=%.3f'
                      % (k, L, W, H, T, i, ln))
        r4 = [x for x in audit(g)[0] if x.startswith('R4')]
        if r4:
            bad += 1
            print('[FAIL] R4 audit %s %gx%gx%g T%g : %s' % (k, L, W, H, T, r4))
    print('\nR4 碎线回归（%d 案例）：%s'
          % (len(FRAG_CASES), '全清 0 残留' if not bad else '%d 处残留' % bad))
    return bad


# 参数联动边界回归：schema 合法但极端组合下，结构参数不得撑破几何（R1 开口 / R5 自交）。
# 来源：属性模糊测试（_bug排查/fuzz_props_1130.py P9）命中，修复后锁回归。
PARAM_EDGE_CASES = [
    # 手提盒：提手孔长曾被硬钳到 16mm，反超面板宽 L=12 → 孔四边穿面板刀线（8 处自交）
    ('gable', 12.0, 200.0, 60.0, {'T': 3.0, 'roof_slope': 1517.1, 'glue_w': 0, 'handle_l': 604.0}),
    # 手提盒：极小箱 + 全参数顶到 schema 上限
    ('gable', 10.0, 10.0, 10.0, {'T': 5.0, 'handle_l': 2000, 'roof_slope': 2000, 'roof_flap': 2000}),
    ('gable', 24.0, 40.0, 60.0, {'T': 0.1, 'handle_l': 0, 'handle_h': 24}),
    # 枕头盒：缺口深 0.9×tr 曾被 0.2L 单独限制，fd=6 时深 13mm 扎穿盒身，上下缺口互交
    ('pillow', 200.0, 40.0, 12.0, {'T': 2.0, 'flap_d': 6, 'thumb_r': 14.72}),
    ('pillow', 10.0, 10.0, 5.0, {'T': 5.0, 'flap_d': 6, 'thumb_r': 30}),
    ('pillow', 300.0, 150.0, 200.0, {'T': 0.1, 'flap_d': 240, 'thumb_r': 30}),
    # 自动锁底：step 曾按未压缩的 D0 取值，D 被 min(2R−gl) 压小后 step 超界，
    # 台阶顶点 y=H+R+step 冲出翼顶 y=H+D → 与翼顶线交叉（2 处自交）
    ('crashlock', 15.0, 10.0, 120.0, {'T': 3.0, 'tuck_h': 98.07, 'lock_step': 4.051, 'major_depth': 300}),
    ('crashlock', 12.0, 8.0, 40.0, {'lock_step': 100, 'major_depth': 300}),
    ('crashlock', 8.0, 6.0, 30.0, {'lock_step': 10, 'major_depth': 300, 'T': 3.0}),
]


def run_param_edges():
    """参数联动边界：每个案例预检/审计不得出现 R1 开口或 R5 自交。"""
    bad = 0
    for k, L, W, H, ov in PARAM_EDGE_CASES:
        g = box(k, L, W, H, overrides=ov)
        iss = [i for i in audit(g)[0] if i.startswith(('R1', 'R5'))]
        if iss:
            bad += 1
            print('[FAIL] 参数边界 %s %gx%gx%g %r : %s' % (k, L, W, H, ov, iss))
    print('\n参数联动边界回归（%d 案例）：%s'
          % (len(PARAM_EDGE_CASES), '全过' if not bad else '%d 处问题' % bad))
    return bad


if __name__ == '__main__':
    sys.exit(1 if run('-v' in sys.argv) else 0)
