# -*- mode: python ; coding: utf-8 -*-
"""Windows 单文件打包配置。

默认从当前 Python 环境收集依赖。若 PDFium 安装在额外目录，可通过
PRINTWB_EXTRA 指定该目录，避免依赖开发者本机的固定盘符路径。
"""
import os
import sys

EXTRA = (os.environ.get('PRINTWB_EXTRA') or '').strip()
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
    pathex=[EXTRA] if EXTRA and os.path.isdir(EXTRA) else [],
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
    name='印刷制版工作台',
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

