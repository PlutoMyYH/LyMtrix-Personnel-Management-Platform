#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""体检：把当前团队版的状态一次性查清楚。

    python check.py

检查：配置、连接、四张表的字段与视图、写权限、日报脚本、定时任务、本地服务。
不修改任何数据（写权限那一项会建一条测试记录再删掉）。
"""

import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from setup_bitable import Api  # noqa: E402

CONF = os.path.join(ROOT, "飞书配置.json")

EXPECT = {
    "todos": (["事项", "状态", "优先级", "截止日期", "负责人", "完成日期", "项目",
               "发起人", "最后修改人", "最后修改时间", "删除时间"],
              ["看板", "团队看板", "加一条"]),
    "board": (["任务", "状态", "负责人", "开始日期", "交付日期", "进度", "是否需要协助", "项目",
               "发起人", "最后修改人", "最后修改时间", "删除时间"],
              ["团队看板", "甘特", "加一条"]),
    "logs":  (["日志标题", "日期", "提交人", "今天做了什么", "遇到的问题",
               "需要的帮助", "明天做什么", "发起人", "最后修改人", "最后修改时间", "删除时间"],
              ["记一笔", "团队日志"]),
    "ideas": (["想法 / 事项", "状态", "提出人", "时间窗",
               "发起人", "最后修改人", "最后修改时间", "删除时间"],
              ["路线图"]),
    "members": (["姓名", "角色", "部门", "状态", "加入日期"],
                ["加成员", "按角色"]),
    "projects": (["项目", "负责人", "状态", "开始日期", "交付日期", "进度"],
                 ["项目看板", "加项目"]),
    "accounts": (["用户名", "姓名", "密码哈希", "盐", "角色", "状态", "邀请码", "注册时间", "最后登录"],
                 ["加账号", "按角色"]),
    "audit": (["时间", "操作人", "动作", "对象类型", "对象标题", "对象ID", "变更", "IP"],
              ["按人看"]),
}
NAMES = {"todos": "待办", "board": "工作看板", "logs": "日志", "ideas": "未来做什么",
         "members": "成员", "projects": "项目", "accounts": "账号", "audit": "操作记录"}

ok, warn, bad = [], [], []


def mark(level, text):
    {"ok": ok, "warn": warn, "bad": bad}[level].append(text)


def report():
    """把收集到的结果打出来（本地库 / 飞书 两条路共用）。"""
    print()
    for t in ok:
        print("  ✔", t)
    for t in warn:
        print("  ⚠", t)
    for t in bad:
        print("  ✘", t)
    print()
    print("小结：%d 项正常，%d 项待办，%d 项有问题" % (len(ok), len(warn), len(bad)))
    if warn or bad:
        print("\n待办清单：")
        for t in warn + bad:
            print("  ·", t)
    return 0 if not bad else 1


def main():
    # ---- 本地数据库模式：不连飞书，检查这个 .db 能不能读写
    try:
        sys.path.insert(0, ROOT)
        from server import store_mode, normalize_conf, DB_PATH, sqlite_schema
    except Exception:
        store_mode = None
    cfg_file = os.path.join(ROOT, "config.json")
    cfg = {}
    if os.path.exists(cfg_file):
        cfg = json.load(open(cfg_file, encoding="utf-8-sig"))
    if store_mode and store_mode(cfg) == "sqlite":
        cfg = normalize_conf(cfg)
        from store_sqlite import SqliteStore
        db = cfg.get("db") or DB_PATH
        print("存储：本地 SQLite")
        print("数据库：", db)
        try:
            try:
                from server import crypto_key as _ck      # 有加密就把密钥带上
                _key = _ck(cfg, create=False)
            except Exception:
                _key = None
            st = SqliteStore(db, sqlite_schema(), key=_key)
            mark("ok", "数据库能打开（%s）" % os.path.basename(db))
        except Exception as e:
            mark("bad", "数据库打不开：%s" % e)
            return 1
        for kind in ("todos", "board", "logs", "ideas", "members", "projects", "accounts", "audit"):
            flds = st.list_fields(None, kind)
            n = len(st.list_records(None, kind))
            mark("ok" if flds else "warn", "%s：%d 个字段，%d 条记录" % (kind, len(flds), n))
        # 写测：建一条 → 改 → 删，确认增删改都通
        try:
            rid = st.create_record(None, "todos", {"事项": "__自检__"})["record"]["record_id"]
            st.update_record(None, "todos", rid, {"事项": "__自检2__"})
            st.delete_record(None, "todos", rid)
            mark("ok", "增 / 改 / 删 都能用")
        except Exception as e:
            mark("bad", "写测试失败：%s" % e)
        n_acc = len(st.list_records(None, "accounts"))
        if n_acc:
            mark("ok", "已有 %d 个账号（可以直接登录）" % n_acc)
        else:
            mark("warn", "账号表还是空的 —— 打开页面用邀请码 %s 注册第一个（超级管理员）"
                 % ((cfg.get("auth") or {}).get("invite") or "LYMTRIX"))
        mark("ok", "备份方式：复制 %s 这一个文件" % os.path.basename(db))
        return report()
    if not os.path.exists(CONF):
        print("✘ 找不到 飞书配置.json —— 先跑 team_setup.py")
        return 1
    conf = json.load(open(CONF, encoding="utf-8-sig"))

    # 1 连接
    try:
        api = Api(conf["app_id"], conf["app_secret"])
        api.auth()
        mark("ok", "应用凭证有效（app_id %s…）" % conf["app_id"][:12])
    except SystemExit as e:
        print("✘ 应用凭证无效：", e)
        return 1

    tok = conf["app_token"]
    print("Base app_token:", tok)
    try:
        tabs = {t["name"]: t["table_id"] for t in api.list_tables(tok)}
        mark("ok", "能读到 Base，共 %d 张表：%s" % (len(tabs), "、".join(tabs)))
    except SystemExit as e:
        print("✘ 读不到 Base：", e)
        return 1

    # 2 逐表检查
    for kind, (need_fields, need_views) in EXPECT.items():
        name = NAMES[kind]
        tid = conf["tables"].get(kind) or tabs.get(name)
        if not tid:
            mark("bad", "%s：配置里没有 table_id，也没在 Base 里找到" % name)
            continue
        try:
            fs = [f["field_name"] for f in api.list_fields(tok, tid)]
            vs = {v["view_name"]: v for v in api.list_views(tok, tid)}
            n = api.count_records(tok, tid)
        except SystemExit as e:
            mark("bad", "%s：读元数据失败 %s" % (name, str(e)[:80]))
            continue

        miss_f = [f for f in need_fields if f not in fs]
        miss_v = [v for v in need_views if v not in vs]
        if miss_f:
            mark("bad", "%s：缺字段 %s" % (name, "、".join(miss_f)))
        if miss_v:
            mark("bad", "%s：缺视图 %s" % (name, "、".join(miss_v)))
        if not miss_f and not miss_v:
            mark("ok", "%s：%d 字段 / %d 视图 / %d 行" % (name, len(fs), len(vs), n))

    # 3 写权限（建一条再删）
    tid = conf["tables"].get("todos")
    if tid:
        try:
            made = api.add_records(tok, tid, [{"事项": "体检自测（自动删除）", "状态": "待办"}])
            new_ids = [r.get("record_id") for r in (made or []) if r.get("record_id")]
            if not new_ids:
                # 兜底：用「建之前 vs 建之后」的差集，绝不按前 N 条盲删
                raise RuntimeError("接口没回记录 id，跳过删除以免误删真实数据")
            api.delete_records(tok, tid, new_ids)
            mark("ok", "写权限正常（建了一条又删掉，待办回到 %d 行）" % api.count_records(tok, tid))
        except SystemExit as e:
            mark("bad", "写权限被拒：%s —— 应用对这个 Base 不是「可编辑」" % str(e)[:90])

    # 4 日报
    try:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "digest.py"), "--dry"],
                           capture_output=True, text=True, encoding="utf-8", timeout=90)
        if r.returncode == 0:
            first = [l for l in r.stdout.splitlines() if l.strip()][:2]
            mark("ok", "日报脚本能跑（%s）" % (first[-1][:40] if first else ""))
        else:
            mark("bad", "日报脚本报错：%s" % (r.stderr or "")[:120])
    except Exception as e:
        mark("bad", "日报脚本跑不起来：%s" % e)

    dig = conf.get("digest") or {}
    if dig.get("webhook"):
        mark("ok", "已配 Webhook，21:00 会推群")
    else:
        mark("warn", "没有 Webhook —— 日报只会写到 日报/ 目录，不会推群")
    # 名册：成员表 > 配置里的 digest.team
    roster, where, why = [], "", ""
    mid = conf["tables"].get("members") or tabs.get("成员")
    if mid:
        try:
            for rec in api.list_records(tok, mid):
                f = rec.get("fields") or {}
                name = f.get("姓名")
                if isinstance(name, list):
                    name = "".join(seg.get("text", "") for seg in name if isinstance(seg, dict))
                status = f.get("状态")
                if isinstance(status, list):
                    status = status[0] if status else ""
                if str(status or "") == "离职":
                    continue
                if name:
                    roster.append(str(name).strip())
            where = "成员表"
        except Exception as e:
            roster, why = [], "（读成员表出错：%s）" % e
    if not roster and dig.get("team"):
        roster, where = list(dig["team"]), "配置"
    if roster:
        mark("ok", "名册 %d 人（来自%s）：%s" % (len(roster), where, "、".join(roster)))
    else:
        mark("warn", "成员表还是空的%s —— 日报算不出「谁没交」；在应用的「管理 → 成员」里加人即可" % why)

    # 6 登录与账号
    invite = ((conf.get("auth") or {}).get("invite") or "LYMTRIX")
    mark("ok", "邀请码：%s（注册时要用）" % invite)
    acc_rows = []
    aid = conf["tables"].get("accounts") or tabs.get("账号")
    if aid:
        try:
            acc_rows = api.list_records(tok, aid)
        except Exception as e:
            mark("warn", "读账号表出错：%s" % e)
    supers = 0
    for rec in acc_rows:
        f = rec.get("fields") or {}
        role = f.get("角色")
        if isinstance(role, list):
            role = role[0] if role else ""
        if str(role or "") == "超级管理员":
            supers += 1
    if not acc_rows:
        mark("warn", "还没有任何账号 —— 打开页面点「用邀请码注册」，第一个注册的就是超级管理员")
    elif not supers:
        mark("bad", "有 %d 个账号但没有超级管理员 —— 没人能管成员和项目" % len(acc_rows))
    else:
        mark("ok", "账号 %d 个，其中超级管理员 %d 个" % (len(acc_rows), supers))

    # 7 定时任务
    try:
        r = subprocess.run(["schtasks", "/Query", "/TN", "飞书团队日报", "/FO", "LIST"],
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        if r.returncode == 0:
            mark("ok", "定时任务「飞书团队日报」在：每天 21:00")
        else:
            mark("warn", "没有定时任务，日报不会自动跑")
    except Exception:
        mark("warn", "查不到定时任务状态")

    # 6 本地服务
    for port in (8790, 8787):
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/status" % port, timeout=4) as r:
                st = json.loads(r.read().decode("utf-8"))
            if st.get("ok"):
                tokid = (st.get("tables") or {}).get("app_token", "")
                mark("ok", "本地服务在线：http://127.0.0.1:%d/（指向 %s…）"
                     % (port, tokid[:12] or "mock"))
            else:
                mark("warn", "本地服务在跑（%d），但没连上 Base：%s" % (port, st.get("error")))
            break
        except Exception:
            continue
    else:
        mark("warn", "本地服务没开（双击 启动工作台.bat）")

    return report()


if __name__ == "__main__":
    sys.exit(main())
