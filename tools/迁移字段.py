#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把已经导入到飞书里的 Base，批量改成「该有的字段类型」。

典型用法：你先把 xlsx 导成了多维表格（Excel 没有单选类型，所以全是文本），
然后跑这个脚本，把 15 个单选列一次性转成单选，并把现有的值原地变成选项——
数据不用重录，也不用你手点 15 次。

    python 迁移字段.py --dry-run     # 先看要改哪些，不写
    python 迁移字段.py               # 真改

前提：同目录有 飞书配置.json（跑过 setup_bitable.py 就会生成）。
注意：飞书「更新字段」是**全量覆盖** options，漏掉的旧选项会被删、记录里的值会丢。
     所以本脚本一定会把「已有的值」并进选项里，不会丢数据。
"""

import json
import os
import sys

from setup_bitable import TABLES, Api, DATE_FIELDS

ROOT = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(ROOT, "飞书配置.json")

SEL_TYPE, DATE_TYPE, NUM_TYPE = 3, 5, 1


def load_conf():
    if not os.path.exists(CONF):
        sys.exit("找不到 飞书配置.json —— 先跑 setup_bitable.py，或者手动建一个：\n"
                 '{"app_id":"cli_x","app_secret":"x","app_token":"bascnX",'
                 '"tables":{"todos":"tblX","board":"tblX","logs":"tblX","ideas":"tblX"}}')
    with open(CONF, encoding="utf-8-sig") as f:
        return json.load(f)


def values_of(api, app_token, table_id, field_name):
    """读全表，收集该字段出现过的所有非空值（去重、保序）。"""
    seen = []
    for rec in api.list_records(app_token, table_id):
        v = (rec.get("fields") or {}).get(field_name)
        if isinstance(v, list):
            v = "".join(x.get("text", "") for x in v if isinstance(x, dict)) or None
        if v in (None, ""):
            continue
        v = str(v)
        if v not in seen:
            seen.append(v)
    return seen


def main():
    dry = "--dry-run" in sys.argv
    conf = load_conf()
    app_token = conf["app_token"]
    # dry-run 也走真接口（只读），只是最后不写
    api = Api(conf["app_id"], conf["app_secret"], dry=False)
    api.auth()

    plan = []
    for kind, name, fields, _view in TABLES:
        tid = (conf.get("tables") or {}).get(kind)
        if not tid:
            print("跳过（配置里没有 table_id）：", name)
            continue
        live = {f["field_name"]: f for f in api.list_fields(app_token, tid)}
        print("\n== %s  (%s)  线上 %d 个字段" % (name, tid, len(live)))

        for spec in fields:
            fname = spec["field_name"]
            cur = live.get(fname)
            if not cur:
                print("  ! 线上没有这个字段，跳过：", fname)
                continue
            cur_type = cur.get("type")
            if spec["type"] == SEL_TYPE and cur_type != SEL_TYPE:
                want = [o["name"] for o in spec["property"]["options"]]
                have = values_of(api, app_token, tid, fname)
                opts = want + [v for v in have if v not in want]
                plan.append((name, tid, cur["field_id"], fname, opts))
                print("  → 文本转单选：%-8s 现有值 %d 个，合并后选项 %d 个"
                      % (fname, len(have), len(opts)))
                extra = [v for v in have if v not in want]
                if extra:
                    print("      多出来的值（会保留成选项）：" + "、".join(extra[:5])
                          + ("…" if len(extra) > 5 else ""))
            elif spec["type"] == DATE_TYPE and cur_type != DATE_TYPE:
                print("  ? 日期字段是 %s 类型，需手工确认：%s" % (cur_type, fname))
            elif spec["type"] == 2 and cur_type != 2:
                print("  ? 数字字段是 %s 类型，需手工确认：%s" % (cur_type, fname))

    if not plan:
        print("\n没有需要改的字段——已经是目标类型了。")
        return 0

    print("\n共 %d 个字段要改。" % len(plan))
    if dry:
        print("（--dry-run 不写入）")
        return 0

    for name, tid, fid, fname, opts in plan:
        body = {"field_name": fname, "type": SEL_TYPE, "ui_type": "SingleSelect",
                "property": {"options": [{"name": o, "color": i % 55}
                                         for i, o in enumerate(opts)]}}
        api.update_field(app_token, tid, fid, body)
        print("  ✔ %s / %s -> 单选（%d 个选项）" % (name, fname, len(opts)))

    print("\n完成。回飞书刷新一下，这些列现在能点出下拉框了。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
