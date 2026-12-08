# -*- coding: utf-8 -*-
"""从 Illustrator PDF 兼容文件中提取刀版几何与参数。

核心思路（行业标准做法）：
  刀线/压痕/糊口在印厂 AI 文件里是【专色层】，常见专色名：
    dao / Die cut / 刀线 / 刀模 / Cut / Cutting / 压痕 / Crease / 糊口 / Glue
  本工具扫描所有流，找到专色对象（Separation），追踪它的 CMYK 替代色，
  然后在内容流里提取使用该颜色的路径。

输出：每个文件的页面尺寸(mm)、专色清单、刀线包围盒、线段数、长度统计。
"""
import sys, os, re, json, zlib

NUM = r'[-+]?(?:\d*\.\d+|\d+)'

# 常见刀版专色名关键词
DIE_KEYWORDS = ['dao', 'die', 'cut', '刀', '压痕', 'crease', 'fold', '折', '糊', 'glue', '粘', '模切']


def is_die_color(name):
    n = name.lower()
    return any(k in n for k in DIE_KEYWORDS)


def decompress(raw):
    for f in (zlib.decompress, lambda x: zlib.decompress(x, -15)):
        try:
            return f(raw)
        except Exception:
            pass
    return raw  # 未压缩


def all_streams(data):
    out = []
    for m in re.finditer(rb'stream\r?\n(.*?)\r?\nendstream', data, re.S):
        d = decompress(m.group(1))
        if isinstance(d, bytes):
            try:
                out.append(d.decode('latin-1'))
            except Exception:
                pass
    return out


def separation_colors(data):
    """返回 {替代色tuple: 专色名}。"""
    result = {}
    for m in re.finditer(rb'\[/Separation\s*/([^\s/>]+)\s*/DeviceCMYK\s*', data):
        name_raw = m.group(1)
        try:
            name = name_raw.decode('latin1')
        except Exception:
            continue
        # 解析 C1 [c m y k]
        tail = data[m.end():m.end()+400]
        c1 = re.search(rb'/C1\s*\[\s*([^\]]+)\]', tail)
        if c1:
            nums = re.findall(NUM.encode(), c1.group(1))
            if len(nums) >= 4:
                key = tuple(round(float(x), 3) for x in nums[:4])
                result[key] = name
    return result


def extract_segments(text, target_cmyk=None):
    """解析内容流的路径，若 target_cmyk 指定则只取该颜色的段。"""
    segs = []
    stack = []
    color = None
    width = 1.0
    last = None
    path_start = None
    # 用 token 流解析，比逐行更稳
    toks = re.findall(r'/(?:CS\d+|DeviceCMYK)|' + NUM + r'|[a-zA-Z*]+|\[[^\]]*\]', text)
    i = 0

    def eq_cmyk(c, t):
        if not c or c.get('type') != 'cmyk' or not t:
            return False
        return all(abs(c[k] - t[j]) < 0.02 for j, k in enumerate(('c', 'm', 'y', 'k')))

    while i < len(toks):
        t = toks[i]
        # CMYK 设色
        if i + 4 < len(toks) and all(re.match(r'^' + NUM + r'$', x) for x in toks[i:i+4]) and toks[i+4] == 'k':
            c, m, y, k = [float(x) for x in toks[i:i+4]]
            color = {'type': 'cmyk', 'c': c, 'm': m, 'y': y, 'k': k}
            i += 5
            continue
        # 灰度
        if i + 1 < len(toks) and re.match(r'^' + NUM + r'$', toks[i]) and toks[i+1] == 'g':
            g = float(toks[i])
            color = {'type': 'gray', 'g': g}
            i += 2
            continue
        # 线宽
        if i + 1 < len(toks) and re.match(r'^' + NUM + r'$', toks[i]) and toks[i+1] == 'w':
            width = float(toks[i]); i += 2; continue
        # scn 专色（若后面跟 scn，取颜色空间名作为标记）
        if t.startswith('/CS') and i + 2 < len(toks) and toks[i+2] in ('scn', 'SCN'):
            color = {'type': 'spot', 'cs': t}
            i += 3
            continue
        if t == 'q':
            stack.append((color, width)); i += 1; continue
        if t == 'Q':
            if stack:
                color, width = stack.pop()
            i += 1; continue
        # m / l
        if i + 2 < len(toks) and re.match(r'^' + NUM + r'$', toks[i]) and re.match(r'^' + NUM + r'$', toks[i+1]) and toks[i+2] in ('m', 'l'):
            p = (float(toks[i]), float(toks[i+1]))
            op = toks[i+2]
            if op == 'm':
                last = p; path_start = p
            else:
                if last and (target_cmyk is None or eq_cmyk(color, target_cmyk) or (color and color.get('type') == 'spot')):
                    segs.append({'x1': last[0], 'y1': last[1], 'x2': p[0], 'y2': p[1],
                                 'w': width, 'color': color})
                last = p
            i += 3
            continue
        # re
        if i + 4 < len(toks) and all(re.match(r'^' + NUM + r'$', x) for x in toks[i:i+4]) and toks[i+4] == 're':
            x, y, w, h = [float(x) for x in toks[i:i+4]]
            if target_cmyk is None or (color and color.get('type') == 'spot') or eq_cmyk(color, target_cmyk):
                for p1, p2 in [((x,y),(x+w,y)), ((x+w,y),(x+w,y+h)), ((x+w,y+h),(x,y+h)), ((x,y+h),(x,y))]:
                    segs.append({'x1':p1[0],'y1':p1[1],'x2':p2[0],'y2':p2[1],'w':width,'color':color})
            i += 5
            continue
        i += 1
    return segs


def analyze(path):
    data = open(path, 'rb').read()
    mb = re.search(rb'/MediaBox\s*\[\s*(' + NUM.encode() + rb')\s+(' + NUM.encode() + rb')\s+(' + NUM.encode() + rb')\s+(' + NUM.encode() + rb')\s*\]', data)
    page_pt = [float(x) for x in mb.groups()] if mb else None
    seps = separation_colors(data)
    die_seps = {k: v for k, v in seps.items() if is_die_color(v)}
    streams = all_streams(data)
    # 所有段的统计
    total = 0
    die_segs = []
    for s in streams:
        segs = extract_segments(s)
        total += len(segs)
        for seg in segs:
            col = seg.get('color')
            if col and col.get('type') == 'spot':
                die_segs.append(seg)
            elif col and col.get('type') == 'cmyk':
                key = (col['c'], col['m'], col['y'], col['k'])
                if key in die_seps:
                    die_segs.append(seg)
    if die_segs:
        xs = [s[k] for s in die_segs for k in ('x1', 'x2')]
        ys = [s[k] for s in die_segs for k in ('y1', 'y2')]
        bbox = [round(min(xs)-float(page_pt[0]),1), round(min(ys)-float(page_pt[1]),1),
                round(max(xs)-float(page_pt[0]),1), round(max(ys)-float(page_pt[1]),1)] if page_pt else None
        lengths = [((s['x2']-s['x1'])**2+(s['y2']-s['y1'])**2)**0.5 for s in die_segs]
    else:
        bbox = None
        lengths = []
    return {
        'file': os.path.basename(path),
        'page_mm': [round((page_pt[2]-page_pt[0])*25.4/72,1), round((page_pt[3]-page_pt[1])*25.4/72,1)] if page_pt else None,
        'separations': list(seps.values()),
        'die_separations': list(die_seps.values()),
        'total_segments': total,
        'die_segments': len(die_segs),
        'die_bbox_pt': bbox,
        'die_bbox_mm': [round(v*25.4/72,1) for v in bbox] if bbox else None,
        'die_len_max': round(max(lengths)*25.4/72,1) if lengths else 0,
        'die_len_min': round(min(lengths)*25.4/72,1) if lengths else 0,
        'segments': die_segs[:5000],
    }


if __name__ == '__main__':
    files = sys.argv[1:]
    out = []
    for f in files:
        try:
            r = analyze(f)
            out.append(r)
            print('%-44s 页%-12s 专刀色%-16s 刀线段%-5d 刀框%s' % (
                r['file'][:42], str(r['page_mm']), str(r['die_separations'])[:16],
                r['die_segments'], str(r['die_bbox_mm'])))
        except Exception as e:
            print('ERR', f, e)
    if len(sys.argv) > 1 and '--json' in sys.argv:
        with open(r'D:\工作台\印刷工作台\tools\samples.json', 'w', encoding='utf-8') as fp:
            json.dump(out, fp, ensure_ascii=False)
