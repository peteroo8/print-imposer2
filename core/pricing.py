# -*- coding: utf-8 -*-
"""
专业印刷报价引擎（按旧软件 print-imposer 的 pricing/sheetplan 模式重建）
行业口径：
- 用纸：按每版件数 + 印面数 + 损耗，算出所需全张纸数（令）
- 纸张费：张数 × 单张纸价（吨价→令价→张价）
- 印刷费：色令数 × 色令价（1 色令 = 500 全张印 1 色）+ 开机/制版费
- 后道：覆膜/UV/烫金按面积，糊盒按个，模切按千张
- 刀模费：一次性
- 利润、税：按百分比叠加
所有价格参数可在界面修改。输出结构化的分项明细，直接填表。
"""
import math
from dataclasses import dataclass, field

from core.materials import (
    PAPER_SPECS, PROCESS_SPECS, SHEET_SIZES,
    paper_price_info, sheet_area_m2,
)


@dataclass
class QuoteParams:
    qty: int = 1000              # 成品数量（个）
    pieces_per_sheet: int = 1    # 每版印件数（拼版得出，可改）
    sides: int = 1               # 印面数 1=单面 2=双面
    colors_per_side: int = 4     # 每面印刷色数
    paper_key: str = 'card_250'  # 纸张规格
    sheet_key: str = 'dd_full'   # 纸尺
    ton_price: float = 0.0       # 纸张吨价 元/吨（用户必填，不再用内置参考价）
    waste_pct: float = 5.0       # 损耗 %
    color_rate: float = 0.0      # 色令价 元/色令（用户填）
    setup_fee: float = 0.0       # 开机/制版费 元（用户填）
    die_fee: float = 0.0         # 刀模费 元（用户填，一次性）
    profit_pct: float = 0.0      # 利润率 %（用户填）
    tax_pct: float = 0.0         # 税率 %（用户填）
    # 后道工艺：{key: bool}，勾选是否启用
    processes: dict = field(default_factory=dict)
    # 后道单价：{key: 单价}，全部由用户填写，不再用材料库内置参考价
    process_prices: dict = field(default_factory=dict)


@dataclass
class QuoteLine:
    label: str
    detail: str
    amount: float
    kind: str = 'cost'   # cost / subtotal / profit / tax / total / unit


@dataclass
class QuoteResult:
    lines: list = field(default_factory=list)
    sheets_needed: int = 0
    reams: float = 0.0
    color_reams: float = 0.0
    total: float = 0.0
    unit_price: float = 0.0
    note: str = ''


def _display_number(value):
    """计价说明保留输入单价和毫米换算平方米所需的小数位。"""
    return ('%.6f' % value).rstrip('0').rstrip('.')


def calc(p: QuoteParams) -> QuoteResult:
    """按行业口径计算报价，返回分项明细。"""
    r = QuoteResult()
    qty = max(1, int(p.qty))
    per = max(1, int(p.pieces_per_sheet))
    sides = 1 if p.sides < 1 else 2 if p.sides > 1 else 1
    colors = max(1, int(p.colors_per_side))
    waste = max(0.0, p.waste_pct) / 100.0

    spec = PAPER_SPECS.get(p.paper_key, PAPER_SPECS['card_250'])
    # 吨价完全由用户填写；未填(<=0)则纸张费为 0，并在明细里提醒
    tp = max(0.0, float(p.ton_price or 0.0))
    pinfo = paper_price_info(spec, p.sheet_key, ton_price=tp)
    sheet_price = pinfo['sheet_price']   # 元/张全张（吨价=0 时为 0）
    area_m2 = sheet_area_m2(pinfo['sheet_w'], pinfo['sheet_h'])
    missing = []

    # ── 用纸量 ─────────────────────────────────────────
    # 用纸只取决于 数量/每版件数：双面印是在同一张纸的正反面各印一次，
    # 纸张用量与单面相同，双面多出来的是印刷色令（见下）。末尾减 1e-9：
    # 抵消二进制浮点误差，避免 6.666…×1.05=7.0000…01 被 ceil 成 8 张。
    net_sheets = qty / per
    sheets = int(math.ceil(net_sheets * (1 + waste) - 1e-9))
    r.sheets_needed = sheets
    r.reams = round(sheets / 500.0, 3)

    r.lines.append(QuoteLine(
        '用纸', '%s · %s · %d件/版 · %s' % (pinfo['name'], pinfo['sheet'], per,
                                        '双面印' if sides == 2 else '单面印'),
        sheets, 'info'))

    # ── 纸张费 ─────────────────────────────────────────
    if tp <= 0:
        missing.append('纸张吨价')
        detail = '未填吨价（请填）· %d张' % sheets
    else:
        detail = '%d张 × %.4f元/张' % (sheets, sheet_price)
    paper_cost = sheets * sheet_price
    r.lines.append(QuoteLine('纸张费', detail, round(paper_cost, 2)))

    # ── 印刷费（色令） ──────────────────────────────────
    # 色令 = 印张数/500 × 总色数；双面则色数×面数
    total_colors = colors * sides
    color_reams = (sheets / 500.0) * total_colors
    r.color_reams = round(color_reams, 3)
    rate = max(0.0, float(p.color_rate or 0.0))
    if rate <= 0:
        missing.append('色令价')
        detail = '%.3f色令 · 未填色令价（请填）' % color_reams
    else:
        # 色令数已包含面数和色数，明细与实际乘式一致。
        detail = '%.3f色令 × %s元/色令' % (color_reams, _display_number(rate))
    print_cost = color_reams * rate
    r.lines.append(QuoteLine('印刷费', detail, round(print_cost, 2)))

    setup = max(0.0, p.setup_fee)
    if setup:
        r.lines.append(QuoteLine('开机/制版费', '一次性', round(setup, 2)))

    # ── 后道加工（单价全部由用户填写）─────────────────
    for key, on in (p.processes or {}).items():
        if not on:
            continue
        ps = PROCESS_SPECS.get(key)
        if not ps:
            continue
        try:
            uprice = max(0.0, float((p.process_prices or {}).get(key, 0.0) or 0.0))
        except (TypeError, ValueError):
            uprice = 0.0
        if uprice <= 0:
            missing.append(ps.name)
        if ps.unit == '元/平方米':
            amount = sheets * area_m2 * uprice
            detail = ('未填单价（请填）· ' if uprice <= 0 else '') + \
                     '%s m² × %s元/m²' % (_display_number(sheets * area_m2), _display_number(uprice))
        elif ps.unit == '元/个':
            amount = qty * uprice
            detail = ('未填单价（请填）· ' if uprice <= 0 else '') + \
                     '%d个 × %s元/个' % (qty, _display_number(uprice))
        elif ps.unit == '元/千张':
            amount = sheets / 1000.0 * uprice
            detail = ('未填单价（请填）· ' if uprice <= 0 else '') + \
                     '%.3f千张 × %s元/千张' % (sheets / 1000.0, _display_number(uprice))
        else:
            amount = 0.0
            detail = ''
        r.lines.append(QuoteLine(ps.name, detail, round(amount, 2)))

    die = max(0.0, p.die_fee)
    if die:
        r.lines.append(QuoteLine('刀模费', '一次性', round(die, 2)))

    # ── 小计 / 利润 / 税 ────────────────────────────────
    # 合计 = 明细分项各自取整后相加（保证 明细三项之和 == 合计，不出现 1 分差）
    subtotal = round(sum(l.amount for l in r.lines if l.kind == 'cost'), 2)
    r.lines.append(QuoteLine('成本小计', '', subtotal, 'subtotal'))

    profit = round(subtotal * max(0.0, p.profit_pct) / 100.0, 2)
    if profit:
        r.lines.append(QuoteLine('利润', '%.1f%%' % p.profit_pct, profit, 'profit'))

    taxable = subtotal + profit
    tax = round(taxable * max(0.0, p.tax_pct) / 100.0, 2)
    if tax:
        r.lines.append(QuoteLine('税金', '%.1f%%' % p.tax_pct, tax, 'tax'))

    total = round(taxable + tax, 2)
    r.total = total
    r.unit_price = round(total / qty, 4)
    r.lines.append(QuoteLine('合计报价', '%d个成品' % qty, r.total, 'total'))
    r.lines.append(QuoteLine('单个价格', '¥%.4f / 个' % r.unit_price, r.unit_price, 'unit'))

    if missing:
        r.note = ('⚠ 以下单价未填写，相关费用按 0 计算：%s。请填入你的实际价格后重新计算。'
                  % '、'.join(dict.fromkeys(missing)))
    else:
        r.note = ('每版 %d 件，%s，损耗 %s%%。单价按填写的价格计算。'
                  % (per, pinfo['sheet'], _display_number(p.waste_pct)))
    return r


if __name__ == '__main__':
    # 自检：1000个，每版12个，单面四色，250g白卡大度全张
    p = QuoteParams(qty=1000, pieces_per_sheet=12, sides=1, colors_per_side=4,
                    paper_key='card_250', waste_pct=5)
    r = calc(p)
    print('用纸 %d张 = %.3f令；色令 %.3f' % (r.sheets_needed, r.reams, r.color_reams))
    for l in r.lines:
        print('  %-10s %-34s %10.2f' % (l.label, l.detail, l.amount))
    print('合计 ¥%.2f  单价 ¥%.4f' % (r.total, r.unit_price))
    assert 0 < r.unit_price < 5, '单价异常'
    print('报价引擎自检通过')
