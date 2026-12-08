"""生成「制版 / 拼版 / 3D」三块的代码交接文档（Markdown，便于粘贴给别人看）。

输出到 D:\\工作台\\_源码浏览\\交接_制版拼版3D.md（项目目录之外，不进交付包）。
调用关系一节里的行号是生成时实测的，不是手写。
"""
import io
import os
import re
import time

ROOT = r'D:\工作台\印刷工作台'
OUT = r'D:\工作台\_源码浏览\交接_制版拼版3D.md'

FILES = [
    ('ui/plate_page.py', '制版页：选盒型 / 改参数 / 画板命令转发 / 四种导出 / 3D 入口'),
    ('ui/impose_page.py', '拼版页：快速出图 / 纸张比选 / 省纸建议 / 拼版 PDF'),
    ('ui/preview3d.py', '3D 预览窗：投影、贴图、折叠滑杆'),
    ('core/fold3d.py', '3D 折叠内核：刀版切面板 → 统一手性折 90°（preview3d 只负责投影和画）'),
]


def read(rel):
    with io.open(os.path.join(ROOT, rel.replace('/', os.sep)), encoding='utf-8') as f:
        return f.read()


def line_of(src, pattern, nth=0):
    hits = [i + 1 for i, ln in enumerate(src.split('\n')) if re.search(pattern, ln)]
    return hits[nth] if len(hits) > nth else '?'


def fence_lang(rel):
    return 'python'


def main():
    body = []
    total = 0
    head = []
    head.append('# 印刷制版工作台 · 制版 / 拼版 / 3D 代码交接\n')
    head.append('生成时间：%s　　源码目录：`D:\\工作台\\印刷工作台`\n' % time.strftime('%Y-%m-%d %H:%M'))
    head.append('本文档为了回答「这三个模块之间怎么调用、几何引擎被谁调用」而生成，'
                '**代码全文附在最后一节**，行号与源码一致。\n')
    head.append('## 0. 文件清单\n')
    head.append('| 文件 | 行数 | 职责 |')
    head.append('| --- | --- | --- |')
    for rel, desc in FILES:
        src = read(rel)
        n = src.count('\n') + 1
        total += n
        head.append('| `%s` | %d | %s |' % (rel, n, desc))
    head.append('\n合计 %d 行（3D 折叠的真正实现在 `core/fold3d.py`，'
                '`ui/preview3d.py` 只负责投影与画，所以两个一起给）。\n' % total)

    plate = read(FILES[0][0])
    impose = read(FILES[1][0])
    pv = read(FILES[2][0])
    f3 = read(FILES[3][0])

    head.append('## 1. 真实调用关系（行号实测）\n')
    head.append('### 1.1 制版：从参数到刀线\n')
    head.append('```')
    head.append('界面上改参数')
    head.append('  → PlatePage._apply_params()                    ui/plate_page.py:%s' %
                line_of(plate, r'def _apply_params'))
    head.append('     → core.dieline.box(kind, L, W, H, overrides) core/dieline.py:%s' %
                line_of(read('core/dieline.py'), r'^def box\('))
    head.append('        → params.resolve(kind, L, W, H, ov)       core/params.py:%s' %
                line_of(read('core/params.py'), r'^def resolve\('))
    head.append('             · 用户覆盖优先，否则 lambda 推导，再按 lo/hi 钳制')
    head.append('        → _BUILDERS[kind](g, v)  各盒型构造器     core/dieline.py:%s' %
                line_of(read('core/dieline.py'), r'^_BUILDERS ='))
    head.append('        → _weld_fragments(g.segments)  焊碎线    core/dieline.py:%s' %
                line_of(read('core/dieline.py'), r'def _weld_fragments'))
    head.append('        → g.invalidate_bounds() + 回填 width/height')
    head.append('  → PlatePage._set_dieline(g)                     ui/plate_page.py:%s' %
                line_of(plate, r'def _set_dieline'))
    head.append('     → canvas.setDieline(g)  画板重绘')
    head.append('     → dieline_changed.emit()  通知拼版页')
    head.append('```')
    head.append('拼版来取数据时走另一条：`PlatePage.build_dieline()`（`ui/plate_page.py:%s`）'
                '返回 Dieline 的**拷贝**，拼版拿的是快照，改拼版不会反过来改制版。\n'
                % line_of(plate, r'def build_dieline'))

    head.append('### 1.2 校验器什么时候跑（关键）\n')
    head.append('- `core.validate.validate()` 现在有**三个**入口：`box()` 出口的 '
                '`dieline.self_check()`（`core/dieline.py:%s`）、导入刀版的同一出口、'
                '以及用户点「刀版自检」按钮（`ui/plate_page.py:%s`）。'
                % (line_of(read('core/dieline.py'), r'^def self_check'),
                   line_of(plate, r'def check_dieline')))
    head.append('- 生成出口跑的是 `core.selfcheck.check(g)`：除了 validate 的几何错，'
                '还把构造器 `_pk()` 记录下来的「参数被结构上限收窄」并成 issues，'
                '结果落 `g.issues` + `g.notes`，制版页标红，导出前 `_export_guard()` 会**实时**'
                '再 validate 一次（不信快照——手工改线后 issues 就过期了）。')
    head.append('- `validate()` 本身只查三类：零长/碎线、CUT 自交、CUT 端点度数为奇；'
                '**不查**插舌越界、防尘翼互碰、开窗与压线关系——这些仍散落在各构造器里，'
                '但收窄那一刻会被 `_pk()` 记下来（例：`dust_h` 的 `≤L/2−1`，'
                'core/dieline.py:%s）。\n' % line_of(read('core/dieline.py'), r"dh = _pk"))

    head.append('### 1.3 拼版怎么拿制版的数据\n')
    head.append('```')
    head.append('ImposePage.__init__  → plate.dieline_changed.connect(...)   ui/impose_page.py:%s' %
                line_of(impose, r'dieline_changed.connect'))
    head.append('重排时 → self.plate.build_dieline()                      ui/impose_page.py:%s' %
                line_of(impose, r'self\.plate\.build_dieline'))
    head.append('       → impose.layout(w, h, sheet_w, sheet_h, ...) → 盒位')
    head.append('       → impose.placed_segments()  唯一几何源（预览与 PDF 都取它）')
    head.append('```')
    head.append('拼版**不缓存**刀线副本：每次重排都从制版页重新取，'
                '所以制版改了尺寸/手工编辑，拼版跟着变。\n')

    head.append('### 1.4 3D 怎么把压痕变成折叠\n')
    head.append('```')
    head.append('PlatePage.preview_3d()                    ui/plate_page.py:%s' %
                line_of(plate, r'def preview_3d'))
    head.append('  参数化盒型 → preview3d.build_model(kind, L, W, H)    ui/preview3d.py:%s' %
                line_of(pv, r'def build_model\('))
    head.append('  导入/手描刀版 → preview3d.build_model_from_dieline(g)')
    head.append('     → fold3d.build_panels(segments)   按连通块切面板     core/fold3d.py:%s' %
                line_of(f3, r'def build_panels'))
    head.append('     → fold3d.fold(panels, angle)      以最底面为根做树   core/fold3d.py:%s' %
                line_of(f3, r'^def fold\('))
    head.append('        · 每条压痕一律同向折（统一手性），角度 0…90°')
    head.append('        · 父子链逐级旋转，不做碰撞/干涉判定')
    head.append('     → BoxPreview 投影 + Newell 法算法向 + 分两遍画')
    head.append('```\n')

    head.append('## 2. 已知限制（写在这里，省得再猜）\n')
    head.append('| 事项 | 现状 | 位置 |')
    head.append('| --- | --- | --- |')
    head.append('| 3D 折叠 | 统一手性 90°，**不是**物理折叠仿真；不做干涉检测；不含纸厚 | `core/fold3d.py` |')
    head.append('| 结构校验 | 几何三类（碎线/自交/闭合）已在生成出口自动跑；'
                '插舌越界/防尘翼互碰/开窗冲突仍由构造器钳制，但收窄会以 issues 报给用户 | `core/validate.py` + `core/selfcheck.py` |')
    head.append('| 纸厚补偿 | `params.effective_outer()` 已用于制版页「外径」显示；'
                '几何本身仍按名义内径（未做纸厚补偿） | `core/params.py:%s` |' %
                line_of(read('core/params.py'), r'def effective_outer'))
    head.append('| bounds 缓存 | 键是 `len(segments)`，靠 `invalidate_bounds()` 显式失效；'
                '拖端点的过程中（未松手）不失效 | `core/dieline.py:%s` |' %
                line_of(read('core/dieline.py'), r'def bounds'))
    head.append('| 参数依赖 | 按 SCHEMA 声明顺序解析；`_selftest_params_deps.py` 用 ast 断言'
                '「默认公式只引用已求值参数」并带违规反例 | `core/params.py:%s` |' %
                line_of(read('core/params.py'), r'^def resolve\('))
    head.append('\n## 3. 想被重点看的地方\n')
    head.append('1. `build_dieline` → `_set_dieline` → `dieline_changed` → 拼版重排 这条链，'
                '是否有更好的「数据流向」结构（现在靠信号 + 直接读对方属性）。')
    head.append('2. `fold3d.build_panels` 用连通块 + 压痕做折叠树，'
                '压痕缺失时只能平摊 —— 这个判据（≥3 条压痕）是否该换。')
    head.append('3. `impose.placed_segments` 作为唯一几何源，'
                '盒位旋转/翻转的坐标变换只在这里做一次，是否合理。')
    head.append('4. 是否值得把 `core/dieline.py`（1380 行）按「原语 / 构造器 / 清理」拆开，'
                '以及拆的边界在哪。\n')
    head.append('---\n')
    head.append('## 附：代码全文\n')

    for rel, desc in FILES:
        src = read(rel)
        body.append('\n### `%s` — %s\n' % (rel, desc))
        body.append('```%s' % fence_lang(rel))
        body.append(src.rstrip('\n'))
        body.append('```\n')

    text = '\n'.join(head) + '\n'.join(body)
    with io.open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    print('lines=%d bytes=%d -> %s' % (text.count('\n') + 1, len(text.encode('utf-8')), OUT))


if __name__ == '__main__':
    main()
