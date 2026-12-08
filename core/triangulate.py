"""多边形三角化（耳切法）。

为什么不用「质心扇形」：扇形三角化只在**凸多边形**上保证铺满。纸盒的 L 形
面板（飞机盒顶盖、带缺口的防尘翼）是凹的，质心到各顶点的连线会跨过凹口，
结果多边形里有一块没有三角形覆盖 —— 贴图案时那块就露出底色，看着像缺了个
角。纯色测试图看不出来，带客户彩稿就很明显。

耳切法对简单多边形（凸、凹、L 形、带缺口）都能铺满，且不产生越界三角形。
返回的是**原始顶点索引**的三元组，贴图时直接拿它索引 UV，不需要重新对位。

退化情况（自交、重复点、共线）不强求：找不到耳朵就停止，剩下的用扇形补齐，
保证至少能画出东西而不是抛异常 —— 预览工具宁可画得糙，不能一崩了之。
"""

_EPS = 1e-9


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def signed_area(poly):
    """有向面积：正＝逆时针，负＝顺时针。"""
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s * 0.5


def _inside_tri(p, a, b, c):
    """点 p 是否在三角形 abc 内（含边界）。三角形按逆时针给。"""
    d1 = _cross(a, b, p)
    d2 = _cross(b, c, p)
    d3 = _cross(c, a, p)
    return d1 >= -_EPS and d2 >= -_EPS and d3 >= -_EPS


def triangulate(poly):
    """把简单多边形拆成三角形，返回 [(i, j, k), ...]（原始顶点索引）。"""
    n = len(poly)
    if n < 3:
        return []
    if n == 3:
        return [(0, 1, 2)]

    idx = list(range(n))
    if signed_area(poly) < 0:          # 统一成逆时针，凸判定才一致
        idx.reverse()

    out = []
    guard = 0
    limit = n * n + 8
    while len(idx) > 3 and guard < limit:
        guard += 1
        m = len(idx)
        clipped = False
        for i in range(m):
            ia, ib, ic = idx[(i - 1) % m], idx[i], idx[(i + 1) % m]
            a, b, c = poly[ia], poly[ib], poly[ic]
            if _cross(a, b, c) <= _EPS:        # 凹顶点或共线
                continue
            # 耳朵里不能夹着别的顶点，否则切出来会盖住凹口
            blocked = False
            for j in idx:
                if j in (ia, ib, ic):
                    continue
                if poly[j] == a or poly[j] == b or poly[j] == c:
                    continue
                if _inside_tri(poly[j], a, b, c):
                    blocked = True
                    break
            if blocked:
                continue
            out.append((ia, ib, ic))
            idx.pop(i)
            clipped = True
            break
        if not clipped:
            break                          # 自交/退化：别死循环

    # 剩下 3 个点（正常收尾）或实在切不动时兜底扇形
    if len(idx) == 3:
        out.append((idx[0], idx[1], idx[2]))
    elif len(idx) > 3:
        for i in range(1, len(idx) - 1):
            out.append((idx[0], idx[i], idx[i + 1]))
    return out
