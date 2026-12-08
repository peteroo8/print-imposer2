"""把源码打包成一个可点击浏览的单文件 HTML（只读展示，不参与交付打包）。

输出到 D:\\工作台\\_源码浏览\\源码浏览.html，位于项目目录之外，
robocopy / build_zip 都不会把它带进交付包。
"""
import io
import json
import os
import time

ROOT = r'D:\工作台\印刷工作台'
OUT_DIR = r'D:\工作台\_源码浏览'
OUT = os.path.join(OUT_DIR, '源码浏览.html')

GROUPS = [
    ('入口', ['main.py']),
    ('core · 几何', ['core/dieline.py', 'core/params.py', 'core/kindmeta.py', 'core/validate.py']),
    ('core · 拼版 / 3D / 报价', ['core/impose.py', 'core/fold3d.py', 'core/materials.py',
                                 'core/pricing.py']),
    ('core · 读稿与导出', ['core/clientdoc.py', 'core/pdfart.py', 'core/ai_import.py',
                           'core/pdfout.py', 'core/dxfout.py', 'core/cf2out.py',
                           'core/quoteout.py']),
    ('core · 数据落盘', ['core/appdata.py']),
    ('ui · 外壳', ['ui/theme.py', 'ui/icons.py', 'ui/home_page.py']),
    ('ui · 页面', ['ui/plate_page.py', 'ui/client_page.py', 'ui/impose_page.py', 'ui/quote_page.py']),
    ('ui · 画板与 3D', ['ui/canvas.py', 'ui/impose_canvas.py', 'ui/preview3d.py']),
    ('构建与工具', ['workbench.spec', 'tools/build_zip.py', 'tools/extract_dieline.py',
                    'tools/parse_ai.py']),
]

NOTES = {
    'main.py': '五页外壳：导航、顶栏、状态栏，界面状态存 data/ui_state.json',
    'core/dieline.py': '29 种盒型的几何生成器（刀线 + 压痕 + 糊口），项目的地基',
    'core/params.py': '盒型参数 schema：每个盒型要填哪些尺寸',
    'core/kindmeta.py': '盒型分类，只影响界面分组',
    'core/validate.py': '刀版几何校验：闭合 / 碎线 / 自交 / 悬空压痕',
    'core/impose.py': '拼版引擎：layout / 嵌套 / 每版个数 / 单件用纸 / 最小纸',
    'core/fold3d.py': '3D 折叠：刀版切面板、统一手性折 90°、按体积选底',
    'core/materials.py': '纸张、印刷机、工艺的材料库',
    'core/pricing.py': '报价计算的唯一真源 calc()：分项取整、用纸量、合计',
    'core/clientdoc.py': '客户稿打开与状态：PDF/AI/图片、选页、贴图范围、3D 取几何',
    'core/pdfart.py': 'pypdfium2 把 PDF 页渲成位图（长边 6000px 封顶）',
    'core/ai_import.py': '从 PDF 的 dao/Die cut 专色层读刀线（必须翻 y）',
    'core/pdfout.py': '刀版导出 PDF',
    'core/dxfout.py': '刀版导出 DXF R12（刀线=1 压痕=2）',
    'core/cf2out.py': '刀版导出 CF2',
    'core/quoteout.py': '报价单 PDF：只排版不加价，单价全部来自用户输入',
    'core/appdata.py': '用户数据落点：程序旁 data/，原子写盘，旧文件自动迁移',
    'ui/theme.py': '浅色紧凑主题 + QSS',
    'ui/icons.py': '图标现画（不依赖图片资源）',
    'ui/home_page.py': '首页：4 个入口卡片 + 概览数据',
    'ui/plate_page.py': '制版页：选盒型 / 改参数 / 画板 / 四种导出 / 3D',
    'ui/client_page.py': '客户稿 3D 页：打开稿件、展开图、框选贴图范围、3D 贴图',
    'ui/impose_page.py': '拼版页：快速出图、纸张比选、省纸建议、拼版 PDF',
    'ui/quote_page.py': '报价页：单价自填、明细、导出报价单',
    'ui/canvas.py': '制版画板：画线 / 拖动 / 吸附 / 辅助线 / 撤销',
    'ui/impose_canvas.py': '拼版画板：盒位拖动 / 旋转 / 框选 / 压位检测',
    'ui/preview3d.py': '3D 预览窗：投影、贴图、折叠滑杆',
    'workbench.spec': 'PyInstaller 打包配置（唯一有效的那份）',
    'tools/build_zip.py': '交付 ZIP：根层白名单 + 校验包内无 PDF/SVG/AI/pyc/data、源码完整、EXE 哈希一致',
    'tools/extract_dieline.py': '开发工具：从样例稿提刀线',
    'tools/parse_ai.py': '开发工具：解析 AI/PDF 结构',
}

SELF_NOTE = '回归自检：每个文件是一组断言，全量由 _bug排查/run_all_selftests.py 调度'


def read(rel):
    p = os.path.join(ROOT, rel.replace('/', os.sep))
    with io.open(p, encoding='utf-8') as f:
        return f.read()


def main():
    files = []
    for gname, rels in GROUPS:
        for rel in rels:
            src = read(rel)
            files.append({
                'g': gname,
                'p': rel,
                'n': os.path.basename(rel),
                'lines': src.count('\n') + 1,
                'note': NOTES.get(rel, ''),
                'code': src,
            })
    # 自检单独成组（自动发现，加新自检不用改本脚本）
    sels = sorted(x for x in os.listdir(ROOT)
                  if x.startswith('_selftest_') and x.endswith('.py'))
    for name in sels:
        src = read(name)
        files.append({'g': '自检', 'p': name, 'n': name, 'lines': src.count('\n') + 1,
                      'note': SELF_NOTE, 'code': src})

    total_lines = sum(f['lines'] for f in files)
    payload = json.dumps({'files': files, 'total': total_lines,
                          'built': time.strftime('%Y-%m-%d %H:%M')},
                         ensure_ascii=False).replace('</', '<\\/')

    html = TEMPLATE.replace('__DATA__', payload)
    if not os.path.isdir(OUT_DIR):
        os.makedirs(OUT_DIR)
    with io.open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(html)
    print('files=%d lines=%d bytes=%d -> %s'
          % (len(files), total_lines, len(html.encode('utf-8')), OUT))


TEMPLATE = r'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>印刷制版工作台 · 源代码</title>
<style>
  :root{
    --bg:#f6f7f9; --panel:#ffffff; --line:#e3e6ea; --text:#1f2328; --sub:#6a7280;
    --accent:#2563eb; --sel:#e8f0fe;
    --c-kw:#a626a4; --c-str:#3f8f3f; --c-num:#986801; --c-com:#9aa0a6;
    --c-fn:#2f6fdb; --c-bi:#b8860b;
  }
  *{box-sizing:border-box}
  html,body{height:100%;margin:0}
  body{font:13px/1.5 "Microsoft YaHei","Segoe UI",sans-serif;color:var(--text);
       background:var(--bg);display:flex;flex-direction:column;overflow:hidden}
  header{flex:0 0 auto;display:flex;align-items:center;gap:12px;
         padding:8px 14px;background:var(--panel);border-bottom:1px solid var(--line)}
  header .t{font-size:14px;font-weight:600}
  header .meta{color:var(--sub);font-size:12px}
  header .sp{flex:1}
  #q{width:260px;padding:5px 9px;border:1px solid var(--line);border-radius:6px;
     font:inherit;outline:none;background:#fbfcfd}
  #q:focus{border-color:var(--accent);background:#fff}
  main{flex:1;display:flex;min-height:0}
  aside{flex:0 0 268px;display:flex;flex-direction:column;min-height:0;
        background:var(--panel);border-right:1px solid var(--line)}
  .hint{padding:9px 12px;border-bottom:1px solid var(--line);background:#fafbfc}
  .hint b{display:block;font-size:12px;margin-bottom:4px}
  .hint p{margin:0;color:var(--sub);font-size:11.5px;line-height:1.65}
  #tree{flex:1;overflow:auto;padding:4px 0 16px}
  .grp{padding:9px 12px 3px;color:var(--sub);font-size:11px;letter-spacing:.4px}
  .item{display:flex;align-items:baseline;gap:6px;padding:4px 12px;cursor:pointer;
        border-left:2px solid transparent}
  .item:hover{background:#f3f5f8}
  .item.on{background:var(--sel);border-left-color:var(--accent)}
  .item .nm{font-family:Consolas,Menlo,monospace;font-size:12.5px;white-space:nowrap;
            overflow:hidden;text-overflow:ellipsis}
  .item .ln{margin-left:auto;color:#a8aeb8;font-size:11px;font-variant-numeric:tabular-nums}
  #hits{border-top:1px solid var(--line);max-height:44%;overflow:auto;display:none}
  #hits.on{display:block}
  .hit{padding:5px 12px;cursor:pointer;border-bottom:1px solid #f0f2f5}
  .hit:hover{background:#f3f5f8}
  .hit .w{color:var(--accent);font-family:Consolas,monospace;font-size:11.5px}
  .hit .x{color:var(--sub);font-family:Consolas,monospace;font-size:11px;
          white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  section{flex:1;display:flex;flex-direction:column;min-width:0;min-height:0}
  .bar{flex:0 0 auto;display:flex;align-items:center;gap:10px;padding:7px 14px;
       background:var(--panel);border-bottom:1px solid var(--line)}
  .bar .path{font-family:Consolas,monospace;font-size:12.5px}
  .bar .note{color:var(--sub);font-size:12px;white-space:nowrap;overflow:hidden;
             text-overflow:ellipsis}
  #scroller{flex:1;overflow:auto;background:#fbfcfd}
  .wrap{display:flex;min-width:100%;width:max-content}
  #gutter{position:sticky;left:0;z-index:2;flex:0 0 auto;margin:0;padding:10px 8px 40px 12px;
          text-align:right;color:#b3b9c2;background:#f3f5f8;border-right:1px solid var(--line);
          font:12.5px/19px Consolas,Menlo,monospace;user-select:none}
  #code{flex:1;margin:0;padding:10px 22px 40px 14px;
        font:12.5px/19px Consolas,Menlo,monospace;white-space:pre;tab-size:4;color:#24292e}
  .c{color:var(--c-com);font-style:italic}
  .s{color:var(--c-str)}
  .n{color:var(--c-num)}
  .k{color:var(--c-kw)}
  .f{color:var(--c-fn)}
  .b{color:var(--c-bi)}
  .empty{padding:40px;color:var(--sub)}
</style>
</head>
<body>
<header>
  <span class="t">印刷制版工作台 · 源代码</span>
  <span class="meta" id="stat"></span>
  <span class="sp"></span>
  <input id="q" placeholder="搜索文件名或代码内容…">
</header>
<main>
  <aside>
    <div class="hint">
      <b>从哪读起</b>
      <p>main.py（外壳）→ core/dieline.py（盒型几何）→<br>
         core/impose.py（拼版）→ ui/client_page.py（客户稿 3D）</p>
    </div>
    <div id="tree"></div>
    <div id="hits"></div>
  </aside>
  <section>
    <div class="bar">
      <span class="path" id="path">—</span>
      <span class="note" id="note"></span>
    </div>
    <div id="scroller"><div class="wrap"><pre id="gutter"></pre><pre id="code"></pre></div></div>
  </section>
</main>
<script>
const DATA = __DATA__;
const files = DATA.files;
document.getElementById('stat').textContent =
  files.length + ' 个文件 · ' + DATA.total.toLocaleString() + ' 行 · 快照 ' + DATA.built;

const KW = new Set(('def class return if elif else for while in not and or is None True False ' +
  'import from as with try except finally raise pass break continue lambda global nonlocal ' +
  'yield assert del async await print').split(' '));
const RE = /(#[^\n]*)|(\x22{3}[\s\S]*?\x22{3}|\x27{3}[\s\S]*?\x27{3}|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|\b(\d+(?:\.\d+)?)\b|\b([A-Za-z_][A-Za-z0-9_]*)\b/g;

function esc(s){return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}

function hl(src){
  let out='', last=0, m;
  RE.lastIndex = 0;
  while((m = RE.exec(src))){
    out += esc(src.slice(last, m.index));
    const t = m[0];
    if(m[1]) out += '<span class="c">' + esc(t) + '</span>';
    else if(m[2]) out += '<span class="s">' + esc(t) + '</span>';
    else if(m[3]) out += '<span class="n">' + t + '</span>';
    else if(KW.has(t)) out += '<span class="k">' + t + '</span>';
    else if(t === 'self' || t === 'cls') out += '<span class="b">' + t + '</span>';
    else if(src[m.index + t.length] === '(') out += '<span class="f">' + t + '</span>';
    else out += esc(t);
    last = m.index + t.length;
  }
  return out + esc(src.slice(last));
}

const tree = document.getElementById('tree');
const hitsBox = document.getElementById('hits');
const scroller = document.getElementById('scroller');
const gutter = document.getElementById('gutter');
const code = document.getElementById('code');
let cur = -1;

function buildTree(){
  let g = '', html = '';
  files.forEach((f, i) => {
    if(f.g !== g){ g = f.g; html += '<div class="grp">' + esc(g) + '</div>'; }
    html += '<div class="item" data-i="' + i + '">' +
              '<span class="nm">' + esc(f.n) + '</span>' +
              '<span class="ln">' + f.lines + '</span></div>';
  });
  tree.innerHTML = html;
  tree.querySelectorAll('.item').forEach(el => {
    el.onclick = () => open(+el.dataset.i, 0);
  });
}

function open(i, gotoLine){
  if(i < 0) return;
  cur = i;
  const f = files[i];
  tree.querySelectorAll('.item').forEach(el =>
    el.classList.toggle('on', +el.dataset.i === i));
  document.getElementById('path').textContent = f.p;
  document.getElementById('note').textContent = f.note || '';
  code.innerHTML = hl(f.code);
  let g = '';
  for(let n = 1; n <= f.lines; n++) g += n + '\n';
  gutter.textContent = g;
  scroller.scrollTop = 0;
  if(gotoLine > 0){
    const lh = parseFloat(getComputedStyle(code).lineHeight) || 19;
    scroller.scrollTop = Math.max(0, (gotoLine - 1) * lh - 60);
  }
}

// 搜索：文件名命中 + 代码行命中（最多 80 条）
const q = document.getElementById('q');
function syncGroups(){
  // 过滤后如果一个分组下一条都没有了，就把分组标题一起收起来，否则左侧像坏了一样
  const kids = [...tree.children];
  kids.forEach((el, i) => {
    if(!el.classList.contains('grp')) return;
    let j = i + 1, any = false;
    while(j < kids.length && !kids[j].classList.contains('grp')){
      if(kids[j].style.display !== 'none'){ any = true; break; }
      j++;
    }
    el.style.display = any ? '' : 'none';
  });
}
q.oninput = () => {
  const s = q.value.trim().toLowerCase();
  tree.querySelectorAll('.item').forEach(el => {
    const f = files[+el.dataset.i];
    const hit = !s || f.p.toLowerCase().includes(s) || f.code.toLowerCase().includes(s);
    el.style.display = hit ? '' : 'none';
  });
  syncGroups();
  if(s.length < 2){ hitsBox.className = ''; hitsBox.innerHTML = ''; return; }
  let out = '', n = 0;
  for(let i = 0; i < files.length && n < 80; i++){
    const f = files[i], low = f.code.toLowerCase();
    let at = low.indexOf(s);
    while(at >= 0 && n < 80){
      const line = f.code.slice(0, at).split('\n').length;
      const end = f.code.indexOf('\n', at);
      const text = f.code.slice(f.code.lastIndexOf('\n', at) + 1,
                                end < 0 ? f.code.length : end).trim();
      out += '<div class="hit" data-i="' + i + '" data-l="' + line + '">' +
             '<div class="w">' + esc(f.n) + ':' + line + '</div>' +
             '<div class="x">' + esc(text.slice(0, 90)) + '</div></div>';
      n++;
      at = low.indexOf(s, at + s.length);
    }
  }
  hitsBox.innerHTML = out || '<div class="hit"><div class="x">没有匹配</div></div>';
  hitsBox.className = 'on';
  hitsBox.querySelectorAll('.hit').forEach(el => {
    if(!el.dataset.i) return;
    el.onclick = () => open(+el.dataset.i, +el.dataset.l);
  });
};

buildTree();
open(files.findIndex(f => f.p === 'main.py'));
</script>
</body>
</html>'''


if __name__ == '__main__':
    main()
