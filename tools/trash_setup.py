#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回收站：给四张业务表加「删除时间」，删除改成软删，14 天后自动清掉。

    python trash_setup.py            # 实际执行
    python trash_setup.py --dry-run  # 只看会做什么

做的事：
  1. 给 待办 / 工作看板 / 日志 / 未来做什么 各加一列「删除时间」（日期）
  2. 顺手把「操作记录」的动作选项补上「恢复」「清空」

可重复跑，已有字段跳过。
"""

import json
import os
import sys

from setup_bitable import Api, sel, text, num, date

ROOT = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(ROOT, "飞书配置.json")

TRASH_TABLES = [("todos", "待办"), ("board", "工作看板"),
                ("logs", "日志"), ("ideas", "未来做什么")]
TRASH_FIELD = date("删除时间")


def main():
    dry = "--dry-run" in sys.argv
    conf = json.load(open(CONF, encoding="utf-8-sig"))
    api = Api(conf["app_id"], conf["app_secret"], dry=dry)
    api.auth()
    tok = conf["app_token"]
    tables = conf.setdefault("tables", {})
    existing = {t["name"]: t["table_id"] for t in api.list_tables(tok)}

    for key, tname in TRASH_TABLES:
        tid = tables.get(key) or existing.get(tname)
        if not tid:
            print("✘ 找不到%s表，跳过" % tname)
            continue
        have = [f["field_name"] for f in api.list_fields(tok, tid)]
        if TRASH_FIELD["field_name"] in have:
            print("· %s 已有「删除时间」" % tname)
            continue
        if dry:
            print("+ 会给 %s 加「删除时间」" % tname)
            continue
        api.add_field(tok, tid, TRASH_FIELD)
        print("+ %s 加字段「删除时间」" % tname)

    # 操作记录：补两个动作选项
    aid = tables.get("audit") or existing.get("操作记录")
    if aid and not dry:
        fs = {f["field_name"]: f for f in api.list_fields(tok, aid)}
        f = fs.get("动作")
        if f:
            opts = [o["name"] for o in (f.get("property") or {}).get("options") or []]
            need = [x for x in ("恢复", "清空") if x not in opts]
            if need:
                allopts = [{"name": o} for o in opts + need]
                api.update_field(tok, aid, f["field_id"],
                                 {"field_name": "动作", "type": 3,
                                  "property": {"options": allopts}})
                print("+ 操作记录 动作选项补：%s" % "、".join(need))
            else:
                print("· 操作记录 动作选项齐全")

    if not dry:
        with open(CONF, "w", encoding="utf-8") as f:
            json.dump(conf, f, ensure_ascii=False, indent=2)
        print("\n已回写 飞书配置.json")
    print("""
下一步：
  1. 重启服务（server.py）
  2. 页面里删东西会先进「回收站」，14 天内可以恢复
""")


if __name__ == "__main__":
    main()
