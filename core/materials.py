# -*- coding: utf-8 -*-
"""
印刷材料库（按旧软件 print-imposer 的 materials/units 模式重建）
- 纸张规格：纸种 + 克重 + 吨价（市场参考，可在界面改）
- 令重 / 令价 / 张价换算：吨价 → 令价 → 单张价，符合印厂实际口径
- 纸尺开数：大度/正度全张及其分数开
- 后道工艺价目：覆膜 / 烫金 / UV / 糊盒 等

价格单位统一为人民币元；长度统一为毫米 mm。
令 = 500 张全张纸。
"""
from dataclasses import dataclass

SHEETS_PER_REAM = 500


# ── 纸尺（全张） ───────────────────────────────────────────────
@dataclass(frozen=True)
class SheetSize:
    key: str
    name: str
    w: float
    h: float


SHEET_SIZES = {
    'dd_full': SheetSize('dd_full', '大度全张', 889, 1194),
    'zd_full': SheetSize('zd_full', '正度全张', 787, 1092),
    'dd_half': SheetSize('dd_half', '大度对开', 889, 597),
    'zd_half': SheetSize('zd_half', '正度对开', 787, 546),
    'dd_quarter': SheetSize('dd_quarter', '大度四开', 444, 597),
    'zd_quarter': SheetSize('zd_quarter', '正度四开', 393, 546),
    'a3': SheetSize('a3', 'A3', 297, 420),
    'a4': SheetSize('a4', 'A4', 210, 297),
}


# ── 纸张规格 ───────────────────────────────────────────────────
@dataclass
class PaperSpec:
    key: str
    name: str
    category: str
    gsm: float          # 克重 g/m²
    ton_price: float    # 吨价 元/吨（市场参考，可改）
    note: str = ''


# 吨价为 2024—2025 国内市场常见区间中值，仅作参考，界面可改。
# 白卡 6200~7200；铜版 5500~6500；双胶 5800~6800；牛皮 5000~6000；双灰板 2300~2900。
PAPER_SPECS = {
    'card_250': PaperSpec('card_250', '250g 白卡', '白卡纸', 250, 6800),
    'card_300': PaperSpec('card_300', '300g 白卡', '白卡纸', 300, 6700),
    'card_350': PaperSpec('card_350', '350g 白卡', '白卡纸', 350, 6600),
    'card_400': PaperSpec('card_400', '400g 白卡', '白卡纸', 400, 6600),
    'ct_128':   PaperSpec('ct_128',  '128g 铜版', '铜版纸', 128, 6000),
    'ct_157':   PaperSpec('ct_157',  '157g 铜版', '铜版纸', 157, 5900),
    'ct_200':   PaperSpec('ct_200',  '200g 铜版', '铜版纸', 200, 5800),
    'ct_250':   PaperSpec('ct_250',  '250g 铜版', '铜版纸', 250, 5800),
    'offset_80': PaperSpec('offset_80', '80g 双胶', '双胶纸', 80, 6400),
    'offset_100': PaperSpec('offset_100', '100g 双胶', '双胶纸', 100, 6300),
    'kraft_250': PaperSpec('kraft_250', '250g 牛皮纸', '牛皮纸', 250, 5400),
    'kraft_300': PaperSpec('kraft_300', '300g 牛皮纸', '牛皮纸', 300, 5300),
    # 灰板纸（双灰纸板）：书型盒/天地盖等精装盒骨架材料。
    # 厚度换算按行业经验 100g/m² ≈ 0.155~0.16mm；贸易上以厚度为准、克重为理论换算值。
    'grey_600':  PaperSpec('grey_600',  '600g 灰板≈1.0mm',  '灰板纸', 600, 2500,
                           '双灰纸板，相框背板/文件夹/薄礼盒'),
    'grey_1000': PaperSpec('grey_1000', '1000g 灰板≈1.5mm', '灰板纸', 1000, 2500,
                           '双灰纸板，精装书壳/礼盒常用'),
    'grey_1200': PaperSpec('grey_1200', '1200g 灰板≈2.0mm', '灰板纸', 1200, 2500,
                           '双灰纸板，月饼盒/酒盒/茶叶盒常用'),
    'grey_1500': PaperSpec('grey_1500', '1500g 灰板≈2.5mm', '灰板纸', 1500, 2500,
                           '双灰纸板，重型礼盒；更厚需裱合'),
}


# ── 后道工艺价目（市场参考，可改） ────────────────────────────
@dataclass
class ProcessSpec:
    key: str
    name: str
    unit: str       # 计价单位
    price: float    # 单价 元/单位
    note: str = ''


PROCESS_SPECS = {
    'lam_gloss': ProcessSpec('lam_gloss', '覆光膜', '元/平方米', 1.6),
    'lam_matte': ProcessSpec('lam_matte', '覆哑膜', '元/平方米', 1.9),
    'uv':        ProcessSpec('uv',        '局部 UV', '元/平方米', 3.5),
    'foil':      ProcessSpec('foil',      '烫金',    '元/平方米', 6.0),
    'glue_box':  ProcessSpec('glue_box',  '糊盒',    '元/个',     0.06),
    'die_cut':   ProcessSpec('die_cut',   '模切',    '元/千张',   30.0),
}


# ── 换算函数 ───────────────────────────────────────────────────
def ream_weight(gsm, sheet_w, sheet_h, sheets=SHEETS_PER_REAM):
    """令重 kg = 长(m) × 宽(m) × 克重(g/m²) × 张数 / 1000"""
    return (sheet_w / 1000.0) * (sheet_h / 1000.0) * gsm * sheets / 1000.0


def ream_price(ton_price, gsm, sheet_w, sheet_h):
    """令价 元 = 吨价(元/吨) / 1000 × 令重(kg)"""
    return ton_price / 1000.0 * ream_weight(gsm, sheet_w, sheet_h)


def sheet_price(ton_price, gsm, sheet_w, sheet_h):
    """单张全张纸价 元 = 令价 / 500"""
    return ream_price(ton_price, gsm, sheet_w, sheet_h) / SHEETS_PER_REAM


def sheet_area_m2(sheet_w, sheet_h):
    """单张纸面积 m²（后道按面积计价用）"""
    return (sheet_w / 1000.0) * (sheet_h / 1000.0)


def paper_price_info(spec, sheet_key='dd_full', ton_price=None):
    """给定纸张规格与纸尺，返回完整价格信息 dict。"""
    sz = SHEET_SIZES.get(sheet_key, SHEET_SIZES['dd_full'])
    tp = spec.ton_price if ton_price is None else float(ton_price)
    rw = ream_weight(spec.gsm, sz.w, sz.h)
    rp = ream_price(tp, spec.gsm, sz.w, sz.h)
    sp = rp / SHEETS_PER_REAM
    return {
        'name': spec.name,
        'sheet': sz.name,
        'sheet_w': sz.w,
        'sheet_h': sz.h,
        'gsm': spec.gsm,
        'ton_price': tp,
        'ream_weight': round(rw, 2),
        'ream_price': round(rp, 2),
        'sheet_price': round(sp, 4),
        'category': spec.category,
    }


def all_paper_info(sheet_key='dd_full'):
    """全部纸张在指定纸尺下的价格信息，用于比选表。"""
    return [paper_price_info(p, sheet_key) for p in PAPER_SPECS.values()]


if __name__ == '__main__':
    # 自检：250g 白卡，大度全张，吨价 6800
    p = PAPER_SPECS['card_250']
    info = paper_price_info(p, 'dd_full')
    print('250g白卡 大度全张：令重 %.2fkg  令价 %.2f元  张价 %.4f元'
          % (info['ream_weight'], info['ream_price'], info['sheet_price']))
    assert 120 < info['ream_weight'] < 145, '令重异常'
    assert 800 < info['ream_price'] < 1000, '令价异常'
    print('材料库自检通过')
