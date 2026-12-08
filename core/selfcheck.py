# -*- coding: utf-8 -*-
"""生成路径上的结构体检：几何是否合法 + 哪些参数被结构上限收窄了。

为什么放在生成路径上：core.validate 以前只在「刀版自检」按钮里跑。参数一改，
刀线重排，就没人再清一次。自交的刀版割样机会走错路径，废掉一整张版纸。

这里只记录、不弹窗、不改几何——界面负责标红，判断留给用户。两个来源：

  1. core.validate 的硬错误（刀线自交 / 零长线）；
  2. 构建器用 _pk() 取参数时被结构上限收窄掉的值。这类问题 validate 查不出来，
     因为几何是"合法"的：防尘翼填 200，两翼对穿，实际只能取 长/2-1，
     但每个参数单看都在 schema 范围内。静默收窄最危险——用户以为刀版是
     他填的尺寸，上了机才发现差一大截。
"""
from core.validate import validate

ERROR = 'error'
WARN = 'warn'


def check(g):
    """返回 [{'level': 'error'|'warn', 'msg': str}]，错误在前。"""
    out = []
    # 空刀版只可能来自未知盒型，box() 已写进 notes，不重复报
    if not getattr(g, 'segments', None):
        return out
    for msg in validate(g).errors:
        out.append({'level': ERROR, 'msg': msg})
    for n in getattr(g, 'narrowed', None) or []:
        why = n.get('why') or ''
        out.append({
            'level': WARN,
            'msg': '%s 填 %g，按结构只能取 %g%s'
                   % (n.get('label') or n.get('key', ''), n.get('want', 0.0),
                      n.get('got', 0.0), ('（' + why + '）') if why else ''),
        })
    return out


def errors_of(issues):
    return [it['msg'] for it in (issues or []) if it.get('level') == ERROR]


def has_error(issues):
    return bool(errors_of(issues))


def has_any(issues):
    return bool(issues)


def lines(issues, limit=None):
    """给界面/自检用的文本行：✗ 错误 / ! 提示。"""
    out = [('✗ ' if it.get('level') == ERROR else '! ') + it.get('msg', '')
           for it in (issues or [])]
    return out[:limit] if limit else out


def summary(issues):
    """一句话，给单行标签用；无问题返回空串。"""
    errs = errors_of(issues)
    if errs:
        return '结构自检未通过：' + errs[0]
    warns = [it['msg'] for it in (issues or []) if it.get('level') == WARN]
    return warns[0] if warns else ''


def headline(issues):
    """一行短句，长度与有无问题无关太高——界面固定行高，细节放 tooltip。

    信息区用 wordWrap 的 QLabel 时高度按单行算，多行会被裁掉半截；
    所以这里刻意只给一句可预测长度的结论。
    """
    n_err = len(errors_of(issues))
    if n_err:
        return '✗ 结构自检 %d 项硬错误（刀线自交/零长），导出前须修' % n_err
    n_warn = len([it for it in (issues or []) if it.get('level') == WARN])
    if n_warn:
        return '! %d 个参数被结构上限收窄（悬停看实际取值）' % n_warn
    return ''
