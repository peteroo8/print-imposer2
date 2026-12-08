# -*- coding: utf-8 -*-
"""制版页参数面板自检：默认只显示长宽高，其他结构参数收进开关，按需展开。

通过公开 seam（Workbench.show_page('plate') -> PlatePage.select_kind -> btn_more）
断言：默认仅 L/W/H 可见；展开后全部可见；切换盒型保持展开状态；
收起后已改过的结构参数仍参与重算（不会悄悄回到默认值）。
可独立运行：QT_QPA_PLATFORM=offscreen python _selftest_plate_params.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from ui import theme

app = QApplication.instance() or QApplication([])
theme.apply(app)

from main import Workbench

BASIC = ('L', 'W', 'H')

w = Workbench()
w.show()
w.show_page('plate')
p = w.plate


def visible_keys():
    out = []
    for key, lab, e in p.param_rows:
        if not lab.isHidden() and not e.isHidden():
            out.append(key)
    return out


p.select_kind('tube')
app.processEvents()
keys = visible_keys()
assert set(keys) == set(BASIC), '默认应只显示长宽高，实际可见：%s' % keys
assert len(keys) == 3, '默认可见行数应为 3，实际 %d' % len(keys)
assert len(p.param_rows) > 3, '结构参数应仍被创建（只是隐藏），实际只有 %d 行' % len(p.param_rows)
assert not p.btn_more.isChecked(), '「更多参数」默认不应展开'
print('[PASS] 默认只显示 长/宽/高 三项，其余 %d 项隐藏' % (len(p.param_rows) - 3))

p.btn_more.click()
app.processEvents()
assert all(not lab.isHidden() and not e.isHidden() for _, lab, e in p.param_rows), '展开后应全部可见'
print('[PASS] 点「更多参数」后全部结构参数可见')

p.select_kind('rsc')
app.processEvents()
assert all(not lab.isHidden() and not e.isHidden() for _, lab, e in p.param_rows), '切换盒型应保持展开状态'
print('[PASS] 切换盒型后保持展开')

# 收起后已改过的值不能丢
p.param_edits['glue_w'].setText('20')
app.processEvents()
p.btn_more.click()
app.processEvents()
assert set(visible_keys()) == set(BASIC), '再次点击应收回到只剩长宽高'
p.param_edits['L'].setText('130')
app.processEvents()
assert abs(float(p.dieline.params['L']) - 130) < 1e-6, '改长后应重算'
assert abs(float(p.dieline.params['glue_w']) - 20) < 1e-6, '收起后已改的糊口宽度不应丢失'
print('[PASS] 收起状态改长宽高，已改过的结构参数保留并参与重算')

# ── ⑦ 手工线覆盖：强确认弹窗（拒绝=回滚参数不重算；确认=覆盖） ──
import ui.plate_page as pp
from PySide6.QtWidgets import QMessageBox as _MB


class _FakeBox:
    Yes, No = _MB.Yes, _MB.No
    answer = _MB.No

    @staticmethod
    def question(*_a, **_k):
        return _FakeBox.answer


_pp_qmb = pp.QMessageBox
pp.QMessageBox = _FakeBox

p.canvas.customized = True                     # 模拟手工编辑过
seg_before = len(p.dieline.segments)
L_before = float(p.dieline.params['L'])
txt_before = p.param_edits['L'].text()

_FakeBox.answer = _MB.No                       # 拒绝覆盖
p.param_edits['L'].setText('999')
p._param_timer.stop()
p._param_timer_fire()
assert p.param_edits['L'].text() == txt_before, \
    '拒绝后参数框应回滚，实际 %s' % p.param_edits['L'].text()
assert abs(float(p.dieline.params['L']) - L_before) < 1e-6, '拒绝后不应重算'
assert len(p.dieline.segments) == seg_before, '拒绝后画板线段应原样保留'
assert p.canvas.customized, '拒绝后手工标记应保留'
print('[PASS] 手工线存在时参数改动弹窗，拒绝→参数回滚、画板不动')

_FakeBox.answer = _MB.Yes                      # 确认覆盖
p.param_edits['L'].setText('888')
p._param_timer.stop()
p._param_timer_fire()
assert abs(float(p.dieline.params['L']) - 888) < 1e-6, '确认后应按新参数重算'
assert not p.canvas.customized, '覆盖后手工标记应清掉'
print('[PASS] 确认覆盖→按新参数重算，手工标记清除')

pp.QMessageBox = _pp_qmb

print('\n[PASS] 制版页参数面板自检全部通过')
