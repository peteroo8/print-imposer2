# -*- coding: utf-8 -*-
"""CF2（Common File Format v2，.cf2）刀版导出。

CF2 是刀模 / 割样机行业的通用交换格式（ArtiosCAD、Impact、Kodak Pandora 等均可导入）。
记录结构参照开源转换器 DXF2Diecut 的写法：只含直线与圆弧记录，
线型码：刀线=1、压痕=2。CF2 只承载要上机加工的线条——糊口标示区（非加工线）不导出。

我们的展开图所有圆弧在构建时已离散为直线段，因此这里只写 L 记录。
坐标系：CF2 与 DXF 同为 Y 向上，导出时翻转 Y；单位毫米（UM）；ASCII、CRLF、无 BOM。

注意：本输出尚未经刀模厂软件实际打开验证（与 pacxio 同样的诚实声明），
交付生产前请先让刀模厂用其软件试开一次。
"""
from core.dieline import LINE_CUT, LINE_CREASE

# CF2 线型码（DXF2Diecut 码表）：1=刀线 2=压痕
LINETYPES = {LINE_CUT: 1, LINE_CREASE: 2}

AUTHORING_TOOL = 'PrintWorkbench'
EOL = '\r\n'


def _n(v):
    """坐标：最多 4 位小数，去尾零，'-0' 归一。"""
    s = ('%.4f' % round(v, 4)).rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def export_cf2(path, dieline, margin=10.0, flip_y=True):
    """把单个展开刀版导出为 CF2。返回路径。"""
    x0, y0, bw, bh = dieline.bounds
    ox, oy = -x0 + margin, -y0 + margin
    H = bh + 2 * margin

    def pt(x, y):
        x, y = x + ox, y + oy
        if flip_y:
            y = H - y
        return x, y

    lines = [
        '$BOF',
        'V2',
        'ORDER',
        '%1 : ' + AUTHORING_TOOL,
        'END',
        'MAIN,%s' % AUTHORING_TOOL,
        'UM',
        'LL,%s,%s' % (_n(margin), _n(margin)),
        'UR,%s,%s' % (_n(bw + margin), _n(bh + margin)),
        'SCALE,1,1',
        'C,MODEL1,0,0,0,1,1',
        'END',
        'SUB,MODEL1',
    ]
    n_skipped = 0
    for s in dieline.segments:
        tool = LINETYPES.get(s.kind)
        if tool is None:            # 糊口标示区等非加工线不进 CF2
            n_skipped += 1
            continue
        x1, y1 = pt(s.x1, s.y1)
        x2, y2 = pt(s.x2, s.y2)
        lines.append('L,1,%d,0,%s,%s,%s,%s,0,0.0' % (tool, _n(x1), _n(y1), _n(x2), _n(y2)))
    lines.append('END')

    with open(path, 'wb') as f:     # 一字节一字符，无 BOM
        f.write((EOL.join(lines) + EOL).encode('ascii'))
    return path


def read_cf2_entities(text):
    """解析 SUB 块里的 L 记录（[(tool, x1, y1, x2, y2), ...]），供自检往返校验。"""
    out, in_sub = [], False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith('SUB,'):
            in_sub = True
        elif line == 'END':
            in_sub = False
        elif in_sub and line.startswith('L,'):
            f = line.split(',')
            out.append((int(f[2]),) + tuple(float(v) for v in f[4:8]))
    return out


if __name__ == '__main__':
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core.dieline import box
    g = box('mailer', 220, 160, 60, glue=15)
    p = r'C:\Users\LENOVO\_wb_mailer.cf2'
    export_cf2(p, g)
    ents = read_cf2_entities(open(p, encoding='ascii').read())
    print('CF2 已导出 %s，加工线 %d 条' % (p, len(ents)))
