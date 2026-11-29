#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一键在飞书里建好这套多维表格（4 张表 + 3 个视图 + 示例数据）。

用法
----
# 0) 先看要发什么请求，不联网
python setup_bitable.py --app-id cli_xxx --app-secret xxx --dry-run

# 1) 全自动：脚本自己新建一个 Base（建在应用自己的空间里）
python setup_bitable.py --app-id cli_xxx --app-secret xxx

# 2) 推荐：你在飞书里先手动建一个空的多维表格，
#    把它「添加文档应用」授权给这个应用，再把 app_token 传进来
python setup_bitable.py --app-id cli_xxx --app-secret xxx --app-token bascnXXXXXX

# 不想灌示例数据
python setup_bitable.py ... --no-data

app_id / app_secret 从飞书开放平台「自建应用 → 凭证与基础信息」取。
需要开通权限（任一即可）：bitable:app
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
OPEN_API = "https://open.feishu.cn/open-apis"
CONF_PATH = os.path.join(ROOT, "飞书配置.json")
SEED_PATH = os.path.join(ROOT, "种子数据.json")

PRI = ["P0 今天", "P1 高", "P2 中", "P3 低"]

# 表结构：字段名与 server.py 的 FIELDS 必须一致
TEXT, NUM, SEL, DATE = 1, 2, 3, 5


def sel(name, options, color0=0):
    return {"field_name": name, "type": SEL, "ui_type": "SingleSelect",
            "property": {"options": [{"name": o, "color": (color0 + i) % 55}
                                     for i, o in enumerate(options)]}}


def num(name, fmt="0.0"):
    return {"field_name": name, "type": NUM, "ui_type": "Number",
            "property": {"formatter": fmt}}


def date(name):
    return {"field_name": name, "type": DATE, "ui_type": "DateTime",
            "property": {"date_formatter": "yyyy/MM/dd", "auto_fill": False}}


def text(name):
    return {"field_name": name, "type": TEXT}


TABLES = [
    ("todos", "待办", [
        text("事项"),
        sel("状态", ["待办", "进行中", "已完成", "搁置", "已取消"], 1),
        sel("优先级", PRI, 6),
        date("截止日期"),
        sel("场景", ["工作", "个人", "学习", "生活", "健康"], 12),
        num("预计分钟", "0"),
        sel("来源", ["会议", "邮件", "IM", "自己", "他人委托"], 18),
        text("备注"),
    ], ("看板", "kanban")),

    ("board", "工作看板", [
        text("任务"),
        sel("状态", ["待做", "本周做", "进行中", "待评审", "已完成", "已搁置"], 1),
        sel("阶段", ["需求", "方案", "开发", "联调", "测试", "上线", "复盘"], 22),
        sel("项目", ["客户自助开通", "数据看板", "官网改版", "工单系统"], 30),
        text("负责人"),
        sel("优先级", PRI, 6),
        date("开始日期"),
        date("交付日期"),
        num("进度", "0"),
        text("阻塞 / 依赖"),
        num("估算人日"),
        num("实际人日"),
    ], ("甘特", "gantt")),

    ("logs", "日志", [
        text("日志标题"),
        date("日期"),
        sel("类型", ["日报", "周报", "随手记", "复盘"], 1),
        text("今日完成"),
        text("进行中"),
        text("卡点与求助"),
        text("明日计划"),
        sel("精力状态", ["充沛", "正常", "疲惫", "透支"], 36),
        text("关联任务"),
        num("工时(h)"),
    ], None),

    ("ideas", "未来做什么", [
        text("想法 / 事项"),
        sel("类型", ["学习", "副业", "项目", "职业", "生活", "健康", "兴趣"], 1),
        sel("状态", ["灵感", "评估中", "已排期", "进行中", "已完成", "已放弃"], 8),
        sel("价值", ["高", "中", "低"], 40),
        sel("成本", ["高", "中", "低"], 44),
        sel("时间窗", ["3 个月内", "半年内", "今年内", "明年", "说不准"], 48),
        date("预想开始"),
        text("触发条件"),
        text("第一步"),
    ], ("路线图", "kanban")),
]

# 示例数据的字段映射（种子数据.json 里的 key -> 飞书字段名）
MAP = {
    "todos": {"title": "事项", "status": "状态", "pri": "优先级", "due": "截止日期",
              "scene": "场景", "mins": "预计分钟", "src": "来源", "note": "备注"},
    "board": {"title": "任务", "status": "状态", "stage": "阶段", "project": "项目",
              "owner": "负责人", "pri": "优先级", "start": "开始日期", "end": "交付日期",
              "pct": "进度", "block": "阻塞 / 依赖", "est": "估算人日", "act": "实际人日"},
    "logs": {"title": "日志标题", "date": "日期", "type": "类型", "done": "今日完成",
             "doing": "进行中", "block": "卡点与求助", "next": "明日计划",
             "energy": "精力状态", "rel": "关联任务", "hours": "工时(h)"},
    "ideas": {"title": "想法 / 事项", "type": "类型", "status": "状态", "value": "价值",
              "cost": "成本", "win": "时间窗", "start": "预想开始",
              "trigger": "触发条件", "first": "第一步"},
}
DATE_FIELDS = {"截止日期", "开始日期", "交付日期", "日期", "预想开始"}


def to_ms(ymd):
    if not ymd:
        return None
    try:
        t = time.strptime(str(ymd)[:10], "%Y-%m-%d")
    except ValueError:
        return None
    return int(time.mktime(t) * 1000)


def seed_fields(kind, row):
    out = {}
    for js_key, fname in MAP[kind].items():
        if js_key not in row:
            continue
        v = row[js_key]
        if fname in DATE_FIELDS:
            ms = to_ms(v)
            if ms:
                out[fname] = ms
        elif isinstance(v, (int, float)):
            out[fname] = v
        elif v not in ("", None):
            out[fname] = str(v)
    return out


class Api:
    """直接对官方接口说话；--dry-run 时只打印。"""

    def __init__(self, app_id, app_secret, dry=False):
        self.app_id, self.app_secret, self.dry = app_id, app_secret, dry
        self.token = None
        self.log = []

    def _req(self, method, path, body=None, auth=True):
        if self.dry:
            self.log.append({"method": method, "path": path, "body": body})
            return self._fake(path, body)
        headers = {"Content-Type": "application/json; charset=utf-8"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if auth:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(OPEN_API + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                payload = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            raise SystemExit("接口报错 %s %s\nHTTP %s %s" % (method, path, e.code, raw[:500]))
        except urllib.error.URLError as e:
            raise SystemExit("连不上 open.feishu.cn：%s" % e.reason)
        if payload.get("code") not in (0, None):
            raise SystemExit("接口报错 %s %s\ncode=%s msg=%s"
                             % (method, path, payload.get("code"), payload.get("msg")))
        return payload

    def _fake(self, path, body):
        """dry-run 的假响应，够脚本往下走。"""
        if path.endswith("/tenant_access_token/internal"):
            return {"code": 0, "tenant_access_token": "t-DRYRUN", "expire": 7200}
        if path == "/bitable/v1/apps":
            return {"code": 0, "data": {"app": {"app_token": "bascnDRYRUN",
                                                "default_table_id": "tblDRYRUN0",
                                                "url": "https://example.feishu.cn/base/bascnDRYRUN"}}}
        if path.endswith("/tables"):
            return {"code": 0, "data": {"table_id": "tblDRYRUN" + str(len(self.log))}}
        if path.endswith("/views"):
            return {"code": 0, "data": {"view": {"view_id": "vewDRYRUN"}}}
        if "/records/batch_create" in path:
            n = len((body or {}).get("records") or [])
            return {"code": 0, "data": {"records": [{"record_id": "recDRY%d" % i} for i in range(n)]}}
        if path.endswith("/fields"):
            return {"code": 0, "data": {"field": {"field_id": "fldDRYRUN"}}}
        return {"code": 0, "data": {}}

    # --- 具体动作
    def auth(self):
        p = self._req("POST", "/auth/v3/tenant_access_token/internal",
                      {"app_id": self.app_id, "app_secret": self.app_secret}, auth=False)
        self.token = p["tenant_access_token"]
        return self.token

    def create_base(self, name):
        p = self._req("POST", "/bitable/v1/apps",
                      {"name": name, "time_zone": "Asia/Shanghai"})
        return p["data"]["app"]

    def list_tables(self, app_token):
        p = self._req("GET", "/bitable/v1/apps/%s/tables?page_size=100" % app_token)
        return p["data"].get("items") or []

    def create_table(self, app_token, name, fields, view_name, view_type):
        body = {"table": {"name": name, "default_view_name": "表格",
                          "fields": fields}}
        p = self._req("POST", "/bitable/v1/apps/%s/tables" % app_token, body)
        tid = p["data"]["table_id"]
        if view_name and view_type and view_type != "grid":
            self.ensure_view(app_token, tid, view_name, view_type)
        return tid

    def list_views(self, app_token, table_id):
        p = self._req("GET", "/bitable/v1/apps/%s/tables/%s/views?page_size=100"
                      % (app_token, table_id))
        return p["data"].get("items") or []

    def ensure_view(self, app_token, table_id, name, vtype):
        """同名视图已存在就不重复建（飞书会报 ViewNameDuplicated）"""
        for v in self.list_views(app_token, table_id):
            if v.get("view_name") == name:
                return v.get("view_id")
        return self.create_view(app_token, table_id, name, vtype)

    def create_view(self, app_token, table_id, name, vtype):
        p = self._req("POST", "/bitable/v1/apps/%s/tables/%s/views" % (app_token, table_id),
                      {"view_name": name, "view_type": vtype})
        return (p["data"].get("view") or {}).get("view_id")

    def add_records(self, app_token, table_id, rows):
        p = self._req("POST", "/bitable/v1/apps/%s/tables/%s/records/batch_create"
                      % (app_token, table_id),
                      {"records": [{"fields": r} for r in rows]})
        return p["data"].get("records") or []

    def list_records(self, app_token, table_id):
        """整表所有记录（带 fields），失败回落 POST search。"""
        items, token = [], ""
        while True:
            q = "?page_size=500" + ("&page_token=" + token if token else "")
            try:
                d = self._req("GET", "/bitable/v1/apps/%s/tables/%s/records%s"
                              % (app_token, table_id, q))["data"]
            except Exception:
                d = self._req("POST", "/bitable/v1/apps/%s/tables/%s/records/search%s"
                              % (app_token, table_id, q), {})["data"]
            items += d.get("items") or []
            token = d.get("page_token") or ""
            if not d.get("has_more") or not token:
                break
        return items

    def count_records(self, app_token, table_id):
        p = self._req("POST", "/bitable/v1/apps/%s/tables/%s/records/search?page_size=1"
                      % (app_token, table_id), {})
        return p["data"].get("total", 0)

    def all_record_ids(self, app_token, table_id):
        ids, token = [], ""
        while True:
            q = "?page_size=500" + ("&page_token=" + token if token else "")
            p = self._req("POST", "/bitable/v1/apps/%s/tables/%s/records/search%s"
                          % (app_token, table_id, q), {})
            d = p["data"]
            ids += [r["record_id"] for r in (d.get("items") or [])]
            token = d.get("page_token") or ""
            if not d.get("has_more") or not token:
                break
        return ids

    def delete_records(self, app_token, table_id, ids):
        for i in range(0, len(ids), 500):
            self._req("POST", "/bitable/v1/apps/%s/tables/%s/records/batch_delete"
                      % (app_token, table_id), {"records": ids[i:i + 500]})

    def rename_table(self, app_token, table_id, name):
        return self._req("PATCH", "/bitable/v1/apps/%s/tables/%s" % (app_token, table_id),
                         {"name": name})

    def rename_field(self, app_token, table_id, field, name):
        # 飞书 PUT fields/{id} 是「整字段替换」，body 必须带 type，否则 99992402 field validation failed
        body = {"field_name": name, "type": field.get("type", 1)}
        if field.get("property"):
            body["property"] = field["property"]
        return self._req("PUT", "/bitable/v1/apps/%s/tables/%s/fields/%s"
                         % (app_token, table_id, field["field_id"]), body)

    def add_field(self, app_token, table_id, field):
        return self._req("POST", "/bitable/v1/apps/%s/tables/%s/fields" % (app_token, table_id),
                         field)

    def update_field(self, app_token, table_id, field_id, body):
        """改字段类型/选项。注意飞书是全量覆盖 property，options 漏一个就删一个。"""
        return self._req("PUT", "/bitable/v1/apps/%s/tables/%s/fields/%s"
                         % (app_token, table_id, field_id), body)

    def sync_fields(self, app_token, table_id, fields):
        """把一张已有表补齐成 spec 里的字段（只增不改：已存在的同名字段跳过，不覆盖数据）"""
        live = self.list_fields(app_token, table_id)
        have = {f.get("field_name"): f for f in live}
        if live:
            first = live[0]
            want = fields[0]["field_name"]
            if first.get("field_name") != want:
                self.rename_field(app_token, table_id, first, want)
                have.pop(first.get("field_name"), None)
                have[want] = first
        for f in fields[1:]:
            if f["field_name"] not in have:
                self.add_field(app_token, table_id, f)

    def list_fields(self, app_token, table_id):
        p = self._req("GET", "/bitable/v1/apps/%s/tables/%s/fields?page_size=100"
                      % (app_token, table_id))
        return p["data"].get("items") or []


def load_seed():
    if not os.path.exists(SEED_PATH):
        return {}
    with open(SEED_PATH, encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-id", required=True)
    ap.add_argument("--app-secret", required=True)
    ap.add_argument("--app-token", default="", help="已有 Base 的 app_token；不传就新建一个")
    ap.add_argument("--name", default="个人工作台", help="新建 Base 的名字")
    ap.add_argument("--no-data", action="store_true", help="不灌示例数据")
    ap.add_argument("--dry-run", action="store_true", help="只打印请求，不联网")
    a = ap.parse_args()

    api = Api(a.app_id, a.app_secret, dry=a.dry_run)
    api.auth()

    result = {"app_id": a.app_id, "app_secret": a.app_secret, "tables": {}}
    existing = {}

    if a.app_token:
        app_token = a.app_token
        print("用已有 Base：", app_token)
        for t in api.list_tables(app_token):
            existing[t.get("name")] = t.get("table_id")
        for name, tid in list(existing.items()):
            spec = next((x for x in TABLES if x[1] == name), None)
            if spec:
                api.sync_fields(app_token, tid, spec[2])
                if spec[3] and spec[3][1] != "grid":
                    api.ensure_view(app_token, tid, spec[3][0], spec[3][1])
                print("  补齐字段/视图：", name)
        result["app_token"] = app_token
    else:
        app = api.create_base(a.name)
        app_token = app["app_token"]
        result["app_token"] = app_token
        result["url"] = app.get("url", "")
        print("已新建 Base：", app_token, app.get("url", ""))
        default_tid = app.get("default_table_id")
        # 把默认表改造成「待办」：改表名 + 改主字段名 + 补字段
        if default_tid:
            spec = TABLES[0]
            api.rename_table(app_token, default_tid, spec[1])
            flds = api.list_fields(app_token, default_tid)
            if flds:
                api.rename_field(app_token, default_tid, flds[0], spec[2][0]["field_name"])
            for f in spec[2][1:]:
                api.add_field(app_token, default_tid, f)
            if spec[3]:
                api.create_view(app_token, default_tid, spec[3][0], spec[3][1])
            existing[spec[1]] = default_tid
            print("  默认表 -> 待办  ✔")

    seed = load_seed()
    for kind, name, fields, view in TABLES:
        tid = existing.get(name)
        if tid:
            print("  表已存在，跳过建表：", name)
        else:
            tid = api.create_table(app_token, name, fields, view and view[0], view and view[1])
            print("  建表：", name, "->", tid)
        result["tables"][kind] = tid
        if not a.no_data and seed.get(kind):
            rows = [seed_fields(kind, r) for r in seed[kind]]
            n = api.count_records(app_token, tid)
            if n:
                print("    表里已有 %d 行，跳过灌数据" % n)
            else:
                api.add_records(app_token, tid, rows)
                print("    灌入 %d 行示例数据" % len(rows))

    if a.dry_run:
        print("\n--- dry-run：将发出 %d 个请求 ---" % len(api.log))
        for i, r in enumerate(api.log, 1):
            body = json.dumps(r["body"], ensure_ascii=False)
            print("%2d. %-6s %s" % (i, r["method"], r["path"]))
            if len(body) > 240:
                body = body[:240] + " …(%d 字符)" % len(body)
            print("     " + body)
        print("\n（dry-run 不写 飞书配置.json）")
        return 0

    # 合并写回：已有配置里的 auth / digest / settings 不能被这次建表覆盖掉
    merged = {}
    if os.path.isfile(CONF_PATH):
        try:
            with open(CONF_PATH, encoding="utf-8") as f:
                merged = json.load(f) or {}
        except Exception:
            merged = {}
    merged.update(result)
    merged["tables"] = dict(merged.get("tables") or {}, **(result.get("tables") or {}))
    with open(CONF_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=1)
    print("\n已写 飞书配置.json")

    print("""
下一步（只做一次，约 1 分钟）：
  1. python server.py          然后打开 http://127.0.0.1:8787/
     手机同一 WiFi 上打开 http://<这台机器 IP>:8787/ 也能用（需把 host 改成 0.0.0.0）
  2. 这三个视图的分组 / 起止日期，飞书 API 不开放，要在网页里手点一下：
     · 待办「看板」   -> 视图设置 -> 分组依据 = 状态
     · 工作看板「甘特」-> 开始日期 = 开始日期，结束日期 = 交付日期
     · 日志           -> 新建日历视图，日期字段 = 日期
  3. 想让别人也能看：把这个 Base 在飞书里「添加文档应用」授权给同一个应用。
""")
    return 0


if __name__ == "__main__":
    sys.exit(main())
