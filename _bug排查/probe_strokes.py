# -*- coding: utf-8 -*-
"""探针：把 PDF 里所有「描边路径」按 颜色 + 线宽 + 虚线 分组统计。

客户稿常把刀线直接画在图案上（细描边），而不是做成 dao 专色层。
这些线的特征是「线宽特别细」+「颜色固定」，正是可识别的锚点。
"""
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from pypdf import PdfReader
from pypdf.generic import ContentStream


def opname(op):
    return op.decode('latin-1') if isinstance(op, bytes) else str(op)


def sep_name(cs):
    try:
        o = cs.get_object() if hasattr(cs, 'get_object') else cs
        if isinstance(o, list) and len(o) >= 2 and opname(o[0]) == '/Separation':
            return opname(o[1]).lstrip('/')
    except Exception:
        pass
    return None


class Scan:
    def __init__(self, reader):
        self.reader = reader
        self.ctm = [1, 0, 0, 1, 0, 0]
        self.paths = []           # (stroke_color, width, dashed, [(x1,y1,x2,y2)...])
        self.cs_map = {}
        self.spots = set()

    def mul(self, m1, m2):
        a, b, c, d, e, f = m1
        A, B, C, D, E, F = m2
        return (a*A+c*B, b*A+d*B, a*C+c*D, b*C+d*D, a*E+c*F+e, b*E+d*F+f)

    def ap(self, x, y):
        a, b, c, d, e, f = self.ctm
        return (a*x+c*y+e, b*x+d*y+f)

    def run(self, content, resources, depth=0):
        if depth > 6:
            return
        ops = content.operations
        res = resources.get_object() if hasattr(resources, 'get_object') else (resources or {})
        xobjs = {}
        try:
            xo = res.get('/XObject')
            if xo is not None:
                xobjs = xo.get_object()
        except Exception:
            pass
        try:
            csd = res.get('/ColorSpace')
            if csd is not None:
                csd = csd.get_object() if hasattr(csd, 'get_object') else csd
                for k, v in csd.items():
                    n = sep_name(v)
                    if n:
                        self.cs_map[opname(k).lstrip('/')] = n
                        self.spots.add(n)
        except Exception:
            pass

        stack = []
        color = ('none',)
        width = 1.0
        dash = False
        path, sub = [], None

        def flush(op):
            nonlocal path, sub
            if path and op in ('S', 's', 'B', 'b', 'B*', 'b*'):
                segs = []
                for p1, p2 in path:
                    a = self.ap(*p1)
                    b = self.ap(*p2)
                    if abs(a[0]-b[0]) < 1e-9 and abs(a[1]-b[1]) < 1e-9:
                        continue
                    segs.append((a[0], a[1], b[0], b[1]))
                if segs:
                    self.paths.append((color, round(width, 3), dash, segs))
            path, sub = [], None

        for operands, operator in ops:
            o = opname(operator)
            try:
                if o == 'q':
                    stack.append((self.ctm, color, width))
                elif o == 'Q':
                    if stack:
                        self.ctm, color, width = stack.pop()
                elif o == 'w' and len(operands) == 1:
                    width = float(operands[0])
                elif o == 'd' and len(operands) == 2:
                    arr = operands[0]
                    arr = arr.get_object() if hasattr(arr, 'get_object') else arr
                    dash = any(float(v) > 0 for v in arr)
                elif o == 'cm' and len(operands) == 6:
                    self.ctm = self.mul(self.ctm, [float(x) for x in operands])
                elif o in ('cs', 'CS') and len(operands) == 1:
                    nm = opname(operands[0]).lstrip('/')
                    color = ('spot', self.cs_map.get(nm, nm))
                elif o in ('scn', 'SCN') and operands:
                    nm = opname(operands[-1]).lstrip('/')
                    try:
                        float(nm)
                        color = color if color[0] == 'spot' else ('?' + nm,)
                    except ValueError:
                        color = ('spot', self.cs_map.get(nm, nm))
                elif o == 'k' and len(operands) == 4:
                    color = ('cmyk',) + tuple(round(float(x), 3) for x in operands)
                elif o == 'g' and len(operands) == 1:
                    color = ('gray', round(float(operands[0]), 3))
                elif o in ('rg', 'RG') and len(operands) == 3:
                    color = ('rgb',) + tuple(round(float(x), 3) for x in operands)
                elif o in ('K',) and len(operands) == 4:
                    color = ('cmyk',) + tuple(round(float(x), 3) for x in operands)
                elif o == 'm' and len(operands) == 2:
                    flush('n')
                    sub = (float(operands[0]), float(operands[1]))
                    path = [(sub, sub)]
                elif o == 'l' and len(operands) == 2 and sub is not None:
                    p = (float(operands[0]), float(operands[1]))
                    path.append((path[-1][1] if path else sub, p))
                elif o in ('c', 'v', 'y') and len(operands) >= 4 and sub is not None:
                    idx = 4 if o == 'c' else 2
                    p = (float(operands[idx]), float(operands[idx+1]))
                    path.append((path[-1][1] if path else sub, p))
                elif o == 're' and len(operands) == 4:
                    x, y, ww, hh = [float(t) for t in operands]
                    cs = [(x, y), (x+ww, y), (x+ww, y+hh), (x, y+hh)]
                    for i in range(4):
                        path.append((cs[i], cs[(i+1) % 4]))
                elif o == 'h':
                    if path and sub:
                        path.append((path[-1][1], sub))
                    sub = None
                elif o in ('S', 's', 'f', 'F', 'f*', 'B', 'b', 'B*', 'b*', 'n', 'W', 'W*'):
                    flush(o)
                elif o == 'Do' and len(operands) == 1:
                    flush('n')
                    xn = opname(operands[0]).lstrip('/')
                    try:
                        xo = xobjs[xn].get_object()
                        if xo.get('/Subtype') == '/Form':
                            xres = xo.get('/Resources', res)
                            try:
                                xc = ContentStream(xo, self.reader)
                            except Exception:
                                xc = xo
                            self.run(xc, xres, depth + 1)
                    except Exception:
                        pass
            except Exception:
                pass


def main(path):
    reader = PdfReader(path)
    sc = Scan(reader)
    for pg in reader.pages:
        res = pg.get('/Resources', {})
        cont = pg.get_contents()
        if cont is None:
            continue
        if not isinstance(cont, list):
            cont = [cont]
        for c in cont:
            co = c.get_object()
            try:
                st = ContentStream(co, reader)
            except Exception:
                st = co
            sc.run(st, res, 0)

    print('专色:', sorted(sc.spots))
    print('描边路径总数:', len(sc.paths))
    groups = defaultdict(lambda: [0, 0])
    for color, width, dash, segs in sc.paths:
        k = (color, width, dash)
        groups[k][0] += 1
        groups[k][1] += len(segs)
    print('\n%-42s %6s %8s %6s' % ('颜色', '线宽pt', '段数', '虚线'))
    for (color, width, dash), (n, nseg) in sorted(groups.items(), key=lambda t: -t[1][1]):
        print('%-42s %6.3f %8d %6s   (%d 条路径)'
              % (str(color), width, nseg, dash, n))


main(sys.argv[1] if len(sys.argv) > 1 else r'D:\印刷制版工作台_完整包\桃酥12.1(2).pdf')
