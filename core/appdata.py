# -*- coding: utf-8 -*-
"""应用数据位置：自定义版式、界面状态这类「用户自己攒下来的东西」。

默认把运行数据放在程序目录的 data/ 下，便于备份和随程序迁移；不依赖固定盘符。
旧版用户目录中的文件仍会在首次读取时迁移到新位置。

目录顺序：
  1. 环境变量 PRINTWB_HOME（自检、绿色版/移动盘部署用）
  2. 程序目录下的 data/：打包后是 EXE 旁边，源码运行是项目根
  3. 上面都写不进去（只读目录、写保护的 U 盘）→ 退到 ~/.printworkbench，
     调用方应当提示用户数据实际落在哪

旧位置（~/.printworkbench_layouts.json、~/.printworkbench_ui.json）在首次
读取时自动搬过来，原文件改名 .migrated-<日期> 留底，不删除。
"""
import datetime
import json
import os
import sys

FOLDER = 'data'                       # 程序目录下的数据子目录
FALLBACK = '.printworkbench'          # 程序目录不可写时的退路（仍在用户目录）
LEGACY_LAYOUTS = '.printworkbench_layouts.json'
LEGACY_STATE = '.printworkbench_ui.json'

_DIR_CACHE = {}                       # env 值 -> 已确定的目录；按 env 分键便于自检切换


def app_dir():
    """程序所在目录：打包后是 EXE 所在目录，源码运行时是项目根。"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _writable(d):
    """真的试写一次：Windows 上 os.access 对目录不可靠（只读属性不生效）。"""
    try:
        os.makedirs(d, exist_ok=True)
        probe = os.path.join(d, '.write-probe')
        with open(probe, 'w', encoding='utf-8') as f:
            f.write('1')
        os.remove(probe)
        return True
    except OSError:
        return False


def data_dir():
    env = (os.environ.get('PRINTWB_HOME') or '').strip()
    if env in _DIR_CACHE:
        return _DIR_CACHE[env]
    picked = None
    if env:
        cand = os.path.abspath(env)
        if _writable(cand):
            picked = cand
    if picked is None:
        cand = os.path.join(app_dir(), FOLDER)
        if _writable(cand):
            picked = cand
    if picked is None:
        # 兜底：程序目录只读（如装在 Program Files、U 盘写保护）
        picked = os.path.join(os.path.expanduser('~'), FALLBACK)
        os.makedirs(picked, exist_ok=True)
    _DIR_CACHE[env] = picked
    return picked


def is_fallback():
    """当前数据目录是否落到了兜底位置（调用方据此提示用户）。"""
    return os.path.abspath(data_dir()) == os.path.abspath(
        os.path.join(os.path.expanduser('~'), FALLBACK))


def layouts_path():
    return os.path.join(data_dir(), 'layouts.json')


def state_path():
    return os.path.join(data_dir(), 'ui_state.json')


def legacy_path(name):
    return os.path.join(os.path.expanduser('~'), name)


def read_json(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json_atomic(path, obj):
    """先写 .tmp、fsync、再 os.replace：写到一半断电不会把原文件截成半截。"""
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path


def _retire(path):
    """旧文件改名留底，不删除——万一迁移写坏了，原数据还在。"""
    stamp = datetime.date.today().strftime('%Y%m%d')
    dst = '%s.migrated-%s' % (path, stamp)
    n = 1
    while os.path.exists(dst):
        n += 1
        dst = '%s.migrated-%s-%d' % (path, stamp, n)
    try:
        os.replace(path, dst)
        return dst
    except OSError:
        return None


def migrate_list(old_path, new_path, key='name'):
    """把旧位置的列表数据搬到新位置，返回搬过去的条数。

    新文件结构有效时按 key 合并，新文件里已有的条目优先——用户在新位置存过
    同名版式时，不能拿旧文件覆盖掉它。新文件损坏或结构错误时不覆盖，也不迁走旧文件。
    """
    if not os.path.exists(old_path):
        return 0
    old = read_json(old_path, None)
    if old is None:                     # 旧文件损坏：不动它，交给调用方提示
        return 0
    if not isinstance(old, list):
        old = [old]
    old = [d for d in old if isinstance(d, dict)]
    if os.path.exists(new_path):
        cur = read_json(new_path, None)
        # 新文件存在但损坏或结构不符时不要把它覆盖成旧数据：先让界面报出
        # 新文件问题，并保留旧文件，用户可以手动恢复两边的数据。
        if not isinstance(cur, list):
            return 0
        have = {d.get(key) for d in cur if isinstance(d, dict)}
        moved = []
        for d in old:
            value = d.get(key)
            if value not in have:
                moved.append(d)
                have.add(value)
        if moved:
            write_json_atomic(new_path, cur + moved)
    else:
        moved = old
        write_json_atomic(new_path, moved)
    _retire(old_path)
    return len(moved)


def migrate_dict(old_path, new_path):
    """把旧位置的字典数据（界面状态）搬过来；新位置已有就不覆盖。返回是否搬了。"""
    if not os.path.exists(old_path):
        return False
    if os.path.exists(new_path):
        return False
    old = read_json(old_path, None)
    if not isinstance(old, dict):
        return False
    write_json_atomic(new_path, old)
    _retire(old_path)
    return True

