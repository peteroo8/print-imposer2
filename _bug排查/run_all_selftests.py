# -*- coding: utf-8 -*-
"""全量自检：把项目根目录下所有 _selftest_*.py 依次跑一遍（离屏，无 GUI）。

用法：
    python _bug排查/run_all_selftests.py            # 全部
    python _bug排查/run_all_selftests.py impose     # 只跑名字里带 impose 的

任何一项非 0 退出即判失败；末尾给一张汇总表。这个文件不进交付包（在 _bug排查 下）。

退出码约定：0=通过，77=跳过（缺 pypdfium2 / 缺样例稿这类环境问题），其他=失败。
跳过项单独统计——以前它们自己打 [PASS] 再 exit(0)，一台没装渲染库的机器
看起来"全绿"，其实一条客户稿用例都没跑（11-25 架构审计）。
"""
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SKIP_EXIT = 77


def main(argv):
    pat = argv[1] if len(argv) > 1 else ''
    files = sorted(glob.glob(os.path.join(ROOT, '_selftest_*.py')))
    if pat:
        files = [f for f in files if pat in os.path.basename(f)]
    if not files:
        print('没有找到自检脚本')
        return 1
    env = dict(os.environ)
    env.setdefault('QT_QPA_PLATFORM', 'offscreen')
    env['PYTHONIOENCODING'] = 'utf-8'
    rows, failed, skipped = [], 0, 0
    for f in files:
        name = os.path.basename(f)
        p = subprocess.run([sys.executable, f], cwd=ROOT, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = p.stdout.decode('utf-8', 'replace')
        ok = (p.returncode == 0)
        skip = (p.returncode == SKIP_EXIT)
        tail = [ln for ln in out.strip().splitlines() if ln.strip()]
        rows.append((name, ok, skip, tail[-1] if tail else ''))
        if skip:
            skipped += 1
        elif not ok:
            failed += 1
            print('\n===== FAIL %s =====' % name)
            print(out[-3000:])
        print('%s %s' % ('SKIP' if skip else ('PASS' if ok else 'FAIL'), name))
    print('\n──────── 汇总 ────────')
    for name, ok, skip, last in rows:
        tag = 'SKIP' if skip else ('PASS' if ok else 'FAIL')
        print('%-34s %s  %s' % (name, tag, last[:70]))
    print('\n%d 通过 / %d 跳过 / %d 失败（共 %d）'
          % (len(rows) - failed - skipped, skipped, failed, len(rows)))
    return 0 if not failed else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
