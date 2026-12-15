# -*- coding: utf-8 -*-
"""重建 Windows 交付 ZIP（仅开发用，不进交付包）。

用法：python tools/build_zip.py <交付目录> [--exe 程序.exe] [--output 输出.zip]
根目录采用白名单打包；用户数据、生产稿、构建缓存不进入交付包。
"""
import argparse
import hashlib
import os
import sys
import zipfile

# 交付包根层只允许程序、启动说明和源码目录；白名单外的文件会被点名但不会打包。
ROOT_ALLOW_FILES = {'启动软件.bat', '报价填写说明.txt'}
ROOT_ALLOW_DIRS = {'源码'}
SKIP_EXT = ('.pyc', '.pdf', '.svg', '.ai', '.eps', '.png', '.jpg', '.jpeg',
            '.tif', '.tiff', '.psd', '.zip', '.rar', '.7z', '.log',
            '.doc', '.docx', '.xls', '.xlsx')
SKIP_DIR = ('__pycache__', 'data', 'dist', 'build')
#   data/  用户自己的版式与界面状态，不进交付包
#   dist/  PyInstaller 产物，里面那个打包 EXE 与根层交付 EXE 重复
#          （包内只允许一个 .exe，否则「包内 EXE 哈希」这条检查分不清该信哪个）
#   build/ PyInstaller 中间产物（实测 workbench.pkg 有 59MB，把包从 60MB 撑到 124MB）


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description='安全打包印刷制版工作台交付目录')
    parser.add_argument('root', help='交付目录根路径')
    parser.add_argument('--exe', default='印刷制版工作台.exe', help='根目录中的程序文件名')
    parser.add_argument('--output', help='ZIP 输出路径；默认写在交付目录旁')
    args = parser.parse_args()
    root = os.path.abspath(args.root)
    if os.path.basename(args.exe) != args.exe:
        print('[FAIL] --exe 只能填写交付目录根层的文件名')
        return 1
    ref_exe = os.path.join(root, args.exe)
    if not os.path.isdir(root):
        print('[FAIL] 交付目录不存在：%s' % root)
        return 1
    if not os.path.isfile(ref_exe):
        print('[FAIL] 找不到程序文件：%s' % ref_exe)
        return 1
    out = os.path.abspath(args.output or (root.rstrip('/\\') + '.zip'))
    if out == os.path.abspath(ref_exe):
        print('[FAIL] ZIP 输出路径不能覆盖程序文件')
        return 1
    part = out + '.part'
    top = os.path.basename(root.rstrip('/\\')) or 'print-workbench'
    allowed_files = set(ROOT_ALLOW_FILES) | {args.exe}

    files, dropped = [], []
    for d, ds, fs in os.walk(root):
        at_root = os.path.abspath(d) == root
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
                if f not in allowed_files:
                    dropped.append(f)
                    continue
            elif f.lower().endswith(SKIP_EXT):
                continue
            p = os.path.join(d, f)
            files.append((p, top + '/' + os.path.relpath(p, root).replace(os.sep, '/')))

    os.makedirs(os.path.dirname(out), exist_ok=True)
    if os.path.exists(part):
        os.remove(part)
    with zipfile.ZipFile(part, 'w', zipfile.ZIP_DEFLATED) as z:
        for p, arc in files:
            z.write(p, arc)

    with open(ref_exe, 'rb') as f:
        ref = sha(f.read())
    with zipfile.ZipFile(part) as z:
        bad = z.testzip()
        names = z.namelist()
        low = [n.lower() for n in names]
        exes = [n for n in low if n.endswith('.exe')]
        ok = len(exes) == 1 and sha(z.read(exes[0])) == ref
        counts = {k: sum(n.endswith(k) for n in low) for k in SKIP_EXT}
        cache = sum('__pycache__' in n for n in names)
        userdata = sum('/data/' in n for n in names)
        # 包内根层反向校验：只允许白名单，防的是「打包逻辑被改坏」这一类回归
        allowed = allowed_files | ROOT_ALLOW_DIRS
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
        os.remove(part)
        print('[FAIL]', '; '.join(problems))
        return 1

    os.replace(part, out)
    print('[PASS] %s' % out)
    print('  条目 %d（源码 %d）；PDF/SVG/AI/pyc/缓存 = %s / %d；包内 EXE 哈希 %s… 与部署一致' % (
        len(names), src_n, [counts[k] for k in ('.pdf', '.svg', '.ai', '.pyc')], cache, ref[:16]))
    if dropped:
        print('  根目录未打包（%d 项，白名单外）：%s' % (len(dropped), '、'.join(dropped)))
    print('  大小 %.1f MB' % (os.path.getsize(OUT) / 1048576.0))
    return 0


if __name__ == '__main__':
    sys.exit(main())

