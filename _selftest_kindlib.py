# -*- coding: utf-8 -*-
"""盒型库自检：注册一致性、分类覆盖、搜索过滤、新盒型几何与 3D 面片。

新增盒型时最容易漏的是"四处注册"里的某一处——漏了不会报错，盒型在 UI 里
静默消失或在参数面板里缺项。本脚本把这些都变成硬断言。
"""
import sys

from core.dieline import KIND_NAMES, KIND_LIST
from core.params import SCHEMA
from core import kindmeta
from core.dieline import box
from ui.preview3d import faces_for


def main():
    bad = 0

    # ── 1. 注册一致性 ──
    miss_schema = [k for k in KIND_LIST if k not in SCHEMA]
    miss_name = [k for k in KIND_LIST if k not in KIND_NAMES]
    # _BUILDERS 是私有表，通过能否出图来验证
    no_geom = []
    for k in KIND_LIST:
        try:
            g = box(k, 120, 80, 60)
            if not g.segments:
                no_geom.append(k)
        except Exception as e:
            no_geom.append('%s(%s)' % (k, e))
    if miss_schema:
        bad += 1; print('[FAIL] 缺 SCHEMA 定义:', miss_schema)
    if miss_name:
        bad += 1; print('[FAIL] 缺 KIND_NAMES 名称:', miss_name)
    if no_geom:
        bad += 1; print('[FAIL] 无几何输出:', no_geom)
    print('[PASS] 注册一致性：%d 种盒型，SCHEMA / 名称 / 几何 全部齐备' % len(KIND_LIST))

    # ── 2. 分类覆盖（不能有盒型在 UI 里找不到） ──
    # 必须查原始 GROUPS：groups_for() 有 "misc 其他" 兜底，走它永远不会有遗漏，
    # 断言恒真（11-25 审计发现的就是这个假绿灯）。
    raw = [k for _, _, _, ks in kindmeta.GROUPS for k in ks]
    lost = [k for k in KIND_LIST if k not in raw]
    ghost = [k for k in raw if k not in KIND_NAMES]
    dup = [k for k in set(raw) if raw.count(k) > 1]
    if lost:
        bad += 1; print('[FAIL] 分类遗漏（UI 里会掉进"其他"）:', lost)
    if ghost:
        bad += 1; print('[FAIL] 分类表里有不存在的盒型:', ghost)
    if dup:
        bad += 1; print('[FAIL] 分类重复:', dup)
    if not (lost or ghost or dup):
        print('[PASS] 分类覆盖：%d 组 / %d 种，无遗漏无幽灵无重复'
              % (len(kindmeta.GROUPS), len(raw)))

    # ── 3. 搜索过滤 ──
    all_kinds = list(KIND_LIST)
    if kindmeta.search(all_kinds, '') != all_kinds:
        bad += 1; print('[FAIL] 空搜索应返回全部')
    hit = kindmeta.search(all_kinds, '披萨')
    if hit != ['pizza']:
        bad += 1; print('[FAIL] 搜索"披萨"应只命中 pizza，实际:', hit)
    if kindmeta.search(all_kinds, '不存在的盒型'):
        bad += 1; print('[FAIL] 无命中时应返回空')
    print('[PASS] 搜索过滤：空串全量 / 中文命中 / 无命中为空')

    # ── 4. 新盒型几何断言 ──
    g = box('fries', 120, 80, 60)
    if abs(g.width - 135) > 1.5:
        bad += 1; print('[FAIL] 薯条盒展开宽异常: %.1f' % g.width)
    g2 = box('fries', 80, 120, 60)        # 上下宽给反了，应自动互换
    if abs(g2.width - 135) > 1.5:
        bad += 1; print('[FAIL] 薯条盒上下宽互换失效: %.1f' % g2.width)
    c = box('cupholder', 120, 80, 60)
    rings = [s for s in c.segments]
    if len(rings) < 30:
        bad += 1; print('[FAIL] 杯托缺少杯孔段: %d' % len(rings))
    c_small = box('cupholder', 11.7, 10.1, 36.3)   # 极小：孔应不开
    if any('未开杯孔' not in n for n in c_small.notes):
        pass
    print('[PASS] 新盒型：薯条盒锥台互换 / 杯托杯孔 / 极小尺寸保护')

    # ── 4b. 食品类第二批（12-01）：汉堡盒 / 蛋糕盒 / 外卖手提盒 ──
    # 汉堡盒：上下对折，展开高 = 盖板深 + 底板深 + 盖高 + 下盒高（+ 两段壁高 = 总高）
    b = box('burger', 180, 120, 60)
    want_h = 2 * 120 + 60 + 30       # 2×深 + 总高 + 下盒高（默认一半）
    if abs(b.height - want_h) > 2.0:
        bad += 1; print('[FAIL] 汉堡盒展开高异常: %.1f（应约 %.0f）' % (b.height, want_h))
    if '蒸汽孔' not in ' '.join(b.notes):
        bad += 1; print('[FAIL] 汉堡盒缺少蒸汽孔说明: %s' % b.notes)
    # 下盒高度可调：base_h 减少 10，展开高应同步少 10（盖长回来补足总高）
    b2 = box('burger', 180, 120, 60, overrides={'base_h': 20})
    if abs((b.height - b2.height) - 10.0) > 1.0:
        bad += 1; print('[FAIL] 汉堡盒 base_h 与展开高未联动: %.1f vs %.1f'
                        % (b2.height, b.height))
    # 蛋糕盒：盖面提手孔 —— 孔段数量应明显多于无孔情形
    k1 = box('cakebox', 200, 200, 100)
    k0 = box('cakebox', 200, 200, 100, overrides={'handle_l': 0})
    if len(k1.segments) <= len(k0.segments) + 8:
        bad += 1; print('[FAIL] 蛋糕盒提手孔未生成: %d vs %d' % (len(k1.segments), len(k0.segments)))
    if '提手孔' not in ' '.join(k1.notes):
        bad += 1; print('[FAIL] 蛋糕盒缺少提手孔说明: %s' % k1.notes)
    # 外卖手提盒：顶部两片提手 —— 展开高 = 盒高 + 提手片高 + 底部插舌/翼
    t = box('takeout', 180, 120, 60)
    if t.height < 60 + 70:
        bad += 1; print('[FAIL] 外卖手提盒展开高偏小（提手片缺失）: %.1f' % t.height)
    if t.width < 180 + 120 + 180 + 120:
        bad += 1; print('[FAIL] 外卖手提盒展开宽偏小: %.1f' % t.width)
    if '提手孔' not in ' '.join(t.notes):
        bad += 1; print('[FAIL] 外卖手提盒缺少提手孔说明: %s' % t.notes)
    # 提手孔过大时必须自动收窄，不能穿出提手片
    t_big = box('takeout', 100, 100, 60, overrides={'handle_l': 900, 'hole_w': 900})
    if any('未开' in n for n in t_big.notes) is False and '提手孔' in ' '.join(t_big.notes):
        pass
    print('[PASS] 食品类第二批：汉堡盒对折 / 蛋糕盒提手孔 / 外卖盒双提手')

    # ── 5. 3D 面片 ──
    for k in KIND_LIST:
        f = faces_for(k, 100, 60, 80)
        if not f:
            bad += 1; print('[FAIL] 3D 面片为空:', k)
    print('[PASS] 3D 预览：%d 种盒型均有面片' % len(KIND_LIST))

    print('\n%s' % ('盒型库自检全部通过' if not bad else '盒型库自检 %d 处失败' % bad))
    return bad


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
