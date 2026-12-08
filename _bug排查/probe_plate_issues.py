# -*- coding: utf-8 -*-
"""临时探针：制版页结构自检的红字与信息区（不进交付）。

用法：QT_QPA_PLATFORM=offscreen python _bug排查/probe_plate_issues.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication, QMessageBox, QFileDialog

app = QApplication.instance() or QApplication([])
from ui import theme
theme.apply(app)

from main import Workbench

# 导出时会弹确认框：探针里全部拦成"否"，不写文件、不阻塞
_asked = []
QMessageBox.warning = staticmethod(
    lambda *a, **k: (_asked.append(a[2] if len(a) > 2 else ''), QMessageBox.No)[1])
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ('', ''))

w = Workbench()
w.show()
w.show_page('plate')
p = w.plate

p.select_kind('tube')
app.processEvents()
print('info 第一行:', p.info.text().splitlines()[0])
print('info 第二行:', p.info.text().splitlines()[1])
assert '外径' in p.info.text(), '信息区第二行应显示外径'
assert not p.issue.isVisible(), '干净盒型不该有红字'

p.param_edits['dust_h'].setText('200')
app.processEvents()
p._apply_params()
app.processEvents()
print('issue:', p.issue.text(), '| 可见:', p.issue.isVisible())
print('tooltip:', p.issue.toolTip()[:80])
assert p.issue.isVisible() and '1 个参数' in p.issue.text(), '防尘翼 200 应标红提示'

p.param_edits['dust_h'].setText('40')
p._apply_params()
app.processEvents()
assert not p.issue.isVisible(), '改回 40 后红字应消失'

# 自交刀版：导出应被拦一次（默认 No）
from core.dieline import Dieline, Seg, LINE_CUT
p._set_dieline(Dieline(name='交叉', kind='t', width=10, height=10, segments=[
    Seg(0, 0, 10, 10, LINE_CUT), Seg(0, 10, 10, 0, LINE_CUT)]))
app.processEvents()
import tempfile
tmp = os.path.join(tempfile.gettempdir(), 'probe_should_not_exist.dxf')
if os.path.exists(tmp):
    os.remove(tmp)
p.export_dxf_file()
app.processEvents()
print('拦截提示:', (_asked[-1][:60] if _asked else '（没弹）'))
assert _asked, '自交刀版导出应弹确认'
assert not os.path.exists(tmp), '用户选「否」后不该写文件'

print('PROBE OK')
