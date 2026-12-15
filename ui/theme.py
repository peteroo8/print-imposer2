# -*- coding: utf-8 -*-
"""拼版设计工坊主题：集中定义配色、全局 QSS 与通用构件。

布局语言：
- 墨蓝色工作流导航 + 雾灰画布 + 青绿生产强调色。
- 白色内容卡片、轻边界和充足留白，突出客户稿与拼版工作区。
- 控件层级优先展示常用操作，详细参数在需要时展开。

两条硬约束（之前用户明确要求，改动不得回退）：
- 页面内控件保持紧凑（按钮 ≤18px、输入框小号）。
- 输入框、表单标签、分组框标题文字居中（见 center_combos / center_forms）。
"""
from PySide6.QtWidgets import (
    QWidget, QFrame, QLabel, QPushButton, QComboBox, QStyledItemDelegate,
    QHBoxLayout, QVBoxLayout, QSizePolicy, QFormLayout, QGroupBox, QApplication,
)
from PySide6.QtCore import Qt, QSize

from ui.icons import pixmap as _icon_pixmap
from ui.icons import icon as _icon

# ── 配色 ──────────────────────────────────────
BG = '#f3f6f8'          # 画布底色
SURFACE = '#ffffff'     # 卡片 / 导航 / 顶栏
NAV_BG = '#142638'
BORDER = '#e1e8ed'      # 细边框
BORDER_SOFT = '#eef2f5'
TEXT = '#1c2f3e'        # 主文字
TEXT_SUB = '#738391'    # 次要文字
NAV_TEXT = '#a9bac7'    # 导航未选中文字
NAV_HOVER = '#20384d'   # 导航悬停底
ACCENT = '#078b83'      # 青绿色：生产与确认操作
ACCENT_DARK = '#06766f'
ACCENT_SOFT = '#e3f4f1'
GREEN = '#00b42a'
GREEN_SOFT = '#e8ffea'
AMBER = '#ff9a2e'
AMBER_SOFT = '#fff7e8'
RED = '#f53f3f'         # 硬错误 / 不能直接投产
RED_SOFT = '#ffece8'
BLUE = '#165dff'
BLUE_SOFT = '#e8f3ff'
VIOLET = '#722ed1'
VIOLET_SOFT = '#f5edff'
PURPLE_SOFT = VIOLET_SOFT   # 兼容旧名

# 统计卡 / 入口卡的四种色调；'purple' 'amber' 是旧调用名，保留兼容
TONES = {
    'accent': (ACCENT, ACCENT_SOFT),
    'green': (GREEN, GREEN_SOFT),
    'blue': (BLUE, BLUE_SOFT),
    'violet': (VIOLET, VIOLET_SOFT),
    'purple': (VIOLET, VIOLET_SOFT),
    'amber': (AMBER, AMBER_SOFT),
}
QSS_SENTINEL = '#1357bd'      # 主题里绝不出现的颜色，仅用于样式表自检（见 GLOBAL_QSS 末尾）


def is_orange(hex_color):
    """判断是否为橙色（红高、绿中、蓝低）。供回归测试确认主色没有被改回紫色。"""
    h = (hex_color or '').lstrip('#')
    if len(h) != 6:
        return False
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r >= 230 and 70 <= g <= 170 and b <= 60


def apply(app):
    """全局套用主题。画布与控件统一浅色，避免系统深色主题造成文字不清。"""
    app.setStyle('Fusion')
    app.setStyleSheet(GLOBAL_QSS)


class _CenterDelegate(QStyledItemDelegate):
    """让不可编辑 QComboBox 的当前文字与下拉项水平居中。"""

    def paint(self, painter, option, index):
        option.displayAlignment = Qt.AlignHCenter | Qt.AlignVCenter
        super().paint(painter, option, index)


def center_combos(root):
    """对 root 下所有下拉框统一启用居中文字（只改显示，不改选择行为）。"""
    delegate = _CenterDelegate(root)
    for combo in root.findChildren(QComboBox):
        combo.setItemDelegate(delegate)


def center_forms(root):
    """全局统一：表单标签、分组框标题水平居中。"""
    for form in root.findChildren(QFormLayout):
        form.setLabelAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
    for grp in root.findChildren(QGroupBox):
        grp.setAlignment(Qt.AlignHCenter)


GLOBAL_QSS = f"""
* {{ font-family: 'Microsoft YaHei', 'Segoe UI', sans-serif; }}
QWidget {{ background: {BG}; color: {TEXT}; font-size: 13px; }}
QMainWindow, QDialog {{ background: {BG}; }}

/* 文字类控件不铺底色：否则白卡片里的每个标签都是一块灰 */
QLabel, QCheckBox, QRadioButton {{ background: transparent; }}

/* ── 主导航 ── */
#SideBar {{ background: {NAV_BG}; border-right: none; }}
#StageBar {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#StageBar QPushButton[Nav="true"] {{
    background: transparent; border: none; border-radius: 7px;
    padding: 0 15px; text-align: center; color: {TEXT_SUB};
    min-height: 34px; font-size: 13px; font-weight: 500;
}}
#StageBar QPushButton[Nav="true"]:hover {{ background: #f3f7f9; color: {TEXT}; }}
#StageBar QPushButton[Nav="true"]:checked {{
    background: {ACCENT_SOFT}; color: {ACCENT_DARK}; font-weight: 700;
}}
#BrandName {{ color: {TEXT}; font-size: 16px; font-weight: 700; }}
#BrandSub {{ color: {TEXT_SUB}; font-size: 9px; letter-spacing: 1px; }}
#NavSection {{ color: {TEXT_SUB}; font-size: 11px; padding-left: 6px; }}
#NavUserName {{ color: {TEXT}; font-size: 12px; font-weight: 600; }}
#NavUserSub {{ color: {TEXT_SUB}; font-size: 10px; }}
QPushButton[Nav="true"] {{
    background: transparent; border: none; border-radius: 8px;
    padding: 0px 10px; text-align: left; color: {NAV_TEXT}; font-size: 13px;
    min-height: 30px; font-weight: 400;
}}
QPushButton[Nav="true"]:hover {{ color: white; }}
QPushButton[Nav="true"]:checked {{ color: #8ce1ce; font-weight: 600; }}

/* ── 顶栏 ── */
#TopBar {{ background: {SURFACE}; border-bottom: none; }}
#TopBar QLabel {{ background: transparent; }}
QPushButton[Link="true"] {{ background: transparent; border: none; padding: 0px 4px; color: {TEXT_SUB}; font-size: 13px; }}
QPushButton[Link="true"]:hover {{ color: {ACCENT}; }}
QPushButton[Ghost="true"] {{ background: transparent; border: none; padding: 0px; }}
QPushButton[Ghost="true"]:hover {{ background: #f2f3f5; border-radius: 6px; }}
#CrumbCur {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
#CrumbSep {{ color: #c9cdd4; }}
#TopDate {{ color: {TEXT_SUB}; font-size: 12px; }}
/* 注意：qproperty-alignment 的值里不能写 "AlignLeft|AlignVCenter" 这种带竖线的组合，
   Qt 解析器会从那一行起静默丢弃后面的全部规则（不报错）。水平方向默认左对齐，只写垂直居中即可。 */
QLineEdit[Search="true"] {{
    background: #f2f3f5; border: 1px solid #f2f3f5; border-radius: 15px;
    padding: 1px 10px 1px 4px; min-height: 18px; max-height: 24px;
    qproperty-alignment: AlignVCenter; color: {TEXT};
}}
QLineEdit[Search="true"]:focus {{ background: {SURFACE}; border-color: {ACCENT}; }}
QLabel[Chip="ok"] {{ background: {GREEN_SOFT}; color: {GREEN}; border-radius: 10px; padding: 2px 10px; font-size: 11px; }}
QLabel[Chip="off"] {{ background: #f2f3f5; color: {TEXT_SUB}; border-radius: 10px; padding: 2px 10px; font-size: 11px; }}

/* ── 底部状态栏 ── */
#StatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; }}
#StatusBar QLabel {{ background: transparent; }}
QLabel#StatusDot {{ background: {GREEN}; border-radius: 3px; }}
#StatusLabel {{ color: {TEXT_SUB}; font-size: 12px; }}
#StatusRight {{ color: {TEXT_SUB}; font-size: 11px; }}

/* ── 页头：一行式紧凑条 ── */
#PageHeader {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; }}
#PageHeader QLabel {{ background: transparent; }}
#PageHeaderBar {{ background: {ACCENT}; border: none; border-radius: 1px; }}
#PageTitle {{ color: {TEXT}; font-size: 14px; font-weight: 700; }}
#PageSubtitle {{ color: {TEXT_SUB}; font-size: 12px; }}
#SectionTitle {{ color: {TEXT}; font-size: 14px; font-weight: 700; }}

/* ── 卡片：白底、细边框、圆角 ── */
QFrame[Card="true"] {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px;
}}
QFrame[Card="true"] QLabel {{ background: transparent; }}
QFrame[KpiCell="true"] {{ background: transparent; border: none; border-radius: 8px; }}
QFrame[KpiCell="true"]:hover {{ background: #f0faf7; }}
QFrame[EntryCard="true"] {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px;
}}
QFrame[EntryCard="true"]:hover {{ border: 1px solid {ACCENT}; background: #f0faf7; }}
QFrame[EntryCard="true"] QLabel {{ background: transparent; }}
QFrame[QuickRow="true"] {{ background: transparent; border: none; border-radius: 6px; }}
QFrame[QuickRow="true"]:hover {{ background: {ACCENT_SOFT}; }}
QFrame[QuickRow="true"] QLabel {{ background: transparent; }}
QPushButton[Pill="true"] {{
    background: #f7f8fa; border: 1px solid {BORDER}; border-radius: 11px;
    padding: 1px 6px; min-height: 16px; color: {NAV_TEXT};
}}
QPushButton[Pill="true"]:hover {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; color: {ACCENT}; }}
QFrame#VLine {{ background: #eceef1; border: none; }}
#ProjectHero {{ background: #173b52; border: none; border-radius: 16px; }}
#ProjectHero QLabel {{ background: transparent; }}
#HeroEyebrow {{ color: #8ce1ce; font-size: 10px; font-weight: 700; letter-spacing: 1px; }}
#HeroTitle {{ color: white; font-size: 25px; font-weight: 700; }}
#HeroSubtitle {{ color: #d3e3ed; font-size: 13px; }}
#WorkflowSection {{ color: {TEXT}; font-size: 17px; font-weight: 700; }}
QFrame#WorkflowCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 13px; }}
QFrame#WorkflowCard QLabel {{ background: transparent; }}
#WorkflowTitle {{ color: {TEXT}; font-size: 16px; font-weight: 700; }}
#WorkflowSubtitle {{ color: {TEXT_SUB}; font-size: 12px; }}
#WorkflowFooter {{ color: {TEXT_SUB}; font-size: 12px; }}
#InputCaption {{ color: {TEXT_SUB}; font-size: 11px; }}
QLabel#StepNum {{ background: {ACCENT_SOFT}; color: {ACCENT}; border-radius: 11px; font-size: 12px; font-weight: 700; }}
QFrame#ArtworkDropHint {{ background: #effaf7; border: 2px dashed #48b99f; border-radius: 10px; }}
QFrame#ArtworkDropHint[DropActive="true"] {{ background: #dcf6ee; border-color: #087f69; }}
QFrame#ArtworkDropHint QLabel {{ background: transparent; }}
#ArtworkDropTitle {{ color: #0c725f; font-size: 14px; font-weight: 700; }}
#ArtworkDropFormat {{ color: {TEXT_SUB}; font-size: 10px; }}
QFrame#FileDropOverlay {{ background: rgba(20, 47, 63, 205); border: 3px dashed #35c4a1; border-radius: 18px; }}
#FileDropTitle {{ color: white; font-size: 25px; font-weight: 700; background: transparent; }}
#FileDropSubtitle {{ color: #ccebe4; font-size: 14px; background: transparent; }}
#Greeting {{ color: {TEXT}; font-size: 18px; font-weight: 700; }}
#GreetingSub {{ color: {TEXT_SUB}; font-size: 12px; }}
#CardTitle {{ color: {TEXT}; font-size: 14px; font-weight: 700; }}
#CardDesc {{ color: {TEXT_SUB}; font-size: 11px; }}
#QuickText {{ color: {TEXT}; font-size: 12px; }}
#StepTitle {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
#StepSub {{ color: {TEXT_SUB}; font-size: 11px; }}

QGroupBox {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 9px;
    margin-top: 7px; padding: 6px 9px 6px 9px; font-weight: 600;
}}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top center; padding: 0 3px; color: {TEXT}; }}

/* 统计卡片内部文字 */
#StatLabel {{ color: {TEXT_SUB}; font-size: 11px; }}
#StatValue {{ color: {TEXT}; font-size: 20px; font-weight: 700; }}
#StatNote {{ color: {TEXT_SUB}; font-size: 11px; }}

/* 按钮 */
QPushButton {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 1px 8px; color: {TEXT}; min-height: 11px; text-align: center; font-size: 12px;
}}
QPushButton:hover {{ background: #f7f8fa; border-color: #d9dde5; }}
QPushButton:pressed {{ background: #f0f1f3; }}
QPushButton:disabled {{ color: #b6bcc6; background: #fafbfc; }}
/* 主色按钮不加粗：粗体会把按钮撑到 18px 以上，违背「模块按键缩小」的约定 */
QPushButton[Primary="true"] {{ background: {ACCENT}; border-color: {ACCENT}; color: white; }}
QPushButton[Primary="true"]:hover {{ background: {ACCENT_DARK}; border-color: {ACCENT_DARK}; }}
QPushButton[Primary="true"]:disabled {{ background: #ffd2b3; border-color: #ffd2b3; color: white; }}
QPushButton:checked {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; color: {ACCENT}; font-weight: 600; }}

/* 输入控件 */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 2px 7px; min-height: 17px; color: {TEXT};
    selection-background-color: {ACCENT_SOFT}; qproperty-alignment: AlignCenter;
}}
QTextEdit {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 4px 8px; color: {TEXT}; selection-background-color: {ACCENT_SOFT};
}}
QLineEdit:focus, QTextEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QCheckBox {{ color: {TEXT}; spacing: 4px; padding: 1px 0px; }}
QRadioButton {{ color: {TEXT}; spacing: 4px; padding: 1px 0px; }}

/* 下拉列表 */
QComboBox QAbstractItemView {{
    background: {SURFACE}; border: 1px solid {BORDER}; padding: 4px;
    selection-background-color: {ACCENT_SOFT}; selection-color: {ACCENT}; outline: none;
}}
QComboBox QAbstractItemView::item {{ min-height: 24px; padding: 0 8px; border-radius: 4px; }}
QListView {{
    background: {SURFACE}; border: 1px solid {BORDER}; padding: 4px; outline: none;
}}
QListView::item {{ min-height: 26px; padding: 0 8px; border-radius: 4px; color: {TEXT}; }}
QListView::item:hover {{ background: #f7f8fa; }}
QListView::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT}; }}

/* 表格 */
QTableWidget, QTableView {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px;
    gridline-color: {BORDER_SOFT}; color: {TEXT};
}}
QHeaderView::section {{
    background: #f7f8fa; color: {TEXT_SUB}; border: none;
    border-bottom: 1px solid {BORDER}; padding: 7px; font-weight: 600;
}}
QTableWidget::item {{ padding: 5px; border-bottom: 1px solid {BORDER_SOFT}; }}
QTableWidget::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT}; }}

/* 滚动区 */
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

/* 滚动条 */
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #d8dde5; border-radius: 4px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: #c3cad5; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; }}
QScrollBar::handle:horizontal {{ background: #d8dde5; border-radius: 4px; min-width: 24px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

/* 菜单 */
QMenuBar {{ background: transparent; border: none; }}
QMenuBar::item {{ padding: 6px 10px; border-radius: 6px; color: {TEXT_SUB}; }}
QMenuBar::item:selected {{ background: {SURFACE}; color: {TEXT}; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 7px 22px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT}; }}

/* 分隔与提示 */
QSplitter::handle {{ background: transparent; width: 8px; }}
QToolTip {{ background: #2b3038; color: white; border: none; border-radius: 5px; padding: 5px 8px; }}
QLabel {{ color: {TEXT}; }}

/* ── AI 助手：单对话页面（明亮风格） ──
   舞台是一张白卡片；空状态时问候语 + 胶囊输入框 + 建议列表，对话后是气泡记录 + 输入框贴底。
   说明性灰字用 NAV_TEXT（白底对比度约 7:1），不用 TEXT_SUB（约 3.3:1，小字不达标）。 */
QFrame#AiStage {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#AiBadge {{ background: {ACCENT_SOFT}; border: none; border-radius: 14px; }}
QFrame#AiBadge QLabel {{ background: transparent; }}
QLabel#AiGreeting {{ color: {TEXT}; font-size: 24px; font-weight: 700; }}
QLabel#AiGreetSub {{ color: {NAV_TEXT}; font-size: 13px; }}
QFrame#InputBar {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 22px; }}
QFrame#InputBar[Focus="true"] {{ border: 1px solid {ACCENT}; }}
QTextEdit#AiInput {{ background: transparent; border: none; padding: 0px; color: {TEXT}; selection-background-color: {ACCENT_SOFT}; }}
/* 圆形图标按钮（输入框两侧的「+」和发送）：不走普通 QPushButton 的紧凑规则，固定 30px 圆 */
QAbstractButton[Round="true"] {{ background: transparent; border: none; border-radius: 15px; padding: 0px; }}
QAbstractButton[Round="true"][Outline="true"] {{ border: 1px solid {BORDER}; }}
QAbstractButton[Round="true"]:hover {{ background: #f2f3f5; }}
QAbstractButton[Round="true"][Accent="true"] {{ background: {ACCENT}; }}
QAbstractButton[Round="true"][Accent="true"]:hover {{ background: {ACCENT_DARK}; }}
QAbstractButton[Round="true"][Accent="true"]:disabled {{ background: #f2f3f5; }}
QLabel#AiStatus {{ color: {ACCENT_DARK}; font-size: 12px; background: transparent; }}
QLabel#AiStatus[Tone="error"] {{ color: #c5221f; }}
QLabel#AiKeyHint {{ color: {NAV_TEXT}; font-size: 12px; background: transparent; }}
QFrame[Suggest="true"] {{ background: transparent; border: 1px solid transparent; border-radius: 10px; }}
QFrame[Suggest="true"]:hover {{ background: #f7f8fa; border-color: {BORDER_SOFT}; }}
QFrame[Suggest="true"] QLabel {{ background: transparent; }}
QLabel#SuggestText {{ color: {NAV_TEXT}; font-size: 13px; }}
/* 对话气泡：右侧为用户，左侧灰白为 AI，浅红为错误 */
QFrame#AiAvatar {{ background: {ACCENT_SOFT}; border: none; border-radius: 14px; }}
QFrame#AiAvatar QLabel {{ background: transparent; }}
QFrame#AiBubble {{ background: #f7f8fa; border: none; border-radius: 12px; }}
QFrame#AiBubble[Role="user"] {{ background: {ACCENT_SOFT}; }}
QFrame#AiBubble[Role="error"] {{ background: #fff1f0; border: 1px solid #ffd6d4; }}
QLabel#AiMsg {{ background: transparent; color: {TEXT}; font-size: 13px; }}
QLabel#AiMsg[Role="error"] {{ color: #c5221f; }}
QLabel#AiSystem {{ background: #f2f3f5; color: {NAV_TEXT}; font-size: 12px; border-radius: 10px; padding: 4px 10px; }}
/* 盒型结果卡片 */
QFrame#AiResult {{ background: {SURFACE}; border: 1px solid {ACCENT}; border-radius: 12px; }}
QLabel#AiResultTitle {{ color: {ACCENT_DARK}; font-size: 12px; font-weight: 600; }}
QLabel#AiResultDesc {{ color: {TEXT}; font-size: 13px; }}
QLabel#AiResultTip {{ color: {NAV_TEXT}; font-size: 12px; }}
QFrame#AiResult QPushButton[Link="true"] {{ color: {ACCENT}; font-weight: 600; padding: 0px; }}

/* ── 视觉更新：工作流导航与生产工作区 ── */
#StageBar {{ background: {NAV_BG}; border: none; }}
#StageBar QLabel {{ background: transparent; }}
#StageBar QPushButton[Nav="true"] {{
    background: transparent; border: 1px solid transparent; border-radius: 9px;
    color: {NAV_TEXT}; padding: 0 13px; min-height: 42px; max-height: 42px;
    text-align: left; font-size: 13px; font-weight: 500;
}}
#StageBar QPushButton[Nav="true"]:hover {{ background: {NAV_HOVER}; color: #ffffff; }}
#StageBar QPushButton[Nav="true"]:checked {{ background: #244356; border-color: #31586a; color: #8ee0d1; font-weight: 700; }}
#BrandName {{ color: #f6fbff; font-size: 14px; font-weight: 700; }}
#BrandSub {{ color: #92a9b9; font-size: 8px; letter-spacing: 1.1px; }}
#NavSection {{ color: #7e95a7; font-size: 10px; font-weight: 700; letter-spacing: 1px; padding: 3px 8px; }}
#SidebarFooter {{ background: #1d3447; border: 1px solid #2a4559; border-radius: 10px; }}
#SidebarFooterTitle {{ color: #eff8fb; font-size: 12px; font-weight: 700; }}
#SidebarFooterNote {{ color: #a9bac7; font-size: 11px; }}
#SidebarVersion {{ color: #7890a1; font-size: 9px; padding-top: 4px; }}
#Workspace {{ background: {BG}; }}
#TopBar {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#CrumbCur {{ color: {TEXT}; font-size: 16px; font-weight: 700; }}
#TopDate {{ color: {TEXT_SUB}; font-size: 11px; padding-left: 5px; }}
#WorkspaceChip {{ background: {ACCENT_SOFT}; color: {ACCENT_DARK}; border-radius: 10px; padding: 4px 10px; font-size: 10px; font-weight: 600; }}
#StatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; }}
#PageHeader {{ background: transparent; border: none; border-radius: 0; }}
#PageHeaderBar {{ background: {ACCENT}; border: none; border-radius: 2px; }}
#PageTitle {{ color: {TEXT}; font-size: 16px; font-weight: 700; }}
#PageSubtitle {{ color: {TEXT_SUB}; font-size: 11px; }}
#ProjectHero {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #15384a, stop:0.58 #17566a, stop:1 #087e7a);
    border: none; border-radius: 18px;
}}
#ProjectHero QLabel {{ background: transparent; }}
#HeroEyebrow {{ color: #a4e5d7; font-size: 10px; font-weight: 700; letter-spacing: 1.2px; }}
#HeroTitle {{ color: #ffffff; font-size: 27px; font-weight: 700; }}
#HeroSubtitle {{ color: #d0e5e8; font-size: 12px; }}
#WorkflowSection {{ color: {TEXT}; font-size: 17px; font-weight: 700; }}
QFrame#WorkflowCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#WorkflowCard:hover {{ border-color: #b8dcd6; background: #fcfefe; }}
#WorkflowTitle {{ color: {TEXT}; font-size: 15px; font-weight: 700; }}
#WorkflowSubtitle {{ color: {TEXT_SUB}; font-size: 11px; }}
QFrame[Card="true"] {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame[StatCard="true"] {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 11px; }}
QLabel#StatLabel {{ color: {TEXT_SUB}; font-size: 10px; }}
QLabel#StatValue {{ color: {TEXT}; font-size: 20px; font-weight: 700; }}
QLabel#StatNote {{ color: {TEXT_SUB}; font-size: 10px; }}
QGroupBox {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 11px; margin-top: 11px; padding: 11px 12px 10px; font-weight: 700; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top center; padding: 0 7px; color: {TEXT}; background: {BG}; }}
QPushButton {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 3px 11px; color: {TEXT}; min-height: 18px; text-align: center; font-size: 12px; }}
QPushButton:hover {{ background: #f7fbfb; border-color: #bfd9d7; }}
QPushButton:pressed {{ background: #e8f2f1; }}
QPushButton[Primary="true"] {{ background: {ACCENT}; border-color: {ACCENT}; color: #ffffff; padding: 5px 14px; min-height: 24px; font-weight: 600; }}
QPushButton[Primary="true"]:hover {{ background: {ACCENT_DARK}; border-color: {ACCENT_DARK}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 3px 9px; min-height: 21px; color: {TEXT};
    selection-background-color: {ACCENT_SOFT}; qproperty-alignment: AlignCenter;
}}
QLineEdit:focus, QTextEdit:focus, QComboBox:focus {{ border: 1px solid {ACCENT}; background: #ffffff; }}
QTableWidget, QTableView {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 11px; gridline-color: {BORDER_SOFT}; color: {TEXT}; alternate-background-color: #f8fafb; }}
QHeaderView::section {{ background: #f6f9fa; color: {TEXT_SUB}; border: none; border-bottom: 1px solid {BORDER}; padding: 9px 10px; font-weight: 700; }}
QTableWidget::item {{ padding: 7px; border-bottom: 1px solid {BORDER_SOFT}; }}
QTabWidget::pane {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {TEXT_SUB}; border: none; border-bottom: 2px solid transparent; padding: 8px 14px; margin-right: 3px; }}
QTabBar::tab:hover {{ color: {TEXT}; background: #f4f8f8; }}
QTabBar::tab:selected {{ color: {ACCENT_DARK}; border-bottom: 2px solid {ACCENT}; font-weight: 700; }}

/* ── 哨兵：必须是最后一条规则 ──
   Qt 的样式表解析器遇到某些写法（例如 qproperty-alignment 值里带竖线）会从那一行起
   静默丢弃后面的全部规则、不报错。自检脚本实际画出这个控件并取像素，确认解析走到了末尾。 */
#QssSentinel {{ background: {QSS_SENTINEL}; }}
"""


def qss_reaches_end():
    """样式表是否一路解析到了最后一条规则（仅自检脚本使用）。

    做法是实际画出一个哨兵控件并取像素颜色：任何一条规则让解析器中途停摆，这里都会返回 False。
    """
    app = QApplication.instance()
    if app is None:
        return False
    f = QFrame()
    f.setObjectName('QssSentinel')
    f.resize(40, 40)
    f.show()
    app.processEvents()
    color = f.grab().toImage().pixelColor(20, 20).name()
    f.close()
    f.deleteLater()
    return color.lower() == QSS_SENTINEL

def card():
    """创建白底圆角卡片 QFrame 供布局填充。"""
    f = QFrame()
    f.setProperty('Card', True)
    f.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    return f


def section_title(text):
    """卡片上方的小节标题（工作台首页用）。"""
    lab = QLabel(text)
    lab.setObjectName('SectionTitle')
    return lab


def page_header(title, subtitle, refresh_slot=None, right=None):
    """一行式页头：强调条 + 标题 + 副标题，右侧可选「刷新」或自定义控件 right。

    页名同时显示在顶栏，所以这里不再用大标题，尽量少占竖向空间。
    right 是一个已建好的控件（通常是一行的 QWidget），放在最右侧，不再另加刷新按钮。
    """
    f = QFrame()
    f.setObjectName('PageHeader')
    f.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    h = QHBoxLayout(f)
    h.setContentsMargins(12, 4, 8, 4)
    h.setSpacing(8)
    bar = QFrame()
    bar.setObjectName('PageHeaderBar')
    bar.setFixedSize(3, 14)
    t = QLabel(title); t.setObjectName('PageTitle')
    s = QLabel(subtitle); s.setObjectName('PageSubtitle')
    h.addWidget(bar)
    h.addWidget(t)
    h.addWidget(s, 1)
    if right is not None:
        h.addWidget(right, 0, Qt.AlignRight | Qt.AlignVCenter)
    elif refresh_slot:
        btn = QPushButton('刷新')
        btn.setIcon(_icon('refresh', TEXT_SUB, 14))
        btn.setIconSize(QSize(14, 14))
        btn.setToolTip('重新计算本页数据')
        btn.clicked.connect(refresh_slot)
        h.addWidget(btn, 0, Qt.AlignRight | Qt.AlignVCenter)
    return f


def stat_card(label, value, note='', tone='accent', glyph='home'):
    """横向紧凑统计卡：标签在上、大数字 + 说明在下，右侧图标徽章。

    glyph 是 ui.icons 里的图标名；tone 取 'accent' / 'green' / 'blue' / 'violet'。
    返回 (card, value_label, note_label)。
    """
    fg, bg = TONES.get(tone, TONES['accent'])
    f = card()
    f.setProperty('StatCard', True)
    f.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    f.setFixedHeight(62)
    h = QHBoxLayout(f)
    h.setContentsMargins(14, 8, 10, 8)
    h.setSpacing(10)
    col = QVBoxLayout()
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(0)
    lab = QLabel(label); lab.setObjectName('StatLabel')
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    val = QLabel(str(value)); val.setObjectName('StatValue')
    nt = QLabel(note); nt.setObjectName('StatNote')
    row.addWidget(val)
    row.addWidget(nt, 0, Qt.AlignVCenter)
    row.addStretch(1)
    col.addWidget(lab)
    col.addLayout(row)
    h.addLayout(col, 1)
    badge = QLabel()
    badge.setPixmap(_icon_pixmap(glyph, fg, 36, badge=bg))
    badge.setFixedSize(36, 36)
    badge.setAlignment(Qt.AlignCenter)
    h.addWidget(badge, 0, Qt.AlignVCenter)
    return f, val, nt
