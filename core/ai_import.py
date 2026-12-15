# -*- coding: utf-8 -*-
"""导入厂里真实 AI/PDF 文件的刀版（dao / Die cut 专色层）。

真实生产刀版千差万别（提手孔、撕裂线、卡扣、圆角、开窗），
无法用参数化盒型库 1:1 还原。本模块直接读取 Illustrator PDF 兼容文件
里的 dao / Die cut 专色路径，转成可显示、可拼版、可导出的 Dieline。

依赖 pypdf（纯 Python）。坐标：PDF 原点是左下、y 向上，而画布是左上、
y 向下，所以这里统一按 `y' = (MediaBox 顶 - y)` 翻转。不翻的话导入的刀版
是上下镜像的——盒子上下近似对称时看不出来，一贴图案就错位（12-03 实测
jasmine 五款内托，不翻 y 时刀线与图案整体错开一个盒高）。
"""
import math

from core.dieline import Dieline, Seg, LINE_CUT, LINE_CREASE, self_check

# 注意：pypdf 一定要在函数里导入，不能放模块顶层。
# 它导入时要做一次 jbig2dec 的 PATH 扫描（这台机器上 550 次 stat、约 0.24s），
# 加上自身模块量，实测 `import pypdf` 780~830ms。而本模块被 ui.plate_page /
# core.clientdoc 在启动时就导入，放在顶层等于让每次启动都白白付掉这笔钱——
# 用户只是要算个报价、根本没打开 PDF 的时候也一样。
# 因此下面几处都是「用到 PDF 时才 import」。改回去会让启动慢将近 1 秒。

DIE_WORDS = ['dao', 'die', 'cut', '刀', 'crease', 'fold', '折', 'glue', '糊', '粘', '模切']
CREASE_WORDS = ['crease', 'fold', '压', '折', '痕']
MM = 25.4 / 72.0


def _opname(op):
    return op.decode('latin-1') if isinstance(op, bytes) else str(op)


def _is_num(v):
    try:
        float(_opname(v))
        return True
    except (TypeError, ValueError):
        return False


def _is_die(name):
    n = (name or '').lower()
    return any(k in n for k in DIE_WORDS)


def _is_crease_name(name):
    """专色名本身就是压痕（如「压痕线」「crease」）——同一层里也会出现。"""
    n = (name or '').lower()
    return any(k in n for k in CREASE_WORDS)


def _sep_name(cs):
    try:
        o = cs.get_object() if hasattr(cs, 'get_object') else cs
        if isinstance(o, list) and len(o) >= 2 and _opname(o[0]) == '/Separation':
            return _opname(o[1]).lstrip('/')
    except Exception:
        pass
    return None


class _Extractor:
    def __init__(self, reader, keep_all=False):
        self.reader = reader
        self.segs = []
        self.spots = set()
        self.ctm = [1, 0, 0, 1, 0, 0]
        self.dash = False          # 当前是否虚线：PDF 里压痕普遍用虚线画
        self.widths = set()        # 出现过的线宽（pt），只用于给用户提示
        # keep_all=True 时把所有「描边」路径（不分颜色）也收一份，
        # 给 core.die_extract 用：客户稿常把刀线当普通描边画在图案上，
        # 没有专色层可认，只能按线宽/线色/几何反推。
        self.keep_all = bool(keep_all)
        self.all = []              # [(颜色键, 线宽pt, 虚线, [(x1,y1,x2,y2)...])]
        self._allpend = []         # 还没画完的子路径
        self._cs = ''              # 当前颜色空间名（ICCBased 专色名也在这里）
        self._col = ()             # 当前颜色分量

    def _mul(self, m1, m2):
        a, b, c, d, e, f = m1
        A, B, C, D, E, F = m2
        return (a*A+c*B, b*A+d*B, a*C+c*D, b*C+d*D, a*E+c*F+e, b*E+d*F+f)

    def _apply(self, x, y):
        a, b, c, d, e, f = self.ctm
        return (a*x+c*y+e, b*x+d*y+f)

    def extract(self, content, resources, depth=0):
        from pypdf.generic import ContentStream     # 延迟导入：见文件头说明
        if depth > 8:
            return
        try:
            ops = content.operations
        except Exception:
            return
        res = resources.get_object() if hasattr(resources, 'get_object') else (resources or {})
        cs_map, xobjs = {}, {}
        try:
            xo = res.get('/XObject')
            if xo is not None:
                xobjs = xo.get_object()
        except Exception:
            pass
        try:
            csd = res.get('/ColorSpace')
            if csd is not None:
                # 资源字典不一定是 pypdf 的间接对象，普通 dict 也要能读
                csd = csd.get_object() if hasattr(csd, 'get_object') else csd
                for k, v in csd.items():
                    n = _sep_name(v)
                    if n:
                        cs_map[_opname(k).lstrip('/')] = n
                        self.spots.add(n)
        except Exception:
            pass

        cur, cur_w = None, 1.0
        stack, path, sub = [], [], None

        def die_color():
            return bool(cur and cur[0] == 'spot' and _is_die(cur[1]))

        def die_kind():
            """这条路径该记成刀线还是压痕。

            两条判据：专色名带 crease/fold/压/折 → 压痕；路径带虚线 → 压痕。
            以前一律记 LINE_CUT，导出的刀版 PDF/DXF 里折线画成实线，
            刀模厂照着做会把该折的地方切穿。
            """
            if not die_color():
                return None
            if self.dash or _is_crease_name(cur[1]):
                return LINE_CREASE
            return LINE_CUT

        def _xform(seq):
            out = []
            for p1, p2 in seq:
                X1, Y1 = self._apply(*p1)
                X2, Y2 = self._apply(*p2)
                if abs(X2 - X1) < 1e-9 and abs(Y2 - Y1) < 1e-9:
                    continue
                out.append((X1, Y1, X2, Y2))
            return out

        def flush(op=''):
            nonlocal path, sub
            kind = die_kind()
            if kind:
                for X1, Y1, X2, Y2 in _xform(path):
                    self.segs.append((X1, Y1, X2, Y2, kind))
            if self.keep_all:
                rec = _xform(path)
                if op in ('S', 's', 'B', 'b', 'B*', 'b*'):
                    # 一条 path 可以有好几个子路径（m...l...m...l...S），
                    # 前面那些子路径已经在自述时攒进 _allpend，这里合并成一条
                    rec = self._allpend + rec
                    if rec:
                        self.all.append(((self._cs, self._col), cur_w, self.dash, rec))
                    self._allpend = []
                elif op == '':
                    self._allpend.extend(rec)       # 还有子路径没画完
                else:
                    self._allpend = []              # 填充/n：不是描边，丢掉
            path, sub = [], None

        for operands, operator in ops:
            o = _opname(operator)
            try:
                if o == 'q':
                    stack.append((self.ctm, cur, cur_w, self._cs, self._col))
                elif o == 'Q':
                    if stack:
                        self.ctm, cur, cur_w, self._cs, self._col = stack.pop()
                elif o == 'd' and len(operands) == 2:
                    arr = operands[0]
                    try:
                        arr = arr.get_object() if hasattr(arr, 'get_object') else arr
                        self.dash = any(float(v) > 0 for v in arr)
                    except Exception:
                        self.dash = False
                elif o == 'w' and len(operands) == 1:
                    try:
                        self.widths.add(round(float(operands[0]), 3))
                    except Exception:
                        pass
                elif o == 'cm' and len(operands) == 6:
                    self.ctm = self._mul(self.ctm, [float(x) for x in operands])
                elif o in ('cs', 'CS') and len(operands) == 1:
                    nm = _opname(operands[0]).lstrip('/')
                    self._cs, self._col = nm, ()
                    sn = cs_map.get(nm)
                    if sn:
                        cur = ('spot', sn)
                        self.spots.add(sn)
                elif o in ('scn', 'SCN') and operands:
                    self._col = tuple(round(float(_opname(v)), 4)
                                      for v in operands if _is_num(v))
                    nm = _opname(operands[-1]).lstrip('/')
                    try:
                        float(nm)       # 数值 tint，颜色空间已由 cs/CS 决定
                    except ValueError:
                        sn = cs_map.get(nm) or nm
                        if _is_die(sn):
                            cur = ('spot', sn)
                            self.spots.add(sn)
                elif o == 'k' and len(operands) == 4:
                    self._col = ('cmyk',) + tuple(round(float(x), 3) for x in operands)
                    cur = ('cmyk', tuple(round(float(x), 3) for x in operands))
                elif o == 'g' and len(operands) == 1:
                    self._col = ('gray', round(float(operands[0]), 3))
                    cur = ('gray', round(float(operands[0]), 3))
                elif o in ('rg', 'RG') and len(operands) == 3:
                    self._col = ('rgb',) + tuple(round(float(x), 3) for x in operands)
                elif o == 'm' and len(operands) == 2:
                    flush('')
                    sub = (float(operands[0]), float(operands[1]))
                    path.append((sub, sub))
                elif o == 'l' and len(operands) == 2 and sub is not None:
                    p = (float(operands[0]), float(operands[1]))
                    path.append((path[-1][1] if path else sub, p))
                elif o in ('c', 'v', 'y') and len(operands) >= 4 and sub is not None:
                    idx = 4 if o == 'c' else 2
                    p = (float(operands[idx]), float(operands[idx+1]))
                    path.append((path[-1][1] if path else sub, p))
                elif o == 're' and len(operands) == 4:
                    x, y, w, h = [float(t) for t in operands]
                    corners = [(x, y), (x+w, y), (x+w, y+h), (x, y+h)]
                    for i in range(4):
                        path.append((corners[i], corners[(i+1) % 4]))
                elif o == 'h':
                    if path and sub:
                        path.append((path[-1][1], sub))
                    sub = None
                elif o in ('S', 's', 'f', 'F', 'f*', 'B', 'b', 'n', 'W', 'W*'):
                    flush(o)
                elif o == 'Do' and len(operands) == 1:
                    flush('')
                    xn = _opname(operands[0]).lstrip('/')
                    try:
                        xo = xobjs[xn].get_object()
                        if xo.get('/Subtype') == '/Form':
                            xres = xo.get('/Resources', res)
                            try:
                                xc = ContentStream(xo, self.reader)
                            except Exception:
                                xc = xo
                            self.extract(xc, xres, depth+1)
                    except Exception:
                        pass
            except Exception:
                pass
        flush()


def page_box(pg):
    """页面 (MediaBox 四值, 宽 mm, 高 mm)；坏文件退到 A4 也不抛异常。"""
    mb = pg.get('/MediaBox') or pg.get('/CropBox') or [0, 0, 612, 792]
    try:
        mb = [float(v) for v in mb]
    except Exception:
        mb = [0.0, 0.0, 612.0, 792.0]
    return mb, (mb[2] - mb[0]) * MM, (mb[3] - mb[1]) * MM


def _extract_page(reader, pg):
    """把一页的内容流跑一遍，收刀线专色路径。"""
    from pypdf.generic import ContentStream         # 延迟导入：见文件头说明
    ex = _Extractor(reader)
    res = pg.get('/Resources', {})
    cont = pg.get_contents()
    if cont is not None:
        if not isinstance(cont, list):
            cont = [cont]
        for c in cont:
            co = c.get_object()
            try:
                stream = ContentStream(co, reader)
            except Exception:
                stream = co
            ex.extract(stream, res, 0)
    return ex


def page_list(path):
    """每页概况：[{index, w, h, has_die, spots, segments}]，用于选页码。

    客户稿经常是多页的：封面、展开图、刀线图各一页，甚至一页画好几个盒。
    以前一律只读第 1 页，刀线在别的页上就永远打不开；现在先体检再让用户挑。
    """
    from pypdf import PdfReader                       # 延迟导入：见文件头说明
    reader = PdfReader(path)
    out = []
    for i, pg in enumerate(reader.pages):
        try:
            ex = _extract_page(reader, pg)
            _, pw, ph = page_box(pg)
            spots = sorted(s for s in ex.spots if _is_die(s))
            # 有专色名不等于有刀线：有些稿子只留了空专色板，一根线都没有
            has_die = bool(spots) and bool(ex.segs)
        except Exception:
            pw = ph = 0.0
            spots, has_die = [], False
        out.append({'index': i, 'w': round(pw, 1), 'h': round(ph, 1),
                    'has_die': has_die, 'spots': spots,
                    'segments': len(ex.segs) if has_die else 0})
    return out


def import_dieline(path, min_len=0.4, page=0):
    """导入 AI/PDF 刀版，返回 Dieline；无 dao 层时返回 None。

    min_len: 过滤掉短于该长度(mm)的碎线（文字笔画/套准标记）。
    page:    取第几页（0 起）。只取一页——多页稿每页的坐标原点相同，
             合在一起会把各页刀线叠到同一个位置（12-03 实测「水清医疗」
             3 页各 202 段，合并后成了 264 段的一团，几何已经错了）。
    """
    from pypdf import PdfReader                       # 延迟导入：见文件头说明
    reader = PdfReader(path)
    pages = reader.pages
    if not len(pages):
        return None
    idx = max(0, min(int(page), len(pages) - 1))
    pg = pages[idx]
    mb, pw_mm, ph_mm = page_box(pg)
    mbx0, mby0, mbx1, mby1 = mb
    top = mby1                        # y 翻转基准：MediaBox 顶边

    ex = _extract_page(reader, pg)

    if not any(_is_die(s) for s in ex.spots):
        return None

    segs = []
    n_crease = 0
    for x1, y1, x2, y2, kind in ex.segs:
        ax, ay = (x1 - mbx0) * MM, (top - y1) * MM
        bx, by = (x2 - mbx0) * MM, (top - y2) * MM
        if math.hypot(bx - ax, by - ay) < min_len:
            continue
        if kind == LINE_CREASE:
            n_crease += 1
        segs.append(Seg(round(ax, 2), round(ay, 2), round(bx, 2), round(by, 2), kind))
    if not segs:
        return None

    g = Dieline(name='导入刀版', kind='imported', width=0, height=0, segments=segs)
    x0, y0, w, h = g.bounds
    g.width, g.height = round(w, 2), round(h, 2)
    g.params = {
        'source': path,
        'die_spots': sorted(s for s in ex.spots if _is_die(s)),
        'origin': (round(x0, 2), round(y0, 2)),
        'page': idx,
        'pages': len(pages),
        'page_mm': (round(pw_mm, 2), round(ph_mm, 2)),
        'flip_y': True,
    }

    def _fname():
        return path.split('\\')[-1].split('/')[-1]

    g.notes = [
        '导入刀版：%s' % _fname(),
        '专色层：%s' % ', '.join(g.params['die_spots']),
        '刀线 %d 条 / 压痕 %d 条，展开 %g×%g mm'
        % (len(segs) - n_crease, n_crease, g.width, g.height),
        '第 %d/%d 页（%.0f×%.0f mm）' % (idx + 1, len(pages), pw_mm, ph_mm),
        '说明：导入的是真实生产刀线（含原文件的圆角/提手孔/撕裂线），非参数化生成。',
    ]
    if len(ex.widths) > 1:
        g.notes.append('该层含 %d 种线宽（%s pt）：压痕按虚线与专色名判定，'
                       '若原稿用线宽区分刀线/压痕，请核对后再交刀模厂。'
                       % (len(ex.widths), '/'.join('%g' % v for v in sorted(ex.widths))))
    # 客户稿的自交/碎线最不能省：原文件的路径错误会原样带进刀版
    self_check(g)
    return g


if __name__ == '__main__':
    import sys
    g = import_dieline(sys.argv[1])
    if g:
        print('OK', len(g.segments), '段', g.width, 'x', g.height, 'mm')
        print('\n'.join(g.notes))
    else:
        print('未找到 dao/Die cut 刀线专色层')
