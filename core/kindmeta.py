"""盒型分类元数据：分类归属 + 检索。

只描述"怎么归类、怎么搜"，不参与几何计算。新增盒型时只改本文件与
dieline.KIND_NAMES / KIND_LIST / _BUILDERS / params.SCHEMA 四处注册。
"""

from .dieline import KIND_NAMES, KIND_LIST

# (组号, 组名, 说明, 含有的盒型 key)
# 顺序即 UI 显示顺序；组内顺序即按钮顺序。
GROUPS = [
    ('food', '食品餐饮', '披萨 / 汉堡 / 薯条 / 蛋糕 / 外卖 / 平顶手提 / 杯托',
     ['pizza', 'burger', 'fries', 'cakebox', 'takeout', 'flattop', 'cupholder']),
    ('ship', '电商快递', '飞机盒 / 拉链盒 / 平口箱',
     ['mailer', 'zip', 'rsc']),
    ('tube', '管式锁底', '双插 / 侧插 / 翻盖 / 糊底 / 自动锁底 / 1-2-3 锁底',
     ['tube', 'sidetuck', 'hinge', 'gluebottom', 'crashlock', 'snaplock']),
    ('gift', '礼盒精装', '天地盖 / 抽屉 / 书型 / 枕头 / 手提 / 烟盒 / 套盒',
     ['lidbase', 'drawer', 'book', 'pillow', 'gable', 'cigarette', 'sleeve']),
    ('display', '展示陈列', '展示盒 / 展示架 / 开窗 / 开口 / 挂耳',
     ['display', 'shelf', 'window', 'openbox', 'hanger']),
    ('inner', '内衬托盘', '托盘 / 内托',
     ['tray', 'insert']),
]

# 反向索引：kind -> (组号, 组名)
GROUP_OF = {}
for _gid, _gname, _desc, _kinds in GROUPS:
    for _k in _kinds:
        GROUP_OF[_k] = (_gid, _gname)


def groups_for(kind_list=None):
    """按当前实际存在的盒型返回分组，自动剔除尚未注册的 key。

    新增盒型时先写几何再注册，本函数保证 UI 不会因缺 key 报错。
    """
    alive = set(kind_list if kind_list is not None else KIND_LIST)
    out = []
    for gid, gname, desc, kinds in GROUPS:
        got = [k for k in kinds if k in alive]
        if got:
            out.append((gid, gname, desc, got))
    # 兜底：未归类的盒型放进"其他"，避免新盒型在 UI 里消失
    placed = {k for _, _, _, ks in out for k in ks}
    rest = [k for k in (kind_list if kind_list is not None else KIND_LIST) if k not in placed]
    if rest:
        out.append(('misc', '其他', '未分类盒型', rest))
    return out


def search(kinds, text):
    """按名称/拼音首字母模糊过滤。text 为空时返回原列表。"""
    t = (text or '').strip().lower()
    if not t:
        return list(kinds)
    out = []
    for k in kinds:
        name = KIND_NAMES.get(k, k)
        if t in name.lower() or t in k.lower():
            out.append(k)
    return out
