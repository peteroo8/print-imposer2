# -*- coding: utf-8 -*-
"""重建交付 ZIP（仅开发用，不进交付包）。

用法：python tools/build_zip.py
把 D:/印刷制版工作台_完整包 打包成 D:/印刷制版工作台_完整包.zip，先写 .part 再替换；
打完自检：压缩包完好、不含 PDF/SVG/AI/缓存、包内 EXE 与已部署的 EXE 哈希一致。
"""
import hashlib
import os
import shutil
import sys
import zipfile

# 2026-12-14 归拢后交付点收敛成一个：D:\印刷制版工作台。
# 原来的 D:\印刷制版工作台_完整包 / D:\PrintWorkbench 都已删除（合并进主目录），
# 所以 ROOT / REF_EXE 必须指向它还活着的位置，否则这个脚本一跑就找不到目录。
ROOT = 'D:/印刷制版工作台'
OUT = 'D:/印刷制版工作台.zip'
PART = OUT + '.part'
TOP = '印刷制版工作台'
REF_EXE = 'D:/印刷制版工作台/印刷制版工作台.exe'
# 交付包根层只允许这几样。以前靠扩展名黑名单——用户往根目录扔一份 .jpg/.xlsx
# 测试稿就会混进包，而且校验与打包共用同一份名单，漏了也不会报。改成白名单后，
# 白名单外的东西一律不打包并在终端点名，包内再反向校验一次。
ROOT_ALLOW_FILES = {'印刷制版工作台.exe', '启动软件.bat', '报价填写说明.txt'}
ROOT_ALLOW_DIRS = {'源码'}
SKIP_EXT = ('.pyc', '.pdf', '.svg', '.ai', '.eps', '.png', '.jpg', '.jpeg',
            '.tif', '.tiff', '.psd', '.zip', '.rar', '.7z', '.log',
            '.doc', '.docx', '.xls', '.xlsx')
SKIP_DIR = ('__pycache__', 'data', 'dist', 'build')
#   data/  用户自己的版式与界面状态，不进交付包
#   dist/  PyInstaller 产物，里面那个 workbench.exe 与根层交付 EXE 重复
#          （包内只允许一个 .exe，否则「包内 EXE 哈希」这条检查分不清该信哪个）
#   build/ PyInstaller 中间产物（实测 workbench.pkg 有 59MB，把包从 60MB 撑到 124MB）


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    files, dropped = [], []
    for d, ds, fs in os.walk(ROOT):
        at_root = os.path.abspath(d) == os.path.abspath(ROOT)
        keep = []
        for x in sorted(ds):
            if x in SKIP_DIR:
                continue
            if at_root and x not in ROOT_ALLOW_DIRS:
                dropped.append(x + '/')
                continue
            keep.append(x)
        ds[:] = keep
        for f in sorted(fs):
            if at_root:
                if f not in ROOT_ALLOW_FILES:
                    dropped.append(f)
                    continue
            elif f.lower().endswith(SKIP_EXT):
                continue
            p = os.path.join(d, f)
            files.append((p, TOP + '/' + os.path.relpath(p, ROOT).replace(os.sep, '/')))

    if os.path.exists(PART):
        os.remove(PART)
    with zipfile.ZipFile(PART, 'w', zipfile.ZIP_DEFLATED) as z:
        for p, arc in files:
            z.write(p, arc)

    with open(REF_EXE, 'rb') as f:
        ref = sha(f.read())
    with zipfile.ZipFile(PART) as z:
        bad = z.testzip()
        names = z.namelist()
        low = [n.lower() for n in names]
        exes = [n for n in low if n.endswith('.exe')]
        ok = len(exes) == 1 and sha(z.read(exes[0])) == ref
        counts = {k: sum(n.endswith(k) for n in low) for k in SKIP_EXT}
        cache = sum('__pycache__' in n for n in names)
        userdata = sum('/data/' in n for n in names)
        # 包内根层反向校验：只允许白名单，防的是「打包逻辑被改坏」这一类回归
        allowed = ROOT_ALLOW_FILES | ROOT_ALLOW_DIRS
        root_entries = {n.split('/')[1] for n in names
                        if len(n.split('/')) == 2 and n.split('/')[1]}
        stray = sorted(root_entries - allowed)
        # 源码完整性：zip 不写目录条目，源码整个丢失时根层检查也看不出来
        src_n = sum('/源码/' in n for n in names)
        has_main = any(n.endswith('/源码/main.py') for n in names)
    problems = []
    if bad is not None:
        problems.append('压缩包损坏：%s' % bad)
    if any(counts.values()) or cache or userdata:
        problems.append('含有不该交付的文件：%s __pycache__=%d data/=%d'
                        % (counts, cache, userdata))
    if stray:
        problems.append('包内根层有白名单外的条目：%s' % stray)
    if src_n < 50 or not has_main:
        problems.append('源码目录不完整：%d 个文件，main.py %s'
                        % (src_n, '在' if has_main else '缺失'))
    if not ok:
        problems.append('包内 EXE 数量或哈希与已部署的不一致')
    if problems:
        os.remove(PART)
        print('[FAIL]', '; '.join(problems))
        return 1

    os.replace(PART, OUT)
    print('[PASS] %s' % OUT)
    print('  条目 %d（源码 %d）；PDF/SVG/AI/pyc/缓存 = %s / %d；包内 EXE 哈希 %s… 与部署一致' % (
        len(names), src_n, [counts[k] for k in ('.pdf', '.svg', '.ai', '.pyc')], cache, ref[:16]))
    if dropped:
        print('  根目录未打包（%d 项，白名单外）：%s' % (len(dropped), '、'.join(dropped)))
    print('  大小 %.1f MB' % (os.path.getsize(OUT) / 1048576.0))
    return 0


if __name__ == '__main__':
    sys.exit(main())
