# -*- coding: utf-8 -*-
"""自检：参数默认值的依赖顺序 + 盒型注册四向一致。

两件以前只能靠人记的事，现在变成断言：

A. 参数依赖顺序
   core.params.resolve 按 SCHEMA 列表顺序逐个求值，默认公式里 v.get('x') 只能
   引用「已经算出来的」参数。新增参数时若把 tuck_r 写在 tuck_h 前面，运行时
   不会报错——v.get 拿不到就静默用兜底 10，圆角按错误的插舌高算，刀版看着正常
   但其实不对。这里用源码静态解析把这种顺序错揪出来。

B. 盒型注册一致
   KIND_NAMES / _BUILDERS / SCHEMA / kindmeta.GROUPS 四处手工注册，漏一处
   不会报错：盒型在 UI 里静默消失，或参数面板缺项。_selftest_kindlib 的分类
   检查走的是 groups_for()，它带 misc 兜底，永远不会有"遗漏"——看着是绿的，
   其实恒真。这里改用原始 GROUPS 表来断言。

第 A 部分自带「故意违规」的反例，确保断言不是恒真。
"""
import ast
import inspect
import os
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.params import BASE, SCHEMA, Param                     # noqa: E402
from core.dieline import KIND_NAMES, KIND_LIST, _BUILDERS      # noqa: E402
from core import kindmeta                                      # noqa: E402

FAILED = []


def check(cond, msg):
    if not cond:
        FAILED.append(msg)
        print('[FAIL] %s' % msg)
    return bool(cond)


# ── A. 参数依赖顺序 ───────────────────────────────────

def refs_of(fn):
    """从默认值函数的源码里找出 v.get('x') / v['x'] 引用的参数名。"""
    try:
        src = textwrap.dedent(inspect.getsource(fn))
        tree = ast.parse(src)
    except (OSError, TypeError, SyntaxError):
        # 源码拿不到（打包后无 .py）：退回字节码常量，宁可漏不可误
        return {c for c in fn.__code__.co_consts if isinstance(c, str)}
    out = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'get'
                and isinstance(node.func.value, ast.Name) and node.func.value.id == 'v'
                and node.args and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            out.add(node.args[0].value)
        if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                and node.value.id == 'v'
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)):
            out.add(node.slice.value)
    return out


def violations(specs):
    """返回 [(参数, 引用的参数)]：引用了尚未求值的参数。"""
    seen = set()
    bad = []
    for p in specs:
        if callable(p.default):
            for ref in refs_of(p.default):
                if ref in seen or not _is_param_name(ref):
                    continue
                bad.append((p.key, ref))
        seen.add(p.key)
    return bad


_ALL_KEYS = {p.key for p in BASE}
for _ps in SCHEMA.values():
    _ALL_KEYS |= {p.key for p in _ps}


def _is_param_name(name):
    return name in _ALL_KEYS


base_keys = {p.key for p in BASE}
all_bad = []
for kind, specs in SCHEMA.items():
    for key, ref in violations(BASE + specs):
        if ref in base_keys:
            continue
        all_bad.append((kind, key, ref))
check(not all_bad, '默认公式引用了后声明的参数：%s' % all_bad)
print('[PASS] 参数依赖顺序：%d 个盒型的默认公式都只引用已求值的参数' % len(SCHEMA))

# 反例：把 tuck_r 提到 tuck_h 前面，断言必须抓得到
_specs = [Param('L', 'L', 100), Param('W', 'W', 60),
          Param('tuck_r', 'r', lambda L, W, H, T, v: v.get('tuck_h', 10) / 2),
          Param('tuck_h', 'h', 20)]
check(bool(violations(_specs)), '顺序违规的反例没被抓到，断言恒真')
print('[PASS] 反例验证：tuck_r 写在 tuck_h 之前会被抓出')

# 同盒型内 key 重复（resolve 会覆盖，参数面板也会出现两行）
dup = {}
for kind, specs in SCHEMA.items():
    keys = [p.key for p in specs]
    d = sorted({k for k in keys if keys.count(k) > 1})
    if d:
        dup[kind] = d
check(not dup, 'SCHEMA 内参数重名：%s' % dup)
print('[PASS] 参数表无重名：SCHEMA %d 个盒型' % len(SCHEMA))

# ── B. 四向注册一致 ───────────────────────────────────

names = set(KIND_NAMES)
builders = set(_BUILDERS)
listed = set(KIND_LIST)
schemas = set(SCHEMA)

check(listed == names, 'KIND_LIST 与 KIND_NAMES 不一致：%s'
      % sorted(listed ^ names))
check(builders == names, '_BUILDERS 与 KIND_NAMES 不一致（UI 里有按钮但画不出图）：%s'
      % sorted(builders ^ names))
check(schemas <= names, 'SCHEMA 里有未注册名称的盒型：%s' % sorted(schemas - names))
check(names <= schemas, '盒型缺 SCHEMA（参数面板会空）：%s' % sorted(names - schemas))
print('[PASS] 注册一致：KIND_LIST / KIND_NAMES / _BUILDERS / SCHEMA 四向齐备（%d 种）'
      % len(names))

# 分类用原始 GROUPS 断言：groups_for 有 misc 兜底，绕开它才有意义
raw = [k for _, _, _, ks in kindmeta.GROUPS for k in ks]
lost = sorted(set(KIND_LIST) - set(raw))
ghost = sorted(set(raw) - set(KIND_NAMES))
dup_g = sorted({k for k in raw if raw.count(k) > 1})
check(not lost, '这些盒型没写进 kindmeta.GROUPS，UI 里会掉进"其他"：%s' % lost)
check(not ghost, 'kindmeta.GROUPS 里有不存在的盒型 key：%s' % ghost)
check(not dup_g, 'kindmeta.GROUPS 内重复：%s' % dup_g)
print('[PASS] 分类表（原始 GROUPS）：%d 组 / %d 种，无遗漏无幽灵无重复'
      % (len(kindmeta.GROUPS), len(raw)))

print('\n%s' % ('参数与注册自检全部通过' if not FAILED else '参数与注册自检 %d 处失败' % len(FAILED)))
sys.exit(1 if FAILED else 0)
