# -*- coding: utf-8 -*-
"""自检：客户 PDF 图案（渲染 / 对齐 / 手性 / 多页 / 压痕 / 3D 贴图）。

12-03 加图案功能时立的规矩，任何一条挂了都是会印废的错：
  - 刀线必须是「y 向下」：翻错方向时刀线整体镜像，贴图必然错位；
  - 多页稿只取一页：三页坐标叠在一起时几何已经错了；
  - 压痕要单独识别：全记成刀线，刀模厂会把该折的地方切穿；
  - 图案位置必须与刀线 bbox 对齐：偏 1mm，3D 上就是一条明显的错位缝。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from core import pdfart
from core.ai_import import import_dieline, _Extractor
from core.dieline import box, LINE_CUT, LINE_CREASE

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(HERE, 'tools', 'samples', 'pdf')
LIKA = os.path.join(SAMPLES, 'LIKA转曲(2) 00202  350g白卡 刀(2).pdf')
MULTI = os.path.join(SAMPLES, '水清医疗 种植牙系统 V3 改版 260806.pdf')
JASMINE = os.path.join(SAMPLES, '260930_jasmine_package_insert_ol 5款.pdf')

FAILED = []


def check(cond, msg):
    if not cond:
        FAILED.append(msg)
        print('[FAIL] %s' % msg)
    return bool(cond)


# ── 1. 渲染库 ────────────────────────────────────────
# SKIP_EXIT：缺依赖/缺样例时用 77 退出，run_all_selftests 认这个码算「跳过」。
# 以前这里打 [PASS] 再 sys.exit(0)——没装 pypdfium2 的机器上，一条都没验，
# 汇总里却是绿的（11-25 审计发现的假绿灯）。
SKIP_EXIT = 77

if not pdfart.available():
    print('[SKIP] 未安装 pypdfium2，图案/客户稿功能不可用（刀线导入不受影响）')
    print(pdfart.why_unavailable())
    sys.exit(SKIP_EXIT)

_missing = [os.path.basename(p) for p in (LIKA, MULTI, JASMINE) if not os.path.exists(p)]
if _missing:
    print('[SKIP] 缺样例稿（tools/samples 不进交付包）：%s' % '、'.join(_missing))
    sys.exit(SKIP_EXIT)

print('[PASS] PDF 渲染库可用')

pdfium = pdfart._pdfium()


# ── 2. 图案位置与尺寸对齐刀线 bbox ───────────────────
g = import_dieline(LIKA)
check(g is not None, '无法从样本导入刀线')
check(g.params.get('flip_y') is True, '导入必须标注已翻转 y，否则无从判断手性')
x0, y0, w, h = g.bounds
art = pdfart.art_for_dieline(g, dpi=100)
check(art is not None, '图案渲染失败')
check(abs(art.x - (x0 - 1.0)) < 0.6 and abs(art.y - (y0 - 1.0)) < 0.6,
      '图案左上角应比刀线 bbox 外扩 1mm：得到 (%.1f, %.1f)，期望 (%.1f, %.1f)'
      % (art.x, art.y, x0 - 1, y0 - 1))
check(abs(art.w - (w + 2.0)) < 0.6 and abs(art.h - (h + 2.0)) < 0.6,
      '图案尺寸应为 bbox + 2mm：得到 %.1f×%.1f，期望 %.1f×%.1f'
      % (art.w, art.h, w + 2, h + 2))
print('[PASS] 图案对齐：位置 %.1f,%.1f 尺寸 %.1f×%.1f mm（bbox +1mm 余量）'
      % (art.x, art.y, art.w, art.h))


# ── 3. 手性：刀线必须落在图案内容上 ───────────────────
def _hit_ratio(path, dpi=100):
    """刀线中点落在「非纯白」像素上的比例。翻错方向时这个值会明显掉。"""
    gg = import_dieline(path)
    pdf = pdfium.PdfDocument(path)
    pg = pdf[0]
    wpt, hpt = pg.get_size()
    ph_mm = hpt * 25.4 / 72
    img = pg.render(scale=dpi / 72.0).to_pil().convert('RGB')
    ppm = img.width / (wpt * 25.4 / 72)
    px = img.load()

    def ratio(flip):
        hit = tot = 0
        for s in gg.segments:
            my = (s.y1 + s.y2) / 2
            if flip:
                my = ph_mm - my
            x, y = int((s.x1 + s.x2) / 2 * ppm), int(my * ppm)
            if 0 <= x < img.width and 0 <= y < img.height:
                tot += 1
                if sum(px[x, y]) < 720:
                    hit += 1
        return hit / max(1, tot)

    return ratio(False), ratio(True)


good, bad = _hit_ratio(LIKA)
check(good > 0.80, '刀线应贴合图案内容（命中率 %.2f < 0.80），说明 y 翻转方向错了' % good)
check(bad < 0.70, '反方向不该也这么贴合（%.2f），样本选取失效' % bad)
print('[PASS] 手性：正向命中 %.2f / 反向 %.2f（刀线压在图案上，未镜像）' % (good, bad))


# ── 4. 多页稿只取一页 ───────────────────────────────
gm = import_dieline(MULTI)
check(gm.params.get('pages') == 3, '应识别出 3 页，实际 %s' % gm.params.get('pages'))
check(gm.params.get('page') == 0, '默认取第 1 页')
check(len(gm.segments) == 88,
      '多页稿只能取单页段数（88），实际 %d —— 说明各页刀线又叠到一起了' % len(gm.segments))
gm2 = import_dieline(MULTI, page=1)
check(len(gm2.segments) == 88 and gm2.params.get('page') == 1, '指定第 2 页应同样只取该页')
print('[PASS] 多页：共 %d 页，取第 1 页 %d 段（不再叠加）'
      % (gm.params['pages'], len(gm.segments)))


# ── 5. 压痕识别：虚线 / 专色名 ───────────────────────
class _FakeContent:
    def __init__(self, ops):
        self.operations = ops


def _segs(ops, res):
    ex = _Extractor(None)
    ex.extract(_FakeContent(ops), res, 0)
    return ex.segs


_res_dao = {'/ColorSpace': {'/CS1': [b'/Separation', b'dao', b'/DeviceCMYK', None]}}
_res_crease = {'/ColorSpace': {'/CS1': [b'/Separation', b'crease', b'/DeviceCMYK', None]}}
_head = [([b'/CS1'], b'cs'), ([b'1'], b'scn')]
_line = [([b'10', b'10'], b'm'), ([b'90', b'10'], b'l'), ([], b'S')]

s = _segs(_head + _line, _res_dao)
check(len(s) == 1 and s[0][4] == LINE_CUT, 'dao 层实线应记刀线，实际 %s' % (s[0][4] if s else None))

s = _segs(_head + [([[3, 2], 0], b'd')] + _line, _res_dao)
check(len(s) == 1 and s[0][4] == LINE_CREASE,
      'dao 层里的虚线应记压痕（压痕普遍用虚线画），实际 %s' % (s[0][4] if s else None))

s = _segs(_head + _line, _res_crease)
check(len(s) == 1 and s[0][4] == LINE_CREASE,
      '专色名带 crease 的应记压痕，实际 %s' % (s[0][4] if s else None))
print('[PASS] 压痕识别：实线→刀线 · 虚线→压痕 · crease 专色→压痕')


# ── 6. 3D 贴图 ──────────────────────────────────────
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402

app = QApplication.instance() or QApplication([])
from PIL import Image  # noqa: E402
from core.pdfart import Art  # noqa: E402
from ui.preview3d import BoxPreview, build_model_from_dieline  # noqa: E402

g3 = box('rsc', 120, 80, 60)
model = build_model_from_dieline(g3)
check(model['exact'] is True, 'rsc 应能按刀版折起')
check(len(model['faces']) >= 6, '面板太少，折不起来：%d' % len(model['faces']))

PPM = 2.0
img_r = Image.new('RGB', (int(g3.width * PPM), int(g3.height * PPM)), (210, 30, 40))
art_r = Art(img_r, g3.bounds[0], g3.bounds[1], g3.width, g3.height, PPM, 50.8, 0, 'test')

v = BoxPreview()
v.resize(520, 460)
v.set_model(model)
v.setArt(art_r)
v._auto = False
v.show()
app.processEvents()


def _red_px(widget):
    qimg = widget.grab().toImage().convertToFormat(QImage.Format_RGB888)
    bpl = qimg.bytesPerLine()
    data = bytes(qimg.constBits())
    n = 0
    for y in range(0, qimg.height(), 2):
        row = data[y * bpl:(y + 1) * bpl]
        for x in range(0, qimg.width(), 2):
            i = x * 3
            if i + 2 < len(row) and row[i] > 120 and row[i + 1] < 110 and row[i + 2] < 110:
                n += 1
    return n


red_on = _red_px(v)
check(len(v._order) == len(v._faces), '面板索引没跟上（order %d / faces %d）'
      % (len(v._order), len(v._faces)))
check(red_on > 1500, '贴图后应有大量红色像素，实际只有 %d' % red_on)
v.setArt(None)
app.processEvents()
red_off = _red_px(v)
check(red_off < red_on * 0.05, '清掉图案后不该还有红色（%d → %d）' % (red_on, red_off))
print('[PASS] 3D 贴图：%d 个面全部命中纹理（红色像素 %d → 清空后 %d）'
      % (len(v._faces), red_on, red_off))


# ── 7. 无来源文件的刀版不取图案 ─────────────────────
check(pdfart.art_for_dieline(box('rsc', 100, 60, 40)) is None,
      '参数化盒型没有客户稿，不该去渲染图案')
print('[PASS] 参数化盒型不取图案')


print()
if FAILED:
    print('[FAIL] 图案自检 %d 项未通过' % len(FAILED))
    sys.exit(1)
print('[PASS] 客户稿图案自检全部通过')
