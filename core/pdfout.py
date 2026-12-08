# -*- coding: utf-8 -*-
"""矢量 PDF 输出：刀版单图 / 拼版大版。

拼版大版的图形位置统一取自 core.impose.placed_segments（与画板预览同一个来源），
本模块只负责把「左上原点、y 向下」的毫米坐标翻成 PDF 的左下原点。
导出一律先写临时文件、成功后再替换目标：中途失败不会留下半个文件。
"""
import os

from reportlab.pdfgen import canvas
from reportlab.lib.colors import black, HexColor
from reportlab.lib.units import mm

LINE_STYLE = {
    'cut':   (black, 0.30, None),
    'crease': (HexColor('#1f6fbf'), 0.22, [3, 2]),
    'glue':  (HexColor('#c0392b'), 0.22, [1, 2]),
}


def _draw_line(c, x1, y1, x2, y2, kind):
    color, width, dash = LINE_STYLE.get(kind, LINE_STYLE['cut'])
    c.setStrokeColor(color)
    c.setLineWidth(width)
    c.setDash(dash) if dash else c.setDash()
    c.line(x1, y1, x2, y2)


def _save(path, pagesize, draw):
    """先写到同目录临时文件，成功后替换目标；失败则清掉临时文件并抛出异常。"""
    tmp = path + '.part'
    try:
        c = canvas.Canvas(tmp, pagesize=pagesize)
        draw(c)
        c.save()
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def export_dieline(path, dieline, margin=10):
    """导出单个盒型展开刀版 PDF（1:1 毫米）。"""
    x0, y0, bw, bh = dieline.bounds

    def _draw(c):
        # PDF 坐标 y 向上：刀版的 y 向下，这里翻过来，并平移到最小角点落在页边距处
        for s in dieline.segments:
            _draw_line(c, (margin + s.x1 - x0) * mm, (margin + bh - (s.y1 - y0)) * mm,
                       (margin + s.x2 - x0) * mm, (margin + bh - (s.y2 - y0)) * mm, s.kind)
        c.setTitle(dieline.name + ' 展开刀版')

    _save(path, ((dieline.width + 2 * margin) * mm, (dieline.height + 2 * margin) * mm), _draw)
    return path


def export_impose(path, result, segments_func, sheet_w, sheet_h, show_crease=True, origin=(0.0, 0.0)):
    """导出拼版大版 PDF（1:1 毫米）。

    segments_func(item_w, item_h) -> 单个展开图的线段（不含出血的相对坐标）；
    origin 为展开图最小角点。show_crease=False 时不画压痕线（只要刀线）。
    """
    from core.impose import placed_segments, printable_rect
    prm = result.params or {}
    bleed = prm.get('bleed', 0.0)
    segs = segments_func(result.item_w - 2 * bleed, result.item_h - 2 * bleed)
    W, H = sheet_w * mm, sheet_h * mm
    px0, py0, px1, py1 = printable_rect(sheet_w, sheet_h, prm.get('margin', 0),
                                        prm.get('gripper', 0), prm.get('gripper_edge', 'bottom'))
    edge = prm.get('gripper_edge', 'bottom')
    gripper = float(prm.get('gripper', 0) or 0)

    def _draw(c):
        for i in range(len(result.placements)):
            for x1, y1, x2, y2, kind in placed_segments(result, segs, i, origin):
                if not show_crease and kind == 'crease':
                    continue
                _draw_line(c, x1 * mm, H - y1 * mm, x2 * mm, H - y2 * mm, kind)
        # 可印刷区与叼口示意：虚线框 = 可印刷区，叼口所在边再画一条灰色点线
        c.setStrokeColor(HexColor('#aaaaaa'))
        c.setLineWidth(0.2)
        c.setDash([4, 3])
        c.rect(px0 * mm, H - py1 * mm, (px1 - px0) * mm, (py1 - py0) * mm, stroke=1, fill=0)
        if gripper > 0:
            c.setStrokeColor(HexColor('#c8a000'))
            c.setDash([2, 2])
            if edge == 'top':
                c.line(px0 * mm, H - py0 * mm, px1 * mm, H - py0 * mm)
            elif edge == 'bottom':
                c.line(px0 * mm, H - py1 * mm, px1 * mm, H - py1 * mm)
            elif edge == 'left':
                c.line(px0 * mm, H - py1 * mm, px0 * mm, H - py0 * mm)
            else:
                c.line(px1 * mm, H - py1 * mm, px1 * mm, H - py0 * mm)
        c.setDash()
        c.setTitle('拼版大版 %gx%gmm %d个' % (sheet_w, sheet_h, result.count))

    _save(path, (W, H), _draw)
    return path
