#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""登录与审计：建「账号」「操作记录」两张表，给四张业务表补三列痕迹。

    python auth_setup.py            # 实际执行
    python auth_setup.py --dry-run  # 只看会做什么

做的事：
  1. 新建「账号」表：用户名 / 姓名 / 密码哈希 / 盐 / 角色 / 状态 / 邀请码 / 注册时间 / 最后登录
  2. 新建「操作记录」表：时间 / 操作人 / 动作 / 对象类型 / 对象标题 / 对象ID / 变更 / IP
  3. 给 待办 / 工作看板 / 日志 / 未来做什么 补 发起人 / 最后修改人 / 最后修改时间
  4. 在 飞书配置.json 里写 auth.invite = LYMTRIX
  5. table_id 回写 飞书配置.json

可重复跑，已有的表和字段会跳过。
"""

import json
import os
import sys

from setup_bitable import Api, sel, text, num, date

ROOT = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(ROOT, "飞书配置.json")

ROLES = ["超级管理员", "成员"]
ACC_STATE = ["在职", "停用"]
ACTIONS = ["登录", "注册", "新建", "修改", "删除", "承接", "提交日志", "设置", "账号"]
OBJ_KINDS = ["待办", "工作项", "日志", "想法", "成员", "项目", "设置", "账号"]

ACCOUNT_FIELDS = [
    text("用户名"),
    text("姓名"),
    text("密码哈希"),
    text("盐"),
    sel("角色", ROLES, 0),
    sel("状态", ACC_STATE, 20),
    text("邀请码"),
    date("注册时间"),
    date("最后登录"),
]

AUDIT_FIELDS = [
    text("时间"),
    text("操作人"),
    sel("动作", ACTIONS, 0),
    sel("对象类型", OBJ_KINDS, 0),
    text("对象标题"),
    text("对象ID"),
    text("变更"),
    text("IP"),
]

TRACE_FIELDS = [text("发起人"), text("最后修改人"), date("最后修改时间")]
TRACE_TABLES = [("todos", "待办"), ("board", "工作看板"),
                ("logs", "日志"), ("ideas", "未来做什么")]

DEFAULT_INVITE = "LYMTRIX"


def main():
    dry = "--dry-run" in sys.argv
    conf = json.load(open(CONF, encoding="utf-8-sig"))
    api = Api(conf["app_id"], conf["app_secret"], dry=dry)
    api.auth()
    tok = conf["app_token"]
    tables = conf.setdefault("tables", {})
    existing = {t["name"]: t["table_id"] for t in api.list_tables(tok)}

    # ---- 1/2 两张新表 ----
    for key, name, fields, views in (
        ("accounts", "账号", ACCOUNT_FIELDS,
         [("表格", "grid"), ("加账号", "form"), ("按角色", "kanban")]),
        ("audit", "操作记录", AUDIT_FIELDS,
         [("表格", "grid"), ("按人看", "kanban")]),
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

    # ---- 3 四张业务表补三个痕迹字段 ----
    for key, tname in TRACE_TABLES:
        tid = tables.get(key) or existing.get(tname)
        if not tid:
            print("✘ 找不到%s表，跳过" % tname)
            continue
        have = [f["field_name"] for f in api.list_fields(tok, tid)]
        for f in TRACE_FIELDS:
            if f["field_name"] in have:
                print("· %s 已有「%s」" % (tname, f["field_name"]))
                continue
            api.add_field(tok, tid, f)
            print("+ %s 加字段「%s」" % (tname, f["field_name"]))

    # ---- 4 邀请码 ----
    auth = conf.setdefault("auth", {})
    if auth.get("invite"):
        print("· 邀请码已存在：%s" % auth["invite"])
    else:
        auth["invite"] = DEFAULT_INVITE
        print("+ 写入邀请码 %s" % DEFAULT_INVITE)

    if not dry:
        with open(CONF, "w", encoding="utf-8") as f:
            json.dump(conf, f, ensure_ascii=False, indent=2)
        print("\n已回写 飞书配置.json")
        print("表：", json.dumps(tables, ensure_ascii=False))

    print("""
下一步：
  1. 重启服务（双击 启动工作台.bat 或 局域网访问.bat）
  2. 打开页面会先让你注册 —— 第一个注册的人自动是「超级管理员」
  3. 注册时填真实姓名；登录账号只能用英文+数字（张三丰 → zhangsan）
""")


if __name__ == "__main__":
    main()
