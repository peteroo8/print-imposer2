# -*- coding: utf-8 -*-
"""客户稿件：一份 PDF / AI / 图片 → 整页彩稿 + 可选刀线 + 一个能看的 3D。

为什么单独一个模块，而不是塞进制版页
--------------------------------------
客户稿是「别人的稿」，我们只借来看效果：图案不导出、不改刀线、不落盘。
之前它长在制版页里，入口一多就互相打架——加载一张没有刀线层的稿子，要先问
「垫在刀版下还是换底图」，问完再裁、再铺满，每一步都可能只显示其中一块。
现在状态集中在这里：一个文件 = 一页彩稿 + 可选一份刀线 + 一个 3D 模型，
页面只做四件事：打开 / 选页 / 套盒型 / 看。

坐标系
------
整页彩稿与刀线都在「页面左上角为原点、单位 mm、y 向下」的同一坐标系里
（刀线导入时已翻 y，见 core.ai_import）。所以叠图、贴 3D 都不需要补偿。

两份数据的分工
--------------
- `die`：客户稿里 dao / Die cut 专色层的真实刀线，用来叠在彩稿上看轮廓、
  也用来判断能不能按客户刀版真折（多数客户稿只画外轮廓，没有一条压痕）。
- `kind/L/W/H`：套一个盒型库里的结构。客户的稿子没有折线时，只能靠它给
  一个几何正确的盒子，把图案贴上去看效果——这是 3D 能出图的兜底。
"""
import os
import re

from PIL import Image

from core import pdfart
from core.ai_import import import_dieline, page_list
from core.dieline import box, LINE_CREASE, KIND_NAMES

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
        self.spots = []
        self.notes = []          # 给用户看的说明（不抛异常，全部落在这里）
        self.problem = ''        # 打不开时的一句话
        self.is_image = False
        # 套盒型（客户稿没折线时的兜底）
        self.kind = None
        self.L = self.W = self.H = 0.0
        self.fit = FIT_STRETCH
        self.region = None       # 贴到盒子上的那一块（页面 mm）；None = 整页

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
        tail = '含刀线 %d 段' % p['segments'] if p['has_die'] else '无刀线层'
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
        self.reset()
        if kind:
            self.use_kind(kind, *dims)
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
        self.reset()
        if kind:
            self.use_kind(kind, *dims)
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
    def use_kind(self, kind, L, W, H):
        """套一个盒型库结构（客户/老板看得懂的盒子），图案照旧来自客户稿。"""
        try:
            L, W, H = float(L), float(W), float(H)
        except (TypeError, ValueError):
            return False
        if not kind or kind not in KIND_NAMES or min(L, W, H) <= 0:
            return False
        self.kind = kind
        self.L, self.W, self.H = L, W, H
        return True

    def clear_kind(self):
        self.kind = None
        self.L = self.W = self.H = 0.0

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

    @property
    def can_fold_die(self):
        """客户刀版能不能真折：至少要有一条压痕。

        实测客户稿（海绵擦 / LIKA / jasmine / 水清医疗）的 dao 层全是纯外轮廓，
        一条压痕都没有——不是我们解析漏了，是原稿就没画。所以这里不装作能折，
        折不了就走「套盒型」。
        """
        return self.die_creases >= 3

    def die_for_view(self):
        """3D 用哪份几何：套了盒型就用盒型，否则用客户刀版（可折时）。"""
        if self.kind:
            g = box(self.kind, self.L, self.W, self.H)
            return g
        if self.die is not None and self.can_fold_die:
            return self.die
        return None

    def art_for(self, die):
        """给 die 配一块图案。

        客户刀版：直接用整页稿（两者坐标本来就是一套，不用裁也不用缩放）。
        套盒型：先把「贴图范围」（默认自动猜的一块，可以手动框）裁出来，再缩到
        刀版范围——拉伸还是等比裁切看 fit。
        """
        if die is None or self.art is None:
            return None
        if not self.kind:
            return self.art
        x, y, w, h = die.bounds
        if w <= 0.5 or h <= 0.5:
            return None
        src = self.art.crop(*self.region) if self.region is not None else self.art
        ppm = min(src.ppm, pdfart.MAX_PX / float(max(w, h)))
        im = src.image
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
            if self.die_creases:
                bits.append('压痕 %d 条' % self.die_creases)
        elif not self.is_image:
            bits.append('没有刀线层')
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
        if self.kind:
            out.append('3D 用的是盒型库里的「%s」%g×%g×%g mm，图案取自客户稿——'
                       '盒子结构按这个盒型算，不是客户刀版折出来的。'
                       % (KIND_NAMES.get(self.kind, self.kind), self.L, self.W, self.H))
            if self.die is not None and not self.can_fold_die:
                out.append('客户刀版里没有压痕线（只有外轮廓），原样折不起来，'
                           '所以用盒型代替结构、图案照客户稿贴。')
        elif self.die is not None and not self.can_fold_die:
            out.append('客户的刀版只有外轮廓、没有压痕线，3D 折不起来。'
                       '想从任意角度看，就在左边套一个盒型（尺寸可改）。')
        elif self.die is None and not self.is_image:
            out.append('这一页没有刀线层：下面是整页彩稿，3D 请在左边选一个盒型。')
        return out
