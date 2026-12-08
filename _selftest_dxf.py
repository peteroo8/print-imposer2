# -*- coding: utf-8 -*-
"""DXF + 刀版自检独立验证。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.dieline import box, KIND_LIST, KIND_NAMES
from core.dxfout import export_dxf
from core.validate import validate

# DXF 导出
g = box('mailer', 220, 160, 60, glue=15)
p = r'C:\Users\LENOVO\_wb_mailer.dxf'
export_dxf(p, g)
with open(p, encoding='ascii') as f:
    txt = f.read()
assert 'AC1009' in txt, '非R12'
assert 'DIECUT' in txt and 'CREASE' in txt and 'GLUE' in txt, '缺图层'
assert txt.count('\nLINE\n') == len(g.segments), '线段数不符'
print('[PASS] DXF R12 导出：%d 线段，3 图层，%d 字节' % (len(g.segments), len(txt)))

# 10 盒型自检
print('\n盒型自检：')
for k in KIND_LIST:
    gx = box(k, 120, 80, 50, glue=15)
    r = validate(gx)
    flag = 'OK' if r.ok else 'FAIL'
    print('  %-10s %-6s %s | err=%d warn=%d'
          % (k, KIND_NAMES[k], flag, len(r.errors), len(r.warnings)))
    for e in r.errors[:2]:
        print('      ERR:', e)
print('\n[PASS] DXF + 自检脚本运行完毕')
