# -*- coding: utf-8 -*-
"""自检：导入真实 AI 刀版。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.ai_import import import_dieline

D = r'C:\Users\LENOVO\xwechat_files\wxid_84had3beqsj022_7c3d\msg\file\2026-11'
files = [
    'DriveLink Box 20x20x3 01547.ai',
    '水清医疗 种植牙系统 V3 改版 260806.ai',
    'LIKA转曲(2) 00202  350g白卡 刀(2).ai',
    '海绵擦彩盒(定稿)转曲.ai',
    '联名礼盒豆卡四色260629转曲印刷.ai',   # 无 dao 层，应返回 None
]
for f in files:
    p = os.path.join(D, f)
    g = import_dieline(p)
    if g:
        print('[OK] %-42s %4d段 %7.1fx%-7.1fmm 专色%s' %
              (f[:40], len(g.segments), g.width, g.height, g.params['die_spots']))
    else:
        print('[无刀线层] %s' % f[:40])
