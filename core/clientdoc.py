# -*- coding: utf-8 -*-
"""客户稿件：一份 PDF / AI / 图片 → 整页彩稿 + 可选刀线 + 一个能看的 3D。

模块边界
--------
客户稿是「别人的稿」，默认只借来看效果：图案不导出、不改刀线、不落盘。
状态集中在这里：一个文件 = 一页彩稿 + 可选一份刀线 + 一个 3D 模型。
独立客户稿页和制版页内的客户稿工作区复用同一组件；只有用户明确点
「应用到制版画板」时，识别出的刀线才进入制版编辑与导出流程。

坐标系
------
整页彩稿与刀线都在「页面左上角为原点、单位 mm、y 向下」的同一坐标系里
（刀线导入时已翻 y，见 core.ai_import）。所以叠图、贴 3D 都不需要补偿。

两份数据的分工
--------------
- `die`：客户稿里 dao / Die cut 专色层的真实刀线，用来叠在彩稿上看轮廓、
  也用来判断能不能按客户刀版真折。客户稿常只画外轮廓、零星几条压痕，
  面板之间的折线没画——`core.diecomplete` 按它自己已有的压痕位置补齐，
  补得起来就按彩稿自己的刀版折，图案 1:1 贴上去（3D 和彩稿对得上）。
- `kind/L/W/H`：补不出来时的兜底，套一个盒型库里的结构。库里的面板位置是按
  参数算的，和彩稿上真实的面板边界对不齐，所以它只在彩稿自己折不起来时用。
"""
import math
import os
import re

from PIL import Image

from core import pdfart
from core.ai_import import import_dieline, page_list
from core.dieline import box, Dieline, Seg, LINE_CREASE, KIND_NAMES
from core import die_extract, kindfit, diecomplete

MAX_PX = 6000
IMAGE_EXT = ('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff')
MIN_PAGE_MM = 1.0          # 小于 1mm 的页面当坏文件（1mm = 2.8pt，不可能有真稿这么小）
FIT_STRETCH = 'stretch'    # 图案铺满刀版（整张稿压进去，不变形也不裁）
FIT_COVER = 'cover'        # 等比铺满、多的裁掉（像印刷时的满版出血）
CLUSTER_TOL = 0.8          # 线段相连的判定容差（mm）
REGION_MIN_RATIO = 0.04    # 贴图块至少占整页 4%，再小就是标注/条码，不是一块设计
REGION_MAX_RATIO = 0.92    # 超过整页 92% 的多半是页面外框，不算「一块」


def _short(e, n=90):
    t = ' '.join(str(e).split())
    return t[:n] + ('…' if len(t) > n else '')


class ClientDoc(object):
    """一份客户稿的运行态。不做任何 UI，方便单测与离屏自检。"""

    def __init__(self):
        self.reset()

    # ── 状态 ────────────────────────────────────────
    def reset(self):
        self.path = ''
        self.name = ''
        self.pages = []          # [{index, w, h, has_die, spots, segments}]
        self.page = 0
        self.art = None          # 整页彩稿（core.pdfart.Art），不上不裁
        self.die = None          # 客户刀版（可能为 None：稿子里没刀线层）
        self.die_source = ''     # 'dao'（专色层）/ 'vector'（稿件里的描边）/ 'raster'（图案轮廓）
        self.spots = []
        self.notes = []          # 给用户看的说明（不抛异常，全部落在这里）
        self.problem = ''        # 打不开时的一句话
        self.is_image = False
        # 套盒型（客户稿没折线时的兜底）
        self.kind = None
        self.kind_forced = False  # 用户自己选的盒型：优先于「按彩稿自己的刀版折」
        self.L = self.W = self.H = 0.0
        self.rot90 = False       # 客户稿竖着排：贴图前把图案转 90°
        self.kind_auto = None    # 自动识别出来的那个候选（None = 手动选 / 没识别）
        self.fit = FIT_STRETCH
        self.region = None       # 贴到盒子上的那一块（页面 mm）；None = 整页
        self._fold_cache = None
        self._own_cache = None

    @property
    def loaded(self):
        return bool(self.art is not None or self.die is not None)

    @property
    def page_count(self):
        return len(self.pages)

    def page_info(self, i=None):
        if not self.pages:
            return {'index': 0, 'w': 0.0, 'h': 0.0, 'has_die': False,
                    'spots': [], 'segments': 0}
        i = self.page if i is None else max(0, min(int(i), len(self.pages) - 1))
        return self.pages[i]

    def page_label(self, i):
        p = self.page_info(i)
        if self.is_image:
            return '图片 · %d×%d px' % (self.art.image.width, self.art.image.height) \
                if self.art is not None else '图片'
        if i == self.page and self.die is not None:
            # 当前页可能刚从彩稿里认出刀线（专色层那套列表里还是不认识的）
            tail = '刀线 %d 段%s' % (len(self.die.segments),
                                   '（自动识别）' if self.die_source in ('vector', 'raster')
                                   else '')
        else:
            tail = '含刀线 %d 段' % p['segments'] if p['has_die'] else '无专色刀线层'
        return '第 %d/%d 页 · %g×%g mm · %s' % (p['index'] + 1, len(self.pages),
                                                p['w'], p['h'], tail)

    # ── 打开文件 ────────────────────────────────────
    def open(self, path):
        """打开 PDF / AI / 图片。返回 (ok, 一句人话)。

        图片只登记，图案等 UI 问完「实际印出来多宽」再 set_image()——像素没有
        物理尺寸，猜一个就等于把客户的稿子按错误比例铺开。

        换文件时保留「套哪个盒型」：那是用户的设置，不是文件的数据，每开一份稿
        都要重选一次盒子会让人烦。
        """
        kind, dims, fit = self.kind, (self.L, self.W, self.H), self.fit
        forced = self.kind_forced
        self.reset()
        if kind:
            self.use_kind(kind, *dims, forced=forced)
        self.fit = fit
        if not path or not os.path.exists(path):
            self.problem = '文件不存在或没有读权限：%s' % (path or '（空路径）')
            return False, self.problem
        self.path = path
        self.name = os.path.basename(path)
        ext = os.path.splitext(path)[1].lower()

        if ext in IMAGE_EXT:
            self.is_image = True
            self.pages = [{'index': 0, 'w': 0.0, 'h': 0.0, 'has_die': False,
                           'spots': [], 'segments': 0}]
            self.page = 0
            return True, '图片已选中，请填实际印刷宽度。'

        if not pdfart.available():
            self.problem = pdfart.why_unavailable()
            return False, self.problem

        sizes = pdfart.page_sizes(path)
        if not sizes:
            self.problem = ('这个文件读不出页面，打不开。\n\n'
                            '· Illustrator 文件请用「另存为 / 存储副本」存成 PDF（勾选保留编辑功能）；\n'
                            '· CDR、PSD 请在原软件里导出 PDF 或 PNG；\n'
                            '· 也可能是文件损坏、加了密码，或只是改了后缀名。')
            return False, self.problem

        # 刀线层信息交给 pypdf；它读不出来不影响看彩稿（这正是以前直接
        # 弹「打不开」的地方——一个解析库的毛病不该让人连图都看不到）
        try:
            info = page_list(path)
        except Exception as e:
            info = []
            self.notes.append('刀线信息读不出来（%s）。不要紧，先按整页彩稿看；'
                              '要刀线请让客户另存一份干净的 PDF。' % _short(e))
        self.pages = []
        for i, (w, h) in enumerate(sizes):
            d = info[i] if i < len(info) else {}
            self.pages.append({
                'index': i, 'w': round(w, 1), 'h': round(h, 1),
                'has_die': bool(d.get('has_die')),
                'spots': list(d.get('spots') or []),
                'segments': int(d.get('segments') or 0),
            })
        if any(p['w'] < MIN_PAGE_MM or p['h'] < MIN_PAGE_MM for p in self.pages):
            self.notes.append('有页面尺寸接近 0，可能是空页或损坏页，换一页看看。')

        # 默认停在第一张「有刀线」的页：客户稿常把封面放第 1 页、展开图放第 2 页
        first_die = next((p['index'] for p in self.pages if p['has_die']), 0)
        ok = self.set_page(first_die)
        if not ok:
            return False, self.problem or '这一页是空的，换一页试试。'
        return True, self.summary()

    def set_page(self, i):
        """切到第 i 页：重渲染彩稿、重取刀线。"""
        if self.is_image or not self.pages:
            return False
        i = max(0, min(int(i), len(self.pages) - 1))
        self.page = i
        self.notes = [n for n in self.notes if '读不出来' in n or '接近 0' in n]
        self.art = None
        self.die = None
        self.die_source = ''
        self._fold_cache = None
        self.spots = []
        self.problem = ''

        self.art = pdfart.render_page(self.path, page=i, dpi=150)
        if self.art is None:
            self.problem = ('第 %d 页渲染不出内容（空白页，或整页只有一个空的专色层）。'
                            % (i + 1))

        if self.page_info(i)['has_die'] or self.page_info(i)['spots']:
            try:
                self.die = import_dieline(self.path, page=i)
            except Exception as e:
                self.notes.append('这一页的刀线层解析失败（%s），只显示彩稿。' % _short(e))
                self.die = None
            if self.die is not None:
                self.die_source = 'dao'
        # 没有 dao / Die cut 专色层：从稿子本身找刀线。
        # 客户稿十有八九没有专色层，但很多设计师会把刀线当普通描边画在图案上，
        # 或者干脆只有满版色块——两条路都在 core.die_extract 里。
        if self.die is None and self.art is not None and not self.is_image:
            try:
                r = die_extract.extract(self.path, page=i, art=self.art)
            except Exception as e:
                r = {'ok': False, 'why': '自动识别出错：%s' % _short(e)}
            if r.get('ok'):
                self.die = r['die']
                self.die_source = r.get('source') or ''
                self.notes.extend(r.get('notes') or [])
            else:
                self.notes.append('这一页没有刀线，自动识别也没找到（%s）。'
                                  '可以只在左边套一个盒型看结构。' % (r.get('why') or ''))
        if self.die is not None:
            self.spots = list(self.die.params.get('die_spots') or [])
            self._check_page_box()
        self.region = self.auto_region()
        return self.loaded

    def _check_page_box(self):
        """页面裁切框和刀版 MediaBox 不一致时，图案会整体偏一点。

        PDFium 按 CropBox 渲染，pypdf 按 MediaBox 算坐标。两者不同（设计稿
        常见：画布比成品大一圈）时没人能替客户决定该信哪个，只能提示。
        """
        pm = (self.die.params or {}).get('page_mm')
        if not pm or self.art is None:
            return
        dw, dh = abs(pm[0] - self.art.w), abs(pm[1] - self.art.h)
        if dw > 1.0 or dh > 1.0:
            self.notes.append(
                '稿件裁切框 %g×%g mm 与刀版页面 %g×%g mm 差 %g/%g mm：'
                '图案可能整体偏一点，请对照右下展开图核对。'
                % (self.art.w, self.art.h, pm[0], pm[1], dw, dh))

    def set_image(self, path, width_mm, dpi_hint=300.0):
        """图片稿件：按用户给的实际宽度落尺寸（像素本身没有 mm）。"""
        if not path or width_mm <= 0:
            self.problem = '图片需要填一个大于 0 的实际宽度。'
            return False
        try:
            im = Image.open(path).convert('RGB')
        except Exception as e:
            self.problem = '这张图片读不出来：%s' % _short(e)
            return False
        kind, dims, fit = self.kind, (self.L, self.W, self.H), self.fit
        forced = self.kind_forced
        self.reset()
        if kind:
            self.use_kind(kind, *dims, forced=forced)
        self.fit = fit
        self.path = path
        self.name = os.path.basename(path)
        self.is_image = True
        if max(im.width, im.height) > pdfart.MAX_PX:
            k = pdfart.MAX_PX / float(max(im.width, im.height))
            im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))),
                           Image.LANCZOS)
        ppm = im.width / float(width_mm)
        h_mm = im.height / ppm
        self.art = pdfart.Art(im, 0.0, 0.0, width_mm, h_mm, ppm, ppm * 25.4, 0, path)
        self.pages = [{'index': 0, 'w': round(width_mm, 1), 'h': round(h_mm, 1),
                       'has_die': False, 'spots': [], 'segments': 0}]
        self.page = 0
        self.region = None
        self.notes.append('图片稿件：%d×%d px，按 %.0f mm 宽铺开（%.0f dpi 等效）'
                          % (im.width, im.height, width_mm, im.width / width_mm * 25.4))
        return True

    # ── 盒型兜底 ────────────────────────────────────
    def use_kind(self, kind, L, W, H, rot=False, auto=None, forced=False):
        """套一个盒型库结构（客户/老板看得懂的盒子），图案照旧来自客户稿。

        rot：客户稿是竖着排的，贴图前要把图案转 90°。
        auto：自动识别出来的候选（dict），只用来在界面上说明「凭什么套这个盒型」。
        forced：用户自己选的盒型。彩稿自己的刀版折得起来时默认还是按彩稿折，
                只有用户明确点了某个盒型才换成库里的结构。
        """
        try:
            L, W, H = float(L), float(W), float(H)
        except (TypeError, ValueError):
            return False
        if not kind or kind not in KIND_NAMES or min(L, W, H) <= 0:
            return False
        self.kind = kind
        self.kind_forced = bool(forced)
        self.L, self.W, self.H = L, W, H
        self.rot90 = bool(rot)
        self.kind_auto = auto
        return True

    def clear_kind(self):
        self.kind = None
        self.kind_forced = False
        self.L = self.W = self.H = 0.0
        self.rot90 = False
        self.kind_auto = None

    # ── 彩稿自己的刀版（缺的压痕按它自己的几何补上）──────
    def _completed(self):
        """(补完压痕的刀版, 补上去的那几段)。按刀版对象缓存。"""
        if self.die is None:
            return None, []
        cache = self._own_cache
        if cache is None or cache[0] is not self.die:
            try:
                segs, added = diecomplete.complete(self.die.segments)
            except Exception:
                segs, added = list(self.die.segments), []
            g = Dieline(name='客户刀版（已补压痕）' if added else '客户刀版',
                        kind='own', width=self.die.width, height=self.die.height,
                        segments=segs)
            cache = (self.die, g, added)
            self._own_cache = cache
        return cache[1], cache[2]

    def own_die(self):
        """客户自己的刀版 + 补出来的压痕，和彩稿同一套页面坐标。"""
        return self._completed()[0]

    def added_die(self):
        """补上去的那几段压痕（展开图里橙色那套）；没补过返回 None。"""
        added = self._completed()[1]
        if not added:
            return None
        return Dieline(name='补的压痕', kind='own', width=self.die.width,
                       height=self.die.height, segments=added)

    @property
    def own_fold(self):
        """3D 是不是按彩稿自己的刀版折的（用户硬选了盒型就不算）。"""
        return self.own_die() is not None and self.can_fold_die and not self.kind_forced

    def scope_segments(self):
        """识别盒型时实际用到的那几段刀线（框了「识别范围」就只算框里的）。"""
        if self.die is None or not self.die.segments:
            return []
        segs = self.die.segments
        if self.region is not None:
            x, y, w, h = self.region
            inside = [s for s in segs
                      if min(s.x1, s.x2) >= x - 1.0 and max(s.x1, s.x2) <= x + w + 1.0
                      and min(s.y1, s.y2) >= y - 1.0 and max(s.y1, s.y2) <= y + h + 1.0]
            if len(inside) >= 6:
                return inside
        return list(segs)

    def guess_kind(self, limit=5, kinds=None):
        """这份刀版最像库里的哪些盒型 → [{kind,name,L,W,H,score,rot,miss}]。

        只认「识别范围」里的线：一页排五款内托时，整页外框会把五款算成一只盒子。
        kinds 默认全库；界面只传能折出 3D 的那些。
        """
        segs = self.scope_segments()
        if not segs:
            return []
        crop = Dieline(name='识别范围', kind='crop', width=0, height=0, segments=segs)
        return kindfit.guess(crop, kinds=kinds, limit=limit)

    def apply_guess(self, cand):
        """把一个识别候选套上（尺寸、是否转 90° 都按识别结果）。"""
        if not cand:
            return False
        return self.use_kind(cand['kind'], cand['L'], cand['W'], cand['H'],
                             rot=cand.get('rot'), auto=cand)

    def reedetect_die(self):
        """重新从彩稿里找刀线（不换页，也不管刚才找到的是什么）。

        「客户稿里明明画着刀线，软件却说没有」是 12-08 报的问题：那些线不是专色，
        是普通描边，按专色名永远找不到。这条路径专门用来重试。
        """
        if self.art is None or not self.path or self.is_image:
            return False, '这一页没有可识别的彩稿'
        try:
            r = die_extract.extract(self.path, page=self.page, art=self.art)
        except Exception as e:
            return False, '识别出错：%s' % _short(e)
        if not r.get('ok'):
            return False, r.get('why') or '没找到刀线'
        self.die = r['die']
        self.die_source = r.get('source') or ''
        self._fold_cache = None
        self.notes = [x for x in self.notes
                      if not x.startswith(('刀线：', '压痕 ', '另有 ', '这一页没有刀线'))]
        self.notes.extend(r.get('notes') or [])
        self.region = self.auto_region()
        return True, '识别到 %d 段刀线（%s）' % (
            len(self.die.segments),
            '稿件里画好的描边' if self.die_source == 'vector' else '按图案外轮廓反推')

    # ── 贴图范围（把「哪一块设计」贴到盒子上）──────────
    def set_region(self, x, y, w, h):
        """手动指定贴到盒子上的那一块（页面 mm）。无效值当「整页」。"""
        if self.art is None or w is None or h is None:
            self.region = None
            return
        w, h = float(w), float(h)
        if w < 1.0 or h < 1.0:
            self.region = None
            return
        x = max(0.0, min(float(x), self.art.w - 1.0))
        y = max(0.0, min(float(y), self.art.h - 1.0))
        w = min(w, self.art.w - x)
        h = min(h, self.art.h - y)
        self.region = (x, y, w, h)

    def clear_region(self):
        self.region = None

    def region_label(self):
        if self.region is None:
            return '整页'
        return '%g×%g mm' % (self.region[2], self.region[3])

    def _seg_clusters(self):
        """刀线段按端点相连分组 → [(bbox, 段数)]，左到右排。

        一页排 5 款内托时（jasmine 实测），整页贴到盒子上，每块面板只能分到
        一点白边。这里先把「独立的一块块」找出来，好让用户/默认值只取其中一块。
        """
        if self.die is None or not self.die.segments:
            return []
        segs = self.die.segments
        par = list(range(len(segs)))

        def find(i):
            while par[i] != i:
                par[i] = par[par[i]]
                i = par[i]
            return i

        first = {}
        for i, s in enumerate(segs):
            for (x, y) in ((s.x1, s.y1), (s.x2, s.y2)):
                k = (round(x / CLUSTER_TOL), round(y / CLUSTER_TOL))
                j = first.get(k)
                if j is None:
                    first[k] = i
                else:
                    a, b = find(i), find(j)
                    if a != b:
                        par[a] = b
        groups = {}
        for i in range(len(segs)):
            groups.setdefault(find(i), []).append(i)
        out = []
        for idx in groups.values():
            xs = [v for i in idx for v in (segs[i].x1, segs[i].x2)]
            ys = [v for i in idx for v in (segs[i].y1, segs[i].y2)]
            out.append(((min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)), len(idx)))
        out.sort(key=lambda t: (t[0][0], t[0][1]))
        return out

    def _ink_bbox(self):
        """印了东西的范围（非白像素的外接框，页面 mm）。

        稿子常把成品放在一张大画布中间，四周留一大圈白；整页贴到盒子上就等于
        把图案缩得很小。按「有墨的范围」裁，图案才能占满盒子。
        """
        if self.art is None:
            return None
        im = self.art.image
        try:
            small = im.copy()
            small.thumbnail((600, 600))
            gray = small.convert('L').point(lambda v: 255 if v < 238 else 0)
            box = gray.getbbox()
        except Exception:
            return None
        if not box:
            return None
        k = self.art.w / float(small.width)
        x, y = box[0] * k, box[1] * k
        w, h = (box[2] - box[0]) * k, (box[3] - box[1]) * k
        if w <= 0 or h <= 0:
            return None
        return (x, y, w, h)

    def auto_region(self):
        """猜「哪一块是一份设计」：够大、又不是整页外框，取面积最大的那块。

        猜不准也没关系——页面上可以手动框选，这里只求多款拼版时别一上来就
        把五款全糊到一个盒子上。
        """
        if self.art is None:
            return None
        page_area = self.art.w * self.art.h
        if page_area <= 0:
            return None
        best, best_area = None, 0.0
        for (x, y, w, h), _n in self._seg_clusters():
            if w <= 0 or h <= 0:
                continue
            ratio = (w * h) / page_area
            if ratio < REGION_MIN_RATIO or ratio > REGION_MAX_RATIO:
                continue
            if w * h > best_area:
                best, best_area = (x, y, w, h), w * h
        if best is None:
            # 拼版稿里找不到「一块」时，退回「有墨的范围」：画布留白很大时特别有用
            ink = self._ink_bbox()
            if ink is not None:
                iw, ih = ink[2], ink[3]
                if iw * ih < page_area * 0.97:
                    best = ink
        if best is None:
            return None
        # 外扩 2mm：刀线压在图案边上，裁太紧会切掉图案的出血
        pad = 2.0
        x, y, w, h = best
        x, y = max(0.0, x - pad), max(0.0, y - pad)
        w = min(self.art.w - x, w + 2 * pad)
        h = min(self.art.h - y, h + 2 * pad)
        return (round(x, 1), round(y, 1), round(w, 1), round(h, 1))

    # ── 3D ─────────────────────────────────────────
    @property
    def die_creases(self):
        if self.die is None:
            return 0
        return sum(1 for s in self.die.segments if s.kind == LINE_CREASE)

    def fold_probe(self):
        """这份刀版能不能真折。返回 dict(ok, why, panels, parts, added)。

        「有压痕」不等于「折得起来」：压痕可能没接在刀线上、可能只覆盖一角。
        真正的判据是切成面板之后——面板够多、纸件够少、纸面几乎全用上。
        2026-12-08 的「桃酥」稿（只有外轮廓 + 2 条锁底斜线）就是这样：压痕有 15 段，
        但切出 4 张纸、只有 2 个铰链，折起来是一堆平板，不是盒子。

        探的是「补完压痕之后」的刀版（见 core.diecomplete）：客户稿没画面板之间
        的折线是常态，补上之后才折得起来。
        """
        g = self.own_die()
        cache = self._fold_cache
        if cache is not None and cache[0] is g:
            return cache[1]
        from core import fold3d
        res = {'ok': False, 'why': '', 'panels': 0, 'parts': 0,
               'added': len(self._completed()[1])}
        if g is None:
            res['why'] = '没有刀线'
        elif sum(1 for s in g.segments if s.kind == LINE_CREASE) < 3:
            res['why'] = '刀线里没有压痕线（只有外轮廓），折不起来'
        else:
            try:
                pan = fold3d.build_panels(g.segments)
                comps = fold3d.components(pan)
                total = sum(pan.area) or 1.0
                kept = sum(pan.area[i] for grp in comps for i in grp)
                res.update(panels=len(pan), parts=len(comps))
                if len(pan) < 5:
                    res['why'] = '压痕没把刀版切成面板（只切出 %d 块）' % len(pan)
                elif len(comps) > 2:
                    res['why'] = ('压痕不连贯，切成了 %d 张独立的纸（不是一只盒子）'
                                  % len(comps))
                elif kept / total < 0.90:
                    res['why'] = '有 %.0f%% 的纸面归不到任何面板' % (100 * (1 - kept / total))
                elif max(pan.area) / total > 0.75:
                    res['why'] = '一半以上的纸面连成一大块，折起来是张平板'
                else:
                    res['ok'] = True
            except Exception as e:
                res['why'] = '切面板出错：%s' % e
        self._fold_cache = (g, res)
        return res

    @property
    def can_fold_die(self):
        """客户刀版能不能真折（见 fold_probe：不看压痕条数，看切出来的面板）。"""
        return self.fold_probe()['ok']

    def art_fit(self, die):
        """图案和刀版对不对得上。返回 (ok, 差多少个百分点, 说明)。

        「整页图案压进刀版」只有在两者是同一套展开图时才成立。客户稿 947×418mm
        被压进飞机盒 366×335mm 的刀版时，横向压到 39%，每个面都取到别人的图案——
        用户看到的就是「图错了」。这里算一下长宽比差多少，差太多就别硬贴。
        """
        if die is None or self.art is None:
            return False, 0.0, ''
        if die is self.own_die() or die is self.die:
            return True, 0.0, ''        # 客户自己的刀版：本来就是同一套坐标
        x, y, w, h = die.bounds
        if w <= 1 or h <= 1:
            return False, 0.0, ''
        src = self.region if self.region is not None else (self.art.x, self.art.y,
                                                           self.art.w, self.art.h)
        aw, ah = float(src[2]), float(src[3])
        if aw <= 1 or ah <= 1:
            return False, 0.0, ''
        ra, rd = aw / ah, w / h
        if self.rot90:
            # 客户稿竖着排：刀版的长边对着图案的短边，比的时候要反过来
            rd = h / w
        diff = abs(math.log(ra / rd)) if ra > 0 and rd > 0 else 9.0
        pct = (math.exp(diff) - 1.0) * 100.0
        ok = pct <= 12.0
        why = ''
        if not ok:
            why = ('图案 %.0f×%.0fmm（%0.2f:1）和这个盒型刀版 %.0f×%.0fmm（%0.2f:1）'
                   '不是同一套展开图，硬贴会各面对不上' % (aw, ah, ra, w, h, rd))
        return ok, pct, why

    def die_for_view(self):
        """3D 用哪份几何：彩稿自己的刀版折得起来就用它（图案 1:1，不会串面）；
        折不起来、或用户硬点了某个盒型，才用盒型库的结构。"""
        if self.own_fold:
            return self.own_die()
        if self.kind:
            return box(self.kind, self.L, self.W, self.H)
        return None

    def struct_die(self):
        """展开图上「软件补的线」，和彩稿同一套坐标。

        彩稿自己的刀版折得起来时 = 补的那几条压痕（橙色）；否则按当前盒型补一份
        完整刀版，外框对外框，竖排就转 90°（与 kindfit 识别时用的是同一个变换）。
        没套盒型、也没补过线时返回 None。
        """
        if self.own_fold:
            return self.added_die()
        segs = self.scope_segments()
        if not self.kind or len(segs) < 6:
            return None
        xs = [v for s in segs for v in (s.x1, s.x2)]
        ys = [v for s in segs for v in (s.y1, s.y2)]
        cx, cy = min(xs), min(ys)
        cw, ch = max(xs) - cx, max(ys) - cy
        if cw <= 1.0 or ch <= 1.0:
            return None
        g = box(self.kind, self.L, self.W, self.H)
        gx, gy, gw, gh = g.bounds
        if gw <= 1.0 or gh <= 1.0:
            return None
        rot = self.rot90
        out = []
        for s in g.segments:
            u1, v1 = (s.x1 - gx) / gw, (s.y1 - gy) / gh
            u2, v2 = (s.x2 - gx) / gw, (s.y2 - gy) / gh
            if rot:
                u1, v1, u2, v2 = v1, 1.0 - u1, v2, 1.0 - u2
            out.append(Seg(cx + u1 * cw, cy + v1 * ch, cx + u2 * cw, cy + v2 * ch,
                           kind=s.kind))
        return Dieline(name='补的刀版 · %s' % KIND_NAMES.get(self.kind, self.kind),
                       kind=self.kind, width=cw, height=ch, segments=out)

    def art_for(self, die):
        """给 die 配一块图案。

        客户自己的刀版（补完压痕的那份 / 原件）：直接用整页稿——两者坐标本来就是
        一套，不用裁也不用缩放，每个面取到的都是它自己那一块图案。
        套盒型：先把「识别范围」（默认自动猜的一块，可以手动框）裁出来，再缩到
        刀版范围——拉伸还是等比裁切看 fit。
        """
        if die is None or self.art is None:
            return None
        if die is self.own_die() or die is self.die:
            return self.art
        if not self.kind:
            return self.art
        x, y, w, h = die.bounds
        if w <= 0.5 or h <= 0.5:
            return None
        src = self.art.crop(*self.region) if self.region is not None else self.art
        ppm = min(src.ppm, pdfart.MAX_PX / float(max(w, h)))
        im = src.image
        if self.rot90:
            # 识别时按「生成刀版 (u,v) ← 图案 (v, 1-u)」比对的，这里是它的逆变换
            im = im.transpose(Image.ROTATE_270)
        tw, th = max(1, int(round(w * ppm))), max(1, int(round(h * ppm)))
        try:
            if self.fit == FIT_COVER:
                # 等比放大到盖住刀版范围，再从中心裁掉多余
                k = max(tw / float(im.width), th / float(im.height))
                mid = im.resize((max(1, int(round(im.width * k))),
                                 max(1, int(round(im.height * k)))), Image.LANCZOS)
                left = max(0, (mid.width - tw) // 2)
                top = max(0, (mid.height - th) // 2)
                img = mid.crop((left, top, left + tw, top + th))
            else:
                img = im.resize((tw, th), Image.LANCZOS)
        except Exception:
            return None
        return pdfart.Art(img, x, y, w, h, img.width / float(w),
                          img.width / float(w) * 25.4, self.art.page, self.art.source)

    # ── 说明文字 ────────────────────────────────────
    def summary(self):
        """一行状态 + 若干条说明，给页面上的信息区直接用。"""
        if not self.loaded and not self.pages:
            return self.problem or '还没有打开稿件。'
        p = self.page_info()
        bits = [self.name or '（未命名）']
        if not self.is_image:
            bits.append('第 %d/%d 页' % (p['index'] + 1, max(1, len(self.pages))))
        if self.art is not None:
            bits.append('彩稿 %d×%d px · %.0f dpi'
                        % (self.art.image.width, self.art.image.height, self.art.dpi))
        if self.die is not None:
            bits.append('刀线 %d 段' % len(self.die.segments))
            if self.die_source in ('vector', 'raster'):
                bits.append('自动识别')
            if self.die_creases:
                bits.append('压痕 %d 条' % self.die_creases)
            n_add = len(self._completed()[1])
            if n_add:
                bits.append('软件补压痕 %d 段' % n_add)
        elif not self.is_image:
            bits.append('没有刀线')
        return '　·　'.join(bits)

    def hints(self):
        """「为什么 3D 长这样」的说明，避免用户以为软件画错了。"""
        out = list(self.notes)
        # 客户刀版的几何异常要最先说：这种稿子直接拿去割，割样机会走错路径。
        # 但语气不能像制版页那样喊「必须修正」——这是客户的文件，用户改不了，
        # 而且真实稿件里 0.2mm 级的路径对不齐很常见，刀模厂通常会顺手修。
        n_bad = 0
        for it in (getattr(self.die, 'issues', None) or []) if self.die is not None else []:
            if it.get('level') != 'error':
                continue
            m = re.search(r'(\d+)\s*处', it.get('msg', ''))
            n_bad += int(m.group(1)) if m else 1
        if n_bad:
            out.insert(0, '客户刀版有 %d 处刀线交叉（含细微对不齐），交刀模厂前核对。' % n_bad)
        if self.own_fold:
            added = self._completed()[1]
            out.append('3D 按彩稿自己的刀版折：'
                       + ('客户稿没画面板之间的折线，按它已有压痕的位置补了 %d 段'
                          '（展开图里橙色那几段）；' % len(added) if added else '')
                       + '图案按原坐标 1:1 贴在各个面上。')
        elif self.kind:
            if self.kind_auto:
                out.append('盒型是自动识别出来的：%s %g×%g×%g mm（相似度 %.2f%s）。'
                           '盒子结构按这个盒型算，图案取自客户稿。'
                           % (KIND_NAMES.get(self.kind, self.kind), self.L, self.W,
                              self.H, self.kind_auto.get('score', 0.0),
                              '，客户稿竖排已转 90°' if self.rot90 else ''))
            else:
                out.append('3D 用的是盒型库里的「%s」%g×%g×%g mm，图案取自客户稿——'
                           '盒子结构按这个盒型算，不是客户刀版折出来的。'
                           % (KIND_NAMES.get(self.kind, self.kind), self.L, self.W, self.H))
            if self.die is not None and not self.can_fold_die:
                out.append('客户刀版里没有完整的压痕线（%s），原样折不起来，'
                           '所以用盒型代替结构。' % (self.fold_probe().get('why') or ''))
        elif self.die is not None and not self.can_fold_die:
            out.append('这份刀版折不起来：%s。3D 现在显示的是平摊图（图案与刀版 1:1），'
                       '想看立体请在左边套一个盒型。'
                       % (self.fold_probe().get('why') or '压痕不全'))
        elif self.die is None and not self.is_image:
            out.append('这一页没有刀线，自动识别也没找到：下面是整页彩稿，'
                       '3D 请在左边选一个盒型。')
        return out
