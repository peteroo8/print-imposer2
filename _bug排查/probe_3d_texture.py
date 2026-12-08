# -*- coding: utf-8 -*-
"""3D 贴图链路体检：找出「几何上必然错位」的面板（开发用）。

用法：python _bug排查/probe_3d_texture.py

查三件事，都是"不需要看渲染图就能判定"的硬缺陷：
  1. 凹面板的质心落在多边形外 → 质心扇形三角化会把三角形画到面板外，
     三角形内的纹理采样自然也取自面板外（贴图错位）。
  2. 面板孤立：没被任何压痕连上，`_fold_from` 的 BFS 到不了它，
     它既不画也不贴（表现为"少一块/图案不全"）。
  3. 压痕成环：E - V + C > 0 时，生成树传播只走其中一棵，非树边两侧
     在折完后对不上（闭合约束没被满足）。
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.dieline import box, KIND_NAMES
from core.fold3d import build_panels, fold


def _signed_area(p):
    s = 0.0
    n = len(p)
    for i in range(n):
        x1, y1 = p[i]
        x2, y2 = p[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s * 0.5


def is_concave(p):
    """叉积符号是否不一致（共线点不算）。"""
    n = len(p)
    if n < 4:
        return False
    area = _signed_area(p)
    sgn = 1.0 if area > 0 else -1.0
    pos = neg = 0
    for i in range(n):
        ax, ay = p[i]
        bx, by = p[(i + 1) % n]
        cx, cy = p[(i + 2) % n]
        cr = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
        if cr * sgn > 1e-9:
            pos += 1
        elif cr * sgn < -1e-9:
            neg += 1
    return pos > 0 and neg > 0


def point_in_poly(pt, p):
    """射线法。点在边界上算在内。"""
    x, y = pt
    n = len(p)
    inside = False
    for i in range(n):
        x1, y1 = p[i]
        x2, y2 = p[(i + 1) % n]
        # 落在边上
        cr = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
        if abs(cr) < 1e-7 and min(x1, x2) - 1e-7 <= x <= max(x1, x2) + 1e-7 \
                and min(y1, y2) - 1e-7 <= y <= max(y1, y2) + 1e-7:
            return True
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xi > x:
                inside = not inside
    return inside


def cycles_of(n_panels, creases):
    """压痕图的独立环数 = E - V + C。"""
    parent = list(range(n_panels))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    vs, edges = set(), 0
    for (_ka, _kb), i, j in creases:
        vs.add(i)
        vs.add(j)
        edges += 1
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj
    comps = len({find(v) for v in vs}) if vs else 0
    return edges - len(vs) + comps, len(vs)


def check(name, g):
    pan = build_panels(g.segments)
    if not len(pan):
        return None
    faces, _lines, order = fold(pan, 90.0, with_index=True)
    bad_concave, bad_centroid = [], []
    for i, poly in enumerate(pan.polys):
        if is_concave(poly):
            bad_concave.append(i)
            cx = sum(q[0] for q in poly) / len(poly)
            cy = sum(q[1] for q in poly) / len(poly)
            if not point_in_poly((cx, cy), poly):
                bad_centroid.append(i)
    cyc, nv = cycles_of(len(pan), pan.creases)
    orphan = [i for i in range(len(pan)) if i not in set(order)]
    return dict(name=name, panels=len(pan), drawn=len(faces),
                concave=bad_concave, centroid_out=bad_centroid,
                orphan=orphan, cycles=cyc, edges=len(pan.creases), verts=nv)


def main():
    rows = []
    for k in KIND_NAMES:
        for (L, W, H) in ((120, 80, 50),):
            try:
                g = box(k, L, W, H)
                r = check(k, g)
            except Exception as e:
                print('EXC %-14s %s: %s' % (k, type(e).__name__, e))
                continue
            if r:
                r['kind'] = KIND_NAMES[k]
                rows.append(r)

    print('%-14s %-10s %6s %6s %6s %6s %6s' %
          ('key', '盒型', '面板', '凹', '质心外', '孤立', '环'))
    print('-' * 62)
    hard = 0
    for r in rows:
        flag = ''
        if r['centroid_out'] or r['orphan'] or r['cycles'] > 0:
            hard += 1
            flag = '  <=='
        print('%-14s %-10s %6d %6d %6d %6d %6d%s' % (
            r['name'], r['kind'][:10], r['panels'], len(r['concave']),
            len(r['centroid_out']), len(r['orphan']), r['cycles'], flag))
        for i in r['centroid_out']:
            print('      质心在外：面板 #%d' % i)
        for i in r['orphan']:
            print('      孤立：面板 #%d' % i)
    print('\n有硬缺陷的盒型：%d / %d' % (hard, len(rows)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
