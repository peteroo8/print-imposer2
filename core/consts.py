# -*- coding: utf-8 -*-
"""刀版线型常量。

单独成模块，只为打断一处循环依赖：
    core.validate 需要 LINE_CUT
    core.dieline   需要调 core.selfcheck（→ core.validate）
两者都从这里取常量，依赖就只剩单向（consts ← dieline / validate）。

历史调用方 `from core.dieline import LINE_CUT` 仍有效（dieline 里再导出）。
"""

LINE_CUT = 'cut'        # 刀线（实线）
LINE_CREASE = 'crease'  # 压痕线（虚线）
LINE_GLUE = 'glue'      # 糊口上胶区（点划线，非裁切）
