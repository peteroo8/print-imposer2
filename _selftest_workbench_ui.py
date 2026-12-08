# -*- coding: utf-8 -*-
"""工作台外壳回归自检（离屏）：参照千牛式工作台布局。

约定（公开 seam，全部通过 Workbench / HomePage 的公开属性断言）：
- 启动落在「工作台」首页；左侧导航含 首页/制版/客户稿/拼版/报价 五项，图标 + 文字，可折叠成纯图标栏。
- 顶栏显示当前页名、盒型快搜（选中后跳到制版页并切盒型）。
- 底部状态栏随页面切换给出提示。
- 首页的数据概览取真实数据，应用卡片能跳转。
- 主题换成千牛式橙色主色，且之前约定的紧凑控件不回退。

可独立运行：QT_QPA_PLATFORM=offscreen python _selftest_workbench_ui.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QLabel, QFrame  # noqa: E402
from PySide6.QtCore import QSize  # noqa: E402
from ui import theme  # noqa: E402

app = QApplication.instance() or QApplication([])
theme.apply(app)

from main import Workbench  # noqa: E402
from core.dieline import KIND_LIST, KIND_NAMES  # noqa: E402


def visible_text(w):
    return [c.text() for c in w.findChildren(QLabel) if c.isVisible() and c.text().strip()]


def _interior(widget):
    """取卡片左侧留白处的像素（避开文字和图标），用来确认卡片底色确实画出来了。"""
    img = widget.grab().toImage()
    return img.pixelColor(6, img.height() // 2).name().lower()


# ── 1. 启动落在工作台首页，导航五项 ──
w = Workbench()
w.resize(1320, 820)
w.show()
app.processEvents()

assert 'home' in w.page_map, '缺少「工作台」首页'
assert w.stack.currentWidget() is w.home, '启动应落在工作台首页'
NAV = (('home', '工作台'), ('plate', '制版'), ('client', '客户稿'),
       ('impose', '拼版'), ('quote', '报价'))
for key, label in NAV:
    b = getattr(w, 'nav_' + key, None)
    assert b is not None, '缺少导航项 %s' % key
    assert b.isCheckable(), '导航项应可选中：%s' % key
    assert not b.icon().isNull(), '导航项没有图标：%s' % key
    assert b.iconSize() == QSize(18, 18), '导航图标应为 18px：%s' % b.iconSize()
    assert label in b.toolTip(), '折叠后要靠 toolTip 认出导航项：%s' % b.toolTip()
    assert key in w.page_map, '导航项没有对应页面：%s' % key
assert not hasattr(w, 'nav_ai') and 'ai' not in w.page_map, 'AI 助手页应已移除'
assert w.nav_home.isChecked(), '启动时「工作台」导航项应为选中'
print('[PASS] 启动落在工作台首页；导航五项均有图标与提示')

# ── 2. 切页：顶栏页名、状态栏提示、互斥选中 ──
w.show_page('quote')
app.processEvents()
assert '报价' in w.top_title.text(), '顶栏应显示当前页名：%r' % w.top_title.text()
assert w.status_label.text().strip(), '切到报价页后状态栏应有提示'
assert [k for k, _ in NAV if getattr(w, 'nav_' + k).isChecked()] == ['quote'], '导航应互斥选中'
w.show_page('home')
app.processEvents()
assert '工作台' in w.top_title.text()
print('[PASS] 切页后顶栏页名与状态栏提示同步更新，导航互斥选中')

# ── 3. 导航可折叠成图标栏 ──
wide = w.nav_frame.width()
w.toggle_nav(True)
app.processEvents()
narrow = w.nav_frame.width()
assert w.nav_collapsed and narrow <= 70, '折叠后导航仍过宽：%d' % narrow
assert w.nav_quote.text() == '' and not w.nav_quote.icon().isNull(), '折叠后应只留图标'
assert w.nav_quote.iconSize() == QSize(20, 20), '折叠态图标应放大到 20px'
w.show_page('impose')
app.processEvents()
assert w.nav_frame.width() <= 70, '折叠状态下切页不应把导航撑开'
w.toggle_nav(False)
app.processEvents()
assert not w.nav_collapsed and w.nav_frame.width() >= wide - 1, '展开后导航宽度未恢复'
assert w.nav_quote.text() == '报价', '展开后应恢复文字'
w.toggle_nav(True); w.toggle_nav(False); app.processEvents()
assert w.nav_frame.width() >= wide - 1
print('[PASS] 导航可折叠成纯图标栏（%dpx ↔ %dpx），切页保持状态' % (narrow, wide))

# ── 4. 顶栏盒型快搜 ──
w.show_page('quote')
app.processEvents()
assert w.search.placeholderText(), '快搜框应有占位提示'
assert w.jump_to_kind('飞机盒'), '按名称应能找到飞机盒'
app.processEvents()
assert w.stack.currentWidget() is w.plate, '快搜选中后应跳到制版页'
assert w.plate.current_kind == 'mailer', '快搜应切换到对应盒型：%r' % w.plate.current_kind
assert '飞机盒' in w.status_label.text(), '快搜后状态栏应提示结果'
ok = w.jump_to_kind('不存在的盒型xyz')
assert ok is False, '找不到的盒型应返回 False'
assert w.plate.current_kind == 'mailer', '找不到时不应改动当前盒型'
print('[PASS] 顶栏快搜：选中盒型后跳到制版页并切换，找不到时明确返回 False')

# ── 5. 主题：千牛式橙色主色，统计卡与页头保持紧凑 ──
assert theme.ACCENT.lower() != '#5b5bd6', '主色仍是旧的靛紫'
assert theme.ACCENT.lower() in theme.GLOBAL_QSS.lower(), '主色应进入全局样式'
assert theme.is_orange(theme.ACCENT), '主色应为千牛式橙色：%s' % theme.ACCENT
# 样式表必须解析到最后一条规则：Qt 遇到某些写法会从那一行起静默丢弃后面的规则（不报错），
# 卡片、页头等会整体失去样式。这里实际画出哨兵控件取像素来确认。
assert theme.qss_reaches_end(), '样式表没有解析到最后一条规则：后面某些规则被静默丢弃了'
w.show_page('plate'); app.processEvents()
assert _interior(w.plate.stat_kinds) == theme.SURFACE.lower(), '统计卡不是白底：卡片规则未生效'
assert _interior(w.plate.findChild(QFrame, 'PageHeader')) == theme.SURFACE.lower(), '页头不是白底：页头规则未生效'
card, val, note = theme.stat_card('合计报价', '¥0.00', '含利润与税', 'accent', 'quote')
card.show(); app.processEvents()
assert card.height() <= 70, '统计卡过高（%dpx），会挤占工作区' % card.height()
hdr = theme.page_header('制版', '参数化盒型 · 精细编辑画板')
hdr.show(); app.processEvents()
assert hdr.height() <= 40, '页头过高（%dpx）' % hdr.height()
print('[PASS] 主色为橙色 %s；统计卡 %dpx、页头 %dpx，均为紧凑横向布局' % (theme.ACCENT, card.height(), hdr.height()))

# ── 6. 首页：应用入口 + 真实数据概览 ──
w.show_page('home')
w.home.refresh()
app.processEvents()
assert len(w.home.entry_cards) == 4, '首页应有 4 个应用入口卡片'
assert [c.key for c in w.home.entry_cards] == ['plate', 'client', 'impose', 'quote']
w.home.enter('impose')
app.processEvents()
assert w.stack.currentWidget() is w.impose, '首页入口应能跳到拼版页'
assert len(w.home.kind_chips) >= 10, '首页「常用盒型」胶囊太少：%d' % len(w.home.kind_chips)
w.home.kind_chips[0].click()
app.processEvents()
assert w.stack.currentWidget() is w.plate and w.plate.current_kind == 'mailer', (
    '点首页「飞机盒」胶囊应到制版页并打开飞机盒：%r' % w.plate.current_kind)
assert w.home.kinds_value.text() == str(len(KIND_LIST)), '概览「参数化盒型」应等于盒型库数量'
assert KIND_NAMES[w.plate.current_kind] in w.home.current_value.text(), '概览「当前盒型」应显示当前盒型名'
assert w.home.slot_value.text() == str(w.impose.result.count), (
    '拼版页默认联动制版页，启动即排好；首页「每版」应显示联动结果：%r vs %r'
    % (w.home.slot_value.text(), w.impose.result.count))
w.impose.ed_prod_w.setText('60'); w.impose.ed_prod_h.setText('40'); w.impose.calc()
app.processEvents()
assert w.impose.result is not None
w.home.refresh()
assert w.home.slot_value.text() == str(w.impose.result.count), (
    '概览「每版」应等于拼版结果：%r vs %r' % (w.home.slot_value.text(), w.impose.result.count))
w.quote.calc(); w.home.refresh()
assert w.home.total_value.text().startswith('¥'), '概览「最新报价」应显示金额：%r' % w.home.total_value.text()
w.show_page('quote'); app.processEvents()
assert any('¥' in t for t in visible_text(w.quote)), '报价页应显示金额'
print('[PASS] 首页 4 个应用入口可跳转；概览数据（盒型数/当前盒型/每版/最新报价）取自真实结果')

# ── 7. 约定不回退：紧凑控件、文本居中、默认不写用户配置 ──
w.show_page('impose')
app.processEvents()
p = w.impose
hs = {'btn_quick': p.btn_quick.height(), 'ed_prod_w': p.ed_prod_w.height(), 'ed_qty': p.ed_qty.height()}
assert all(14 <= v <= 32 for v in hs.values()), '页面控件紧凑度回退：%s' % hs
assert w.persist is False, '直接构造 Workbench 不应读写用户的界面配置文件'
print('[PASS] 页面内控件保持紧凑 %s；默认不写用户配置' % hs)

print('\n[PASS] 工作台外壳回归自检全部通过')
