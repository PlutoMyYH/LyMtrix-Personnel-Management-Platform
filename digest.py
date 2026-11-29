#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
团队日报 · 每日汇总推送

把当天 6 个人的日志并成一份，推到你飞书里（群自定义机器人 webhook）。
没有配 webhook 时，退化为写到 日报/YYYY-MM-DD.md，不影响使用。

用法：
    python digest.py                # 汇总今天，推
    python digest.py --date 11-23   # 指定某天（也接受 2026-11-23）
    python digest.py --dry          # 只打印，不推送、不写文件

配置（飞书配置.json 里加一段，可缺省）：
    "digest": {
        "webhook": "https://open.feishu.cn/open-apis/bot/v2/hook/xxxx",
        "team": ["张三", "李四", "王五", "赵六", "钱七", "孙八"],
        "title": "团队日报"
    }
"""

import datetime as dt
import io
import json
import os
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from server import (Feishu, decode, CONF_PATH, sqlite_schema,   # noqa: E402
                    store_mode, normalize_conf, DB_PATH)

OUT_DIR = os.path.join(ROOT, "日报")


def open_store(conf):
    """按配置返回存储客户端：本地 sqlite（默认）或飞书多维表格。"""
    if store_mode(conf) == "sqlite":
        from store_sqlite import SqliteStore
        try:
            from server import crypto_key as _ck         # 有加密就把密钥带上
            _key = _ck(conf, create=False)
        except Exception:
            _key = None
        return SqliteStore(conf.get("db") or DB_PATH, sqlite_schema(), key=_key)
    return Feishu(conf["app_id"], conf["app_secret"])


def parse_date(arg):
    today = dt.date.today()
    # 提交时段默认到 23:59，汇总一般放在次日凌晨跑：00:00–06:00 之间默认算「昨天」
    if not (arg or "").strip() and dt.datetime.now().hour < 6:
        today = today - dt.timedelta(days=1)
        return today
    if not arg:
        return today
    s = arg.strip()
    for fmt in ("%Y-%m-%d", "%m-%d"):
        try:
            d = dt.datetime.strptime(s, fmt).date()
            if fmt == "%m-%d":
                d = d.replace(year=today.year)
            return d
        except ValueError:
            continue
    raise SystemExit("日期看不懂：%s（用 2026-11-24 或 11-24）" % arg)


def fetch(conf, date):
    api = open_store(conf)
    tok = conf["app_token"]
    T = conf["tables"]

    logs = [decode("logs", r) for r in api.list_records(tok, T["logs"])]
    todos = [decode("todos", r) for r in api.list_records(tok, T["todos"])]
    board = [decode("board", r) for r in api.list_records(tok, T["board"])]

    # 名册：优先读「成员」表（在职），读不到再回退配置里的 digest.team
    roster = []
    if T.get("members"):
        try:
            for r in api.list_records(tok, T["members"]):
                m = decode("members", r)
                if (m.get("status") or "在职") == "在职" and m.get("name"):
                    roster.append(m["name"])
        except Exception:
            roster = []

    ymd = date.strftime("%Y-%m-%d")
    today_logs = [l for l in logs if (l.get("date") or "")[:10] == ymd]

    def d(s):
        try:
            return dt.date.fromisoformat((s or "")[:10])
        except ValueError:
            return None

    week_end = date + dt.timedelta(days=(7 - date.isoweekday()))
    open_todos = [t for t in todos if not t.get("done")]
    stats = {
        "due_today": len([t for t in open_todos if d(t.get("due")) and d(t["due"]) <= date]),
        "doing": len([b for b in board if b.get("status") == "进行中"]),
        "due_week": len([b for b in board if b.get("status") != "已完成"
                         and d(b.get("end")) and date < d(b["end"]) <= week_end]),
        "done_today": len([t for t in todos if d(t.get("done_at")) == date]),
    }
    return today_logs, stats, week_end, roster


def person_of(log):
    p = log.get("submitter") or log.get("提交人") or ""
    return p or "未署名"


def build(date, logs, stats, conf, roster=None):
    dig = conf.get("digest") or {}
    team = roster or dig.get("team") or []
    title = dig.get("title") or "团队日报"
    wd = "一二三四五六日"[date.weekday()]

    submitters = []
    blocks = []
    blocks_lack = []
    blocks_help = []

    for l in sorted(logs, key=lambda x: person_of(x)):
        who = person_of(l)
        if who not in submitters:
            submitters.append(who)
        lack = (l.get("block") or "").strip()
        if lack and lack != "—":
            blocks_lack.append("- **%s**：%s" % (who, lack))
        help_ = (l.get("help") or "").strip()
        if help_ and help_ != "—":
            blocks_help.append("- **%s**：%s" % (who, help_))
        lines = []
        for label, key in (("今天做了什么", "done"),
                           ("明天做什么", "next")):
            v = (l.get(key) or "").strip()
            if v and v != "—":
                lines.append("　%s：%s" % (label, v))
        blocks.append("**%s**\n%s" % (who, "\n".join(lines) or "　（空）"))

    missing = [n for n in team if n not in submitters]

    head = "**提交 %d 人%s**" % (
        len(submitters),
        ("　｜　未交：%s" % "、".join(missing)) if missing else "")
    if not submitters:
        head = "**今天还没有人交日志**" + (
            "（应到 %d 人）" % len(team) if team else "")

    parts = [head]
    if blocks_help:
        parts.append("**🙋 需要帮助**\n" + "\n".join(blocks_help))
    if blocks_lack:
        parts.append("**⚠ 遇到的问题**\n" + "\n".join(blocks_lack))
    parts.extend(blocks)
    parts.append(
        "**团队数据**\n今日到期 %d　进行中 %d　本周交付 %d　今日完成 %d"
        % (stats["due_today"], stats["doing"], stats["due_week"], stats["done_today"]))

    body = "\n\n".join(parts)
    return "%s · %s 周%s" % (title, date.strftime("%m-%d"), wd), body


def push(webhook, title, body, workbench=""):
    elements = [{"tag": "div", "text": {"tag": "lark_md", "content": body}}]
    if workbench:
        elements.append({"tag": "hr"})
        elements.append({
            "tag": "action",
            "actions": [{
                "tag": "button",
                "text": {"tag": "plain_text", "content": "打开团队工作台"},
                "type": "primary",
                "url": workbench,
            }],
        })
    card = {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": "blue",
            },
            "elements": elements,
        },
    }
    data = json.dumps(card, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(webhook, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    args = sys.argv[1:]
    dry = "--dry" in args
    date_arg = ""
    if "--date" in args:
        i = args.index("--date")
        if i + 1 < len(args):
            date_arg = args[i + 1]
    date = parse_date(date_arg)

    # 配置位置：--conf > 环境变量 > 默认（程序目录）
    global CONF_PATH
    if "--conf" in args:
        i = args.index("--conf")
        if i + 1 < len(args):
            CONF_PATH = os.path.abspath(args[i + 1])
    elif os.environ.get("LYMTRIX_CONF"):
        CONF_PATH = os.path.abspath(os.environ["LYMTRIX_CONF"])

    conf = {}
    if os.path.exists(CONF_PATH):
        with open(CONF_PATH, encoding="utf-8-sig") as f:
            conf = json.load(f)
    elif store_mode({}) != "sqlite":          # 飞书模式必须有配置
        raise SystemExit("找不到配置文件：" + CONF_PATH)

    # 本地数据库：--db > 环境变量 > 配置里的 db > 程序目录 工作台.db
    if "--db" in args:
        i = args.index("--db")
        if i + 1 < len(args):
            conf["db"] = os.path.abspath(args[i + 1])
    elif os.environ.get("LYMTRIX_DB"):
        conf["db"] = os.path.abspath(os.environ["LYMTRIX_DB"])
    conf = normalize_conf(conf)

    logs, stats, _, roster = fetch(conf, date)
    title, body = build(date, logs, stats, conf, roster)

    print("=" * 56)
    print(title)
    print("-" * 56)
    print(body)
    print("=" * 56)

    if dry:
        print("（--dry：不推送、不写文件）")
        return 0

    webhook = ((conf.get("digest") or {}).get("webhook") or "").strip()
    workbench = ((conf.get("digest") or {}).get("workbench") or "").strip()
    if webhook:
        try:
            r = push(webhook, title, body, workbench)
            code = r.get("code", r.get("StatusCode", 0))
            if code in (0, 200):
                print("已推送飞书群 ✔")
            else:
                print("推送返回异常：", json.dumps(r, ensure_ascii=False)[:200])
        except Exception as e:
            print("推送失败：%s" % e)
            webhook = ""      # 落到写文件
    if not webhook:
        os.makedirs(OUT_DIR, exist_ok=True)
        path = os.path.join(OUT_DIR, date.strftime("%Y-%m-%d") + ".md")
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("# %s\n\n%s\n" % (title, body))
        print("没配 webhook，已存到：%s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
