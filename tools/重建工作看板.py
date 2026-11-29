#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
重建「工作看板」表。

原因：现有 工作看板 的第一个字段是「人员」（人员字段），飞书把它当主键列，
      而主键列不能改成单选、也不能留空 —— 应用里新建的工作就会变成没有名字的空白行。
      这张表当前只有一条空记录，重建代价为零。

新表字段：任务(主键) / 状态 / 阶段 / 负责人(单选) / 优先级 / 开始日期 / 交付日期
        / 进度 / 是否需要协助 / 阻塞·依赖 / 备注
新表视图：表格 / 团队看板(看板) / 甘特 / 加一条(表单)

跑法：
    python 重建工作看板.py --dry-run
    python 重建工作看板.py
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from setup_bitable import Api  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(ROOT, "飞书配置.json")

STATUS = ["待做", "本周做", "进行中", "待评审", "已完成", "已搁置"]
STAGE = ["需求", "方案", "开发", "联调", "测试", "上线", "复盘", "宣发", "搜集"]
PRI = ["P0 今天", "P1 高", "P2 中", "P3 低"]
HELP = ["需要", "不需要"]


def sel(name, options, colors=None):
    return {"field_name": name, "type": 3,
            "property": {"options": [{"name": o, "color": (colors or {}).get(o, i % 54)}
                                     for i, o in enumerate(options)]}}


def build_fields():
    return [
        {"field_name": "任务", "type": 1},
        sel("状态", STATUS, {"待做": 0, "本周做": 1, "进行中": 2, "待评审": 3,
                             "已完成": 4, "已搁置": 5}),
        sel("阶段", STAGE),
        sel("负责人", []),                      # 选项由应用写入时自动补
        sel("优先级", PRI, {"P0 今天": 0, "P1 高": 1, "P2 中": 2, "P3 低": 3}),
        {"field_name": "开始日期", "type": 5,
         "property": {"date_formatter": "yyyy/MM/dd", "auto_fill": False}},
        {"field_name": "交付日期", "type": 5,
         "property": {"date_formatter": "yyyy/MM/dd", "auto_fill": False}},
        {"field_name": "进度", "type": 2, "property": {"formatter": "0"}},
        sel("是否需要协助", HELP, {"需要": 0, "不需要": 1}),
        {"field_name": "阻塞 / 依赖", "type": 1},
        {"field_name": "备注", "type": 1},
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--keep-old", action="store_true", help="不删旧表（只新建并切换配置）")
    a = ap.parse_args()

    with open(CONF, encoding="utf-8-sig") as f:
        conf = json.load(f)
    api = Api(conf["app_id"], conf["app_secret"], dry=a.dry_run)
    api.auth()
    app_token = conf["app_token"]
    old = (conf.get("tables") or {}).get("board")

    # 表名不能重名：先把旧表改名让位，建好新表再删旧表
    if old:
        try:
            api.rename_table(app_token, old, "工作看板_旧")
        except SystemExit as e:
            print("[跳过] 旧表改名：", e)

    tid = api.create_table(app_token, "工作看板", build_fields(), "团队看板", "kanban")
    print("[建]", "工作看板 =", tid)
    api.ensure_view(app_token, tid, "表格", "grid")
    for name, vtype in (("甘特", "gantt"), ("加一条", "form")):
        api.ensure_view(app_token, tid, name, vtype)
    print("[视图]", [v.get("view_name") for v in api.list_views(app_token, tid)])

    conf.setdefault("tables", {})["board"] = tid
    if not a.dry_run:
        with open(CONF, "w", encoding="utf-8") as f:
            json.dump(conf, f, ensure_ascii=False, indent=2)
        print("[配置] tables.board ->", tid)

    if old and old != tid and not a.keep_old:
        try:
            api._req("DELETE", "/bitable/v1/apps/%s/tables/%s" % (app_token, old))
            print("[删] 旧工作看板", old)
        except SystemExit as e:
            print("[跳过] 旧表没删掉：", e)

    # 顺手清掉待办里那条只剩状态空壳的行
    todos = (conf.get("tables") or {}).get("todos")
    if todos:
        for rid in api.all_record_ids(app_token, todos):
            try:
                d = api._req("GET", "/bitable/v1/apps/%s/tables/%s/records/%s"
                             % (app_token, todos, rid))
            except SystemExit:
                continue
            fields = (d.get("data") or {}).get("record", {}).get("fields") or {}
            if not str(fields.get("事项") or "").strip():
                api.delete_records(app_token, todos, [rid])
                print("[清理] 待办空壳行", rid)

    print("完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
