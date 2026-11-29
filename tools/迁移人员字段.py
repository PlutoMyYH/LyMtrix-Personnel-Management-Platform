#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把四个「人员」字段改成「单选」（下拉 6 个名字）。

为什么要改：
    飞书人员字段写入必须是真实 open_id（[{"id":"ou_xxx"}]），
    实测写名字一律 UserFieldConvFail (code=1254066)；
    要拿 open_id 得再加通讯录只读权限 contact:contact.base:readonly 并重新发布版本。
    7 人团队用单选更省事：应用层能直接写、能按人分组看板、导出就是人名。

改哪些：
    待办.负责人 / 看板.负责人 / 看板.指派给 / 日志.提交人 / 未来.提出人
    已经出现过的名字会保留成选项；没有就建空选项表，之后写入时自动补。

跑法：
    python 迁移人员字段.py --dry-run     # 只看改什么
    python 迁移人员字段.py               # 真改
    python 迁移人员字段.py --names 张三,李四   # 顺便预置 6 个名字
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from setup_bitable import Api  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(ROOT, "飞书配置.json")

# (表, 字段名)
TARGETS = [
    ("todos", "负责人"),
    ("board", "负责人"),
    ("board", "指派给"),
    ("logs", "提交人"),
    ("ideas", "提出人"),
]
PERSON_TYPE = 11
SELECT_TYPE = 3


def load_conf():
    if not os.path.exists(CONF):
        sys.exit("找不到 飞书配置.json")
    with open(CONF, encoding="utf-8-sig") as f:
        return json.load(f)


def existing_names(api, app_token, tid, fname, fields):
    """把已有记录里的人员名字捞出来，避免改类型时丢数据。"""
    out = []
    try:
        rows = api._req("POST", "/bitable/v1/apps/%s/tables/%s/records/search?page_size=500"
                        % (app_token, tid), {}).get("data", {}).get("items") or []
    except SystemExit:
        return out
    for r in rows:
        v = (r.get("fields") or {}).get(fname)
        for item in (v or []) if isinstance(v, list) else [v]:
            if isinstance(item, dict):
                n = item.get("name") or item.get("text")
            else:
                n = item
            if n and n not in out:
                out.append(str(n))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", default="", help="逗号分隔，预置成下拉选项")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    conf = load_conf()
    api = Api(conf["app_id"], conf["app_secret"], dry=a.dry_run)
    api.auth()
    app_token = conf["app_token"]
    preset = [x.strip() for x in a.names.replace("，", ",").split(",") if x.strip()]

    changed = 0
    for kind, fname in TARGETS:
        tid = (conf.get("tables") or {}).get(kind)
        if not tid:
            print("跳过 %s.%s（配置里没这张表）" % (kind, fname))
            continue
        live = api.list_fields(app_token, tid)
        field = next((f for f in live if f.get("field_name") == fname), None)
        if not field:
            print("跳过 %s.%s（表里没这个字段）" % (kind, fname))
            continue
        if field.get("type") != PERSON_TYPE:
            print("已是 type=%s，不动 %s.%s" % (field.get("type"), kind, fname))
            continue

        names = []
        for n in preset + existing_names(api, app_token, tid, fname, field):
            if n not in names:
                names.append(n)
        options = [{"name": n, "color": i % 54} for i, n in enumerate(names)]
        body = {"field_name": fname, "type": SELECT_TYPE,
                "property": {"options": options}}
        print("%s %s.%s：人员 -> 单选，选项 %s"
              % ("[dry]" if a.dry_run else "[改]", kind, fname,
                 [o["name"] for o in options] or "（空，写入时自动补）"))
        api.update_field(app_token, tid, field["field_id"], body)
        changed += 1

    print("-" * 52)
    print("改完 %d 个字段。" % changed if changed else "没有需要改的字段。")
    if changed and not a.dry_run:
        print("提示：以后要让应用写入新名字，跑 server.py 时会自动往选项里补。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
