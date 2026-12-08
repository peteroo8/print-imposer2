# -*- coding: utf-8 -*-
"""报价单 PDF 导出（A4 纵向，可直接打印或发客户）。

设计边界（与项目约定一致）：
- 只做排版，不做任何价格推断；所有金额都来自 core.pricing.calc 的结果行。
- 中文字体优先用系统字体，兜底 reportlab 内置 STSong-Light，缺字体不会导致导出失败。
- 先写 .part 再替换目标文件，中途失败不留半个 PDF。
"""
import os
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate, Flowable, Frame, HRFlowable, PageTemplate, Paragraph,
    Spacer, Table, TableStyle,
)

ACCENT = colors.HexColor('#e8590c')
INK = colors.HexColor('#222222')
GREY = colors.HexColor('#6b7280')
LINE = colors.HexColor('#d8dde3')
SOFT = colors.HexColor('#fff4ec')
ZEBRA = colors.HexColor('#f7f8fa')

MARGIN = 16 * mm
CONTENT_W = A4[0] - 2 * MARGIN

_FONTS = {}


def fonts():
    """返回 {'regular':..., 'bold':...}。系统有中文字体就嵌入，没有则用 CID 兜底。"""
    if _FONTS:
        return _FONTS
    win = os.environ.get('WINDIR', r'C:\Windows')
    font_dir = os.path.join(win, 'Fonts')

    def _ttf(name, fname, index=None):
        p = os.path.join(font_dir, fname)
        if not os.path.exists(p):
            return False
        try:
            f = TTFont(name, p) if index is None else TTFont(name, p, subfontIndex=index)
            pdfmetrics.registerFont(f)
            return True
        except Exception:
            return False

    bold_ok = _ttf('CJK-Bold', 'msyhbd.ttc', 0)
    regular_ok = _ttf('CJK-Regular', 'msyh.ttc', 0)
    if not regular_ok:
        regular_ok = _ttf('CJK-Regular', 'simhei.ttf')
    if not regular_ok:
        regular_ok = _ttf('CJK-Regular', 'simsun.ttc', 0)
    if not regular_ok:
        try:
            pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
            _FONTS['regular'] = _FONTS['bold'] = 'STSong-Light'
            return _FONTS
        except Exception:
            _FONTS['regular'] = 'Helvetica'
            _FONTS['bold'] = 'Helvetica-Bold'
            return _FONTS
    if not bold_ok:
        bold_ok = _ttf('CJK-Bold', 'simhei.ttf')
    _FONTS['regular'] = 'CJK-Regular'
    _FONTS['bold'] = 'CJK-Bold' if bold_ok else 'CJK-Regular'
    return _FONTS


def _esc(s):
    """Paragraph 会把 < & 当标签/实体，正文一律转义。"""
    return (str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))


def _p(text, size=9, bold=False, color=INK, align='left', leading=None, space=0):
    f = fonts()
    st = ParagraphStyle(
        'p%d' % id(text), fontName=f['bold'] if bold else f['regular'],
        fontSize=size, leading=leading if leading else size * 1.55,
        textColor=color, alignment={'left': TA_LEFT, 'right': TA_RIGHT,
                                    'center': TA_CENTER}[align],
        spaceAfter=space)
    return Paragraph(_esc(text), st)


def _money(v, kind='cost'):
    if kind == 'info':
        return '%d 张' % int(v)
    if kind == 'unit':
        return '¥ %.4f' % v
    return '¥ %s' % format(v, ',.2f')


def _int_upper(num):
    """整数 → 中文大写（壹拾贰万…），0 返回「零」。

    从高位往低位扫：连续零只在后面还有非零数字时补一个「零」，
    组单位（万/亿）挂在每组最高位之后，整组为零时不出组单位。
    """
    digits = '零壹贰叁肆伍陆柒捌玖'
    units = ['', '拾', '佰', '仟']
    groups = ['', '万', '亿', '万亿']
    if num == 0:
        return '零'
    s = str(num)
    n = len(s)
    out = ''
    prev_zero = False
    for i, ch in enumerate(s):
        d = int(ch)
        pos = n - 1 - i
        gi, ui = divmod(pos, 4)
        if d == 0:
            prev_zero = True
        else:
            if prev_zero and out:
                out += '零'
            prev_zero = False
            out += digits[d] + units[ui]
        if ui == 0 and gi > 0:
            seg = s[max(0, n - (gi + 1) * 4):n - gi * 4]
            if int(seg) != 0:
                out += groups[gi]
                prev_zero = False
    return out


def rmb_upper(amount):
    """金额 → 人民币大写，如 5223.45 → 伍仟贰佰贰拾叁元肆角伍分。"""
    digits = '零壹贰叁肆伍陆柒捌玖'
    cents = int(round(abs(float(amount)) * 100))
    yuan, rest = divmod(cents, 100)
    jiao, fen = divmod(rest, 10)
    if yuan == 0 and jiao == 0 and fen == 0:
        return '零元整'
    s = (_int_upper(yuan) + '元') if yuan else ''
    if jiao == 0 and fen == 0:
        s += '整'
    else:
        if jiao:
            s += digits[jiao] + '角'
        elif fen:
            s += '零'
        if fen:
            s += digits[fen] + '分'
    return ('负' if amount < 0 else '') + s


class _FlexSpacer(Flowable):
    """弹性占位：吃掉当前页剩余高度，把后面的签章区推到页底。

    wrap 收到的 availHeight 就是本页剩余可用高度，所以高度取「剩余 − 保留高度」；
    上限 cap 防止内容很少时把签章推得过远。
    """

    def __init__(self, keep_mm=32, cap_mm=140):
        Flowable.__init__(self)
        self.keep = keep_mm * mm
        self.cap = cap_mm * mm
        self.height = 0.0

    def wrap(self, availWidth, availHeight):
        self.height = max(0.0, min(availHeight - self.keep, self.cap))
        return 0.0, self.height

    def draw(self):
        pass


def _page_deco(canvas, doc):
    """页眉横线 + 页脚声明与页码。"""
    f = fonts()
    canvas.saveState()
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.5)
    canvas.line(MARGIN, 15 * mm, A4[0] - MARGIN, 15 * mm)
    canvas.setFont(f['regular'], 7.5)
    canvas.setFillColor(GREY)
    canvas.drawString(MARGIN, 10.5 * mm, '印刷制版工作台 · 报价单（单价由报价方填写，系统仅做数量与合计核算）')
    canvas.drawRightString(A4[0] - MARGIN, 10.5 * mm, '第 %d 页' % doc.page)
    canvas.restoreState()


def export_quote_pdf(path, result, params, meta=None):
    """把一次报价导出成 A4 报价单 PDF，返回 path。

    result: core.pricing.QuoteResult
    params: core.pricing.QuoteParams（取口径文字用）
    meta:   {'customer','product','quote_no','date','valid_days','prepared_by','remark'}
    """
    if result is None or not getattr(result, 'lines', None):
        raise ValueError('没有报价结果，请先计算报价')

    meta = dict(meta or {})
    f = fonts()
    date = str(meta.get('date') or datetime.now().strftime('%Y-%m-%d'))
    quote_no = str(meta.get('quote_no') or ('BJ-' + datetime.now().strftime('%Y%m%d-%H%M')))
    valid_days = meta.get('valid_days', 30)
    customer = str(meta.get('customer') or '').strip() or '—'
    product = str(meta.get('product') or '').strip() or '—'
    prepared_by = str(meta.get('prepared_by') or '').strip() or '—'

    story = []

    # ── 抬头 ──────────────────────────────────────────────
    story.append(_p('报 价 单', 21, True, INK, space=2))
    story.append(_p('QUOTATION', 8.5, False, GREY, space=6))
    story.append(HRFlowable(width='100%', thickness=1.6, color=ACCENT,
                            spaceBefore=0, spaceAfter=10))

    # ── 信息区 ────────────────────────────────────────────
    def info_cell(label, value):
        return [_p(label, 8, False, GREY), _p(value, 9.5, True, INK)]

    rows = [
        (info_cell('客户名称', customer), info_cell('报价单号', quote_no)),
        (info_cell('产品名称', product), info_cell('报价日期', date)),
        (info_cell('报价有效期', '%s 天内有效' % valid_days if valid_days else '—'),
         info_cell('制单人', prepared_by)),
    ]
    grid = []
    for left, right in rows:
        grid.append([left[0], left[1], right[0], right[1]])
    w = CONTENT_W
    t = Table(grid, colWidths=[w * 0.13, w * 0.40, w * 0.13, w * 0.34])
    t.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 2.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
        ('LINEBELOW', (0, 0), (-1, -1), 0.4, LINE),
    ]))
    story.append(t)
    story.append(Spacer(1, 12))

    # ── 明细表 ────────────────────────────────────────────
    story.append(_p('报价明细', 10.5, True, INK, space=4))
    head = [_p('项目', 9, True, colors.white), _p('说明', 9, True, colors.white),
            _p('金额（元）', 9, True, colors.white, 'right')]
    data = [head]
    styles = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#333a44')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('GRID', (0, 0), (-1, -1), 0.35, LINE),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#b9c0c9')),
    ]
    ri = 0
    for l in result.lines:
        ri += 1
        kind = getattr(l, 'kind', 'cost')
        is_total = kind == 'total'
        detail = getattr(l, 'detail', '') or ''
        if not detail and l.label == '成本小计':
            detail = '上方各项费用之和'
        data.append([
            _p(l.label, 9.5 if is_total else 9, is_total, INK),
            _p(detail, 8.5, False, GREY if not is_total else INK),
            _p(_money(l.amount, kind), 11 if is_total else 9, is_total,
               ACCENT if is_total else INK, 'right'),
        ])
        if kind == 'subtotal':
            styles += [('BACKGROUND', (0, ri), (-1, ri), ZEBRA),
                       ('LINEABOVE', (0, ri), (-1, ri), 0.8, colors.HexColor('#9aa3ad'))]
        elif kind == 'total':
            styles += [('BACKGROUND', (0, ri), (-1, ri), SOFT),
                       ('LINEABOVE', (0, ri), (-1, ri), 1.2, ACCENT)]
        elif kind == 'unit':
            styles += [('BACKGROUND', (0, ri), (-1, ri), SOFT)]
        elif kind == 'info':
            styles += [('BACKGROUND', (0, ri), (-1, ri), colors.HexColor('#eef4fb'))]

    t = Table(data, colWidths=[CONTENT_W * 0.20, CONTENT_W * 0.58, CONTENT_W * 0.22],
              repeatRows=1)
    t.setStyle(TableStyle(styles))
    story.append(t)
    story.append(Spacer(1, 6))
    story.append(_p('合计人民币（大写）：%s' % rmb_upper(result.total), 9.5, True, INK))
    story.append(Spacer(1, 8))

    # ── 口径与提示 ────────────────────────────────────────
    if getattr(result, 'note', ''):
        story.append(_p('计算口径：' + result.note, 8.5, False, GREY))
        story.append(Spacer(1, 4))
    extra = str(meta.get('remark') or '').strip()
    if extra:
        story.append(_p('备注：' + extra, 8.5, False, INK))
        story.append(Spacer(1, 8))

    # ── 条款 ──────────────────────────────────────────────
    terms = [
        '本报价按上表列明的工艺与数量核算，未列明的后道工艺不在报价范围内。',
        '报价有效期内下单按本单价执行；逾期或纸价大幅波动需重新核算。',
        '大货以双方确认的刀模图与稿件为准，印刷色差在行业标准范围内视为合格。',
        '纸张吨价、色令价、后道单价均由报价方按实际情况填写，本单不含未填项费用。',
    ]
    story.append(_p('报价说明', 9, True, INK, space=3))
    for i, s in enumerate(terms, 1):
        story.append(_p('%d. %s' % (i, s), 8.2, False, GREY, leading=12.5))
    story.append(_FlexSpacer())

    # ── 签章区 ────────────────────────────────────────────
    sign = [[_p('报价方（签章）', 8.5, False, GREY), _p('客户确认（签章）', 8.5, False, GREY)],
            [_p('日期：', 8.5, False, GREY), _p('日期：', 8.5, False, GREY)]]
    t = Table(sign, colWidths=[CONTENT_W / 2.0] * 2, rowHeights=[26, 20])
    t.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('LINEBELOW', (0, 0), (0, 0), 0.6, colors.HexColor('#9aa3ad')),
        ('LINEBELOW', (1, 0), (1, 0), 0.6, colors.HexColor('#9aa3ad')),
    ]))
    story.append(t)

    # ── 写盘（原子替换）────────────────────────────────────
    tmp = path + '.part'
    try:
        doc = BaseDocTemplate(tmp, pagesize=A4,
                              leftMargin=MARGIN, rightMargin=MARGIN,
                              topMargin=14 * mm, bottomMargin=18 * mm,
                              title='报价单 %s' % quote_no, author='印刷制版工作台',
                              subject='印刷包装报价', creator='PrintWorkbench')
        frame = Frame(MARGIN, 18 * mm, CONTENT_W, A4[1] - 14 * mm - 18 * mm,
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        doc.addPageTemplates([PageTemplate(id='q', frames=[frame], onPage=_page_deco)])
        doc.build(story)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def suggest_filename(meta=None, when=None):
    """建议文件名：报价单_客户_20261201-1430.pdf（客户为空则省略）。"""
    meta = meta or {}
    stamp = (when or datetime.now()).strftime('%Y%m%d-%H%M')
    name = str(meta.get('customer') or '').strip()
    bad = '\\/:*?"<>|\r\n\t'
    name = ''.join(ch for ch in name if ch not in bad)[:20]
    return '报价单_%s%s.pdf' % ((name + '_') if name else '', stamp)
