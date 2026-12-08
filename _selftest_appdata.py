# -*- coding: utf-8 -*-
"""应用数据位置自检：版式/状态文件不再落 C 盘、旧数据能搬过来、写入是原子的。

为什么值得单列一个自检：这三件事都是"静默出错"型的——
数据搬错位置用户找不到、迁移写坏旧版式不会报错、写一半断电把整份版式截断。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import appdata

BAD = []


def check(cond, msg):
    if not cond:
        BAD.append(msg)
        print('[FAIL] %s' % msg)
    return bool(cond)


tmp = tempfile.mkdtemp(prefix='appdata_selftest_')


def fresh_env(home, extra=None):
    os.environ['PRINTWB_HOME'] = home
    os.environ['USERPROFILE'] = extra or home
    os.environ['HOME'] = extra or home


# ── 1. PRINTWB_HOME 生效：数据目录就在指定处 ──────────
home = os.path.join(tmp, 'home1')
fresh_env(home)
appdata._DIR_CACHE.clear()
d = appdata.data_dir()
check(os.path.abspath(d) == os.path.abspath(home), 'PRINTWB_HOME 未生效：%s' % d)
check(appdata.layouts_path().startswith(d), '版式文件不在数据目录下：%s' % appdata.layouts_path())
check(appdata.state_path().startswith(d), '状态文件不在数据目录下：%s' % appdata.state_path())
check(not appdata.is_fallback(), '显式指定目录时不应判为兜底')
print('[PASS] 数据目录＝PRINTWB_HOME：%s' % d)

# ── 2. 不指定时落在程序目录下，绝不是 C 盘用户目录 ──────
os.environ.pop('PRINTWB_HOME', None)
appdata._DIR_CACHE.clear()
default_dir = appdata.data_dir()
here = os.path.dirname(os.path.dirname(os.path.abspath(appdata.__file__)))
check(os.path.abspath(default_dir) == os.path.abspath(os.path.join(here, 'data')),
      '默认应落在程序目录下的 data/，实际 %s' % default_dir)
check(os.path.abspath(default_dir) != os.path.abspath(os.path.expanduser('~')),
      '默认目录不该是用户主目录：%s' % default_dir)
print('[PASS] 默认数据目录在程序旁边：%s' % default_dir)

# ── 3. 原子写：内容可读、无 .tmp 残留 ─────────────────
fresh_env(os.path.join(tmp, 'home3'))
appdata._DIR_CACHE.clear()
p = appdata.layouts_path()
appdata.write_json_atomic(p, [{'name': '测试稿', 'kind': 'mailer'}, {'name': 'B'}])
back = appdata.read_json(p, None)
check(isinstance(back, list) and len(back) == 2 and back[0]['name'] == '测试稿',
      '原子写后读回内容不对：%s' % (back,))
check(not os.path.exists(p + '.tmp'), '原子写留下了 .tmp 残留')
check(appdata.read_json(os.path.join(tmp, 'nope.json'), {'x': 1}) == {'x': 1},
      '读不存在的文件应返回 default')
print('[PASS] 原子写：写入即可读回，无 .tmp 残留')

# ── 4. 迁移：旧文件搬到新位置，原文件改名留底 ──────────
legacy_home = os.path.join(tmp, 'home4')
fresh_env(os.path.join(tmp, 'home4_new'), extra=legacy_home)
appdata._DIR_CACHE.clear()
old = appdata.legacy_path(appdata.LEGACY_LAYOUTS)
appdata.write_json_atomic(old, [{'name': '老版式', 'kind': 'pizza'},
                                {'name': '老版式2', 'kind': 'tube'}])
n = appdata.migrate_list(old, appdata.layouts_path())
check(n == 2, '迁移条数应为 2，实际 %s' % n)
new_data = appdata.read_json(appdata.layouts_path(), [])
check([d['name'] for d in new_data] == ['老版式', '老版式2'], '迁移后内容不对：%s' % (new_data,))
check(not os.path.exists(old), '迁移后旧文件应改名，不该原地留着')
leftovers = [f for f in os.listdir(legacy_home) if '.migrated-' in f]
check(len(leftovers) == 1, '迁移后应有一份 .migrated- 留底，实际 %s' % leftovers)
print('[PASS] 迁移：2 条版式搬到新位置，旧文件改名 %s' % (leftovers[0] if leftovers else ''))

# ── 5. 合并：新位置已有同名条目时以新为准，不覆盖 ─────
appdata.write_json_atomic(old, [{'name': '同名', 'v': 'old'},
                                {'name': '新的', 'v': 'new'}])
appdata.write_json_atomic(appdata.layouts_path(), [{'name': '同名', 'v': 'keep'}])
n = appdata.migrate_list(old, appdata.layouts_path())
merged = {d['name']: d['v'] for d in appdata.read_json(appdata.layouts_path(), [])}
check(n == 1, '合并时应只搬 1 条新条目，实际 %s' % n)
check(merged.get('同名') == 'keep', '同名条目被旧文件覆盖了：%s' % merged)
check(merged.get('新的') == 'new', '新条目没搬过来：%s' % merged)
print('[PASS] 迁移合并：同名保留新位置的值，只补差异条目')

# ── 6. 状态文件（字典）迁移 ────────────────────────────
os.environ['PRINTWB_HOME'] = os.path.join(tmp, 'home6')
appdata._DIR_CACHE.clear()
sold = appdata.legacy_path(appdata.LEGACY_STATE)
appdata.write_json_atomic(sold, {'page': 'impose', 'nav_collapsed': True})
moved = appdata.migrate_dict(sold, appdata.state_path())
st = appdata.read_json(appdata.state_path(), {})
check(moved and st == {'page': 'impose', 'nav_collapsed': True},
      '界面状态没搬对：moved=%s st=%s' % (moved, st))
check(not os.path.exists(sold), '状态文件迁移后旧文件应改名')
again = appdata.migrate_dict(sold, appdata.state_path())
check(again is False, '旧文件已搬走，第二次迁移应返回 False')
print('[PASS] 界面状态迁移：page/nav_collapsed 到位')

# ── 7. 旧文件损坏：不破坏、不误搬 ─────────────────────
os.environ['PRINTWB_HOME'] = os.path.join(tmp, 'home7')
appdata._DIR_CACHE.clear()
bad_old = appdata.legacy_path(appdata.LEGACY_LAYOUTS)
with open(bad_old, 'w', encoding='utf-8') as f:
    f.write('{ 这不是 json')
n = appdata.migrate_list(bad_old, appdata.layouts_path())
check(n == 0, '损坏的旧文件不该算出迁移条数：%s' % n)
check(os.path.exists(bad_old), '损坏的旧文件必须原样保留，不能改名/删除')
check(not os.path.exists(appdata.layouts_path()), '损坏文件不该写出一个空的新文件')
print('[PASS] 旧文件损坏：不迁移、不删除、不伪造空文件')

# ── 8. 打包后的形态：数据落在 EXE 旁边，不是 _MEI 临时目录 ──
os.environ.pop('PRINTWB_HOME', None)
fake_exe_dir = os.path.join(tmp, 'фake_exe')
os.makedirs(fake_exe_dir, exist_ok=True)
old_frozen, old_exe = getattr(sys, 'frozen', None), sys.executable
sys.frozen = True
sys.executable = os.path.join(fake_exe_dir, 'workbench.exe')
appdata._DIR_CACHE.clear()
exe_data = appdata.data_dir()
sys.executable = old_exe
if old_frozen is None:
    del sys.frozen
else:
    sys.frozen = old_frozen
appdata._DIR_CACHE.clear()
check(os.path.abspath(exe_data) == os.path.abspath(os.path.join(fake_exe_dir, 'data')),
      'frozen 形态下数据应落在 EXE 旁的 data/，实际 %s' % exe_data)
check('_MEI' not in exe_data, '数据目录不能落进 PyInstaller 临时解包目录：%s' % exe_data)
print('[PASS] 打包形态：数据目录＝EXE 旁的 data/（%s）' % os.path.basename(exe_data))

if BAD:
    print('\n[FAIL] %d 项不通过' % len(BAD))
    sys.exit(1)
print('\n[PASS] 应用数据位置自检全部通过')
