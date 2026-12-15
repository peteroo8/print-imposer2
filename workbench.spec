# -*- mode: python ; coding: utf-8 -*-
"""打包配置。

pypdfium2（客户稿图案渲染）装在项目外的一个扩展目录里（D:/工作台/pyextra），
不放在 Python 的 site-packages：一是用户要求文件都放 D 盘，二是那台机器的
site-packages 里残留过一个缺 internal 子模块的半截 pypdfium2，会让 import 命中坏包。
这里显式把扩展目录加进 pathex，并把它的二进制（PDFium 内核 dll）一起收进来。
"""
import os
import sys

EXTRA = os.environ.get('PRINTWB_EXTRA') or r'D:/工作台/pyextra'
if os.path.isdir(EXTRA) and EXTRA not in sys.path:
    sys.path.insert(0, EXTRA)

hidden = ['pypdf', 'PIL', 'PIL.Image', 'PIL.ImageDraw', 'PIL.ImageFilter',
          'ui.theme', 'ui.preview3d', 'core.fold3d', 'core.cf2out', 'core.quoteout',
          'core.pdfart', 'core.clientdoc', 'core.diecomplete', 'ui.client_page',
          'json', 're']
bins = []
try:
    from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules
    for mod in ('pypdfium2', 'pypdfium2_raw', 'pypdfium2.internal', 'pypdfium2._helpers'):
        try:
            hidden += collect_submodules(mod)
        except Exception:
            pass
        try:
            bins += collect_dynamic_libs(mod)
        except Exception:
            pass
    hidden = sorted(set(hidden))
except Exception:
    pass

a = Analysis(
    ['main.py'],
    pathex=[EXTRA] if os.path.isdir(EXTRA) else [],
    binaries=bins,
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='workbench',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
