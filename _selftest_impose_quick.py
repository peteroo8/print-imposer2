# -*- coding: utf-8 -*-
"""拼版页快速出图自检：只填产品长宽即可生成拼版图，高级选项默认折叠。

通过公开 seam（Workbench.show_page('impose') -> 输入框 -> 生成按钮）
断言：输入框驱动刀版尺寸、拼版结果产生、高级选项可展开。
可独立运行：QT_QPA_PLATFORM=offscreen python _selftest_impose_quick.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from ui import theme

app = QApplication.instance() or QApplication([])
theme.apply(app)

from main import Workbench

w = Workbench()
w.show()
w.show_page('impose')
p = w.impose

assert not p.btn_adv.isChecked(), '高级选项默认不应展开'
assert p.adv_panel.isHidden(), '高级选项默认应隐藏，不特意体现'
assert p.ed_pw.isVisible() and p.ed_ph.isVisible(), '特殊纸张宽高应在快速出图区直接可见'

# 默认联动制版页：打开拼版页就已按制版页当前盒型排好（不联动是旧行为，曾被用户指出「没有做到联动」）
assert p.chk_use_plate.isChecked(), '默认应勾选「跟随制版页盒型」'
assert p.result is not None, '默认联动下打开拼版页应已排出结果'
assert not p.ed_prod_w.isEnabled(), '联动时产品长宽输入应禁用'
assert '已联动' in p.link_label.text(), '联动标签应显示盒型：%s' % p.link_label.text()
p.chk_use_plate.setChecked(False)      # 下面这段测手动输入路径
app.processEvents()
assert p.ed_prod_w.isEnabled(), '取消联动后产品长宽应可输入'
print('[PASS] 默认联动制版页：启动即排好；取消勾选才走手动输入')

p.ed_prod_w.setText('200')
p.ed_prod_h.setText('120')
p.ed_qty.setText('1000')
p.btn_quick.click()
app.processEvents()

assert p.result is not None, '点击生成后应产生拼版结果'
assert abs(p._dieline.width - 200) < 1e-6, '产品长未驱动刀版宽度'
assert abs(p._dieline.height - 120) < 1e-6, '产品宽未驱动刀版高度'
print('[PASS] 产品 200x120mm -> 直接生成拼版图，刀版尺寸正确')

# ── 快速矩形刀版没有插拼收益时，一键按钮也要清掉手工散排并明确说明 ──
p.arrange.setCurrentText('普通排法')
p.btn_quick.click()
app.processEvents()
_quick_expected = [(q.x, q.y, q.w, q.h, q.rotated, q.flip)
                   for q in p.result.placements]
for _i, _q in enumerate(p.result.placements):
    _q.dx, _q.dy = 30.0 + _i, -20.0 - _i
p.btn_nest.click()
app.processEvents()
assert all(q.dx == 0 and q.dy == 0 for q in p.result.placements), \
    '无插拼收益时一键按钮也应恢复自动位置，实际 %r' % [(q.dx, q.dy) for q in p.result.placements]
assert [(q.x, q.y, q.w, q.h, q.rotated, q.flip) for q in p.result.placements] == _quick_expected, \
    '无插拼收益时应恢复普通自动网格'
assert not p.result.params.get('nest'), '矩形刀版无收益时不应伪造插拼结果'
assert '插拼没有多放' in p.summary.text(), '无收益时必须明确说明：%s' % p.summary.text()
assert '已恢复普通自动排布' in p.sel_label.text(), '无收益时也应明确反馈已清除手工散排'
p.arrange.setCurrentText('普通排法')
p.calc()
app.processEvents()
print('[PASS] 一键插拼混拼：无收益时清除手工散排并明确说明')

p.btn_adv.setChecked(True)
app.processEvents()
assert p.adv_panel.isVisible(), '高级选项展开后应可见'
print('[PASS] 高级选项默认折叠，可按需要展开')

# ── 界面控件 ↔ 引擎 对照：每个高级选项改了值，结果里必须看得到（不能有摆设控件） ──
p.ed_qty.setText('1000')
p.paper.setCurrentText('A3')
p.btn_adv.setChecked(True)
p.btn_quick.click()
app.processEvents()
r = p.result
assert r is not None and not r.rotated, '200x120 在 A3 上应能正放'
assert (r.item_w, r.item_h) == (206.0, 126.0), '格位应为产品尺寸 + 两侧出血(3)，实际 %sx%s' % (r.item_w, r.item_h)
assert p.canvas._origin == p._origin, '画板与导出应使用同一个刀版原点'

p.ed_bleed.setText('5')
app.processEvents()
assert (p.result.item_w, p.result.item_h) == (210.0, 130.0), '出血控件未生效'
p.ed_gutter.setText('8')
app.processEvents()
assert p.result.params['gutter'] == 8, '刀缝控件未生效'
p.ed_margin.setText('15')
app.processEvents()
assert p.result.params['margin'] == 15 and min(q.x for q in p.result.placements) >= 15, '边距控件未生效'
p.ed_gripper.setText('20')
app.processEvents()
assert p.result.params['gripper'] == 20, '叼口宽度控件未生效'
y_bottom = max(q.ry + q.h for q in p.result.placements)
assert y_bottom <= 420 - 15 - 20 + 1e-6, '叼口在下：盒位不应进入底部叼口区，实际到 %.1f' % y_bottom
p.cb_gripper.setCurrentText('上')
app.processEvents()
assert p.result.params['gripper_edge'] == 'top', '叼口位置控件未传入引擎'
y_top = min(q.ry for q in p.result.placements)
assert y_top >= 15 + 20 - 1e-6, '叼口在上：盒位不应进入顶部叼口区，实际从 %.1f 开始' % y_top
print('[PASS] 出血 / 刀缝 / 边距 / 叼口宽度 / 叼口位置：控件值全部进入引擎并改变排布')

p.ed_waste.setText('0')
app.processEvents()
exact = p.stat_sheets_val.text()
p.ed_waste.setText('10')
app.processEvents()
assert int(p.stat_sheets_val.text()) > int(exact), '放数控件未生效：0%% 时 %s 张，10%% 时 %s 张' % (exact, p.stat_sheets_val.text())
# 比选表里当前纸张那一行的张数，应与上方「需用纸张」一致
row = next(i for i in range(p.table.rowCount()) if p.table.item(i, 0).text() == 'A3')
assert p.table.item(row, 6).text() == p.stat_sheets_val.text(), \
    '比选表需张数(%s) 与 需用纸张(%s) 不一致' % (p.table.item(row, 6).text(), p.stat_sheets_val.text())
# 「单件用纸」= 纸面积 ÷ 每版个数：这个数才是用户能直观比较「哪张纸省」的口径
per_txt = p.table.item(row, 5).text()
per_val = float(per_txt)
sheet_area = 297 * 420 / 1e6
assert abs(per_val - sheet_area / max(1, p.result.count)) < 2e-3, \
    'A3 单件用纸 %s m² 与 纸面积/每版个数(%.3f) 不符' % (per_txt, sheet_area / max(1, p.result.count))
print('[PASS] 放数参与张数；比选表与「需用纸张」数字一致；单件用纸 = 纸面积÷每版个数')

# ── 同版重排必须保留单个盒位的手动旋转，不能一点重新拼版就回正 ──
from ui.impose_canvas import rot_angle  # noqa: E402

p.paper.setCurrentText('大度全张')
p.ed_cols.setText('2')
p.ed_rows.setText('2')
p.btn_calc.click()
app.processEvents()
_rot_pl = p.result.placements[0]
_rot_before = rot_angle(_rot_pl)
p.canvas.selection = [0]
p.canvas.selected = 0
assert p.canvas.rotate_selected(1) == 1, '应先能手动旋转一个盒位'
_rot_state = (rot_angle(_rot_pl), _rot_pl.w, _rot_pl.h, _rot_pl.dx, _rot_pl.dy)
assert _rot_state[0] != _rot_before, '手动旋转应改变盒位角度'
p.btn_calc.click()
app.processEvents()
_rot_after_pl = p.result.placements[0]
_rot_after = (rot_angle(_rot_after_pl), _rot_after_pl.w, _rot_after_pl.h,
              _rot_after_pl.dx, _rot_after_pl.dy)
assert _rot_after == _rot_state, \
    '同版重新拼版后手动旋转被重置：%r → %r' % (_rot_state, _rot_after)
p.ed_cols.clear()
p.ed_rows.clear()
print('[PASS] 同版重排保留手动旋转角度、宽高与位置')

# ── 纸面积：大版留白要说清「每个盒子摊多少纸」，并给出真的更省的纸 ──
import re  # noqa: E402
from core.impose import PAPERS as _PAPERS  # noqa: E402

p.paper.setCurrentText('正度四开')
p.btn_calc.click()
app.processEvents()
hint = p._paper_hint(p.result)
assert hint.startswith('纸面积：单件 '), '摘要缺少「单件用纸」：%r' % hint
per_cur = 393 * 546 / 1e6 / max(1, len(p.result.active()))
assert abs(float(hint.split('纸面积：单件 ')[1].split(' ')[0]) - per_cur) < 2e-3, \
    '单件用纸应 = 纸面积 ÷ 每版个数 %.3f，实际 %r' % (per_cur, hint)
m = re.search(r'换「([^」]+)」(\d+) 个/版 → 单件 ([0-9.]+) m²，省 (\d+)%', hint)
assert m, '正度四开上排这么空，应建议换更省纸的方案：%r' % hint
_pname, _cnt, _per_new, _save = m.group(1), int(m.group(2)), float(m.group(3)), int(m.group(4))
assert _pname != '正度四开', '不该建议换成当前这张纸'
assert abs(_PAPERS[_pname][0] * _PAPERS[_pname][1] / 1e6 / _cnt - _per_new) < 2e-3, \
    '建议里的单件用纸与那张纸的实际不符：%r' % hint
assert _per_new < per_cur and _save >= 3, \
    '建议必须真的更省：当前 %.3f → %s %.3f' % (per_cur, _pname, _per_new)
print('[PASS] 纸面积：单件 %.3f m²；建议换「%s」%d 个/版 → 单件 %.3f m²（省 %d%%）'
      % (per_cur, _pname, _cnt, _per_new, _save))

# ── 三种结论都要说全：能换 / 最省的纸被机型挡住 / 已经是能上机最省 ──
# 实测坑：以前「上不了机的纸」被直接跳过。飞机盒 366×335 在 CD102 上，
# 正度全张 6 个/版能省 33%，却因为 787×1092 进不去机器被悄悄吞掉，
# 摘要只剩一句「单件 0.215」，用户自然觉得「改了跟没改一样」。
_was_link = p.chk_use_plate.isChecked()
if _was_link:
    p.chk_use_plate.setChecked(False)
app.processEvents()
p.ed_prod_w.setText('366')
p.ed_prod_h.setText('335')
p.press.setCurrentText('海德堡 CD102-6+L')
app.processEvents()
p.paper.setCurrentText('正度四开')
p.btn_calc.click()
app.processEvents()
assert len(p.result.active()) == 1, '飞机盒 366×335 在正度四开上只能放 1 个（几何极限）'
_h2 = p._paper_hint(p.result)
assert '⚠ 最省的是' in _h2 and '上不了' in _h2 and '换机型' in _h2, \
    '最省的纸被机型挡住时必须点名说清，不能悄悄不提：%r' % _h2
print('[PASS] 最省纸被机型挡住 → 摘要点名：%s' % _h2.split('　｜　')[-1])

# 一键换最省纸：摘要里的建议要让用户点得到，别指望自己去比选表里找那一行
p.press.setCurrentText('不限')
app.processEvents()
p.paper.setCurrentText('正度四开')
p.btn_calc.click()
app.processEvents()
_per_before = p.result.sheet_w * p.result.sheet_h / max(1, len(p.result.active()))
_cnt_before = len(p.result.active())
_cheap_name = p._paper_hint(p.result).split('换「')[1].split('」')[0]
_expected_paper = '自定义…' if _cheap_name.startswith('自定义最小') else _cheap_name
p.btn_cheap.click()
app.processEvents()
assert p.paper.currentText() == _expected_paper, \
    '「换最省纸」应换成摘要推荐的那张 %s，实际 %s' % (_cheap_name, p.paper.currentText())
_per_after = p.result.sheet_w * p.result.sheet_h / max(1, len(p.result.active()))
assert _per_after < _per_before * 0.97, \
    '换最省纸后单件用纸没降下来：%.3f → %.3f' % (_per_before, _per_after)
assert len(p.result.active()) >= _cnt_before, '换最省纸后每版个数不能减少'
assert '已是能上机最省的纸' in p.summary.text(), '换成最省纸后应说明「已是最省」：%s' % p.summary.text()
p.btn_cheap.click()          # 幂等：已经最省时再点不能乱换
app.processEvents()
assert p.paper.currentText() == _expected_paper, '已经最省时再点「换最省纸」不该换纸'
assert '已经是最省' in p.summary.text(), '再点应说明「已经是最省」，不能空转：%s' % p.summary.text()
print('[PASS] 一键换最省纸：正度四开 %d 个/版 单件 %.3f → %s %d 个/版 单件 %.3f'
      % (_cnt_before, _per_before / 1e6, _cheap_name, len(p.result.active()), _per_after / 1e6))

# ── 自定义纸 + 按这版裁到最小：标准纸规格就那么几档，放 1 个的大版空白一半，得让用户自己裁 ──
p.paper.setCurrentText('大度四开')
p.btn_calc.click()
app.processEvents()
assert (p.result.sheet_w, p.result.sheet_h) == (444, 597), '起点应为大度四开 444×597'
_per_std = p.result.sheet_w * p.result.sheet_h / max(1, len(p.result.active()))
p.btn_minp.click()
app.processEvents()
assert p.paper.currentText() == '自定义…', '点了「按这版裁到最小」应切到自定义纸，实际 %s' % p.paper.currentText()
_w_txt, _h_txt = p.ed_pw.text(), p.ed_ph.text()
assert _w_txt.replace('.', '').isdigit() and _h_txt.replace('.', '').isdigit(), \
    '裁切尺寸应填成数字，实际 %r × %r' % (_w_txt, _h_txt)
assert (p.result.sheet_w, p.result.sheet_h) == (float(_w_txt), float(_h_txt)), \
    '排布用的纸与裁切尺寸不一致：%s×%s vs %s×%s' % (
        p.result.sheet_w, p.result.sheet_h, _w_txt, _h_txt)
# 裁完盒位数不能少：少一个盒子就是真亏，比空白严重得多
assert len(p.result.active()) == _cnt_before, \
    '裁切后盒位数掉了：%d → %d' % (_cnt_before, len(p.result.active()))
_per_min = p.result.sheet_w * p.result.sheet_h / len(p.result.active())
assert _per_min < _per_std * 0.7, '大度四开只放 1 个，裁到刚够应省一半以上：%.3f → %.3f' % (
    _per_std / 1e6, _per_min / 1e6)
# 公式核对：列×格位 + 刀缝 + 两侧边距 + 叼口（不能拿盒位坐标的外框算：
# layout 会把格位居中，外框里带着居中偏移，算出来会比实际需要的大两圈）
_r = p.result
_p0 = _r.active()[0]
_prm = _r.params
_exp_w = _r.cols * _p0.w + max(0, _r.cols - 1) * _prm['gutter'] + 2 * _prm['margin']
_exp_h = _r.rows * _p0.h + max(0, _r.rows - 1) * _prm['gutter'] + 2 * _prm['margin']
if _prm.get('gripper_edge') in ('left', 'right'):
    _exp_w += _prm['gripper']
else:
    _exp_h += _prm['gripper']
assert abs(_r.sheet_w - _exp_w) <= 60 and abs(_r.sheet_h - _exp_h) <= 60, \
    '刚够尺寸离公式算的 %g×%g 太远（实际 %g×%g），八成又用了居中偏移的外框' % (
        _exp_w, _exp_h, _r.sheet_w, _r.sheet_h)
# 自定义纸要进比选表，否则用户裁完在表里找不到自己这张
assert p.table.item(0, 0).text() == '自定义', '比选表第一行应是自定义纸，实际 %r' % p.table.item(0, 0).text()
# 填错（清空高度）不能崩，要明说卡在哪
p.ed_ph.setText('')
app.processEvents()
assert p.result is None, '自定义纸没填好时不该留着上一版结果'
assert '自定义纸张还没填' in p.summary.text(), '自定义纸没填好应明确提示：%s' % p.summary.text()
p.ed_ph.setText(_h_txt)
app.processEvents()
assert p.result is not None and len(p.result.active()) == _cnt_before, '填回高度后应恢复正常排布'
print('[PASS] 自定义纸：大度四开 %d 个/版 单件 %.3f → 裁到 %s×%s 单件 %.3f（省 %.0f%%）'
      % (_cnt_before, _per_std / 1e6, _w_txt, _h_txt, _per_min / 1e6,
         (1 - _per_min / _per_std) * 100))

# 换最省纸不能只比较标准纸：自定义纸已经比标准纸省，但继续裁到最小还能再省。
p.ed_pw.setText('420')
p.ed_ph.setText('400')
app.processEvents()
assert p.result is not None and p.result.count == 1
_per_before_cheap = p.result.sheet_w * p.result.sheet_h
p.btn_cheap.click()
app.processEvents()
assert p.paper.currentText() == '自定义…', '最小候选是特殊纸时仍应保持自定义纸'
assert (p.result.sheet_w, p.result.sheet_h) == (406, 387), \
    '换最省纸应把 420×400 自定义纸裁到 406×387，实际 %s×%s' % (p.result.sheet_w, p.result.sheet_h)
assert p.result.sheet_w * p.result.sheet_h < _per_before_cheap, '换最省纸后单件用纸应下降'
print('[PASS] 换最省纸：自定义纸也参与比较，并自动采用最小特殊纸候选')

p.press.setCurrentText('不限')
p.ed_prod_w.setText('200')
p.ed_prod_h.setText('120')
if _was_link:
    p.chk_use_plate.setChecked(True)
app.processEvents()
p.btn_calc.click()
app.processEvents()

# 摘要多行时不能被裁成一行（曾经的 bug：wordWrap 的 QLabel 只拿到单行高度，
# 「上机 / 纸面积 / 提示 / ⚠ 超出可印刷区」全部看不见，用户只看到半句话）
assert p.summary.height() >= p.summary.sizeHint().height(), \
    '摘要被裁：实际 %dpx / 需要 %dpx（%d 行）' % (
        p.summary.height(), p.summary.sizeHint().height(),
        p.summary.text().count('\n') + 1)
print('[PASS] 摘要 %d 行全部可见（%dpx）'
      % (p.summary.text().count('\n') + 1, p.summary.height()))
p.paper.setCurrentText('A3')
p.btn_calc.click()
app.processEvents()

p.ed_cols.setText('2')
p.ed_rows.setText('3')
p.btn_calc.click()          # 手动调整区：点「重新拼版」生效
app.processEvents()
assert (p.result.cols, p.result.rows, p.result.count) == (2, 3, 6), '手动行列控件未生效'
assert p.result.manual, '手动行列应为手动模式'
p.ed_bleed.setText('3')
p.chk_rot.setChecked(True)
p.btn_calc.click()
app.processEvents()
assert p.result.rotated, '整体旋转控件未生效'
assert (p.result.item_w, p.result.item_h) == (126.0, 206.0), \
    '旋转 90° 后格位宽高应互换为 126x206，实际 %sx%s' % (p.result.item_w, p.result.item_h)
print('[PASS] 手动行列、整体旋转：生效，且旋转后格位宽高互换（不会压到相邻盒位）')

# 放不下要明说，不能点了没反应
p.chk_rot.setChecked(False)
p.ed_cols.clear()
p.ed_rows.clear()
p.btn_calc.click()
app.processEvents()
p.paper.setCurrentText('A4')
p.ed_prod_w.setText('180')
p.ed_prod_h.setText('120')
app.processEvents()
assert p.result is not None, '180x120 应能放进 A4'
p.ed_prod_w.setText('260')
app.processEvents()
assert p.result is None, '260 宽放不进 A4，不应给出排布结果'
assert '放不进' in p.summary.text(), '放不下时应在界面明说：%s' % p.summary.text()
assert p.stat_slots_val.text() == '—', '放不下时统计卡应显示 —，而不是上一次的旧数字'
print('[PASS] 产品放不下纸张：界面明确提示，统计卡不残留旧数字')

# 用户实测：967×438 纸看似比 947.05×418.18 产品大，但扣出血/边距/叼口后放不下。
# 提示必须把真实可印刷区和最小用纸算给用户看，不能只报纸张外形。
p.ed_bleed.setText('3')
p.ed_gutter.setText('3')
p.ed_margin.setText('8')
p.ed_gripper.setText('12')
p.cb_gripper.setCurrentText('下')
p.paper.setCurrentText('自定义…')
p.ed_pw.setText('967')
p.ed_ph.setText('438')
p.ed_prod_w.setText('947.05')
p.ed_prod_h.setText('418.18')
app.processEvents()
assert p.result is None, '当前参数下 947.05×418.18 不应排进 967×438 纸'
_fit_msg = p.summary.text()
assert '加四边 3 mm 出血后需 953.05×424.18 mm' in _fit_msg, _fit_msg
assert '可印刷区只有 951×410 mm' in _fit_msg, _fit_msg
assert '下边叼口 12 mm' in _fit_msg, _fit_msg
assert '969.05×452.18 mm' in _fit_msg, _fit_msg
assert '自动旋转也放不下' in _fit_msg, _fit_msg
assert '四边统一边距最多约 0.91 mm' in _fit_msg, _fit_msg
assert '若叼口可为 0，四边统一边距最多约 6.91 mm' in _fit_msg, _fit_msg
p.ed_margin.setText('0')
p.ed_gripper.setText('0')
app.processEvents()
assert p.result is not None and p.result.count == 1, '去掉边距和叼口后应能放下 1 个'
p.ed_margin.setText('8')
p.ed_gripper.setText('12')
app.processEvents()
print('[PASS] 放不下提示：含出血尺寸、可印刷区、边距/叼口和最小纸张均计算正确')

# 标准对开不是万能的：产品长边 953.05mm 已超过大度对开最长边 889mm。
# 全张能放下，但特殊采购纸只要尺寸足够，不应被强制换成全张。
for _name in ('正度对开', '大度对开'):
    p.paper.setCurrentText(_name)
    app.processEvents()
    assert p.result is None, '%s 放不下 947.05×418.18 产品' % _name
    assert '即使边距和叼口都为 0' in p.summary.text(), p.summary.text()
for _name, _count in (('正度全张', 1), ('大度全张', 2)):
    p.paper.setCurrentText(_name)
    app.processEvents()
    assert p.result is not None and p.result.count == _count, \
        '%s 应能放下 %d 个，实际 %s' % (_name, _count, p.result.count if p.result else None)
p.paper.setCurrentText('A4')
app.processEvents()
print('[PASS] 标准纸：正度/大度对开确实放不下；正度全张 1 个、大度全张 2 个')

# ── 极端参数不卡死（假死回归：负刀缝曾让格位趋近 0、行列数爆炸，界面线程卡死「未响应」）──
import time as _t

p.ed_prod_w.setText('50')
p.ed_prod_h.setText('40')
p.ed_bleed.setText('-5')          # 负出血
p.ed_gutter.setText('-2')         # 负刀缝：修复前会让 (w+gutter)≈0，行列数爆炸
p.ed_margin.setText('-1')
p.ed_gripper.setText('-3')
t0 = _t.time()
p.btn_calc.click()
app.processEvents()
assert _t.time() - t0 < 10, '负的出血/刀缝/边距/叼口不应卡死界面'
assert p.result is not None, '负数按 0 处理后 50x40 应能正常拼版'
assert p.result.params['gutter'] == 0.0 and p.result.params['bleed'] == 0.0, '负参数应被钳到 0'
p.ed_bleed.setText('3')
p.ed_gutter.setText('3')
p.ed_margin.setText('8')
p.ed_gripper.setText('12')

p.ed_cols.setText('99999')        # 超出上限的手动行列：按自动处理，不卡死
p.ed_rows.setText('99999')
t0 = _t.time()
p.btn_calc.click()
app.processEvents()
assert _t.time() - t0 < 10, '超大手动行列不应卡死界面'
assert p.result is not None and p.result.count <= 50000, '盒位数量应有上限'
p.ed_cols.clear()
p.ed_rows.clear()

p.ed_prod_w.setText('0.01')       # 超小产品：格子极小、数量大但有界
p.ed_prod_h.setText('0.01')
t0 = _t.time()
p.btn_calc.click()
app.processEvents()
assert _t.time() - t0 < 10, '超小产品不应卡死界面'
print('[PASS] 极端参数（负出血/负刀缝/超大行列/超小产品）：全部有界，界面不卡死')

# ── 印刷机匹配：纸能不能上机的判定（正放/横放进纸都算）──
from core.impose import PRESSES, PAPERS as _PAPERS, paper_fits_press

assert paper_fits_press(597, 889, '海德堡 CD102-6+L'), '大度对开横放应能上 CD102'
assert not paper_fits_press(889, 1194, '海德堡 CD102-6+L'), '大度全张应上不了 CD102'
assert not paper_fits_press(597, 889, '海德堡 SM74'), '大度对开应上不了 SM74'
assert paper_fits_press(444, 597, '海德堡 SM74'), '大度四开应能上 SM74'
assert paper_fits_press(210, 297, '海德堡 SM74'), 'A4 应能上 SM74'
assert paper_fits_press(889, 1194, '不限'), '未选印刷机时不做限制'
print('[PASS] 上机判定：CD102 收对开、SM74 收四开，全张上不了对开机')

# 选机型 → 叼口预置 + 纸张下拉与比选表只留能上机的纸
p.ed_prod_w.setText('200')
p.ed_prod_h.setText('120')
p.press.setCurrentText('海德堡 SM74')
app.processEvents()
assert p.ed_gripper.text() == '10', 'SM74 叼口应预置 10mm，实际 %s' % p.ed_gripper.text()
papers = [p.paper.itemText(i) for i in range(p.paper.count())]
assert '大度全张' not in papers and '大度四开' in papers, '纸张下拉应只留能上 SM74 的纸：%s' % papers
tbl = [p.table.item(i, 0).text() for i in range(p.table.rowCount())]
assert tbl and all(paper_fits_press(*_PAPERS[n], '海德堡 SM74') for n in tbl), \
    '比选表应只含可上机纸张：%s' % tbl
assert '上机：海德堡 SM74' in p.summary.text(), '摘要应显示上机信息：%s' % p.summary.text()
print('[PASS] 选 SM74：叼口预置 10mm，纸张与比选表只列能上机的纸')

# 当前纸被机型排除 → 自动换到「能上机且最省纸」的那张，摘要明说
p.press.setCurrentText('不限')
app.processEvents()
p.paper.setCurrentText('大度全张')
app.processEvents()
p.press.setCurrentText('海德堡 CD102-6+L')
app.processEvents()
assert p.ed_gripper.text() == '12', 'CD102 叼口应预置 12mm，实际 %s' % p.ed_gripper.text()
# 候选里按「单件用纸 = 纸面积 ÷ 每版个数」挑最小，而不是挑最大的纸
from core.impose import layout as _layout  # noqa: E402
_cd = [p.paper.itemText(i) for i in range(p.paper.count())]
_cd = [n for n in _cd if n in _PAPERS]      # 自定义纸没有固定尺寸，不参与这轮比选
_cands = {}
for _n in _cd:
    _r = _layout(p._dieline.width, p._dieline.height, *_PAPERS[_n], **p._params())
    if _r and _r.count > 0:
        _cands[_n] = _PAPERS[_n][0] * _PAPERS[_n][1] / _r.count
_cheapest = min(_cands, key=lambda n: _cands[n])
assert p.paper.currentText() == _cheapest, \
    '上不了机时应换到最省纸的「%s」(单件 %.0f mm²)，实际 %s' % (
        _cheapest, _cands[_cheapest], p.paper.currentText())
assert '最省纸' in p.summary.text(), '自动换纸应在摘要里说明：%s' % p.summary.text()
p.press.setCurrentText('不限')
app.processEvents()
print('[PASS] 纸张上不了所选机型：自动换成「能上机且单件最省纸」的那张并明说')

# ── 制版联动：勾选跟随 → 用制版页盒型展开尺寸；制版页改动自动重排 ──
w.show_page('plate')
w.plate.select_kind('mailer')
app.processEvents()
g0 = w.plate.dieline
assert g0 is not None and g0.width > 0, '制版页应有可用盒型'
w.show_page('impose')
p.chk_use_plate.setChecked(True)
app.processEvents()
assert p._dieline is not None and abs(p._dieline.width - g0.width) < 1e-6, \
    '联动后应用制版页盒型的展开尺寸：%s vs %s' % (p._dieline.width, g0.width)
assert p.result is not None, '勾选跟随后应立即排出结果'
assert not p.ed_prod_w.isEnabled(), '联动时产品长宽输入应禁用'
assert '已联动' in p.link_label.text(), '联动标签应显示盒型：%s' % p.link_label.text()
old_w = p._dieline.width
w.plate.param_edits['H'].setText('100')     # 制版页改高 → 展开宽度变 → 拼版应自动跟随
app.processEvents()
assert p._dieline is not None and abs(p._dieline.width - old_w) > 1e-6, \
    '制版页改参数后拼版未自动跟随（宽仍为 %s）' % p._dieline.width
print('[PASS] 制版联动：跟随盒型展开尺寸；制版页改参数自动重排')
p.chk_use_plate.setChecked(False)
app.processEvents()
assert p.ed_prod_w.isEnabled(), '取消联动后应恢复手动输入'
assert '未联动' in p.link_label.text()
print('[PASS] 取消联动：恢复手动输入尺寸')

# ── 旋转避让走真实页面链路：R → 画板浮层 + 信息栏 + 摘要同步，且绝不叠位 ──
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from core.dieline import box  # noqa: E402
import core.impose as impmod  # noqa: E402
from ui.impose_canvas import rot_angle  # noqa: E402

_g2 = box('pillow', 150, 100, 50)
_r2 = impmod.layout(_g2.width, _g2.height, 2400, 1400, cols=4, rows=2)
_o2 = (min(v for sg in _g2.segments for v in (sg.x1, sg.x2)),
       min(v for sg in _g2.segments for v in (sg.y1, sg.y2)))
p.result = _r2
p._dieline = _g2
p._origin = _o2
p.canvas.setLayout(_r2, _g2.segments, origin=_o2)
_p2 = _r2.placements[0]
_before = (_p2.rx, _p2.ry, _p2.w, _p2.h, rot_angle(_p2))
p.canvas.selection = [0]
p.canvas.selected = 0
p._on_select(0, _p2)
QTest.keyClick(p.canvas, Qt.Key_R)
app.processEvents()
assert rot_angle(_p2) == 90, '页面上按 R 应顺转 90°，实际 %d°' % rot_angle(_p2)
assert '移位避让' in p.canvas._toast_text, '挪位后画板要浮层提示，实际=%r' % p.canvas._toast_text
assert '旋转 90°' in p.sel_label.text(), '信息栏应立即显示新角度：%s' % p.sel_label.text()
assert '1 个盒位单独转向' in p.summary.text(), '摘要应点明单独转向的盒位数：%s' % p.summary.text()
_act = [(q.rx, q.ry, q.w, q.h) for q in _r2.placements if not q.removed]
for _i in range(len(_act)):
    for _j in range(_i + 1, len(_act)):
        _x1, _y1, _w1, _h1 = _act[_i]
        _x2, _y2, _w2, _h2 = _act[_j]
        assert _x1 >= _x2 + _w2 - 0.05 or _x2 >= _x1 + _w1 - 0.05 or \
            _y1 >= _y2 + _h2 - 0.05 or _y2 >= _y1 + _h1 - 0.05, '页面旋转后盒位重叠：%r/%r' % (_i, _j)
QTest.keyClick(p.canvas, Qt.Key_Z, Qt.ControlModifier)
app.processEvents()
assert (_p2.rx, _p2.ry, _p2.w, _p2.h, rot_angle(_p2)) == _before, '页面里旋转应可 Ctrl+Z 撤销'
print('[PASS] 页面链路旋转：浮层提示/信息栏/摘要同步，不叠位，可撤销')

# ── 换纸/换排法重排后不沿用旧的手动偏移（旧偏移会把盒子压到邻位上）──
p.chk_use_plate.setChecked(False)
app.processEvents()
p.ed_prod_w.setText('120')
p.ed_prod_h.setText('80')
p.btn_quick.click()
app.processEvents()
assert p.result is not None and len(p.result.placements) >= 2, '压位用例至少要 2 个盒位'
_z = p.result.placements
_z[0].dx, _z[0].dy = -20.0, 10.0
_old_paper = p.paper.currentText()
_papers = [p.paper.itemText(i) for i in range(p.paper.count())]
_new_paper = next(t for t in _papers if t != _old_paper)
p.paper.setCurrentText(_new_paper)
app.processEvents()
assert p.result is not None
assert all(q.dx == 0.0 and q.dy == 0.0 for q in p.result.placements), \
    '换纸重排后旧的手动偏移必须清除，实际还有 %r' % [(q.dx, q.dy) for q in p.result.placements if q.dx or q.dy]
assert '重排' in p._edits_note, '清除旧偏移要说一声，实际=%r' % p._edits_note

# 压位时摘要转红并写清哪几对重了
_z = p.result.placements
_z[0].dx = _z[1].rx - _z[0].x + 10.0
p._show_summary()
app.processEvents()
assert '压住' in p.summary.text(), '压位必须写进摘要：%s' % p.summary.text()
assert '#b00020' in p.summary.styleSheet(), '压位的摘要要转红：%r' % p.summary.styleSheet()
_z[0].dx = 0.0
p._show_summary()
assert '压住' not in p.summary.text(), '挪开后摘要应恢复正常'
print('[PASS] 压位报警：摘要转红并说清哪几对；换纸重排后旧偏移清除')

# 「几何结构一致才沿用旧偏移」的判断本身也要锁住
from core.impose import ImposeResult as _IR  # noqa: E402
_sa = _IR(889, 1194, 372, 341, 2, 3, 6, False, 0.7, params={})
_sb = _IR(889, 1194, 372, 341, 2, 3, 6, False, 0.7, params={})
assert p._same_layout(_sa, _sb), '同尺寸同排法应判为同一套版'
_sb.params['nest'] = 'rows'
assert not p._same_layout(_sa, _sb), '换排法不该沿用旧偏移'
_sb.params.clear()
_sb.sheet_w = 787
assert not p._same_layout(_sa, _sb), '换纸不该沿用旧偏移'
print('[PASS] 旧偏移沿用判定：同版才沿用，换纸/换排法一律作废')

print('\n[PASS] 拼版页快速出图自检全部通过')
