#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""团队版 v2：补上「成员表」和「项目表」，把写死的人名全部去掉。

    python team_v2.py            # 建表 / 补字段 / 清掉演示人名
    python team_v2.py --dry-run  # 只看会做什么

做的事：
  1. 新建「成员」表：姓名 / 角色 / 部门 / 邮箱 / 状态 / 加入日期 / 备注
  2. 新建「项目」表：项目 / 负责人 / 状态 / 开始 / 交付 / 进度 / 说明
  3. 给「待办」「工作看板」补一个「项目」单选字段（选项留空，写入时自动补）
  4. 把 提交人 / 负责人 / 提出人 里的演示人名清空 —— 团队有多少人由你填
  5. table_id 回写 飞书配置.json

可重复跑，已经有的表和字段会跳过。
"""

import json
import os
import sys

from setup_bitable import Api, sel, text, num, date

ROOT = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(ROOT, "飞书配置.json")

DEPTS = ["产品", "设计", "研发", "测试", "运营", "市场", "其他"]
ROLES = ["负责人", "成员"]
STATUS = ["在职", "离职"]
PROJ_STATUS = ["规划中", "进行中", "已交付", "已暂停"]

MEMBER_FIELDS = [
    text("姓名"),
    sel("角色", ROLES, 1),
    sel("部门", DEPTS, 8),
    text("邮箱"),
    sel("状态", STATUS, 20),
    date("加入日期"),
    text("备注"),
]

PROJECT_FIELDS = [
    text("项目"),
    sel("负责人", [], 0),
    sel("状态", PROJ_STATUS, 1),
    date("开始日期"),
    date("交付日期"),
    num("进度", "0"),
    text("说明"),
]

# 需要清掉演示人名的字段
DEMO_CLEAN = [("logs", "提交人"), ("todos", "负责人"),
              ("board", "负责人"), ("ideas", "提出人")]


def main():
    dry = "--dry-run" in sys.argv
    clean_demo = "--clean-demo" in sys.argv   # 只在明确要求时删演示人名
    conf = json.load(open(CONF, encoding="utf-8-sig"))
    api = Api(conf["app_id"], conf["app_secret"], dry=dry)
    api.auth()
    tok = conf["app_token"]
    tables = conf.setdefault("tables", {})

    existing = {t["name"]: t["table_id"] for t in api.list_tables(tok)}

    # ---- 1/2 两张新表 ----
    for key, name, fields, views in (
        ("members", "成员", MEMBER_FIELDS,
         [("表格", "grid"), ("加成员", "form"), ("按角色", "kanban")]),
        ("projects", "项目", PROJECT_FIELDS,
         [("表格", "grid"), ("项目看板", "kanban"), ("加项目", "form")]),
    ):
        tid = tables.get(key) or existing.get(name)
        if tid:
            print("· %s 表已存在：%s" % (name, tid))
            api.sync_fields(tok, tid, fields)
        else:
            print("+ 建表 %s（%d 个字段）" % (name, len(fields)))
            tid = api.create_table(tok, name, fields, views[0][0], views[0][1])
            print("  -> %s" % tid)
        for vname, vtype in views[1:]:
            api.ensure_view(tok, tid, vname, vtype)
        tables[key] = tid

    # ---- 3 待办 / 工作看板补「项目」 ----
    for kind, tname in (("todos", "待办"), ("board", "工作看板")):
        tid = tables.get(kind) or existing.get(tname)
        if not tid:
            print("✘ 找不到%s表，跳过" % tname)
            continue
        have = [f["field_name"] for f in api.list_fields(tok, tid)]
        if "项目" in have:
            print("· %s 已有「项目」字段" % tname)
        else:
            api.add_field(tok, tid, sel("项目", [], 30))
            print("+ %s 加字段「项目」" % tname)

    # ---- 4 清掉演示人名（默认不动；加 --clean-demo 才执行）----
    DEMO_NAMES = {"刘宇航", "小林", "阿May", "老周", "小陈", "大鹏", "何工",
                  "阿哲", "文文", "老徐"}
    for kind, fname in (DEMO_CLEAN if clean_demo else []):
        tid = tables.get(kind) or existing.get(
            {"logs": "日志", "todos": "待办", "board": "工作看板", "ideas": "未来做什么"}[kind])
        if not tid:
            continue
        for f in api.list_fields(tok, tid):
            if f["field_name"] != fname:
                continue
            opts = (f.get("property") or {}).get("options") or []
            drop = [o for o in opts if (o.get("name") or "") in DEMO_NAMES]
            keep = [o for o in opts if (o.get("name") or "") not in DEMO_NAMES]
            if not drop:
                print("· %s.%s 没有演示人名，不动" % (kind, fname))
                break
            body = {"field_name": fname, "type": f["type"],
                    "property": {"options": keep}}
            try:
                api.update_field(tok, tid, f["field_id"], body)
                print("- %s.%s 只删演示人名 %s（保留 %d 个真实值）"
                      % (kind, fname, [o["name"] for o in drop], len(keep)))
            except SystemExit as e:
                print("⚠ %s.%s 清不动（%s），留着也不影响使用"
                      % (kind, fname, str(e)[:60]))
            break

    if not dry:
        with open(CONF, "w", encoding="utf-8") as f:
            json.dump(conf, f, ensure_ascii=False, indent=2)
        print("\n已回写 飞书配置.json")
        print("表：", json.dumps(tables, ensure_ascii=False))

    print("""
下一步：
  1. 打开飞书里的「成员」表，把自己填成 负责人（角色=负责人、状态=在职），
     再把团队成员一个个填进去 —— 应用和日报都只认这张表
  2. 「项目」表里填上在做的项目；待办/工作看板的「项目」列就能选到
  3. 重启本地服务（双击 启动工作台.bat）
""")


if __name__ == "__main__":
    main()
