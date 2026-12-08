# -*- coding: utf-8 -*-
"""生成「3D 预览」专项源码文档（开发用，不进交付包）。

用法：python _bug排查/build_3d_source_doc.py
输出：D:/工作台/_源码浏览/3D预览源码.html

为什么单独出一份：源码浏览页里 56 个文件平铺，找 3D 要翻。这份只留
「刀线 → 面板 → 折叠 → 投影 → 屏幕」这一条链路上的代码，带真实行号，
方便对着改。全文不裁剪的部分（fold3d / preview3d）是完整文件。
"""
import html
import io
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join('D:/工作台/_源码浏览', '3D预览源码.html')

RE_DEF = re.compile(r'^(\s*)(def|class)\s+([A-Za-z_]\w*)')
RE_IMP = re.compile(r'^(\s*)(from|import)\s+([\w\.]+)')

SECTIONS = [
    dict(
        path='core/fold3d.py',
        title='core/fold3d.py',
        tag='几何折叠',
        desc='把平摊的刀线切成一块块面板，再按父子关系绕折线转 90°。'
             '这里没有任何物理仿真，也不做干涉检测——它只回答一个问题：'
             '「这块纸立起来以后，它的四个角落在空间哪一点」。',
        parts=None,
    ),
    dict(
        path='ui/preview3d.py',
        title='ui/preview3d.py',
        tag='投影绘制',
        desc='两种建模型的来源（盒型参数 / 客户刀版）+ 一块 QWidget：'
             '正交投影、按法线做背面剔除、把彩稿按仿射贴到每个面上、'
             '鼠标拖动旋转与滚轮缩放。',
        parts=None,
    ),
    dict(
        path='core/triangulate.py',
        title='core/triangulate.py',
        tag='三角化',
        desc='耳切法：把一块面板拆成三角形，贴图时逐片做仿射。'
             '不能用「质心扇形」——纸盒的 L 形面板（飞机盒顶盖）是凹的，'
             '扇形会跨过凹口，多边形里留出一小块没三角形覆盖，贴图案就露底色。',
        parts=None,
    ),
    dict(
        path='ui/client_page.py',
        title='ui/client_page.py（3D 部分）',
        tag='接线',
        desc='客户稿页怎么用上面两块：中栏放 BoxPreview，折叠滑杆 0~100% 直连 '
             'set_fold，重建时决定「用盒型还是用客户刀版」。只摘 3D 相关两段，'
             '展开图/框选贴图范围的代码不在这里。',
        parts=[(330, 373), (568, 626)],
    ),
    dict(
        path='core/clientdoc.py',
        title='core/clientdoc.py（3D 相关部分）',
        tag='取几何 / 取图',
        desc='3D 用什么几何、贴什么图，由这两个方法决定。'
             '`can_fold_die` 是整套方案的分水岭：客户 dao 层压痕不足 3 条就不硬折。',
        parts=[(386, 442)],
    ),
    dict(
        path='_selftest_preview3d.py',
        title='_selftest_preview3d.py',
        tag='回归检查',
        desc='3D 的自动化检查：29 种盒型都能建出闭合模型、法线朝外、'
             '折叠后体积为正、贴图坐标不越界。改 3D 代码后先跑这个。',
        parts=None,
    ),
]


def _esc(s):
    return html.escape(s, quote=False)


def _decorate(esc_line):
    """只做三件事：整行注释标灰、def/class 着色、import 着色。

    刻意不碰行尾注释和字符串——刀线代码里有大量坐标字符串和 '#' 出现在
    f-string 里的情况，正则硬切会把内容标错，宁可少上色。
    """
    if not esc_line.strip():
        return esc_line
    if esc_line.lstrip().startswith('#'):
        return '<span class="cmt">%s</span>' % esc_line
    m = RE_DEF.match(esc_line)
    if m:
        head = esc_line[:m.start(3)]
        name = m.group(3)
        rest = esc_line[m.end(3):]
        return '%s<span class="kw">%s</span>%s' % (head, name, rest)
    m = RE_IMP.match(esc_line)
    if m:
        return '%s<span class="imp">%s</span>%s' % (m.group(1), m.group(2), esc_line[m.end(2):])
    return esc_line


def render(section, ix):
    src = io.open(os.path.join(ROOT, section['path']), encoding='utf-8').read().splitlines()
    segs = section['parts'] or [(1, len(src))]
    slug = 'f%d' % ix
    rows, toc, prev_end = [], [], 0
    for a, b in segs:
        if prev_end:
            rows.append('<div class="gap">⋯ 省略第 %d–%d 行（与本链路无关）⋯</div>'
                        % (prev_end + 1, a - 1))
        for n in range(a, min(b, len(src)) + 1):
            line = src[n - 1]
            m = RE_DEF.match(line)
            if m:
                toc.append(('%s-L%d' % (slug, n),
                            '%s%s' % ('　' if m.group(2) == 'def' else '', m.group(3)), n))
            rows.append('<div class="row" id="%s-L%d"><a class="ln" href="#%s-L%d">%d</a>'
                        '<span class="lc">%s</span></div>'
                        % (slug, n, slug, n, n, _decorate(_esc(line))))
        prev_end = b
    span = '%d 行' % (sum(min(b, len(src)) - a + 1 for a, b in segs))
    head = ('<h2 id="%s">%s <span class="tag">%s</span>'
            '<span class="meta">%s · %s</span></h2>\n<p class="desc">%s</p>'
            % (slug, section['title'], section['tag'], span, section['path'], section['desc']))
    return head + '<div class="code">' + '\n'.join(rows) + '</div>', toc


def main():
    bodies, navs = [], []
    for ix, sec in enumerate(SECTIONS):
        body, toc = render(sec, ix)
        bodies.append('<section>%s</section>' % body)
        items = ''.join('<a href="#%s">%s<em>%d</em></a>' % (aid, nm, ln) for aid, nm, ln in toc)
        navs.append('<div class="navbox"><a class="navhead" href="#f%d">%s</a>%s</div>'
                    % (ix, sec['title'], items))

    flow = [
        ('刀线', 'Dieline.segments<br>cut / crease'),
        ('切面板', 'arrange()<br>共线合并、找折线'),
        ('拓扑', 'build_panels()<br>邻接 + 连通块'),
        ('定根', '_pick_root()<br>按面积/包围盒'),
        ('折', 'fold()<br>绕轴 ±90°，父子链'),
        ('面', 'faces_for()<br>参数盒型直建'),
        ('投影', 'layout()<br>正交 +  painter 排序'),
        ('屏幕', 'paintEvent()<br>QPainter 多边形'),
    ]
    chain = '<div class="flow">' + ''.join(
        '<div class="node"><b>%s</b>%s</div>%s' % (t, d, '<span class="arw">→</span>' if i < len(flow) - 1 else '')
        for i, (t, d) in enumerate(flow)) + '</div>'

    doc = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>3D 预览源码</title>
<style>
* { box-sizing: border-box; }
body { margin:0; display:flex; gap:0; background:#f5f6f7;
       font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif; color:#24292f; }
aside { width:270px; flex:0 0 270px; height:100vh; overflow:auto; position:sticky; top:0;
        background:#fff; border-right:1px solid #e3e7eb; padding:16px 12px 40px; }
aside h1 { font-size:14px; margin:0 0 4px; letter-spacing:.5px; }
aside .sub { font-size:12px; color:#7a828b; margin-bottom:14px; }
.navbox { margin-bottom:10px; border-left:2px solid #e3e7eb; padding-left:8px; }
.navhead { display:block; font-weight:600; font-size:12.5px; color:#1f4e8c;
           text-decoration:none; margin-bottom:3px; word-break:break-all; }
.navbox a:not(.navhead) { display:flex; justify-content:space-between; font-size:12px;
    color:#4b5563; text-decoration:none; padding:1px 4px; border-radius:3px; }
.navbox a:not(.navhead):hover { background:#eef4fb; color:#1f4e8c; }
.navbox em { color:#9aa3ad; font-style:normal; font-size:11px; }
main { flex:1; min-width:0; padding:24px 28px 80px; max-width:1180px; }
h1.top { font-size:21px; margin:0 0 6px; }
.lead { color:#57606a; font-size:13px; margin:0 0 16px; }
.flow { display:flex; flex-wrap:wrap; align-items:center; gap:2px; margin:0 0 20px; }
.node { background:#fff; border:1px solid #dde3e9; border-radius:6px; padding:6px 9px;
        font-size:12px; color:#57606a; min-width:78px; text-align:center; }
.node b { display:block; color:#1f4e8c; font-size:12.5px; margin-bottom:1px; }
.arw { color:#b6bfc8; padding:0 2px; }
section { margin:0 0 34px; }
h2 { font-size:16px; margin:0 0 4px; padding-top:6px; }
h2 .tag { font-size:11px; font-weight:400; background:#eaf1fa; color:#1f4e8c;
          padding:2px 6px; border-radius:3px; margin-left:6px; vertical-align:2px; }
h2 .meta { font-size:11.5px; color:#9aa3ad; font-weight:400; margin-left:8px; }
.desc { color:#57606a; font-size:12.5px; margin:0 0 10px; max-width:900px; }
.desc code { background:#eef1f4; padding:1px 4px; border-radius:3px; }
.code { background:#fbfcfd; border:1px solid #e3e7eb; border-radius:6px; overflow:auto;
        font:12.5px/1.62 ui-monospace,"Cascadia Mono",Consolas,"Courier New",monospace; }
.row { display:flex; min-height:20px; }
.row:hover { background:#f0f6ff; }
.ln { flex:0 0 52px; text-align:right; padding-right:10px; color:#b3bcc6;
      text-decoration:none; user-select:none; font-size:11.5px; }
.ln:hover { color:#1f4e8c; }
.lc { flex:1; white-space:pre; padding-right:20px; }
.cmt { color:#8a949e; }
.kw { color:#8250df; font-weight:600; }
.imp { color:#1a7f37; font-weight:600; }
.gap { color:#a4adb6; font-size:11.5px; padding:4px 0 4px 52px; background:#f4f6f8;
       border-top:1px dashed #e3e7eb; border-bottom:1px dashed #e3e7eb; }
</style></head><body>
<aside><h1>3D 预览源码</h1>
<div class="sub">印刷制版工作台 · 只含 3D 链路</div>
__NAV__
</aside>
<main>
<h1 class="top">3D 预览：从刀线到屏幕</h1>
<p class="lead">渲染只做正交投影 + 画家算法，不做光照、不做干涉检测。折叠是「统一手性 90°」的
运动学折叠，不是物理仿真——所以盒子立起来的样子是规整的，真实纸张的鼓包与回弹看不到。</p>
__CHAIN__
__BODY__
</main></body></html>"""

    doc = doc.replace('__NAV__', '\n'.join(navs))
    doc = doc.replace('__CHAIN__', chain)
    doc = doc.replace('__BODY__', '\n'.join(bodies))
    io.open(OUT, 'w', encoding='utf-8', newline='\n').write(doc)
    total = sum(1 for _ in io.open(OUT, encoding='utf-8'))
    print('%s  %d 行  %.0f KB' % (OUT, total, os.path.getsize(OUT) / 1024.0))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
