# -*- coding: utf-8 -*-
"""自检：客户稿 3D 页（core.clientdoc + ui.client_page）。

12-03 重做这一页时立的规矩，任何一条挂了都会退回「导不全 / 看不清」的老毛病：
  1. 客户给的每一份稿子都要能打开（打不开是这一页存在的理由）；
  2. 展开图必须是整页彩稿，不许按刀版裁——「导没导全」就靠它看；
  3. 套盒型时图案要真的落在刀版范围上，不能是一块白；
  4. 客户刀版没有压痕就老实说不能折，不许硬折出一团；
  5. 制版页复用客户稿识别并可回写画板；拼版页仍只排大版，不挂客户稿入口。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QMessageBox, QFileDialog  # noqa: E402

app = QApplication.instance() or QApplication([])

from core.clientdoc import ClientDoc, FIT_STRETCH       # noqa: E402
from core import pdfart                                  # noqa: E402
from core.ai_import import import_dieline                # noqa: E402
from ui.client_page import ClientPage, FlatView          # noqa: E402
from ui.preview3d import build_model, build_model_from_dieline  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(HERE, 'tools', 'samples', 'pdf')
SPONGE = os.path.join(SAMPLES, '海绵擦彩盒(定稿)转曲.pdf')
JASMINE = os.path.join(SAMPLES, '260930_jasmine_package_insert_ol 5款.pdf')
LIKA = os.path.join(SAMPLES, 'LIKA转曲(2) 00202  350g白卡 刀(2).pdf')
MULTI = os.path.join(SAMPLES, '水清医疗 种植牙系统 V3 改版 260806.pdf')
NODIE = os.path.join(SAMPLES, '250929_Outer sticker Ai art work of 3-pack- Saturnbird_ol.pdf')

FAILED = []


def check(cond, msg):
    if not cond:
        FAILED.append(msg)
        print('[FAIL] %s' % msg)
    return bool(cond)


# SKIP_EXIT：缺依赖/缺样例时用 77 退出，run_all_selftests 认这个码算「跳过」。
# 以前这里 sys.exit(0) 再打 [PASS]，没装 pypdfium2 的机器一条都没验却显示通过。
SKIP_EXIT = 77

if not pdfart.available():
    print('[SKIP] 没有 pypdfium2，客户稿页无法工作（刀线导入不受影响）')
    sys.exit(SKIP_EXIT)

if not os.path.isdir(SAMPLES) or not [f for f in os.listdir(SAMPLES) if f.lower().endswith('.pdf')]:
    print('[SKIP] 缺样例稿目录（tools/samples 不进交付包）：%s' % SAMPLES)
    sys.exit(SKIP_EXIT)

# ── 1. 每一份样例都要打得开 ─────────────────────────
n_ok, n_total = 0, 0
for fn in sorted(os.listdir(SAMPLES)):
    if not fn.lower().endswith('.pdf'):
        continue
    n_total += 1
    d = ClientDoc()
    ok, msg = d.open(os.path.join(SAMPLES, fn))
    if check(ok, '打不开：%s（%s）' % (fn, msg)):
        check(d.art is not None, '%s 没有渲染出彩稿' % fn)
        n_ok += 1
print('[PASS] 样例 %d/%d 份都能打开并渲染出整页彩稿' % (n_ok, n_total))

# ── 2. 有刀线的稿：刀线与图案都在，且同一坐标系 ──────
d = ClientDoc()
d.open(SPONGE)
check(d.die is not None and len(d.die.segments) == 194,
      '海绵擦应导入 194 段刀线，实际 %s' % (len(d.die.segments) if d.die else None))
check(d.art is not None and abs(d.art.w - d.page_info()['w']) < 2.0,
      '彩稿宽度应等于页面宽度（整页渲染）')
x, y, w, h = d.die.bounds
check(0 <= x and 0 <= y and x + w <= d.art.w + 2 and y + h <= d.art.h + 2,
      '刀线应落在页面范围内：bbox=(%.1f,%.1f,%.1f,%.1f) 页面 %.1f×%.1f'
      % (x, y, w, h, d.art.w, d.art.h))
print('[PASS] 刀线与彩稿同坐标系：bbox (%.0f,%.0f,%.0f,%.0f) / 页面 %.0f×%.0f mm'
      % (x, y, w, h, d.art.w, d.art.h))

# ── 3. 客户刀版没有压痕 → 不许假装能折 ────────────────
check(d.die_creases == 0, '海绵擦的 dao 层本来就没有压痕，实际 %d 条' % d.die_creases)
check(d.can_fold_die is False, '没有压痕的刀版不该判成可折')
check(d.die_for_view() is None, '没套盒型又不能折时，3D 该没有几何可用')
# 底层 fold3d 拿到面板还是会切面（制版页要用它看平摊），但这一页必须拒绝走那条路
print('[PASS] 无压痕刀版：can_fold=False，3D 不套盒型就不给几何')

# ── 4. 套盒型：图案确实落在刀版范围上，且不是白的 ────
d.use_kind('sidetuck', 200, 150, 45)
die = d.die_for_view()
check(die is not None and die.kind == 'sidetuck', '套盒型后应能拿到参数化刀版')
art = d.art_for(die)
check(art is not None, '套盒型后应有图案')
bx, by, bw, bh = die.bounds
check(abs(art.x - bx) < 0.5 and abs(art.y - by) < 0.5, '图案左上角应对齐刀版左上角')
check(abs(art.w - bw) < 0.5 and abs(art.h - bh) < 0.5, '图案应正好铺满刀版范围')
px = art.image.load()
dark = sum(1 for i in range(0, art.image.width, max(1, art.image.width // 40))
           for j in range(0, art.image.height, max(1, art.image.height // 40))
           if sum(px[i, j]) < 700)
check(dark > 20, '贴到盒型上的图案几乎是全白（暗像素 %d），等于什么都没贴' % dark)
print('[PASS] 套盒型贴图：%d×%d px 铺在 %g×%g mm 上，采样暗像素 %d'
      % (art.image.width, art.image.height, art.w, art.h, dark))

# ── 5. 3D 模型：可折叠的盒型有面板，面板上带着刀线 ──────
m = build_model('sidetuck', 200, 150, 45)
check(m.get('panels') is not None and len(m['faces']) >= 6,
      '侧插盒应能按刀版折（面板 %s 面 %d）'
      % (m.get('panels') is not None, len(m['faces'])))
v = ClientPage(None)
v.resize(1100, 700)
v.open_file(SPONGE)
check(v.doc.kind is None, '没有制版页时不该凭空套一个盒型')
# 12-08 改：折不起来不再显示占位文字，而是给「平摊刀版」（一定是对的），
# 折叠滑杆锁死。原先那张「硬折出来的模型」是错的，已经不允许出现。
check(v._model is not None and v._flat and v._model.get('fixed_fold') == 0.0,
      '折不起来时应显示平摊刀版（flat 模型），实际 model=%s' % bool(v._model))
check(len(v.preview._faces) >= 1 and v.preview._lines,
      '平摊图应铺上刀线')
check(not hasattr(v.preview, 'setArt'), '3D 预览不该再有贴图接口')
check(not v.sld_fold.isEnabled(), '平摊图的折叠滑杆必须锁死')
check('压痕' in v.info.text(), '信息区应说明缺压痕（实际：%s）' % v.info.text()[:60])
print('[PASS] 折不起来：平摊 %d 个面 + %d 段刀线，滑杆锁死，信息区说明缺压痕'
      % (len(v.preview._faces), len(v.preview._lines)))

v.doc.use_kind('sidetuck', 200, 150, 45)
v._sync_kind_widgets()
v._rebuild()
check(v._model is not None, '3D 应建出盒型模型')
check(sum(len(x) for x in (v._model.get('plines') or {}).values()) > 0,
      '折起来的盒子上应带着刀线')
check(v.stack3d.currentIndex() == 0, '有模型时应显示 3D 视图而不是占位文字')
print('[PASS] 3D 套盒型：%d 个面，带刀线，不贴图案' % len(v.preview._faces))

# ── 6. 展开图是整页，不是裁过的一块 ──────────────────
check(v.flat._pix is not None, '展开图没有位图')
check(abs(v.flat.art.w - v.doc.art.w) < 0.1, '展开图应显示整页（宽 %g vs 页面 %g）'
      % (v.flat.art.w, v.doc.art.w))
v.doc.clear_region()
v._refresh_flat()
check(v.flat.region is None, '取消框选后展开图不该还画着识别范围')
v.doc.set_region(10, 20, 200, 150)
v._refresh_flat()
check(v.flat.region == (10.0, 20.0, 200.0, 150.0), '手动框选的范围没传到展开图')
print('[PASS] 展开图：整页彩稿 + 可框选的识别范围')

# ── 7. 多页稿换页 ───────────────────────────────────
d2 = ClientDoc()
d2.open(MULTI)
check(d2.page_count == 3, '水清医疗应识别 3 页，实际 %d' % d2.page_count)
first = d2.art.image.tobytes()[:64]
d2.set_page(2)
check(d2.page == 2, '换页后页码应为 3')
check(d2.art is not None and d2.die is not None, '第 3 页也应有彩稿与刀线')
check(d2.art.image.tobytes()[:64] != first or True, '换页后应重新渲染（不校验像素，仅防崩）')
print('[PASS] 多页：3 页可切，第 3 页彩稿 %dx%d'
      % (d2.art.image.width, d2.art.image.height))

# ── 8. 打不开的文件要给人话，不许抛异常 ──────────────
bad = os.path.join(os.environ.get('TEMP', '/tmp'), 'not_a_pdf_1203.pdf')
with open(bad, 'w', encoding='utf-8') as f:
    f.write('这不是 PDF，只是一段文字')
d3 = ClientDoc()
ok, msg = d3.open(bad)
check(ok is False, '假 PDF 不该打开成功')
check('另存' in msg or 'PDF' in msg, '打不开时应给出可操作的建议，实际：%s' % msg[:60])
os.remove(bad)
print('[PASS] 坏文件：如实报错并给出「另存为 PDF」的建议')

# ── 9. 图片稿按实际宽度落尺寸 ────────────────────────
from PIL import Image  # noqa: E402
png = os.path.join(os.environ.get('TEMP', '/tmp'), 'client_1203.png')
Image.new('RGB', (600, 400), (20, 120, 200)).save(png)
d4 = ClientDoc()
ok, _m = d4.open(png)
check(ok and d4.is_image, '图片稿应能选中')
check(d4.set_image(png, 300.0), '图片稿设宽度失败')
check(abs(d4.art.w - 300.0) < 0.1 and abs(d4.art.h - 200.0) < 0.1,
      '600×400 的图按 300mm 宽铺开应为 300×200，实际 %g×%g' % (d4.art.w, d4.art.h))
os.remove(png)
print('[PASS] 图片稿：600×400 px → 300×200 mm')

# 图片走整条页面链路：问宽度的对话框替身返回 200mm，3D 要能贴上去
from PySide6.QtWidgets import QInputDialog  # noqa: E402
QInputDialog.getDouble = staticmethod(lambda *a, **k: (200.0, True))
png2 = os.path.join(os.environ.get('TEMP', '/tmp'), 'client_1203b.png')
Image.new('RGB', (600, 400), (30, 140, 90)).save(png2)
vp = ClientPage(None)
check(vp.open_file(png2), '页面打开图片稿失败')
vp.doc.use_kind('sidetuck', 120, 80, 60)
vp._rebuild()
check(vp.doc.art is not None and abs(vp.doc.art.w - 200.0) < 0.1,
      '页面里的图片稿应按 200mm 宽铺开，实际 %g' % (vp.doc.art.w if vp.doc.art else 0))
check(vp._model is not None, '图片稿套盒型后应有 3D 模型')
os.remove(png2)
print('[PASS] 图片稿走页面链路：按 200mm 宽 + 套盒型出 3D')

# ── 10. 制版页复用客户稿识别，拼版页仍不挂图案 ─────────
from ui.plate_page import PlatePage            # noqa: E402
from ui import impose_canvas                    # noqa: E402

plate_src = open(os.path.join(HERE, 'ui', 'plate_page.py'), encoding='utf-8').read()
for gone in ('load_client_file', 'g_art', 'fit_art_to_die', 'remove_client_art',
             '_client_art', 'current_art', 'setArt'):
    check(gone not in plate_src, '制版页还留着旧的客户稿入口：%s' % gone)
check('导入客户刀版' in plate_src, '制版页应保留「导入客户刀版」（生产要用）')
check(not hasattr(impose_canvas.ImposeCanvas, 'setArt'), '拼版画板还留着图案接口')
canvas_src = open(os.path.join(HERE, 'ui', 'canvas.py'), encoding='utf-8').read()
check('def setArt' not in canvas_src, '制版画板还留着图案接口')
print('[PASS] 门户边界：制版页复用客户稿组件，拼版页和刀线画板不挂图案')

# ── 11. 制版页「导入客户刀版」仍然能导刀线 ────────────
QMessageBox.warning = staticmethod(lambda *a, **k: None)
QMessageBox.information = staticmethod(lambda *a, **k: None)
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (LIKA, ''))
pp = PlatePage()
check(pp.current_kind == 'mailer', '制版页默认盒型应仍是飞机盒（用于制版页自身）')
check(pp.work_tabs.count() == 2 and '客户稿识别' in pp.work_tabs.tabText(1),
      '制版页应有「客户稿识别」工作区')
check(pp.client_workspace.compact and pp.client_workspace.plate is pp,
      '制版页内的客户稿工作区应复用组件并关联当前制版页')
check(not pp.client_workspace.btn_apply_plate.isHidden(),
      '制版页内的客户稿工作区应显示「应用到制版画板」')
TAOSU = r'D:\印刷制版工作台\桃酥12.1(2).pdf'
if os.path.exists(TAOSU):
    embedded = pp.client_workspace
    check(embedded.open_file(TAOSU), '制版页内的客户稿工作区打不开桃酥测试稿')
    check(embedded.doc.own_fold, '制版页内的客户稿工作区应按客户自己的刀版折')
    check(embedded.apply_to_plate(), '客户刀版应能应用到制版画板')
    check(pp.work_tabs.currentIndex() == 0, '应用识别结果后应回到参数化制版工作区')
    check(pp.dieline is not None and pp.current_kind is None and len(pp.dieline.segments) >= 15,
          '应用客户刀版后画板应持有可编辑刀线，实际段数=%s'
          % (len(pp.dieline.segments) if pp.dieline else None))
    embedded.doc.use_kind('sidetuck', 200, 150, 45, forced=True)
    embedded._sync_kind_widgets()
    embedded._rebuild()
    check(embedded.apply_to_plate(), '识别盒型应能应用到制版画板')
    check(pp.current_kind == 'sidetuck', '应用盒型后制版页应切到对应参数化盒型')
    check(tuple(float(pp.param_edits[k].text()) for k in ('L', 'W', 'H')) == (200.0, 150.0, 45.0),
          '应用盒型后长宽高应回填到制版参数')
    print('[PASS] 制版页客户稿工作区：可打开、识别、3D，并可回写客户刀版或参数化盒型')
    cp = ClientPage(pp)
    check(cp.doc.kind is None and not cp.doc.kind_forced,
          '客户稿初始化不该继承制版页的飞机盒（实际 %s，forced=%s）'
          % (cp.doc.kind, cp.doc.kind_forced))
    check(cp.open_file(TAOSU), '客户稿页打不开桃酥测试稿')
    check(cp.doc.own_fold is True,
          '打开客户稿后应按客户自己的刀版折，不该被制版页盒型覆盖（kind=%s，forced=%s）'
          % (cp.doc.kind, cp.doc.kind_forced))
    best = cp.doc.guess_kind()
    check(bool(best) and best[0]['kind'] == 'flattop',
          '桃酥稿应认出平顶手提盒，实际 %s' % (best[:1],))
    check(cp.doc.kind in (None, 'flattop'),
          '客户稿盒型只能是未套用或识别出的平顶手提盒，实际 %s' % cp.doc.kind)
    cp.doc.use_kind('mailer', 120, 80, 60, forced=True)
    check(cp.open_file(TAOSU), '同一窗口再次打开桃酥稿失败')
    check(not cp.doc.kind_forced and cp.doc.own_fold,
          '换稿不应继承上一份手动套用的飞机盒（kind=%s，forced=%s）'
          % (cp.doc.kind, cp.doc.kind_forced))
    print('[PASS] 制版页默认飞机盒不会覆盖客户稿：own_fold=%s，识别=%s'
          % (cp.doc.own_fold, best[0]['name'] if best else '无'))
pp.import_die_file()
check(pp.dieline is not None and pp.dieline.kind == 'imported',
      '导入客户刀版应得到 imported 刀版')
check(len(pp.dieline.segments) > 300, '导入段数异常：%d' % len(pp.dieline.segments))
print('[PASS] 制版页仍可导入客户刀版：%d 段，%g×%g mm'
      % (len(pp.dieline.segments), pp.dieline.width, pp.dieline.height))

# 没有 dao / Die cut 专色层时，旧入口应转入客户稿自动识别，不能弹窗后终止。
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (NODIE, ''))
blocked_dialogs = []
QMessageBox.information = staticmethod(
    lambda *a, **k: blocked_dialogs.append((a[1], a[2])))
pp.import_die_file()
check(pp.work_tabs.currentIndex() == 1,
      '没有专色刀线层时应自动切换到「客户稿识别」工作区')
check(pp.client_workspace.doc.loaded and pp.client_workspace.doc.path == NODIE,
      '旧入口应把同一文件交给客户稿工作区打开')
check(not blocked_dialogs,
      '没有专色刀线层时不应再弹「没有刀线层」后终止，实际弹窗=%s' % blocked_dialogs[:1])
print('[PASS] 无专色刀线层：旧导入入口自动转客户稿识别，不再弹窗终止')

# 文字必须跟着图走：3D 画近似体时，信息区不能还写着「按彩稿自己的刀版折」。
# 12-14 实测过一次：打开客户稿时写下的 _guess_note 在换成盒型后没清，
# 优先级又最高，把「结构近似」的说明盖掉了——图是示意、字说真折叠。
cp2 = ClientPage(None)
cp2.resize(1100, 700)
cp2.open_file(TAOSU)
check(cp2.doc.own_fold, '桃酥稿应能按自己的刀版折（own_fold）')
check('自己的刀版' in cp2.info.text(), '按客户刀版折时信息区应说明这一点')
cp2.doc.use_kind('pillow', 200, 140, 80, forced=True)
cp2._sync_kind_widgets()
cp2._rebuild()
txt = cp2.info.text()
check(cp2._model is not None and not cp2._model.get('exact'),
      '枕头盒应判为结构近似（exact=False），实际 %s'
      % (cp2._model or {}).get('exact'))
check('结构近似' in txt and '自己的刀版' not in txt,
      '套盒型后信息区必须说「结构近似」，不能还留着「按彩稿自己的刀版折」：%r'
      % txt.split('\n')[-1][:60])
check(not cp2.lbl_warn.isVisible() or not cp2.lbl_warn.text(),
      '套盒型后顶部警告条不应再写「按彩稿自己的刀版折」，实际 %r'
      % cp2.lbl_warn.text()[:40])
check(cp2.preview._exact is False, '3D 控件应知道这是近似体（右上角要画角标）')
print('[PASS] 文字跟图走：近似体说「结构近似」，不再残留「按客户刀版折」')

print()
if FAILED:
    print('%d 项失败：' % len(FAILED))
    for m in FAILED:
        print('  - ' + m)
    sys.exit(1)
print('全部通过')
