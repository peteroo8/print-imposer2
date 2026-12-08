# -*- coding: utf-8 -*-
"""报价单 PDF 导出自检：字体、大写金额、正常/未填单价/多页/失败原子性。可独立运行。"""
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.pricing import QuoteParams, QuoteResult, QuoteLine, calc
from core.quoteout import export_quote_pdf, fonts, rmb_upper, suggest_filename

TMP = tempfile.mkdtemp(prefix='qw_quote_')


def pages_of(path):
    data = open(path, 'rb').read()
    return len(re.findall(rb'/Type\s*/Page[^s]', data))


def head_of(path):
    return open(path, 'rb').read(5)


# ── 1. 字体 ────────────────────────────────────────────────
f = fonts()
print('字体：regular=%s bold=%s' % (f['regular'], f['bold']))
assert f['regular'] and f['bold'], '字体解析失败'

# ── 2. 人民币大写 ──────────────────────────────────────────
CASES = [
    (0, '零元整'), (0.05, '零伍分'), (0.5, '伍角'), (1.05, '壹元零伍分'),
    (10.0, '壹拾元整'), (20.0, '贰拾元整'), (120.10, '壹佰贰拾元壹角'),
    (1005, '壹仟零伍元整'), (10000, '壹万元整'), (100001, '壹拾万零壹元整'),
    (1000010, '壹佰万零壹拾元整'), (1000000, '壹佰万元整'), (100000000, '壹亿元整'),
    (5223.45, '伍仟贰佰贰拾叁元肆角伍分'),
    (123456789.01, '壹亿贰仟叁佰肆拾伍万陆仟柒佰捌拾玖元零壹分'),
]
bad = [(v, rmb_upper(v), e) for v, e in CASES if rmb_upper(v) != e]
assert not bad, '大写金额错误：%s' % bad
print('[PASS] 大写金额 %d 例' % len(CASES))

# ── 3. 正常报价单 ──────────────────────────────────────────
p = QuoteParams(qty=3000, pieces_per_sheet=8, sides=2, colors_per_side=4,
                paper_key='card_250', sheet_key='dd_full', ton_price=6800,
                waste_pct=6, color_rate=32, setup_fee=800, die_fee=1200,
                profit_pct=18, tax_pct=13,
                processes={'lam_matte': True, 'die_cut': True, 'glue_box': True},
                process_prices={'lam_matte': 1.9, 'die_cut': 32, 'glue_box': 0.06})
r = calc(p)
meta = {'customer': '杭州鼎盛包装有限公司', 'product': '飞机盒 300×200×80mm',
        'prepared_by': '张工', 'valid_days': 30}
out = os.path.join(TMP, suggest_filename(meta))
export_quote_pdf(out, r, p, meta)
size = os.path.getsize(out)
assert head_of(out) == b'%PDF-', 'PDF 头异常'
assert size > 20000, 'PDF 过小：%d 字节' % size
assert pages_of(out) == 1, '正常报价应 1 页，实得 %d' % pages_of(out)
print('[PASS] 正常报价单 %.0fKB，%d 页；大写 %s' % (size / 1024.0, pages_of(out), rmb_upper(r.total)))

# ── 4. 未填单价（全 0）也要能导出，且提示写进口径 ─────────────
p0 = QuoteParams(qty=500, pieces_per_sheet=4, sides=1, colors_per_side=4,
                 paper_key='card_250', sheet_key='dd_full',
                 processes={'glue_box': True}, process_prices={'glue_box': 0})
r0 = calc(p0)
assert '⚠' in r0.note, '未填单价时应给出提醒'
out0 = os.path.join(TMP, 'quote_empty.pdf')
export_quote_pdf(out0, r0, p0, {'customer': ''})
assert os.path.getsize(out0) > 10000
print('[PASS] 未填单价场景可导出（合计 %s）' % rmb_upper(r0.total))

# ── 5. 多页：明细行很多时自动分页并重复表头 ──────────────────
fake = QuoteResult()
fake.lines.append(QuoteLine('用纸', '250g 白卡 · 大度全张 · 8张/版', 400, 'info'))
for i in range(44):
    fake.lines.append(QuoteLine('工序%02d' % i, '批量测试行 %d × 2.00 元' % i, 10.0 + i))
fake.lines.append(QuoteLine('成本小计', '', 1000.0, 'subtotal'))
fake.lines.append(QuoteLine('合计报价', '3000个成品', 1200.0, 'total'))
fake.total = 1200.0
outm = os.path.join(TMP, 'quote_multi.pdf')
export_quote_pdf(outm, fake, p, {'customer': '多页测试'})
np = pages_of(outm)
assert np >= 2, '45 行明细应分页，实得 %d 页' % np
print('[PASS] 多页报价单自动分页：%d 页' % np)

# ── 6. 空结果必须拒绝，不能生成空单据 ────────────────────────
try:
    export_quote_pdf(os.path.join(TMP, 'bad.pdf'), QuoteResult(), p)
    raise AssertionError('空报价结果应抛 ValueError')
except ValueError:
    pass
assert not os.path.exists(os.path.join(TMP, 'bad.pdf')), '失败时不应留下文件'
print('[PASS] 空报价结果被拒绝')

# ── 7. 写盘失败不留残件（.part）────────────────────────────
baddir = os.path.join(TMP, 'no_such_dir', 'x.pdf')
try:
    export_quote_pdf(baddir, r, p, {})
except Exception:
    pass
assert not os.path.exists(baddir + '.part'), '失败后残留 .part 文件'
print('[PASS] 写盘失败不残留临时文件')

# ── 8. 文件名建议：非法字符过滤、空客户不出现多余下划线 ───────
n1 = suggest_filename({'customer': 'A/B:C*?'})
assert not any(c in n1 for c in '\\/:*?"<>|'), '文件名残留非法字符：%s' % n1
n2 = suggest_filename({'customer': ''})
assert n2.startswith('报价单_') and n2.count('_') == 1, '空客户文件名异常：%s' % n2
print('[PASS] 文件名建议：%s / %s' % (n1, n2))

print('\n[PASS] 报价单 PDF 自检全部通过')
