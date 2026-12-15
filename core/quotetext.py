# -*- coding: utf-8 -*-
"""报价单的纯文本工具（不依赖 reportlab）。

单独成文件的原因：报价页每次刷新都要用 `rmb_upper` 显示金额大写，
所以它必须在启动链路上；而 `export_quote_pdf` 只在点「导出」时才用。
两者放在同一个模块里，reportlab 就会跟着启动一起被导入（实测 ~0.8s）。
"""
from datetime import datetime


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


def suggest_filename(meta=None, when=None):
    """建议文件名：报价单_客户_20261201-1430.pdf（客户为空则省略）。"""
    meta = meta or {}
    stamp = (when or datetime.now()).strftime('%Y%m%d-%H%M')
    name = str(meta.get('customer') or '').strip()
    bad = '\\/:*?"<>|\r\n\t'
    name = ''.join(ch for ch in name if ch not in bad)[:20]
    return '报价单_%s%s.pdf' % ((name + '_') if name else '', stamp)
