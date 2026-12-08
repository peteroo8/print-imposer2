# -*- coding: utf-8 -*-
"""解析 Illustrator 的 PDF 兼容文件，提取图层、路径、颜色、页面尺寸。

不依赖外部库，只用标准库 zlib + re。
输出结构化 JSON，供刀版结构分析使用。

用法： python tools/parse_ai.py <file.ai> [out.json]
"""
import sys, os, re, json, zlib

NUMBER = r'[-+]?(?:\d*\.\d+|\d+)'
BNUMBER = NUMBER.encode('ascii')


def decode_pdf_name(raw):
    """PDF Name 可能是 UTF-16 (BOM) 或 PDF 八进制转义。"""
    if raw.startswith(b'\xfe\xff'):
        try: return raw[2:].decode('utf-16-be', 'ignore')
        except Exception: pass
    if raw.startswith(b'\xff\xfe'):
        try: return raw[2:].decode('utf-16-le', 'ignore')
        except Exception: pass
    # 八进制转义 \ddd
    def oct_sub(m):
        return bytes([int(m.group(1), 8)])
    raw = re.sub(rb'\\([0-7]{1,3})', oct_sub, raw)
    return raw.decode('utf-8', 'ignore')


def load_streams(data):
    """解压所有 stream，返回可解码的文本流列表。"""
    outs = []
    for m in re.finditer(rb'stream\r?\n(.*?)\r?\nendstream', data, re.S):
        raw = m.group(1)
        for dec in (zlib.decompress, lambda x: x):
            try:
                out = dec(raw)
                break
            except Exception:
                out = None
        if not out:
            continue
        # 只保留包含图形指令的流
        if re.search(rb'\b(m|l|c|re|S|f|scn|SCN|rg|RG|k|K)\b', out):
            try:
                outs.append(out.decode('latin-1'))
            except Exception:
                pass
    return outs


def parse_layers(data):
    """提取 OCG 图层名 -> 索引。"""
    layers = {}
    for m in re.finditer(rb'/OC\s*(\w+)\s+BDC', data):
        pass
    # 图层定义 /OC << /Name (...) >>
    for m in re.finditer(rb'/OC(?:Gs)?\s*(?:<<|\d+\s+\d+\s+R)', data):
        pass
    names = []
    for m in re.finditer(rb'/Name\s*\(([^)]*)\)', data):
        names.append(decode_pdf_name(m.group(1)))
    # BDC 标记顺序对应图层
    marks = re.findall(rb'/OC\s*(\w+)\s+BDC', data)
    for i, mk in enumerate(marks):
        key = mk.decode('latin-1')
        if i < len(names):
            layers[key] = names[i]
    return layers


def parse_content(text, layer_names):
    """解析内容流，提取路径段（带颜色/宽度/图层）。"""
    segs = []
    toks = re.findall(r'/OC\s+(\w+)\s+BDC|(%s)' % NUMBER, text)
    # 逐行解析状态机
    cur_layer = None
    stack = []
    path_start = None
    last = None
    color = None
    width = 1.0
    dash = None

    lines = re.split(r'[\r\n]+', text)
    for line in lines:
        line = line.strip()
        if not line:
            continue
        ml = re.match(r'/OC\s+(\w+)\s+BDC', line)
        if ml:
            cur_layer = ml.group(1)
            continue
        if line.endswith('EMC'):
            cur_layer = None
            continue
        if line == 'q':
            stack.append((color, width, dash))
            continue
        if line == 'Q':
            if stack:
                color, width, dash = stack.pop()
            continue
        m = re.match(r'^(%s)\s+(%s)\s+(%s)\s+(%s)\s+k' % (NUMBER, NUMBER, NUMBER, NUMBER), line)
        if m:
            c, mm, y, k = [float(x) for x in m.groups()]
            color = {'c': c, 'm': mm, 'y': y, 'k': k, 'type': 'cmyk'}
            continue
        m = re.match(r'^(%s)\s+(%s)\s+(%s)\s+rg' % (NUMBER, NUMBER, NUMBER), line)
        if m:
            color = {'r': float(m.group(1)), 'g': float(m.group(2)), 'b': float(m.group(3)), 'type': 'rgb'}
            continue
        m = re.match(r'^(%s)\s+w' % NUMBER, line)
        if m:
            width = float(m.group(1))
            continue
        if re.search(r'\bd\s*\[', line):
            nums = re.findall(NUMBER, line)
            dash = nums
            continue
        # 路径指令
        m = re.match(r'^(%s)\s+(%s)\s+m' % (NUMBER, NUMBER), line)
        if m:
            last = (float(m.group(1)), float(m.group(2)))
            path_start = last
            continue
        m = re.match(r'^(%s)\s+(%s)\s+l' % (NUMBER, NUMBER), line)
        if m:
            p = (float(m.group(1)), float(m.group(2)))
            if last:
                segs.append({'x1': last[0], 'y1': last[1], 'x2': p[0], 'y2': p[1],
                             'layer': layer_names.get(cur_layer, cur_layer),
                             'color': color, 'w': width, 'dash': dash, 'op': 'l'})
            last = p
            continue
        m = re.match(r'^re\b', line)
        if m:
            nums = re.findall(NUMBER, line)
            if len(nums) >= 4:
                x, y, w, h = [float(v) for v in nums[:4]]
                for p1, p2 in [((x, y), (x+w, y)), ((x+w, y), (x+w, y+h)),
                               ((x+w, y+h), (x, y+h)), ((x, y+h), (x, y))]:
                    segs.append({'x1': p1[0], 'y1': p1[1], 'x2': p2[0], 'y2': p2[1],
                                 'layer': layer_names.get(cur_layer, cur_layer),
                                 'color': color, 'w': width, 'dash': dash, 'op': 're'})
            continue
        m = re.match(r'^(%s)\s+(%s)\s+(%s)\s+(%s)\s+(%s)\s+(%s)\s+c' % ((NUMBER,)*6), line)
        if m:
            p = (float(m.group(5)), float(m.group(6)))
            if last:
                segs.append({'x1': last[0], 'y1': last[1], 'x2': p[0], 'y2': p[1],
                             'layer': layer_names.get(cur_layer, cur_layer),
                             'color': color, 'w': width, 'dash': dash, 'op': 'c'})
            last = p
            continue
        if line in ('h', 'S', 's', 'f', 'F', 'f*', 'B', 'b'):
            if line == 'h' and last and path_start:
                segs.append({'x1': last[0], 'y1': last[1], 'x2': path_start[0], 'y2': path_start[1],
                             'layer': layer_names.get(cur_layer, cur_layer),
                             'color': color, 'w': width, 'dash': dash, 'op': 'h'})
                last = path_start
            if line in ('S', 's', 'f', 'F', 'f*', 'B', 'b'):
                last = None
                path_start = None
            continue
    return segs


def analyze(path):
    data = open(path, 'rb').read()
    mb = re.search(rb'/MediaBox\s*\[\s*(' + BNUMBER + rb')\s+(' + BNUMBER + rb')\s+(' + BNUMBER + rb')\s+(' + BNUMBER + rb')\s*\]', data)
    page = [float(x) for x in mb.groups()] if mb else None
    layers = parse_layers(data)
    streams = load_streams(data)
    all_segs = []
    for s in streams:
        all_segs.extend(parse_content(s, layers))
    # 统计
    layer_stat = {}
    color_stat = {}
    for s in all_segs:
        lay = s['layer'] or '(无图层)'
        layer_stat[lay] = layer_stat.get(lay, 0) + 1
        col = s['color']
        if col:
            key = ','.join('%.2f' % v for v in col.values() if isinstance(v, float))
        else:
            key = 'none'
        color_stat[key] = color_stat.get(key, 0) + 1
    # 坐标范围
    if all_segs:
        xs = [s[k] for s in all_segs for k in ('x1', 'x2')]
        ys = [s[k] for s in all_segs for k in ('y1', 'y2')]
        bbox = [round(min(xs), 2), round(min(ys), 2), round(max(xs), 2), round(max(ys), 2)]
    else:
        bbox = None
    return {
        'file': os.path.basename(path),
        'size_bytes': len(data),
        'page_pt': page,
        'page_mm': [round((page[2]-page[0])*25.4/72, 1), round((page[3]-page[1])*25.4/72, 1)] if page else None,
        'layers': layers,
        'layer_stat': layer_stat,
        'color_stat': dict(sorted(color_stat.items(), key=lambda x: -x[1])[:15]),
        'bbox': bbox,
        'segment_count': len(all_segs),
        'segments': all_segs,
    }


if __name__ == '__main__':
    path = sys.argv[1]
    res = analyze(path)
    if len(sys.argv) > 2:
        with open(sys.argv[2], 'w', encoding='utf-8') as f:
            json.dump(res, f, ensure_ascii=False)
        print('saved', sys.argv[2], 'segments', res['segment_count'])
    else:
        summ = {k: v for k, v in res.items() if k != 'segments'}
        print(json.dumps(summ, ensure_ascii=False, indent=2))
