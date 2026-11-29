#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
团队版 · 一键建表（7 人用：6 名成员 + 1 名管理）

在一个**你自己新建的空 Base** 上，建出团队版四张表 + 6 个视图，并写好 飞书配置.json。

用法：
    python team_setup.py --app-token bascnXXXX          # 灌 0 行数据（干净起步）
    python team_setup.py --app-token bascnXXXX --with-demo   # 灌少量示范数据，日期放昨天，不进日报

前提：这个 Base 里已经把你那个自建应用加成「可编辑」（Base 右上 ··· → 添加文档应用）。

和 setup_bitable.py 的区别：
  · 单人版那套是 demo 结构；这套是团队结构（人员字段、完成日期、团队视图、两张表单）
  · 不再灌 43 行示例，避免污染每日汇总
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from setup_bitable import Api, TEXT, NUM, SEL, DATE  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(ROOT, "飞书配置.json")
PERSON = 11

PRI = ["P0 今天", "P1 高", "P2 中", "P3 低"]


def sel(name, options, c0=0):
    return {"field_name": name, "type": SEL, "ui_type": "SingleSelect",
            "property": {"options": [{"name": o, "color": (c0 + i) % 55}
                                     for i, o in enumerate(options)]}}


def num(name, fmt="0.0"):
    return {"field_name": name, "type": NUM, "ui_type": "Number",
            "property": {"formatter": fmt}}


def date(name):
    return {"field_name": name, "type": DATE, "ui_type": "DateTime",
            "property": {"date_formatter": "yyyy/MM/dd", "auto_fill": False}}


def text(name):
    return {"field_name": name, "type": TEXT}


def person(name):
    return {"field_name": name, "type": PERSON, "ui_type": "User",
            "property": {"multiple": False}}


# (kind, 表名, 字段, [(视图名, 类型), ...])
TABLES = [
    ("todos", "待办", [
        text("事项"),
        sel("状态", ["待办", "进行中", "已完成", "搁置"], 1),
        sel("优先级", PRI, 6),
        date("截止日期"),
        person("负责人"),
        date("完成日期"),
        sel("场景", ["工作", "个人", "学习", "生活", "健康"], 12),
        num("预计分钟", "0"),
        sel("来源", ["会议", "邮件", "IM", "自己", "他人委托"], 18),
        text("备注"),
    ], [("看板", "kanban"), ("团队看板", "kanban"), ("加一条", "form")]),

    ("board", "工作看板", [
        text("任务"),
        sel("状态", ["待做", "本周做", "进行中", "待评审", "已完成", "已搁置"], 1),
        sel("阶段", ["需求", "方案", "开发", "联调", "测试", "上线", "复盘"], 22),
        sel("项目", ["项目 A", "项目 B", "项目 C", "内部"], 30),
        person("指派给"),
        sel("优先级", PRI, 6),
        date("开始日期"),
        date("交付日期"),
        num("进度", "0"),
        text("阻塞 / 依赖"),
        num("估算人日"),
        num("实际人日"),
    ], [("甘特", "gantt"), ("本周交付", "grid")]),

    ("logs", "日志", [
        text("日志标题"),
        date("日期"),
        person("提交人"),
        sel("类型", ["日报", "周报", "随手记", "复盘"], 1),
        text("今日完成"),
        text("进行中"),
        text("卡点与求助"),
        text("明日计划"),
        sel("精力状态", ["充沛", "正常", "疲惫", "透支"], 36),
        num("工时(h)"),
    ], [("记一笔", "form"), ("团队日志", "grid")]),

    ("ideas", "未来做什么", [
        text("想法 / 事项"),
        sel("类型", ["学习", "副业", "项目", "职业", "生活", "健康", "兴趣"], 1),
        sel("状态", ["灵感", "评估中", "已排期", "进行中", "已完成", "已放弃"], 8),
        person("提出人"),
        sel("价值", ["高", "中", "低"], 40),
        sel("成本", ["高", "中", "低"], 44),
        sel("时间窗", ["3 个月内", "半年内", "今年内", "明年", "说不准"], 48),
        date("预想开始"),
        text("触发条件"),
    ], [("路线图", "kanban")]),
]

# 极少量示范数据：日期放昨天，不会污染当天日报
def demo_rows(kind):
    y = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
    if kind == "todos":
        return [{"事项": "示范：把周会结论落成 3 条工单", "状态": "进行中", "优先级": "P1 高",
                 "截止日期": y, "场景": "工作", "预计分钟": 30}]
    if kind == "board":
        return [{"任务": "示范：Q4 交付项", "状态": "进行中", "阶段": "开发", "项目": "项目 A",
                 "优先级": "P1 高", "开始日期": y, "交付日期": y, "进度": 40}]
    if kind == "logs":
        return [{"日志标题": "示范：一条日志", "日期": y, "类型": "日报",
                 "今日完成": "示例内容，可直接删", "进行中": "—", "卡点与求助": "—",
                 "明日计划": "—", "精力状态": "正常", "工时(h)": 8}]
    if kind == "ideas":
        return [{"想法 / 事项": "示范：一个还没决定要不要做的想法", "类型": "学习",
                 "状态": "灵感", "价值": "中", "成本": "中", "时间窗": "明年"}]
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-token", required=True, help="你新建那个 Base 的 app_token")
    ap.add_argument("--with-demo", action="store_true", help="灌 1 行示范数据（日期在昨天）")
    a = ap.parse_args()

    if not os.path.exists(CONF):
        sys.exit("找不到 飞书配置.json（里面要有 app_id / app_secret）")
    old = json.load(open(CONF, encoding="utf-8-sig"))
    api = Api(old["app_id"], old["app_secret"])
    api.auth()
    tok = a.app_token

    existing = {t["name"]: t["table_id"] for t in api.list_tables(tok)}
    print("这个 Base 里现有表：", "、".join(existing) or "（空）")

    # 把"只有一个陌生表"的情况当成默认表，改造为 待办
    ours = {t[1] for t in TABLES}
    strangers = [n for n in existing if n not in ours]
    if "待办" not in existing and len(strangers) == 1:
        default_name = strangers[0]
        tid = existing.pop(default_name)
        api.rename_table(tok, tid, "待办")
        print(f"  默认表「{default_name}」-> 待办")
        existing["待办"] = tid

    conf_tables = {}
    for kind, name, fields, views in TABLES:
        tid = existing.get(name)
        if tid:
            api.sync_fields(tok, tid, fields)
            print(f"  表已存在，补齐字段：{name}")
        else:
            tid = api.create_table(tok, name, fields,
                                   views[0][0] if views else None,
                                   views[0][1] if views else None)
            print(f"  建表：{name} -> {tid}")
            if views:
                api.ensure_view(tok, tid, views[0][0], views[0][1])
        for vname, vtype in views:
            api.ensure_view(tok, tid, vname, vtype)
        conf_tables[kind] = tid
        if a.with_demo and api.count_records(tok, tid) == 0:
            rows = demo_rows(kind)
            if rows:
                api.add_records(tok, tid, rows)
                print("    灌了 1 行示范数据")

    conf = {"app_id": old["app_id"], "app_secret": old["app_secret"],
            "app_token": tok, "tables": conf_tables}
    if old.get("digest"):
        conf["digest"] = old["digest"]
    with open(CONF, "w", encoding="utf-8") as f:
        json.dump(conf, f, ensure_ascii=False, indent=1)

    print("\n已写 飞书配置.json：", json.dumps(conf_tables, ensure_ascii=False))
    print("""
下一步（界面里点，各一次）：
  1. 待办 ->「团队看板」-> 视图设置 -> 分组依据 = 状态
  2. 工作看板 ->「甘特」-> 开始 = 开始日期，结束 = 交付日期
  3. 日志 ->「记一笔」-> 表单设置 -> 勾「提交人」必填
  4. 待办 ->「加一条」-> 表单设置 -> 勾「负责人」必填
  5. 右上「分享」-> 加 6 个人 / 团队群 -> 权限给「可编辑」
然后双击 启动工作台.bat 或等每天 21:00 的日报。
""")
    return 0


if __name__ == "__main__":
    sys.exit(main())
