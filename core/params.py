# -*- coding: utf-8 -*-
"""参数化盒型设计系统。

底层逻辑参照 Esko ArtiosCAD 的 RDT（可缩放设计模板）与 FEFCO / ECMA 规范：
  盒型存在库里，尺寸是变量，改一个参数全图联动重算，
  并保证重算后仍是一个"折得上"的合法盒型。

每个盒型暴露一组结构化参数：默认值、取值范围、行业依据说明。
default 可以是常数，也可以是 f(L, W, H, T, vals) -> 数值 的自动推导函数，
vals 为已解析的其它参数，用于表达"插舌斜切 = 插舌高 × 0.3"这类约束关系。

行业经验依据（小林印务 / UpToGo 结构设计教程 / ArtiosCAD 模板规范）：
  - 纸厚 T：内径/外径差 = 纸厚 × 折叠层数，所有补偿的基准
  - 糊口：卡纸 10~15mm，瓦楞裱盒 15~20mm，两端做 15° 斜角内缩防卡机
  - 插舌(盖高)：约盒宽 1/3~1/2，且不小于 20mm；两角 45° 斜切防鼓包
  - 防尘翼(飞机耳)：长度 ≤ 盒长 1/2，与面板间留 2~3mm 刀缝防干涉
  - 天地盖：上盖内径比盒底外径大 1~3mm（由纸厚决定）
  - 开窗：距折线 ≥8mm，距切线 ≥5mm
"""
from dataclasses import dataclass, field


@dataclass
class Param:
    key: str
    label: str
    default: object            # float 或 callable(L,W,H,T,vals)->float
    lo: float = 0.0
    hi: float = 2000.0
    step: float = 1.0
    group: str = '结构'
    desc: str = ''             # 行业依据，UI 悬停提示


# 所有盒型共用的基础尺寸（内径 + 纸厚）
BASE = [
    Param('L', '长 L（内径）', 100, 10, 2000, 1, '基础尺寸', '盒子成型后的内部长度'),
    Param('W', '宽 W（内径）', 60, 10, 2000, 1, '基础尺寸', '盒子成型后的内部宽度'),
    Param('H', '高 H（内径）', 120, 5, 2000, 1, '基础尺寸', '盒子成型后的内部高度'),
    Param('T', '纸厚', 0.5, 0.1, 5.0, 0.1, '基础尺寸',
          '卡纸约 0.3~0.6mm，瓦楞 1.5~3mm。内径/外径差 = 纸厚 × 折叠层数'),
]

# 各盒型专属结构参数（在 BASE 之后解析，可引用前面算出的值）
def _glue():
    """管式盒糊口（所有带糊口的盒型共用）。"""
    return [Param('glue_w', '糊口宽度', 15, 0, 40, 1, '糊口/粘口',
                  '标准 10~15mm（瓦楞 15~20），且 ≤ 宽-2；0=不用糊口。不缩进、两端到压线角')]


def _tuck():
    """插舌盖（RTE / STE 及两种锁底共用，取值为经实物打样确认的数值）。"""
    return [
        Param('tuck_h', '插舌高度', lambda L, W, H, T, v: round(min(0.2 * W + 6, 25, 0.5 * H), 1),
              0, 100, 1, '插舌/盖', 'min(0.2×宽+6, 25, 高/2)，须小于盒高；0=无插舌'),
        Param('tuck_r', '插舌圆角', lambda L, W, H, T, v: round(min(5, v.get('tuck_h', 10) / 2), 1),
              0, 20, 0.5, '插舌/盖', '插舌满宽，两角圆角半径'),
        Param('dust_h', '防尘翼深度', lambda L, W, H, T, v: round(min(0.4 * L, W), 1),
              0, 500, 1, '防尘翼', 'min(0.4×长, 宽)，且 ≤ 长/2-1（两翼不相碰）'),
    ]


def _mailer_tuck():
    """飞机盒 / 披萨盒的盖：插舌约盒高-5，插耳约盒高-纸厚。"""
    return [
        Param('tuck_h', '插舌高度', lambda L, W, H, T, v: round(max(H - 5, 8), 1),
              0, 200, 1, '插舌/盖', '约 盒高-5，插入前壁内侧'),
        Param('tuck_r', '插舌圆角', lambda L, W, H, T, v: round(min(5, v.get('tuck_h', 10) / 2), 1),
              0, 20, 0.5, '插舌/盖', '插舌两角圆角半径'),
        Param('tuck_inset', '插舌内缩', lambda L, W, H, T, v: round(max(2, 2 * T), 1),
              0, 30, 0.5, '插舌/盖', '插舌两侧比盖板每侧内缩量，避开侧壁卷边'),
        Param('tab_h', '盖侧插耳高', lambda L, W, H, T, v: round(max(H - max(T, 0.5), 3), 1),
              0, 200, 1, '插舌/盖', '盖板两侧插耳，约 盒高-纸厚，合盖时滑入侧壁内侧'),
    ]


# 各盒型专属结构参数（在 BASE 之后解析，可引用前面算出的值）
SCHEMA = {
    'tube': _glue() + _tuck(),
    'rsc': _glue() + [
        Param('flap_h', '摇盖高度', lambda L, W, H, T, v: round(W / 2, 1),
              5, 400, 1, '摇盖', '标准 RSC 上下摇盖 = 宽/2，两外盖中间碰头'),
        Param('flap_gap', '摇盖间隙', lambda L, W, H, T, v: round(max(3, 2 * T), 1),
              1, 10, 0.5, '摇盖', '摇盖间刀缝（开槽宽）≥3 且 ≥2×纸厚'),
    ],
    'mailer': _mailer_tuck() + [
        Param('corner_tab', '角舌深度', lambda L, W, H, T, v: round(max(H - 2 * T, 3), 1),
              0, 200, 1, '盒体', '前后壁两端角舌，约 盒高-2×纸厚，折入后被侧壁内层压住'),
        Param('roll_w', '卷边宽度', lambda L, W, H, T, v: round(min(max(3 * T + 0.5, 3), 8), 1),
              3, 8, 0.5, '盒体', '侧壁外层与内折层之间的卷边条，约 3×纸厚+0.5'),
    ],
    'hanger': _glue() + _tuck() + [
        Param('ear_h', '吊耳高度', lambda L, W, H, T, v: round(min(L * 0.3, 25), 1),
              5, 100, 1, '吊耳/吊孔', '前板上方吊耳高度，居中布置'),
        Param('hole_r', '吊孔半径', lambda L, W, H, T, v: round(min(6, v.get('ear_h', 25) * 0.3), 1),
              0, 20, 0.5, '吊耳/吊孔', '默认圆孔直径 6，距刀线/压线 ≥3'),
    ],
    'lidbase': [
        Param('lid_gap', '盖底间隙', lambda L, W, H, T, v: round(max(T * 3, 1.5), 1),
              0.5, 10, 0.1, '天地盖配合', '上盖内径比盒底内径大出的量，由纸厚决定'),
        Param('wall_h', '侧壁高度', lambda L, W, H, T, v: round(H, 1),
              5, 400, 1, '天地盖配合', '底侧壁高度（盖壁再加深 2×纸厚）'),
        Param('corner_w', '角翼宽度', lambda L, W, H, T, v: round(min(W, L) * 0.28, 1),
              0, 150, 1, '盘体', '四角对折角翼的斜切宽度'),
    ],
    'drawer': _glue() + [
        Param('sleeve_h', '外套高度', lambda L, W, H, T, v: round(H, 1),
              5, 400, 1, '抽屉结构', '外套筒高度（两端通）'),
        Param('inner_ratio', '内盘高度比', 0.8, 0.2, 1.0, 0.05, '抽屉结构', '内盘高 = 外套高 × 此比例'),
        Param('corner_w', '角翼宽度', lambda L, W, H, T, v: round(min(W, L) * 0.25, 1),
              0, 150, 1, '抽屉结构', '内盘四角对折角翼宽度'),
    ],
    'window': _glue() + _tuck() + [
        Param('win_w', '开窗宽度', lambda L, W, H, T, v: round(L * 0.5, 1),
              5, 500, 1, '开窗', '开窗距压线 ≥6'),
        Param('win_h', '开窗高度', lambda L, W, H, T, v: round(H * 0.35, 1),
              5, 500, 1, '开窗', ''),
        Param('win_r', '开窗圆角', 3, 0, 50, 1, '开窗', '圆角半径'),
        Param('win_cx', '开窗中心X', lambda L, W, H, T, v: round(L / 2, 1),
              0, 500, 1, '开窗', '相对前面板左侧'),
        Param('win_cy', '开窗中心Y', lambda L, W, H, T, v: round(H / 2, 1),
              0, 500, 1, '开窗', '相对前面板顶部'),
    ],
    'display': [
        Param('front_ratio', '前壁高度比', 0.35, 0.15, 1.0, 0.05, '展示结构', '前壁高 = 后壁高(=盒高) × 此比例'),
        Param('glue_tab', '角糊舌深度', 12, 0, 60, 1, '展示结构', '四角糊舌，折 90° 粘到侧板内侧'),
    ],
    'cigarette': [
        Param('inner_tab', '底舌高度', lambda L, W, H, T, v: round(min(H * 0.22, 14), 1),
              0, 60, 1, '盒体', '折入底部压在内框底下的舌'),
        Param('lid_side_h', '盖侧壁高', lambda L, W, H, T, v: round(H - 1, 1),
              0, 120, 1, '盒体', '盖顶两侧折成的盖侧壁'),
        Param('side_tab', '侧糊舌宽', lambda L, W, H, T, v: round(min(W * 0.5 - 1, 22), 1),
              0, 60, 1, '糊口/粘口', '前板/后板两侧糊舌，叠合糊在内框上'),
    ],
    'openbox': [
        Param('wall_h', '盒壁高度', lambda L, W, H, T, v: round(H, 1),
              5, 400, 1, '盘体', '四壁高度'),
        Param('corner_w', '角翼宽度', lambda L, W, H, T, v: round(min(W, L) * 0.28, 1),
              0, 150, 1, '盘体', '四角对折角翼宽度'),
    ],
    'sidetuck': _glue() + _tuck(),
    'crashlock': _glue() + _tuck() + [
        Param('major_depth', '主翼深度', lambda L, W, H, T, v: round(min(L, W) * 0.75, 1),
              5, 300, 1, '自动锁底', '两片主翼深度 = 0.75×跨越方向（主翼恒在较宽面板，宽>长时自动换向）'),
        Param('lock_step', '锁合台阶', lambda L, W, H, T, v: round(max(0.0, min(4, 0.32 * (min(L, W) * 0.75 - min(L, W) / 2))), 1),
              0, 20, 0.5, '自动锁底', '主翼中央竖直台阶高度，两片主翼在此互锁'),
    ],
    'snaplock': _glue() + _tuck() + [
        Param('major_depth', '主翼深度', lambda L, W, H, T, v: round(W * 0.75, 1),
              5, 300, 1, '1-2-3 锁底', '两片主翼深度 = 0.75×宽'),
        Param('notch_w', '缺口宽度', lambda L, W, H, T, v: round(L * 0.45, 1),
              4, 300, 1, '1-2-3 锁底', '缺口翼自由边中央的矩形缺口宽 = 0.45×长'),
        Param('notch_d', '缺口深度', lambda L, W, H, T, v: round(v.get('major_depth', 30) * 0.3, 1),
              1.5, 100, 0.5, '1-2-3 锁底', '缺口深 = 0.3×主翼深'),
        Param('tongue_w', '锁舌宽度', lambda L, W, H, T, v: round(L * 0.42, 1),
              3, 300, 1, '1-2-3 锁底', '锁舌宽 = 0.42×长，比缺口至少窄 1'),
        Param('tongue_len', '锁舌长度', lambda L, W, H, T, v: round(v.get('major_depth', 30) * 0.32, 1),
              3, 100, 0.5, '1-2-3 锁底', '锁舌长 = 0.32×主翼深，与缺口对位'),
        Param('minor_depth', '侧翼深度', lambda L, W, H, T, v: round(min(W * 0.5, L * 0.5 - 1), 1),
              3, 150, 1, '1-2-3 锁底', 'min(0.5×宽, 0.5×长-1)'),
    ],
    'hinge': _glue() + _tuck() + [
        Param('glue_band', '糊底胶带宽', 12, 0, 40, 1, '糊口/粘口', '底片近自由边的上胶带宽度，压合在对侧底片上'),
    ],
    'tray': [
        Param('wall_h', '盘壁高度', lambda L, W, H, T, v: round(H, 1),
              5, 300, 1, '托盘结构', '四壁高度'),
        Param('corner_w', '角翼宽度', lambda L, W, H, T, v: round(min(W, L) * 0.28, 1),
              0, 150, 1, '托盘结构', '四角对折角翼的斜切宽度'),
    ],
    'insert': [
        Param('wall_h', '内托高度', lambda L, W, H, T, v: round(max(H * 0.5, 20), 1),
              5, 250, 1, '内托结构', '插卡高度'),
        Param('notch_w', '卡槽宽度', lambda L, W, H, T, v: round(max(T + 0.3, 0.5), 1),
              0.3, 20, 0.1, '内托结构', '十字卡槽宽 = 纸厚 + 0.3 配合间隙'),
    ],
    'book': [
        Param('spine_w', '书脊宽度', lambda L, W, H, T, v: round(max(T * 6, 8), 1),
              3, 60, 0.5, '书型结构', '书脊宽度，按纸厚 × 页数补偿'),
        Param('cover_ext', '包边宽度', 12, 0, 20, 0.5, '书型结构', '糊面比灰板四周外扩量（包灰板糊边）'),
        Param('lid_tab', '封面插舌', 0, 0, 60, 0.5, '书型结构', '封面外侧插舌，0=不带（纯糊面）'),
    ],
    'pizza': _mailer_tuck() + [
        Param('corner_tab', '角舌深度', lambda L, W, H, T, v: round(max(H - 2 * T, 3), 1),
              0, 200, 1, '盒体', '侧壁两端角舌，折入后被前壁内层 / 后壁外侧夹住'),
        Param('roll_w', '卷边宽度', lambda L, W, H, T, v: round(min(max(3 * T + 0.5, 3), 8), 1),
              3, 8, 0.5, '盒体', '前壁外层与内折层之间的卷边条'),
        Param('vent', '透气孔半径', 4, 0, 20, 0.5, '其他', '盖面透气孔半径，0=不开'),
    ],
    'shelf': [
        Param('wall_h', '展示盘壁高', lambda L, W, H, T, v: round(H * 0.6, 1),
              5, 250, 1, '展示结构', '后壁高度'),
        Param('front_low', '前壁降低比', 0.5, 0.1, 1.0, 0.05, '展示结构',
              '前壁高度 = 壁高 × 此比例，方便看到商品'),
        Param('corner_w', '角翼宽度', lambda L, W, H, T, v: round(min(W, L) * 0.25, 1),
              0, 150, 1, '展示结构', '角翼宽度'),
    ],
    'sleeve': _glue() + [
        Param('thumb_r', '拇指缺口半径', 8, 0, 30, 1, '其他',
              '两端拇指缺口，方便抽取内盒，0=不开'),
    ],
    'zip': _glue() + _tuck() + [
        Param('zip_pos', '撕拉线距顶', lambda L, W, H, T, v: round(H * 0.25, 1),
              3, 100, 0.5, '撕拉结构', '齿刀撕拉线距盒口的高度，三面断开、后板留作铰链'),
    ],
    'gluebottom': _glue() + _tuck() + [
        Param('glue_band', '糊底胶带宽', 12, 4, 30, 1, '糊口/粘口',
              '糊底翻片近自由边上的涂胶带宽，机糊底专用'),
    ],
    'pillow': _glue() + [
        Param('flap_d', '封口翼深度', lambda L, W, H, T, v: round(0.8 * W, 1),
              6, 2000, 1, '封口结构', '外封口翼深度 ≈ 0.8×宽；内翼自动取短（0.55×）'),
        Param('thumb_r', '拇指缺口半径', 8, 0, 30, 1, '封口结构',
              '外封口翼中央的拇指缺口，0=不开'),
    ],
    'gable': _glue() + _tuck() + [
        Param('roof_slope', '坡面斜长', lambda L, W, H, T, v: round(0.6 * W, 1),
              5, 2000, 1, '山墙顶', '前后坡面斜长 ≈ 0.6×宽，须 > 宽/2，决定屋脊高度'),
        Param('roof_flap', '盖片外延', lambda L, W, H, T, v: round(0.3 * W, 1),
              4, 1000, 1, '山墙顶', '前坡过屋脊的外延盖片长度，盖住后坡'),
        Param('handle_l', '提手孔长', lambda L, W, H, T, v: round(min(0.35 * L, 90.0), 1),
              0, 1000, 1, '提手', '前后坡面居中的提手孔长度，0=不开孔'),
        Param('handle_h', '提手孔宽', 12, 5, 24, 1, '提手', '提手孔高度，两端半圆'),
    ],
    'fries': _glue() + [
        Param('base_d', '底片深度', lambda L, W, H, T, v: round(max(4.0, 0.22 * min(L, W)), 1),
              2, 60, 0.5, '盒体', '底部折片深度，折入后由侧壁压住成盒底'),
    ],
    'cupholder': [
        Param('cup_r', '杯孔半径', lambda L, W, H, T, v: round(min(L * 0.18, W * 0.3), 1),
              0, 60, 0.5, '杯孔', '圆杯孔半径；0=不开孔。受半格宽与半板深共同限制'),
        Param('handle_w', '提手宽', lambda L, W, H, T, v: round(min(30.0, L * 0.3), 1),
              8, 200, 1, '提手', '中央提手片宽度'),
        Param('handle_h', '提手高', lambda L, W, H, T, v: round(H, 1),
              0, 200, 1, '提手', '提手片高度（超出底板部分折起）'),
    ],
    'burger': [
        Param('base_h', '下盒高度', lambda L, W, H, T, v: round(H * 0.5, 1),
              3, 400, 0.5, '对折结构', '下盒（装食物的一侧）壁高，盖高 = 总高 - 此值'),
        Param('vent', '蒸汽孔半径', lambda L, W, H, T, v: round(min(3.0, W * 0.06), 1),
              0, 20, 0.5, '开孔', '盖面两个蒸汽孔半径，0=不开；受盒宽限制'),
        Param('corner_tab', '角舌宽度', lambda L, W, H, T, v: round(min(H * 0.42, W * 0.3), 1),
              0, 100, 1, '对折结构', '四角折入的角舌宽度，>0 才做；<3mm 自动不做'),
    ],
    'cakebox': [
        Param('wall_h', '盒底壁高', lambda L, W, H, T, v: round(H * 0.62, 1),
              5, 400, 0.5, '对折结构', '装蛋糕的下盒壁高，盖高 = 总高 - 此值'),
        Param('handle_l', '提手孔长', lambda L, W, H, T, v: round(min(L * 0.45, 90.0), 1),
              0, 500, 1, '提手', '盖面中央长圆提手孔长度，0=不开'),
        Param('handle_w', '提手孔宽', 12, 0, 100, 1, '提手', '提手孔宽度（两端半圆）'),
        Param('corner_tab', '角舌宽度', lambda L, W, H, T, v: round(min((H * 0.62) * 0.85, W * 0.3), 1),
              0, 100, 1, '对折结构', '四角折入的角舌宽度，>0 才做；<3mm 自动不做'),
    ],
    'takeout': _glue() + _tuck() + [
        Param('handle_h', '提手片高度', lambda L, W, H, T, v: round(W * 0.5 + 12, 1),
              20, 800, 1, '提手', '前后板顶两片提手的高度，须 ≥ 半深+重叠量'),
        Param('handle_l', '提手孔长', lambda L, W, H, T, v: round(L * 0.5, 1),
              0, 500, 1, '提手', '提手长圆孔长度，0=不开'),
        Param('hole_w', '提手孔宽', 12, 0, 100, 1, '提手', '提手孔宽（两端半圆）'),
    ],
    'flattop': [
        Param('glue_w', '糊口宽度', lambda L, W, H, T, v: round(min(W * 0.17, 40.0), 1),
              0, 60, 1, '糊口/粘口', '平顶手提盒糊口较宽，约 0.17×宽；0=不用糊口'),
        Param('lid_depth', '盖板深度', lambda L, W, H, T, v: round(W, 1),
              5, 500, 1, '顶部', '前后两片平盖的深度，满深（=宽）时折合后完全重叠成平顶'),
        Param('lid_chamfer', '盖板倒角', lambda L, W, H, T, v: round(min(30.0, L * 0.1), 1),
              0, 100, 1, '顶部', '盖板两角斜切，0=直角'),
        Param('wing_depth', '侧翼深度', lambda L, W, H, T, v: round(W * 0.42, 1),
              0, 300, 1, '顶部', '两块侧板顶的短翼深度，0=不设'),
        Param('handle_l', '提手孔长', lambda L, W, H, T, v: round(L * 0.38, 1),
              0, 500, 1, '提手', '后盖中央提手孔长度，0=不开'),
        Param('hole_w', '提手孔宽', lambda L, W, H, T, v: round(W * 0.2, 1),
              0, 200, 1, '提手', '提手孔宽度'),
        Param('slot_w', '卡槽宽', 6, 0, 20, 0.5, '提手', '前盖两个卡槽的宽度，0=不开'),
        Param('slot_h', '卡槽高', 20, 0, 200, 1, '提手', '前盖两个卡槽的高度，0=不开'),
    ],
}


_LABEL_OF = {p.key: p.label for p in BASE}
for _ps in SCHEMA.values():
    for _p in _ps:
        _LABEL_OF.setdefault(_p.key, _p.label)


def param_label(key):
    """参数 key 的中文名（提示语里给用户看的，别让界面冒出 glue_w 这种）。"""
    return _LABEL_OF.get(key, key)


def schema_for(kind):
    """返回盒型的完整参数列表（基础 + 专属）。"""
    return BASE + SCHEMA.get(kind, [])


def _value(p, L, W, H, T, vals):
    d = p.default
    if callable(d):
        try:
            return float(d(L, W, H, T, vals))
        except Exception:
            return float(p.lo)
    return float(d)


def _finite(x, default):
    """解析为有限浮点；nan/inf/非数字回退 default。"""
    try:
        v = float(x)
    except (ValueError, TypeError):
        return float(default)
    if v != v or v in (float('inf'), float('-inf')):
        return float(default)
    return v


def _finite_clamp(x, lo, hi, default):
    v = _finite(x, default)
    return min(max(v, lo), hi)


def resolve(kind, L, W, H, overrides=None):
    """解析盒型全部参数为数值字典。overrides 中提供的值优先（显式设定）。

    所有输入（含 overrides）做有限性检查并按 schema lo/hi 钳制，
    0/负数/99999/nan 都进不了几何内核。
    返回 dict，含 L/W/H/T 及所有专属参数；被显式覆盖或改动过的参数保持用户值（钳制后）。
    """
    overrides = overrides or {}
    L = _finite_clamp(L, 10, 2000, 100)
    W = _finite_clamp(W, 10, 2000, 60)
    H = _finite_clamp(H, 5, 2000, 120)
    T = _finite_clamp(overrides.get('T', 0.5), 0.1, 5.0, 0.5)
    vals = {'L': L, 'W': W, 'H': H, 'T': T}
    for p in SCHEMA.get(kind, []):
        if p.key in ('T',):
            continue
        if p.key in overrides and overrides[p.key] not in (None, ''):
            try:
                v = float(overrides[p.key])
            except (ValueError, TypeError):
                v = None
            if v is not None and v == v and v not in (float('inf'), float('-inf')):
                vals[p.key] = min(max(v, p.lo), p.hi)
                continue
        vals[p.key] = min(max(_value(p, L, W, H, T, vals), p.lo), p.hi)
    # 基础尺寸始终以传入为准
    vals['L'], vals['W'], vals['H'] = L, W, H
    return vals


def effective_outer(L, W, H, T, layers=2):
    """由内径 + 纸厚推算外径（每面叠加 layers 层纸厚）。"""
    return (round(L + 2 * T * layers, 2),
            round(W + 2 * T * layers, 2),
            round(H + 2 * T * layers, 2))


if __name__ == '__main__':
    for k in SCHEMA:
        v = resolve(k, 100, 60, 120)
        print('%-10s %s' % (k, {kk: round(vv, 2) for kk, vv in v.items()}))
