# -*- coding: utf-8 -*-
"""客户设计稿图案：把 PDF 页面渲染成位图，按刀版范围裁出来。

为什么不用 pypdf 自己画：pypdf 只解析内容流，不做栅格化，图像/渐变/透明度
都得自己实现——那是一条没有尽头的路。这里用 PDFium（Chrome 同款渲染内核，
pypdfium2 是它的 Python 封装）把整页画成位图，再按刀版 bbox 裁一块。

坐标约定与 core.ai_import 完全一致：原点在 MediaBox 左上，mm，y 向下。
导入时已经把 PDF 的 y 向上翻转过来了，所以图案和刀线天生同一个坐标系，
贴图时不需要再猜手性——这一点在 12-03 用 jasmine 五款内托实测过。

图案只在内存里，不落盘、不进交付包、不写入导出的刀版 PDF：客户稿是客户的，
我们只借用来看效果。
"""
import os
import sys

# pypdfium2 不在标准库里：优先使用当前环境，再查环境变量和项目内的 _vendor。
_EXTRA_HINTS = [
    (os.environ.get('PRINTWB_EXTRA') or '').strip(),
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '_vendor'),
]

MAX_PX = 6000          # 单边最大像素：再大只是吃内存，屏幕和 3D 都用不上


def _pdfium():
    """取 pypdfium2 模块；没装则返回 None（调用方据此降级，不影响刀线功能）。"""
    preferred = _EXTRA_HINTS[0]
    if preferred and os.path.isdir(preferred) and preferred not in sys.path:
        # 显式配置的运行库优先，避免命中系统里不完整的同名包。
        sys.path.insert(0, preferred)
    try:
        import pypdfium2
        return pypdfium2
    except Exception:
        pass
    for h in _EXTRA_HINTS:
        if h and os.path.isdir(h) and h not in sys.path:
            # 必须插到最前：site-packages 里可能残留一个缺 internal 子模块的
            # 半截 pypdfium2（12-03 这台机器上就有），append 会让它先被命中
            sys.path.insert(0, h)
            try:
                import pypdfium2
                return pypdfium2
            except Exception:
                continue
    return None


def available():
    return _pdfium() is not None


def why_unavailable():
    return ('缺少 PDF 渲染库 pypdfium2，只能导入刀线、看不到图案。\n'
            '请重新安装完整软件包；若在源码环境运行，请执行  python -m pip install pypdfium2。')


class Art(object):
    """一块客户图案：位图 + 它在刀版坐标里的位置。"""

    __slots__ = ('image', 'x', 'y', 'w', 'h', 'ppm', 'dpi', 'page', 'source')

    def __init__(self, image, x, y, w, h, ppm, dpi, page, source):
        self.image = image          # PIL.Image（RGB）
        self.x = x                  # 左上角 x（mm，与刀版同一坐标系）
        self.y = y                  # 左上角 y（mm）
        self.w = w                  # 宽（mm）
        self.h = h                  # 高（mm）
        self.ppm = ppm              # 像素 / 毫米
        self.dpi = dpi
        self.page = page
        self.source = source

    def __repr__(self):
        return '<Art %dx%d px  %.1f×%.1f mm @%.0fdpi>' % (
            self.image.width, self.image.height, self.w, self.h, self.dpi)

    def crop_px(self, x, y, w, h):
        """按刀版坐标(mm)再裁一块，给 3D 的单个面板用。"""
        x0 = int(round((x - self.x) * self.ppm))
        y0 = int(round((y - self.y) * self.ppm))
        x1 = int(round((x + w - self.x) * self.ppm))
        y1 = int(round((y + h - self.y) * self.ppm))
        x0 = max(0, min(x0, self.image.width))
        y0 = max(0, min(y0, self.image.height))
        x1 = max(x0, min(x1, self.image.width))
        y1 = max(y0, min(y1, self.image.height))
        return self.image.crop((x0, y0, x1, y1))

    def crop(self, x, y, w, h):
        """按 mm 再裁一块，返回新的 Art（位置同步换算）。

        参数化盒型 + 客户稿的组合要用它：整页图案按坐标铺着，刀版只占其中一块。
        """
        x0 = int(round((x - self.x) * self.ppm))
        y0 = int(round((y - self.y) * self.ppm))
        x1 = int(round((x + w - self.x) * self.ppm))
        y1 = int(round((y + h - self.y) * self.ppm))
        cx0 = max(0, min(x0, self.image.width))
        cy0 = max(0, min(y0, self.image.height))
        cx1 = max(cx0, min(x1, self.image.width))
        cy1 = max(cy0, min(y1, self.image.height))
        img = self.image.crop((cx0, cy0, cx1, cy1))
        # 用实际裁到的像素反算 mm 位置：边界外那块被夹住了，不能照抄请求值
        return Art(img, self.x + cx0 / self.ppm, self.y + cy0 / self.ppm,
                   img.width / self.ppm, img.height / self.ppm,
                   self.ppm, self.dpi, self.page, self.source)

    def moved(self, x, y):
        """换一个 mm 位置（图不变），用于把稿件左上角对齐到刀版左上角。"""
        return Art(self.image, x, y, self.w, self.h,
                   self.ppm, self.dpi, self.page, self.source)


def _render(path, page, dpi, max_px):
    """渲染一页 → (PIL 图, 页宽 mm, 页高 mm, 实际页码, 实际 dpi)。失败抛异常。"""
    pdfium = _pdfium()
    if pdfium is None:
        return None
    pdf = pdfium.PdfDocument(path)
    if len(pdf) == 0:
        return None
    idx = max(0, min(int(page), len(pdf) - 1))
    pg = pdf[idx]
    wpt, hpt = pg.get_size()
    page_w_mm, page_h_mm = wpt * 25.4 / 72.0, hpt * 25.4 / 72.0

    # 大页降 dpi：1417×442mm 的稿子 150dpi 就是 8000px 宽、65MB 内存，
    # 屏幕根本用不上，只会让拖动卡顿。
    dpi = max(36.0, min(float(dpi), max_px * 25.4 / max(page_w_mm, page_h_mm)))
    scale = dpi / 72.0
    img = pg.render(scale=scale).to_pil().convert('RGB')
    return img, page_w_mm, page_h_mm, idx, dpi


def page_sizes(path):
    """每页尺寸 [(宽 mm, 高 mm), ...]；读不出返回空列表。

    用 PDFium 而不是 pypdf 列页：AI 导出的 PDF 常有怪对象、加密或交叉引用
    损坏，pypdf 会整体抛异常（这正是「客户稿打不开」的常见成因之一），
    PDFium 是浏览器同款内核，宽容得多。
    """
    pdfium = _pdfium()
    if pdfium is None:
        return []
    try:
        pdf = pdfium.PdfDocument(path)
        out = []
        for i in range(len(pdf)):
            wpt, hpt = pdf[i].get_size()
            out.append((wpt * 25.4 / 72.0, hpt * 25.4 / 72.0))
        return out
    except Exception:
        return []


def page_size_mm(path, page=0):
    """页面尺寸(mm)；拿不到返回 None。用于在没有刀线时也能判断页面大小。"""
    pdfium = _pdfium()
    if pdfium is None:
        return None
    try:
        pdf = pdfium.PdfDocument(path)
        if len(pdf) == 0:
            return None
        wpt, hpt = pdf[max(0, min(page, len(pdf) - 1))].get_size()
        return (wpt * 25.4 / 72.0, hpt * 25.4 / 72.0)
    except Exception:
        return None


def render_page(path, page=0, dpi=150, max_px=MAX_PX):
    """整页图案（不裁）：没有刀线层的客户稿就靠它铺底图。

    返回 Art，左上角在 (0, 0)，尺寸就是纸张尺寸；同一坐标系下画刀线。
    """
    try:
        got = _render(path, page, dpi, max_px)
    except Exception:
        return None
    if not got:
        return None
    img, pw, ph, idx, dpi = got
    ppm = img.width / pw if pw else 1.0
    return Art(img, 0.0, 0.0, pw, ph, ppm, dpi, idx, path)


def render_art(path, box_mm, dpi=150, page=0, pad_mm=1.0, max_px=MAX_PX):
    """渲染客户 PDF 的指定页，裁出 box_mm=(x, y, w, h) 那一块图案。

    box_mm 用刀版坐标（mm，原点 MediaBox 左上，y 向下）。
    pad_mm 四周多留一点，避免裁切线正好压在图案边缘上出现半像素白边。
    返回 Art；库缺失或渲染失败返回 None。
    """
    try:
        got = _render(path, page, dpi, max_px)
    except Exception:
        return None
    if not got:
        return None
    img, page_w_mm, _page_h_mm, idx, dpi = got

    ppm = img.width / page_w_mm if page_w_mm else 1.0
    bx, by, bw, bh = box_mm
    px0 = (bx - pad_mm) * ppm
    py0 = (by - pad_mm) * ppm
    px1 = (bx + bw + pad_mm) * ppm
    py1 = (by + bh + pad_mm) * ppm
    # 超界的部分由 PIL 补白，不裁掉刀版——宁可多一块白，也不能少一角图案
    left, top = int(round(px0)), int(round(py0))
    crop = img.crop((left, top, int(round(px1)), int(round(py1))))
    return Art(crop, left / ppm, top / ppm,
               crop.width / ppm, crop.height / ppm, ppm, dpi, idx, path)


def art_for_dieline(dieline, dpi=150, page=None, pad_mm=1.0):
    """按 Dieline 的 bbox 取图案；没来源文件或没装渲染库返回 None。

    import_dieline 导入时已把坐标原点挪到 MediaBox 左上，而渲染图也从左上
    起算，两边天然对齐，所以这里不需要任何偏移补偿。

    没有线段时（只有底图的稿件）取整页：这时 bbox 是 (0,0,0,0)，按它裁只会得到空图。
    """
    if dieline is None:
        return None
    prm = getattr(dieline, 'params', None) or {}
    src = prm.get('source')
    if not src or not os.path.exists(src):
        return None
    pg = page if page is not None else (prm.get('page') or 0)
    if dieline.segments:
        x0, y0, w, h = dieline.bounds
        return render_art(src, (x0, y0, w, h), dpi=dpi, page=pg, pad_mm=pad_mm)
    return render_page(src, page=pg, dpi=dpi)

