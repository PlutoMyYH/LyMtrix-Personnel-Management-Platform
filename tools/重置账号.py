# -*- coding: utf-8 -*-
"""清空账号表（用户账号全部删除）。

用法（先看，再删）：
    python 重置账号.py                 # 只列出，不动手（默认 dry-run）
    python 重置账号.py --yes           # 真的删
    python 重置账号.py --yes --keep yuhang    # 保留某个账号不删
    python 重置账号.py --conf /opt/lymtrix/飞书配置.json --yes

删完之后：下次打开页面，第一个注册的人自动成为超级管理员（邀请码不变）。
业务数据（待办 / 看板 / 日志 / 想法 / 项目 / 成员名册）不受影响。
"""
import os
import sys
import json

# 允许 --conf 指定配置文件（和 server.py 一致）
_args = sys.argv[1:]
if "--conf" in _args:
    _i = _args.index("--conf")
    if _i + 1 < len(_args):
        os.environ["LYMTRIX_CONF"] = os.path.abspath(_args[_i + 1])

import server as srv  # noqa: E402

if os.environ.get("LYMTRIX_CONF"):
    srv.CONF_PATH = os.environ["LYMTRIX_CONF"]

YES = "--yes" in _args
KEEP = []
if "--keep" in _args:
    _i = _args.index("--keep")
    if _i + 1 < len(_args):
        KEEP = [x.strip().lower() for x in _args[_i + 1].split(",") if x.strip()]


def main():
    if not os.path.exists(srv.CONF_PATH):
        raise SystemExit("找不到配置文件：" + srv.CONF_PATH)
    with open(srv.CONF_PATH, encoding="utf-8-sig") as f:
        conf = json.load(f)

    tables = conf.get("tables") or {}
    tid = tables.get("accounts")
    if not tid:
        raise SystemExit("配置里没有 accounts 表 id，先跑 auth_setup.py")

    api = srv.Feishu(conf["app_id"], conf["app_secret"])
    app_token = conf["app_token"]

    rows = api.list_records(app_token, tid)
    print("=" * 56)
    print("配置文件  %s" % srv.CONF_PATH)
    print("账号表    %s" % tid)
    print("现有账号  %d 个" % len(rows))
    print("-" * 56)
    for r in rows:
        f = srv.decode("accounts", r)
        print("  %-14s %-8s %s" % (f.get("user", ""), f.get("name", ""), f.get("role", "")))
    print("=" * 56)

    if not YES:
        print("这是演练（dry-run），什么都没删。")
        print("确认要清空就再跑一次，加 --yes：")
        print("    python %s --yes" % os.path.basename(__file__))
        return

    victims = []
    for r in rows:
        f = srv.decode("accounts", r)
        u = (f.get("user") or "").strip().lower()
        if u and u in KEEP:
            print("  跳过（--keep）：%s" % u)
            continue
        victims.append(r["record_id"])

    if not victims:
        print("没有要删的账号。")
        return

    api.delete_records(app_token, tid, victims)
    print("已删除 %d 个账号。" % len(victims))
    print("下一步：打开网页，用第一个账号注册 —— 它自动成为超级管理员。")


if __name__ == "__main__":
    main()
