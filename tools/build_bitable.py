# -*- coding: utf-8 -*-
"""生成可导入飞书多维表格的 Excel 工作簿（每个工作表 = 一张数据表）。

表：日志 / 待办 / 工作看板 / 未来做什么
"""
import datetime as dt
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

FONT = "微软雅黑"
HEAD_FILL = PatternFill("solid", fgColor="1F3A5F")
BAND_FILL = PatternFill("solid", fgColor="F5F8FC")
HEAD_FONT = Font(name=FONT, bold=True, color="FFFFFF", size=11)
BODY_FONT = Font(name=FONT, color="1F2937", size=10.5)
THIN = Side(style="thin", color="DCE3EC")
BORDER = Border(bottom=THIN)

D = dt.date


def d(s):
    return dt.date.fromisoformat(s)


# ---------------------------------------------------------------- 字段定义
# (字段名, 类型, 列宽)  type: text | long | date | num | pct
TABLES = {}

TABLES["日志"] = dict(
    row_height=64,
    fields=[
        ("日志标题", "text", 30),
        ("日期", "date", 12),
        ("类型", "text", 10),
        ("今日完成", "long", 54),
        ("进行中", "long", 40),
        ("卡点与求助", "long", 40),
        ("明日计划", "long", 40),
        ("精力状态", "text", 10),
        ("关联任务", "text", 24),
        ("工时(h)", "num", 9),
    ],
    select_options={
        "类型": ["日报", "周报", "随手记", "复盘"],
        "精力状态": ["充沛", "正常", "疲惫", "透支"],
    },
    rows=[
        ("目标对齐 · 拆完 Q4 工单", D(2026, 11, 17), "日报",
         "和运营过了一遍 Q4 三个目标；把「客户自助开通」拆成 6 张工单并按影响面排了优先级。",
         "数据看板的指标口径还在和财务对，先把能定的 6 个指标圈出来。",
         "埋点缺 3 个字段（来源渠道、首次开通时间、试用转正），等后端补。",
         "出看板原型第二版；给团队发排期。",
         "正常", "客户自助开通 / 数据看板", 8.0),
        ("看板原型 v2 · 只留 6 个核心指标", D(2026, 11, 18), "日报",
         "原型第二版出图，指标从 14 个砍到 6 个；找 3 个业务方各过了一遍，确认优先级顺序。",
         "原型里的环比卡片交互还没画。",
         "「活跃客户」到底按登录算还是按使用功能算，业务方意见不一致。",
         "和财务确认 GMV 口径；补埋点字段清单。",
         "正常", "数据看板", 7.5),
        ("需求评审 · 砍掉两个伪需求", D(2026, 11, 19), "日报",
         "评审会 90 分钟，砍掉「自定义皮肤」和「导出 PPT」两个伪需求，省下约 5 人日。",
         "评审后剩下的 4 条需求重新估了工时。",
         "官网首页文案卡在法务，等合规确认。",
         "准备开通流程联调环境。",
         "充沛", "客户自助开通 / 官网改版", 8.0),
        ("联调日 · 接口对不上", D(2026, 11, 20), "日报",
         "开通接口联调通了 3 个，剩下鉴权那一段对不上。",
         "写了一半联调记录，明天继续。",
         "后端把鉴权字段从 token 改成 sessionId，文档没同步，白调了半天。",
         "拉后端对齐鉴权方案；写 Q4 复盘初稿。",
         "疲惫", "客户自助开通", 9.0),
        ("周复盘 · 本周交付了什么", D(2026, 11, 21), "周报",
         "本周交付：看板原型 v2、6 张工单拆解、需求评审结论。卡了 2 天在鉴权字段上。",
         "复盘初稿写到一半，缺数据支撑。",
         "排期太满，没留缓冲，一个接口变更就顶掉两天。",
         "下周只排 4 件核心事，其余进待做池。",
         "正常", "全部", 7.0),
        ("休息 · 看完《深度工作》第三章", D(2026, 11, 22), "随手记",
         "断网两小时看书，记了 3 条笔记：时间块、注意力残留、刻意练习的反馈闭环。",
         "—",
         "—",
         "把时间块方法试用到下周的上午。",
         "充沛", "—", 2.0),
        ("重新排期 · 把下周压到 4 件", D(2026, 11, 23), "日报",
         "下周只留 4 件事：鉴权联调、看板前端、复盘初稿、给团队发排期；其余全进待做池。",
         "复盘初稿还差经营数据。",
         "经营数据要从财务系统导，权限还没开。",
         "上午先推鉴权联调，下午写复盘。",
         "正常", "全部", 6.5),
    ],
)

TABLES["待办"] = dict(
    row_height=30,
    fields=[
        ("事项", "text", 40),
        ("状态", "text", 10),
        ("优先级", "text", 12),
        ("截止日期", "date", 12),
        ("场景", "text", 10),
        ("预计分钟", "int", 11),
        ("来源", "text", 10),
        ("备注", "text", 34),
    ],
    select_options={
        "状态": ["待办", "进行中", "已完成", "搁置", "已取消"],
        "优先级": ["P0 今天", "P1 高", "P2 中", "P3 低"],
        "场景": ["工作", "个人", "学习", "生活", "健康"],
        "来源": ["会议", "邮件", "IM", "自己", "他人委托"],
    },
    rows=[
        ("把「客户自助开通」拆成 6 张工单", "已完成", "P0 今天", D(2026, 11, 17), "工作", 30, "会议", "拆完直接进了工作看板"),
        ("出数据看板原型 v2", "已完成", "P1 高", D(2026, 11, 18), "工作", 180, "自己", "指标从 14 个砍到 6 个"),
        ("找后端补 3 个埋点字段", "进行中", "P0 今天", D(2026, 11, 20), "工作", 60, "会议", "来源渠道、首次开通时间、试用转正"),
        ("和财务确认 GMV 口径", "进行中", "P1 高", D(2026, 11, 20), "工作", 45, "会议", "等财务出确认邮件"),
        ("拉后端对齐鉴权方案", "待办", "P0 今天", D(2026, 11, 24), "工作", 30, "自己", "sessionId 替换 token，要同步文档"),
        ("给团队发下周排期", "待办", "P1 高", D(2026, 11, 24), "工作", 20, "自己", "只排 4 件，留缓冲"),
        ("写 Q4 复盘初稿", "待办", "P2 中", D(2026, 11, 27), "工作", 240, "自己", "先搭骨架，数据后补"),
        ("整理会议纪要模板", "待办", "P2 中", dt.date(2026, 11, 30), "工作", 45, "自己", "三块：结论 / 待办 / 遗留问题"),
        ("预约牙医", "待办", "P2 中", D(2026, 11, 25), "生活", 10, "自己", "半年一次的洗牙"),
        ("续签域名", "搁置", "P3 低", D(2026, 12, 1), "个人", 15, "邮件", "12 月到期，等提醒"),
        ("报名周三的产品分享会", "已完成", "P3 低", D(2026, 11, 18), "学习", 5, "IM", "主题：从 0 到 1 做增长"),
        ("跑一次 5 公里", "已完成", "P2 中", D(2026, 11, 22), "健康", 40, "自己", "配速 6'10\""),
    ],
)

TABLES["工作看板"] = dict(
    row_height=30,
    fields=[
        ("任务", "text", 36),
        ("状态", "text", 10),
        ("阶段", "text", 9),
        ("项目", "text", 16),
        ("负责人", "text", 14),
        ("优先级", "text", 12),
        ("开始日期", "date", 12),
        ("交付日期", "date", 12),
        ("进度", "pct", 8),
        ("阻塞 / 依赖", "text", 46),
        ("估算人日", "num", 12),
        ("实际人日", "num", 12),
    ],
    select_options={
        "状态": ["待做", "本周做", "进行中", "待评审", "已完成", "已搁置"],
        "阶段": ["需求", "方案", "开发", "联调", "测试", "上线", "复盘"],
        "项目": ["客户自助开通", "数据看板", "官网改版", "工单系统"],
        "优先级": ["P0 今天", "P1 高", "P2 中", "P3 低"],
    },
    rows=[
        ("客户资料校验规则梳理", "已完成", "需求", "客户自助开通", "我", "P1 高", D(2026, 11, 10), D(2026, 11, 12), 100, "—", 2, 2),
        ("开通流程原型", "已完成", "方案", "客户自助开通", "我", "P1 高", D(2026, 11, 12), D(2026, 11, 14), 100, "—", 2, 2.5),
        ("开通接口联调", "进行中", "联调", "客户自助开通", "我 / 后端-李", "P0 今天", D(2026, 11, 18), D(2026, 11, 26), 55, "后端鉴权字段从 token 改 sessionId，文档未同步", 5, 4),
        ("自助开通灰度上线", "待做", "上线", "客户自助开通", "我 / 运维-王", "P1 高", D(2026, 11, 27), D(2026, 12, 5), 0, "依赖联调完成 + 灰度名单确认", 3, 0),
        ("埋点字段补齐", "待做", "开发", "数据看板", "后端-李", "P0 今天", D(2026, 11, 19), D(2026, 11, 25), 10, "缺 3 个字段：来源渠道 / 首次开通时间 / 试用转正", 2, 0.5),
        ("看板原型 v2", "已完成", "方案", "数据看板", "我", "P1 高", D(2026, 11, 17), D(2026, 11, 19), 100, "—", 2, 2),
        ("看板前端实现", "本周做", "开发", "数据看板", "前端-陈", "P1 高", D(2026, 11, 24), D(2026, 12, 3), 0, "依赖埋点字段补齐", 6, 0),
        ("指标口径文档", "进行中", "需求", "数据看板", "我 / 财务-赵", "P2 中", D(2026, 11, 17), D(2026, 11, 28), 60, "GMV 口径待财务确认", 1.5, 1),
        ("官网首页文案", "待评审", "需求", "官网改版", "运营-孙", "P2 中", D(2026, 11, 16), D(2026, 11, 24), 80, "卡法务合规确认", 2, 2),
        ("官网视觉稿", "待做", "方案", "官网改版", "设计-周", "P3 低", D(2026, 11, 26), D(2026, 12, 8), 0, "等文案定稿", 4, 0),
        ("工单系统迁移方案", "待做", "需求", "工单系统", "我", "P3 低", D(2026, 12, 1), D(2026, 12, 20), 0, "—", 3, 0),
        ("周报自动化脚本", "已完成", "开发", "工单系统", "我", "P3 低", D(2026, 11, 13), D(2026, 11, 15), 100, "—", 1.5, 1.5),
        ("Q4 复盘", "待做", "复盘", "客户自助开通", "我", "P2 中", D(2026, 11, 24), D(2026, 11, 30), 15, "缺经营数据（财务系统权限未开）", 2, 0.5),
    ],
)

TABLES["未来做什么"] = dict(
    row_height=30,
    fields=[
        ("想法 / 事项", "text", 34),
        ("类型", "text", 9),
        ("状态", "text", 10),
        ("价值", "text", 8),
        ("成本", "text", 8),
        ("时间窗", "text", 10),
        ("预想开始", "date", 12),
        ("触发条件", "text", 42),
        ("第一步", "text", 56),
    ],
    select_options={
        "类型": ["学习", "副业", "项目", "职业", "生活", "健康", "兴趣"],
        "状态": ["灵感", "评估中", "已排期", "进行中", "已完成", "已放弃"],
        "价值": ["高", "中", "低"],
        "成本": ["高", "中", "低"],
        "时间窗": ["3 个月内", "半年内", "今年内", "明年", "说不准"],
    },
    rows=[
        ("英语口语练到能开会", "学习", "进行中", "高", "中", "3 个月内", D(2026, 12, 1),
         "下次和海外团队开周会时直接用英文", "每周二、四各 30 分钟跟读 + 每周一次 15 分钟自述录音"),
        ("搭一套自动化周报", "项目", "已排期", "中", "低", "3 个月内", D(2026, 12, 5),
         "手写周报连续三周超过 40 分钟", "先写脚本抓工单和日历，再用模板拼成 Markdown"),
        ("换一台 4K 显示器", "生活", "已排期", "中", "低", "3 个月内", D(2026, 12, 12),
         "双十一/年终促销", "列 3 个候选型号，去线下看一眼色彩"),
        ("固定每周三次运动", "健康", "进行中", "高", "低", "3 个月内", D(2026, 11, 25),
         "—", "先把周一/三/六 19:00 写进日历，连续打卡两周再加量"),
        ("学 Rust 并写一个小工具", "学习", "评估中", "高", "高", "明年", None,
         "手头有需要高性能处理的场景", "先跟完官方 Book 前 12 章，再拿日志解析器练手"),
        ("做一个个人知识库站点", "副业", "灵感", "中", "中", "半年内", None,
         "笔记超过 500 条、检索开始变慢", "选静态站框架，先把 20 篇笔记迁进去"),
        ("考 PMP", "职业", "已排期", "中", "中", "今年内", D(2027, 1, 10),
         "报名费与考试排期确认", "查最近一场考试时间，倒排 8 周复习计划"),
        ("带家人去一次长途旅行", "生活", "灵感", "高", "中", "明年", None,
         "攒够 10 天年假且避开项目上线期", "先定目的地和大致月份，再看机票价格曲线"),
        ("做一个小程序试试水", "副业", "评估中", "中", "高", "半年内", None,
         "找到一个能一周做出 MVP 的点子", "列 5 个自己每天都在用、但体验很差的小工具"),
        ("学摄影后期", "兴趣", "灵感", "低", "中", "说不准", None,
         "—", "先把 Lightroom 基础调色过一遍"),
        ("每周写一篇复盘", "学习", "进行中", "高", "低", "3 个月内", D(2026, 11, 23),
         "周日晚上留出 60 分钟", "用日志表导出本周记录，套固定四段式模板"),
    ],
)


# ---------------------------------------------------------------- 写工作簿
wb = Workbook()
wb.remove(wb.active)

for sheet_name, spec in TABLES.items():
    ws = wb.create_sheet(sheet_name)
    fields = spec["fields"]
    rows = spec["rows"]

    # 表头
    for ci, (name, kind, width) in enumerate(fields, start=1):
        cell = ws.cell(row=1, column=ci, value=name)
        cell.font = HEAD_FONT
        cell.fill = HEAD_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(ci)].width = width
    ws.row_dimensions[1].height = 40

    # 数据
    for ri, row in enumerate(rows, start=2):
        for ci, (name, kind, width) in enumerate(fields, start=1):
            value = row[ci - 1]
            cell = ws.cell(row=ri, column=ci, value=value)
            cell.font = BODY_FONT
            cell.border = BORDER
            if ri % 2 == 1:
                cell.fill = BAND_FILL
            if kind == "date":
                cell.number_format = "yyyy-mm-dd"
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif kind == "int":
                cell.number_format = "0"
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif kind == "num":
                cell.number_format = "0.0"
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif kind == "pct":
                cell.number_format = '0"%"'
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif kind == "long":
                cell.font = Font(name=FONT, color="1F2937", size=9.5)
                cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
        if spec.get("row_height"):
            ws.row_dimensions[ri].height = spec["row_height"]

    last_col = get_column_letter(len(fields))
    last_row = len(rows) + 1

    # 冻结首行 + 筛选
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{last_col}{last_row}"

    # 单选字段给 Excel 里的下拉（导入飞书后再转成单选字段）
    for name, options in spec.get("select_options", {}).items():
        col_idx = [f[0] for f in fields].index(name) + 1
        col_letter = get_column_letter(col_idx)
        dv = DataValidation(
            type="list",
            formula1='"' + ",".join(options) + '"',
            allow_blank=True,
            showDropDown=False,
        )
        dv.error = "请从下拉选项中选择"
        dv.errorTitle = "选项不匹配"
        ws.add_data_validation(dv)
        dv.add(f"{col_letter}2:{col_letter}500")

    # 打印设置：横向、按宽度缩放
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True

wb.properties.title = "个人工作台 · 日志 / 待办 / 工作看板 / 未来做什么"
wb.properties.creator = "DeepSeek Harness"
wb.save("飞书多维表格-个人工作台.xlsx")

# 自检
from openpyxl import load_workbook
wb2 = load_workbook("飞书多维表格-个人工作台.xlsx")
for ws in wb2.worksheets:
    print(f"{ws.title}: {ws.max_row - 1} 行 x {ws.max_column} 列 | 冻结={ws.freeze_panes} | 筛选={ws.auto_filter.ref}")
    assert ws.cell(row=1, column=1).fill.fgColor.rgb.endswith("1F3A5F"), "表头填充丢失"
