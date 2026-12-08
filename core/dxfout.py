# -*- coding: utf-8 -*-
"""
DXF R12 刀版导出（刀模行业通用格式）。
参考 pacxio 的生产规范：刀线 / 压痕 / 糊口分图层，不混色，不用贝塞尔。
割样机 / 激光机普遍只认 R12 的 LINE / ARC，这里先全部输出 LINE（圆弧离散）。
坐标系：DXF 用 Y 向上，我们的展开图 Y 向下 —— 导出时翻转 Y。
单位：毫米（$INSUNITS=4），1:1。
"""
from core.dieline import LINE_CUT, LINE_CREASE, LINE_GLUE

# 图层名 / 颜色号（ACI）：刀线=7 白黑，压痕=5 蓝，糊口=1 红
LAYERS = {
    LINE_CUT: ('DIECUT', 7),
    LINE_CREASE: ('CREASE', 5),
    LINE_GLUE: ('GLUE', 1),
}
# 兼容旧名（若有）
LAYERS.update({
    'cut': ('DIECUT', 7),
    'crease': ('CREASE', 5),
    'glue': ('GLUE', 1),
})


def _g(code, value):
    """一条 DXF 组码：两行（组码 / 值）。"""
    if isinstance(value, float):
        value = '%.6f' % value
    return '%d\n%s\n' % (code, value)


def export_dxf(path, dieline, margin=10.0, flip_y=True):
    """把单个展开刀版导出为 DXF R12。返回路径。"""
    x0, y0, bw, bh = dieline.bounds
    ox, oy = -x0 + margin, -y0 + margin
    H = bh + 2 * margin

    out = []
    # ── HEADER ──
    out += [_g(0, 'SECTION'), _g(2, 'HEADER')]
    out += [_g(9, '$ACADVER'), _g(1, 'AC1009')]
    out += [_g(9, '$INSUNITS'), _g(70, 4)]          # 4 = 毫米
    out += [_g(9, '$MEASUREMENT'), _g(70, 1)]       # 公制
    out += [_g(0, 'ENDSEC')]

    # ── TABLES / LAYER ──
    out += [_g(0, 'SECTION'), _g(2, 'TABLES')]
    out += [_g(0, 'TABLE'), _g(2, 'LAYER'), _g(70, 3)]
    for kind, (name, aci) in LAYERS.items():
        if kind not in (LINE_CUT, LINE_CREASE, LINE_GLUE):
            continue
        out += [
            _g(0, 'LAYER'), _g(2, name), _g(70, 0),
            _g(62, aci), _g(6, 'CONTINUOUS'),
        ]
    out += [_g(0, 'ENDTAB'), _g(0, 'ENDSEC')]

    # ── ENTITIES ──
    out += [_g(0, 'SECTION'), _g(2, 'ENTITIES')]
    for s in dieline.segments:
        name, _aci = LAYERS.get(s.kind, LAYERS[LINE_CUT])
        x1, y1 = s.x1 + ox, s.y1 + oy
        x2, y2 = s.x2 + ox, s.y2 + oy
        if flip_y:
            y1, y2 = H - y1, H - y2
        out += [
            _g(0, 'LINE'), _g(8, name),
            _g(10, round(x1, 6)), _g(20, round(y1, 6)), _g(30, 0.0),
            _g(11, round(x2, 6)), _g(21, round(y2, 6)), _g(31, 0.0),
        ]
    out += [_g(0, 'ENDSEC'), _g(0, 'EOF')]

    with open(path, 'w', encoding='ascii', errors='replace', newline='\n') as f:
        f.write(''.join(out))
    return path


if __name__ == '__main__':
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core.dieline import box
    g = box('mailer', 220, 160, 60, glue=15)
    export_dxf(r'C:\Users\LENOVO\_wb_mailer.dxf', g)
    print('DXF 已导出，线段数', len(g.segments))
