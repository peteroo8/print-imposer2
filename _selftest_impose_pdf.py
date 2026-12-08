# -*- coding: utf-8 -*-
"""拼版输出基准：导出 PDF 后重新打开，量实际坐标。

做法来自拼版类工具最容易犯的错——预览显示一件事、输出文件却是另一件。
这里不信任引擎的自述：把 PDF 内容流里的每条直线解析回毫米坐标，与测试里
**独立推导**的期望位置逐条比对（期望值不从被测代码导入，所以测试能与引擎意见不合）。

覆盖：页面尺寸 / 图形落在可印刷区内 / 正放与旋转件的精确位置（出血四周对称）/
手动微调与删除盒位 / 叼口边 / 张数估算 / 出片前检查 / 导出失败不破坏原文件。

纯 core，无 Qt。可独立运行：python _selftest_impose_pdf.py
"""
import math
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pypdf import PdfReader
from reportlab.lib.units import mm

from core.dieline import Seg, LINE_CUT, LINE_CREASE
from core.impose import layout, placed_segments, printable_rect, preflight, sheets_needed
from core.pdfout import export_impose

TOL = 0.05          # mm；reportlab 写 4 位小数（pt），换算后远小于此
SHEET = (297.0, 420.0)   # A3 竖放
MARGIN, BLEED, GUTTER, GRIPPER = 8.0, 3.0, 3.0, 12.0

# 一个带刀线+压痕的不对称刀版：能分辨旋转方向与平移
SEGS = [
    Seg(0, 0, 60, 0, LINE_CUT), Seg(60, 0, 60, 40, LINE_CUT),
    Seg(60, 40, 0, 40, LINE_CUT), Seg(0, 40, 0, 0, LINE_CUT),
    Seg(0, 20, 60, 20, LINE_CREASE), Seg(10, 0, 10, 40, LINE_CREASE),
]
IW, IH = 60.0, 40.0

_num = r'[-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?'
_PAT = re.compile(r'(%s)|([A-Za-z]+)' % _num)
GUIDE_COLORS = ((0.667, 0.667, 0.667), (0.784, 0.627, 0.0))   # 可印刷区点线 / 叼口示意线：不算刀线


def _is_guide(c):
    return c is not None and any(all(abs(a - b) <= 0.02 for a, b in zip(c, g)) for g in GUIDE_COLORS)


def read_pdf_lines(path):
    """解析 PDF 第 1 页内容流里的直线（排除辅助线）。

    返回 (宽mm, 高mm, [((x1,y1),(x2,y2))...])，坐标左上原点、y 向下。
    """
    page = PdfReader(path).pages[0]
    w = float(page.mediabox.width) / mm
    h = float(page.mediabox.height) / mm
    data = page.get_contents().get_data().decode('latin-1')
    nums, color, cur, lines = [], None, None, []
    for m in _PAT.finditer(data):
        tok = m.group(0)
        if m.group(1):
            nums.append(float(tok))
            continue
        op = tok
        if op == 'RG' and len(nums) >= 3:
            color = tuple(nums[-3:])
        elif op == 'G' and nums:
            color = (nums[-1],) * 3
        elif op == 'm' and len(nums) >= 2:
            cur = (nums[-2] / mm, h - nums[-1] / mm)      # PDF 左下原点 -> 左上原点
        elif op == 'l' and len(nums) >= 2 and cur is not None:
            if not _is_guide(color):
                lines.append((cur, (nums[-2] / mm, h - nums[-1] / mm)))
            cur = None
        nums = []
    return w, h, lines


def expected(result, keep=lambda p: True):
    """独立推导：每个盒位的刀线在大版上应该落在哪（左上原点 mm）。"""
    out = []
    for p in result.placements:
        if p.removed or not keep(p):
            continue
        b = BLEED
        x, y = p.x + p.dx, p.y + p.dy
        for s in SEGS:
            if p.rotated:      # 顺时针 90°：(x, y) -> (ih - y, x)，ih 为不含出血的刀版高
                a = (x + b + (IH - s.y1), y + b + s.x1)
                c = (x + b + (IH - s.y2), y + b + s.x2)
            else:
                a = (x + b + s.x1, y + b + s.y1)
                c = (x + b + s.x2, y + b + s.y2)
            out.append((a, c))
    return out


def close(a, b):
    return abs(a[0] - b[0]) <= TOL and abs(a[1] - b[1]) <= TOL


def assert_same_set(actual, exp, what):
    assert len(actual) == len(exp), '%s：线段数不符，PDF 里 %d 条，应为 %d 条' % (what, len(actual), len(exp))
    left = list(exp)
    for a in actual:
        hit = next((i for i, e in enumerate(left)
                    if (close(a[0], e[0]) and close(a[1], e[1])) or (close(a[0], e[1]) and close(a[1], e[0]))), None)
        assert hit is not None, '%s：PDF 里多出一条不在期望位置的线 %s' % (what, tuple(tuple(round(v, 2) for v in q) for q in a))
        left.pop(hit)
    assert not left, '%s：PDF 里缺少 %d 条期望的线，例如 %s' % (what, len(left), left[0])


def bbox(lines):
    xs = [v for ln in lines for v in (ln[0][0], ln[1][0])]
    ys = [v for ln in lines for v in (ln[0][1], ln[1][1])]
    return min(xs), min(ys), max(xs), max(ys)


def do_export(path, r):
    return export_impose(path, r, lambda iw, ih: list(SEGS), SHEET[0], SHEET[1])


tmpdir = tempfile.mkdtemp(prefix='pw_impose_')
out = os.path.join(tmpdir, 'sheet.pdf')

def assert_inside_cells(result, keep=lambda p: True):
    """每个盒位的图形必须落在自己的格位内，否则会压到相邻盒位。"""
    for i, p in enumerate(result.placements):
        if p.removed or not keep(p):
            continue
        l, t, r_, b = p.x + p.dx, p.y + p.dy, p.x + p.dx + p.w, p.y + p.dy + p.h
        got = [((a, c), (e, f)) for a, c, e, f, _k in placed_segments(result, SEGS, i)]
        gx0, gy0, gx1, gy1 = bbox(got)
        assert gx0 >= l - TOL and gy0 >= t - TOL and gx1 <= r_ + TOL and gy1 <= b + TOL, \
            '盒位 %d 的图形 (%.1f,%.1f)-(%.1f,%.1f) 超出自身格位 (%.1f,%.1f)-(%.1f,%.1f)，会压到相邻盒位' \
            % (i + 1, gx0, gy0, gx1, gy1, l, t, r_, b)


# ── 1. 正放：每条线都应在期望位置，且整体在可印刷区内 ──
r = layout(IW, IH, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER)
assert r is not None and not r.rotated and r.count >= 2, 'A3 上 60x40 应能排下多个且无需旋转'
do_export(out, r)
w, h, lines = read_pdf_lines(out)
assert close((w, h), SHEET), '页面尺寸应为纸张 %s，实际 %.2fx%.2f' % (SHEET, w, h)
print('[PASS] 页面尺寸 = 纸张尺寸 %.0fx%.0f mm' % (w, h))
assert_same_set(lines, expected(r), '正放')
assert_inside_cells(r)
print('[PASS] 正放：%d 条线全部落在独立推导的期望位置（±%.2fmm）' % (len(lines), TOL))
x0, y0, x1, y1 = printable_rect(SHEET[0], SHEET[1], MARGIN, GRIPPER, 'bottom')
bx0, by0, bx1, by1 = bbox(lines)
assert bx0 >= x0 - TOL and bx1 <= x1 + TOL and by0 >= y0 - TOL and by1 <= y1 + TOL, \
    '图形超出可印刷区：图形 (%.2f,%.2f)-(%.2f,%.2f)，可印区 (%.2f,%.2f)-(%.2f,%.2f)' % (bx0, by0, bx1, by1, x0, y0, x1, y1)
print('[PASS] 正放：全部图形在可印刷区内（四周边距 %g、叼口 %g）' % (MARGIN, GRIPPER))

# ── 2. 旋转件：出血必须四周对称，不能偏一个出血 ──
r = layout(IW, IH, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER, rotate=True)
assert r is not None and r.rotated, '手动「整体旋转 90°」应生效'
do_export(out, r)
w, h, lines = read_pdf_lines(out)
assert_same_set(lines, expected(r), '旋转件')
assert_inside_cells(r)
print('[PASS] 旋转件：%d 条线全部落在期望位置，出血四周对称，且不压相邻盒位' % len(lines))

# ── 2b. 自动比选出的旋转方案同样要落在格位内 ──
r = layout(200, 30, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER)
assert r is not None, '200x30 应能排进 A3'
SEGS_BAK = list(SEGS)
IW_BAK, IH_BAK = IW, IH
try:
    globals()['SEGS'] = [Seg(0, 0, 200, 0, LINE_CUT), Seg(200, 0, 200, 30, LINE_CUT),
                         Seg(200, 30, 0, 30, LINE_CUT), Seg(0, 30, 0, 0, LINE_CUT)]
    globals()['IW'], globals()['IH'] = 200.0, 30.0
    for rot in (False, True):
        rr = layout(IW, IH, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN,
                    gripper=GRIPPER, rotate=rot)
        do_export(out, rr)
        _, _, ln = read_pdf_lines(out)
        assert_same_set(ln, expected(rr), '200x30 rot=%s' % rot)
        assert_inside_cells(rr)
    print('[PASS] 200x30 产品：正放与自动旋转方案都与期望一致')
finally:
    globals()['SEGS'], globals()['IW'], globals()['IH'] = SEGS_BAK, IW_BAK, IH_BAK

# ── 3. 手动微调 / 删除盒位要如实反映到 PDF ──
r = layout(IW, IH, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER)
r.placements[0].dx, r.placements[0].dy = 2.5, -1.5
r.placements[1].removed = True
do_export(out, r)
w, h, lines = read_pdf_lines(out)
assert_same_set(lines, expected(r), '微调与删除')
assert_inside_cells(r, keep=lambda p: not p.removed)
print('[PASS] 手动微调 (+2.5,-1.5) 与删除盒位已如实写入 PDF')

# ── 4. 叼口边：设置在哪一边，哪一边就不能有图形 ──
r = layout(IW, IH, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER,
           gripper_edge='top')
do_export(out, r)
w, h, lines = read_pdf_lines(out)
_, by0, _, _ = bbox(lines)
assert by0 >= MARGIN + GRIPPER - TOL, '叼口在上：图形顶部 %.2f 不应进入叼口区（< %g）' % (by0, MARGIN + GRIPPER)
assert_same_set(lines, expected(r), '叼口在上')
print('[PASS] 叼口设为「上」：图形避开顶部叼口区')
r = layout(IW, IH, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER,
           gripper_edge='bottom')
do_export(out, r)
w, h, lines = read_pdf_lines(out)
_, _, _, by1 = bbox(lines)
assert by1 <= SHEET[1] - MARGIN - GRIPPER + TOL, '叼口在下：图形底部 %.2f 不应进入叼口区（> %g）' % (by1, SHEET[1] - MARGIN - GRIPPER)
print('[PASS] 叼口设为「下」：图形避开底部叼口区')

# ── 5. 唯一几何来源：placed_segments 必须与独立推导一致（预览与 PDF 都靠它） ──
for rot in (False, True):
    r = layout(IW, IH, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER, rotate=rot)
    got = []
    for i in range(len(r.placements)):
        got += [((a, b), (c, d)) for a, b, c, d, _k in placed_segments(r, SEGS, i)]
    assert_same_set(got, expected(r), 'placed_segments rot=%s' % rot)
print('[PASS] placed_segments（预览/PDF 共用）与独立推导一致')

# ── 6. 张数估算：整除不能多算一张，不整除向上取整 ──
assert sheets_needed(24, 24) == 1, '24 个 / 每版 24 个 应为 1 张，实际 %d' % sheets_needed(24, 24)
assert sheets_needed(25, 24) == 2, '25 个 / 每版 24 个 应为 2 张'
assert sheets_needed(1000, 24, waste=0.03) == math.ceil(1000 * 1.03 / 24), '放数 3%% 应参与张数'
print('[PASS] 张数：整除不多算、不整除进位、放数参与')

# ── 7. 出片前检查：盒位被拖进叼口/纸边必须报错，正常版面不报 ──
r = layout(IW, IH, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER)
errs, notes = preflight(r)
assert not errs, '正常版面不应报错：%s' % errs
p = r.active()[0]
p.dy = SHEET[1]          # 拖到纸外
errs, notes = preflight(r)
assert errs, '盒位拖出纸张后必须报错'
p.dy = 0
r2 = layout(IW, IH, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER, cols=9, rows=1)
errs2, _ = preflight(r2)
assert errs2, '手动 9 列超出 A3 宽度必须报错：%s' % errs2
print('[PASS] 出片前检查：正常版面无错误；盒位出纸、手动行列超纸均报错')

# ── 8. 导出失败不能破坏已有文件 ──
with open(out, 'w', encoding='utf-8') as f:
    f.write('ORIGINAL')
try:
    export_impose(out, r, lambda iw, ih: (_ for _ in ()).throw(RuntimeError('boom')), SHEET[0], SHEET[1])
    raise SystemExit('应当抛出异常')
except RuntimeError:
    pass
with open(out, encoding='utf-8') as f:
    assert f.read() == 'ORIGINAL', '导出中途失败后原文件被破坏'
leftovers = [n for n in os.listdir(tmpdir) if n != 'sheet.pdf']
assert not leftovers, '导出失败后残留临时文件：%s' % leftovers
print('[PASS] 导出中途失败：原文件保持不变，无临时文件残留')

# ── 9. 单图刀版：PDF 与 DXF 必须是同一个朝向（都应与画板一致：上边还在上边） ──
from core.dieline import Dieline
from core.dxfout import export_dxf
from core.pdfout import export_dieline

g = Dieline(name='基准', kind='custom', width=IW, height=IH, segments=list(SEGS))
p_pdf, p_dxf = os.path.join(tmpdir, 'one.pdf'), os.path.join(tmpdir, 'one.dxf')
export_dieline(p_pdf, g)
export_dxf(p_dxf, g)
_, _, pdf_lines = read_pdf_lines(p_pdf)
exp = [((10 + s.x1, 10 + s.y1), (10 + s.x2, 10 + s.y2)) for s in SEGS]     # 页边距 10mm，朝向不变
assert_same_set(pdf_lines, exp, '单图 PDF')
with open(p_dxf, encoding='ascii') as f:
    vals = f.read().split('\n')
pts = []
i = 0
while i + 9 < len(vals):
    # DXF LINE 组码顺序：10 x / 20 y / 30 / 11 x2 / 21 y2
    if vals[i].strip() == '10' and vals[i - 4].strip() == '0' and vals[i - 3].strip() == 'LINE':
        try:
            xs, ys, xe, ye = (float(vals[i + 1]), float(vals[i + 3]), float(vals[i + 7]), float(vals[i + 9]))
        except ValueError:
            i += 1
            continue
        H = IH + 20      # DXF y 向上，翻转成左上原点
        pts.append(((xs, H - ys), (xe, H - ye)))
        i += 9
    i += 1
assert_same_set(pts, exp, '单图 DXF')
print('[PASS] 单图刀版：PDF 与 DXF 逐条坐标一致，朝向与画板相同（上边在上）')

# ── 10. 自动比选：正放与旋转个数相同时必须稳定选正放（不能看取整方向随机转） ──
r = layout(200, 120, SHEET[0], SHEET[1], bleed=5, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER)
assert r is not None and not r.rotated and r.count == 2, \
    '200x120 出血 5 在 A3 上正放/旋转都是 2 个，应稳定选正放，实际 rotated=%s count=%s' % (
        getattr(r, 'rotated', None), getattr(r, 'count', None))
r = layout(30, 200, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER)
assert r is not None and r.rotated and r.count > 1, '30x200 细长产品旋转后能多排，应选旋转'
r = layout(30, 200, SHEET[0], SHEET[1], bleed=BLEED, gutter=GUTTER, margin=MARGIN, gripper=GRIPPER, allow_rotate=False)
assert r is not None and not r.rotated, 'allow_rotate=False 时不应旋转'
print('[PASS] 自动比选：并列稳定选正放；旋转确实更优时才旋转')

print('\n[PASS] 拼版输出基准自检全部通过')
