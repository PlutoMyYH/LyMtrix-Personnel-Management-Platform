# -*- coding: utf-8 -*-
"""清空业务数据：待办、工作看板、日志、想法、项目、成员名册。

默认只统计（dry-run），加 --yes 才真删。

用法：
    python 重置数据.py                      # 只看看有多少条
    python 重置数据.py --yes                # 六个表全清
    python 重置数据.py --yes --only logs,todos   # 只清指定的表
    python 重置数据.py --yes --audit        # 连「操作记录」一起清
    python 重置数据.py --conf /opt/lymtrix/飞书配置.json --yes

不动的东西：账号表（用 重置账号.py）、飞书多维表格的表结构和字段。
"""
import json
import os
import sys

_args = sys.argv[1:]
if "--conf" in _args:
    _i = _args.index("--conf")
    if _i + 1 < len(_args):
        os.environ["LYMTRIX_CONF"] = os.path.abspath(_args[_i + 1])

import server as srv  # noqa: E402

if os.environ.get("LYMTRIX_CONF"):
    srv.CONF_PATH = os.environ["LYMTRIX_CONF"]

YES = "--yes" in _args
WITH_AUDIT = "--audit" in _args
ONLY = None
if "--only" in _args:
    _i = _args.index("--only")
    if _i + 1 < len(_args):
        ONLY = [x.strip() for x in _args[_i + 1].split(",") if x.strip()]

# kind -> 中文名（按清空顺序：先日志/想法，再待办/看板，最后项目/成员）
KINDS = [
    ("logs", "日志"),
    ("ideas", "未来/想法"),
    ("todos", "待办"),
    ("board", "工作看板"),
    ("projects", "项目"),
    ("members", "成员名册"),
]
if WITH_AUDIT:
    KINDS.append(("audit", "操作记录"))

CHUNK = 500


def main():
    if not os.path.exists(srv.CONF_PATH):
        raise SystemExit("找不到配置文件：" + srv.CONF_PATH)
    with open(srv.CONF_PATH, encoding="utf-8-sig") as f:
        conf = json.load(f)

    tables = conf.get("tables") or {}
    api = srv.Feishu(conf["app_id"], conf["app_secret"])
    app_token = conf["app_token"]

    targets = [(k, n) for k, n in KINDS if (not ONLY or k in ONLY)]
    missing = [k for k, _ in targets if not tables.get(k)]
    if missing:
        raise SystemExit("配置里缺表 id：" + ", ".join(missing))

    print("=" * 56)
    print("配置文件  %s" % srv.CONF_PATH)
    print("=" * 56)

    plan = []
    total = 0
    for kind, label in targets:
        rows = api.list_records(app_token, tables[kind])
        ids = [r["record_id"] for r in rows if r.get("record_id")]
        plan.append((kind, label, ids))
        total += len(ids)
        print("  %-10s %5d 条" % (label, len(ids)))
    print("-" * 56)
    print("  合计 %d 条" % total)

    if not YES:
        print("=" * 56)
        print("这是演练（dry-run），什么都没删。")
        print("确认要清空就再跑一次，加 --yes：")
        print("    python %s --yes" % os.path.basename(__file__))
        return

    deleted = 0
    for kind, label, ids in plan:
        if not ids:
            continue
        for i in range(0, len(ids), CHUNK):
            part = ids[i:i + CHUNK]
            api.delete_records(app_token, tables[kind], part)
            deleted += len(part)
        print("  已清 %s：%d 条" % (label, len(ids)))

    print("=" * 56)
    print("完成：共删除 %d 条记录。" % deleted)
    print("账号不受影响；成员名册清空后，去「管理 → 成员」重新加人。")


if __name__ == "__main__":
    main()
