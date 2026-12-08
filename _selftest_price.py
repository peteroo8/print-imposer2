# -*- coding: utf-8 -*-
"""价格链路自检：材料库换算 + 报价引擎。可独立运行。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.materials import paper_price_info, PAPER_SPECS
from core.pricing import QuoteParams, calc

info = paper_price_info(PAPER_SPECS['card_250'], 'dd_full')
print('250g白卡 大度全张：令重 %.2fkg  令价 %.2f元  张价 %.4f元'
      % (info['ream_weight'], info['ream_price'], info['sheet_price']))
assert 120 < info['ream_weight'] < 145
assert 800 < info['ream_price'] < 1000

# 灰板纸（精装盒骨架材料）必须在纸种库里，且令重换算合理
for k in ('grey_600', 'grey_1000', 'grey_1200', 'grey_1500'):
    assert k in PAPER_SPECS, '缺少灰板纸：%s' % k
g = paper_price_info(PAPER_SPECS['grey_1200'], 'dd_full')
print('1200g灰板 大度全张：令重 %.2fkg  张价 %.4f元（按参考吨价）' % (g['ream_weight'], g['sheet_price']))
assert 600 < g['ream_weight'] < 680, '1200g 灰板大度令重应约 637kg：%s' % g['ream_weight']

# 单价全部由用户填写（不再有内置参考价）
p = QuoteParams(qty=1000, pieces_per_sheet=12, sides=1, colors_per_side=4,
                paper_key='card_250', waste_pct=5,
                ton_price=6800, color_rate=30, setup_fee=300, die_fee=300,
                profit_pct=20)
r = calc(p)
print('\n用纸 %d张 = %.3f令；色令 %.3f' % (r.sheets_needed, r.reams, r.color_reams))
for l in r.lines:
    print('  %-10s %-34s %10.2f' % (l.label, l.detail, l.amount))
print('\n合计 ¥%.2f  单价 ¥%.4f' % (r.total, r.unit_price))
assert 0 < r.unit_price < 5, '单价异常'
assert r.total > 0

# 双面印：用纸量不变（同一张纸印正反两面），印刷色令翻倍，总价只多出色令费
p1 = QuoteParams(qty=1000, pieces_per_sheet=12, sides=1, colors_per_side=4,
                 paper_key='card_250', waste_pct=5, ton_price=6800, color_rate=30)
p2 = QuoteParams(qty=1000, pieces_per_sheet=12, sides=2, colors_per_side=4,
                 paper_key='card_250', waste_pct=5, ton_price=6800, color_rate=30)
r1, r2 = calc(p1), calc(p2)
assert r1.sheets_needed == r2.sheets_needed, '双面用纸量不应变化：%d vs %d' % (r1.sheets_needed, r2.sheets_needed)
assert abs(r2.color_reams - 2 * r1.color_reams) < 1e-6, '双面色令应翻倍：%.3f vs %.3f' % (r2.color_reams, r1.color_reams)
assert r2.total > r1.total, '双面总价应高于单面'
print('[PASS] 双面印：用纸不变（%d 张），色令 %.3f → %.3f，差价 = 多一面的印刷费'
      % (r2.sheets_needed, r1.color_reams, r2.color_reams))

# 用纸取整：二进制浮点不得多算 1 张（80/12×1.05 = 7.0000…01 的坑）
p3 = QuoteParams(qty=80, pieces_per_sheet=12, sides=1, colors_per_side=4,
                 paper_key='card_250', waste_pct=5, ton_price=6800, color_rate=30)
assert calc(p3).sheets_needed == 7, '80个/每版12/损耗5%% 应为 7 张，实得 %d' % calc(p3).sheets_needed
print('[PASS] 用纸取整带浮点容差：80 个/每版 12/损耗 5% → 7 张')

print('\n[PASS] 价格链路自检通过')
