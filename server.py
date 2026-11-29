#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
飞书多维表格 · 本地代理

作用：把飞书多维表格包成几个本地接口，给 工作台.html 用。
      浏览器不接触 app_secret，凭证只留在这台机器上。

跑法：
    python server.py                      # 用 飞书配置.json 连真表
    python server.py --mock               # 不连飞书，用内存假数据（自测用）
    python server.py --port 8787

接口：
    GET  /                 -> 工作台.html
    GET  /api/status       -> 配置是否就绪
    GET  /api/bootstrap    -> 四张表的全部记录 + 下拉选项（前端一次拿全）
    POST /api/patch        -> {kind,id,fields} 改一条
    POST /api/create       -> {kind,fields} 新建一条（待办/工作看板/日志/未来）
    POST /api/delete       -> {kind,id} 删一条
    POST /api/log          -> 新建一条日志（等同 create kind=logs）

只用标准库，不需要 pip install。
"""

import io
import json
import os
import re
import sys
import time
import base64
import hashlib
import hmac
import secrets
import threading
import urllib.parse
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor

REG_LOCK = threading.Lock()      # 注册时「查重 + 建号」必须原子，否则两个人同时点会都成超管
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import sys as _sys
if getattr(_sys, "frozen", False):          # PyInstaller 打包后：配置/网页都放 exe 旁边
    ROOT = os.path.dirname(os.path.abspath(_sys.executable))
else:
    ROOT = os.path.dirname(os.path.abspath(__file__))
CONF_NAMES = ("飞书配置.json", "config.json")   # 中文名 / 纯英文名都认（跨系统传文件常被改名）


def _pick_conf():
    for n in CONF_NAMES:
        p = os.path.join(ROOT, n)
        if os.path.exists(p):
            return p
    return os.path.join(ROOT, CONF_NAMES[0])


CONF_PATH = _pick_conf()

# ---- 存储：sqlite（默认，数据全在本地 .db 文件里）/ feishu（老的飞书多维表格）
DB_PATH = os.path.join(ROOT, "工作台.db")
STORE_MODE = ""              # 空 = 看配置/命令行再定；"sqlite" / "feishu"
try:                         # 本地存储不依赖 server.py 的其它部分，单独一个文件
    from store_sqlite import SqliteStore
except Exception:            # 万一没带上这个文件，退回飞书模式（老部署不至于直接起不来）
    SqliteStore = None

try:                         # 数据加密模块（没有也能跑，只是不加密）
    import crypto_store as CRY
except Exception:
    CRY = None
WEB_DIR = ROOT                             # 前后端分离：静态页面目录，可用 --web 覆盖
CORS_ORIGINS = []                          # 跨域白名单，可用 --cors 或配置里的 cors 指定
INDEX_NAMES = ("index.html", "工作台.html", "workspace.html")
ADMIN_NAMES = ("管理后台.html", "admin.html")
OPEN_API = "https://open.feishu.cn/open-apis"

# ---------------------------------------------------------------- 字段映射
# js 字段名 -> 飞书字段名（建表脚本用的是同一套名字，改这里要一起改）
FIELDS = {
    "todos": {
        "title": "事项", "status": "状态", "pri": "优先级", "due": "截止日期",
        "scene": "场景", "mins": "预计分钟", "src": "来源", "note": "备注", "proj": "项目",
        "owner": "负责人", "done_at": "完成日期",
        "creator": "发起人", "editor": "最后修改人", "edited_at": "最后修改时间",
             "deleted_at": "删除时间",
    },
    "board": {
        "title": "任务", "status": "状态", "stage": "阶段", "owner": "负责人",
        "pri": "优先级", "start": "开始日期", "end": "交付日期", "pct": "进度",
        "needhelp": "是否需要协助", "block": "阻塞 / 依赖", "note": "备注", "proj": "项目",
        "creator": "发起人", "editor": "最后修改人", "edited_at": "最后修改时间",
             "deleted_at": "删除时间",
    },
    "logs": {
        "title": "日志标题", "date": "日期", "type": "类型", "done": "今天做了什么",
        "block": "遇到的问题", "help": "需要的帮助",
        "next": "明天做什么",
        "energy": "精力状态", "rel": "关联任务", "hours": "工时(h)",
        "submitter": "提交人",
        "creator": "发起人", "editor": "最后修改人", "edited_at": "最后修改时间",
             "deleted_at": "删除时间",
    },
    "ideas": {
        "title": "想法 / 事项", "type": "类型", "status": "状态", "value": "价值",
        "cost": "成本", "win": "时间窗", "start": "预想开始",
        "trigger": "触发条件", "author": "提出人",
        "creator": "发起人", "editor": "最后修改人", "edited_at": "最后修改时间",
             "deleted_at": "删除时间",
    },
    "members": {
        "name": "姓名", "role": "角色", "dept": "部门", "mail": "邮箱",
        "status": "状态", "join": "加入日期", "note": "备注",
    },
    "projects": {
        "title": "项目", "owner": "负责人", "status": "状态",
        "start": "开始日期", "end": "交付日期", "pct": "进度", "note": "说明",
    },
    "accounts": {
        "user": "用户名", "name": "姓名", "hash": "密码哈希", "salt": "盐",
        "role": "角色", "state": "状态", "invite": "邀请码",
        "join": "注册时间", "last": "最后登录", "avatar": "头像",
    },
    "comments": {
        "log": "日志ID", "body": "内容", "author": "评论人", "at": "时间",
    },
    "messages": {
        "from": "发送人", "to": "收件人", "body": "内容", "at": "时间",
    },
    "posts": {
        "kind": "类型", "body": "内容", "author": "提出人", "at": "时间", "likes": "赞",
    },
    "audit": {
        "at": "时间", "who": "操作人", "act": "动作", "kind": "对象类型",
        "title": "对象标题", "obj": "对象ID", "change": "变更", "ip": "IP",
    },
}
DATE_KEYS = {
    "todos": {"due", "done_at", "edited_at", "deleted_at"},
    "board": {"start", "end", "edited_at", "deleted_at"},
    "logs": {"date", "edited_at", "deleted_at"},
    "ideas": {"start", "edited_at", "deleted_at"},
    "members": {"join"}, "projects": {"start", "end"},
    "accounts": {"join", "last"}, "comments": set(), "audit": set(),
    "messages": set(), "posts": set(),
}
NUM_KEYS = {
    "todos": {"mins"}, "board": {"pct", "est", "act"},
    "logs": {"hours"}, "ideas": set(), "members": set(), "projects": {"pct"},
    "accounts": set(), "comments": set(), "audit": set(),
    "messages": set(), "posts": {"likes"},
}
# 待办的完成状态落成单选值
DONE_ON, DONE_OFF = "已完成", "待办"
# 这些键在飞书里是单选：写进去的值不在选项里会 UserFieldConvFail，所以先补选项
SEL_KEYS = {
    "todos": {"status", "pri", "scene", "src", "owner", "proj"},
    "board": {"status", "stage", "pri", "needhelp", "owner", "proj"},
    "logs": {"type", "submitter", "energy"},
    "ideas": {"type", "status", "value", "cost", "win", "author"},
    "members": {"role", "dept", "status"},
    "projects": {"owner", "status"},
    "accounts": {"role", "state"},
    "comments": {"author"},
    "audit": {"act", "kind"},
    "messages": {"from", "to"},
    "posts": {"kind", "author"},
}
# 每条记录归谁：成员只能改自己的，负责人不受限
OWNER_KEY = {"todos": "owner", "board": "owner", "logs": "submitter", "ideas": "author",
             "comments": "author", "messages": "from", "posts": "author"}
# 这四种记录要留「发起人 / 最后修改人 / 修改时间」
TRASH_KINDS = ("todos", "board", "logs", "ideas")
# 这些字段存的是「人」，选项要跟着成员/账号自动长出来，不能只靠建库时那一次
PERSON_KEYS = {
    "todos": ("owner",), "board": ("owner",), "logs": ("submitter",),
    "ideas": ("author",), "projects": ("owner",), "comments": ("author",),
    "messages": ("from", "to"), "posts": ("author",),
}
TRACE_KINDS = ("todos", "board", "logs", "ideas")
TITLE_OF = {"todos": "待办", "board": "工作项", "logs": "日志", "ideas": "想法",
            "members": "成员", "projects": "项目", "accounts": "账号", "audit": "操作记录",
            "messages": "消息", "posts": "茶水间"}
MANAGER = "负责人"
# ---- 登录 / 审计
SUPER = "超级管理员"
ROLE_MEMBER = "成员"
PWD_ROUNDS = 120000
# 账号：英文字母开头，只含英文数字，3–20 位；可纯英文，不可纯数字
USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{2,19}$")
SESSION_DAYS = 30
SESSIONS = {}            # token -> {"user","name","role","exp"}
SESS_LOCK = threading.Lock()

SESS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sessions.json")


def _sess_load():
    """启动时把上次的会话读回来 —— 否则每次 restart 全员掉线。"""
    try:
        with open(SESS_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return
    now = time.time()
    with SESS_LOCK:
        for tok, v in (raw or {}).items():
            if isinstance(v, dict) and v.get("user") and float(v.get("exp") or 0) > now:
                SESSIONS[tok] = {"user": v.get("user"), "name": v.get("name") or "",
                                 "role": v.get("role") or MEMBER,
                                 "exp": float(v.get("exp") or 0),
                                 "seen": float(v.get("seen") or 0)}


def _sess_save():
    """原子写：先写 .tmp 再 rename，写坏了也不会留下半个文件。"""
    try:
        with SESS_LOCK:
            data = dict(SESSIONS)
        tmp = SESS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, SESS_FILE)
        try:
            os.chmod(SESS_FILE, 0o600)
        except OSError:
            pass
    except Exception:
        pass


def new_salt():
    return base64.b64encode(os.urandom(16)).decode()


def hash_pwd(pwd, salt_b64):
    raw = hashlib.pbkdf2_hmac("sha256", pwd.encode("utf-8"),
                              base64.b64decode(salt_b64), PWD_ROUNDS)
    return base64.b64encode(raw).decode()


def verify_pwd(pwd, salt_b64, hash_b64):
    try:
        return hmac.compare_digest(hash_pwd(pwd, salt_b64), hash_b64 or "")
    except Exception:
        return False


def is_manager(role):
    """负责人（老口径）和超级管理员（账号口径）都算管理者。"""
    return role in (MANAGER, SUPER)


def sess_open(user, name, role):
    tok = secrets.token_urlsafe(24)
    with SESS_LOCK:
        SESSIONS[tok] = {"user": user, "name": name, "role": role,
                         "exp": time.time() + SESSION_DAYS * 86400}
    _sess_save()
    return tok


def sess_get(tok):
    if not tok:
        return None
    with SESS_LOCK:
        s = SESSIONS.get(tok)
        if not s:
            return None
        if s["exp"] < time.time():
            SESSIONS.pop(tok, None)
            _sess_save()
            return None
        s["seen"] = time.time()          # 心跳：每个已登录请求都刷新一次，用来算在线
        return dict(s)


def sess_online(within=300):
    """最近 within 秒内有过请求的账号（按人合并，一个人多端只算一次）。"""
    now = time.time()
    out = {}
    with SESS_LOCK:
        for tok, v in list(SESSIONS.items()):
            if v["exp"] < now:
                SESSIONS.pop(tok, None)
                continue
            seen = v.get("seen") or 0
            if now - seen > within:
                continue
            u = v.get("user") or ""
            if not u:
                continue
            cur = out.get(u)
            if not cur or seen > cur["seen"]:
                out[u] = {"user": u, "name": v.get("name") or u,
                          "role": v.get("role") or "", "seen": seen,
                          "ago": int(now - seen)}
    rows = sorted(out.values(), key=lambda r: r["seen"], reverse=True)
    return rows


KICKED = {}          # tok -> 时间；被「别处登录」踢掉的会话，用来给旧设备一句明确提示


def was_kicked(tok):
    tok = tok or ""
    if not tok:
        return False
    now = time.time()
    for t, ts in list(KICKED.items()):      # 只留 1 小时，避免无限增长
        if now - ts > 3600:
            KICKED.pop(t, None)
    return tok in KICKED


def sess_drop_user(user, keep=""):
    """把某个账号的所有会话踢掉（改密码、停用、删账号、别处登录时用）。

    keep: 要保留的那个 token（同一账号在别处登录时，新 token 留下，其余全清）。
    """
    user = (user or "").strip()
    if not user:
        return 0
    n = 0
    with SESS_LOCK:
        for tok, v in list(SESSIONS.items()):
            if v.get("user") == user and tok != keep:
                SESSIONS.pop(tok, None)
                if keep:
                    KICKED[tok] = time.time()    # 有 keep = 同一账号在别处登录
                n += 1
    if n:
        _sess_save()
    return n


def sess_drop(tok):
    with SESS_LOCK:
        SESSIONS.pop(tok or "", None)
    _sess_save()
# 离线/假数据时给前端的下拉选项（真表会从字段 property 里读）
MOCK_OPTIONS = {
    "todos": {"状态": ["待办", "进行中", "已完成", "搁置"],
              "优先级": ["P0 今天", "P1 高", "P2 中", "P3 低"],
              "场景": ["工作", "个人", "学习", "生活", "健康"],
              "来源": ["会议", "邮件", "IM", "自己", "他人委托"],
              "负责人": ["阿哲", "文文", "老徐"]},
    "board": {"状态": ["待做", "本周做", "进行中", "待评审", "已完成", "已搁置"],
              "阶段": ["需求", "方案", "开发", "联调", "测试", "上线", "复盘", "宣发", "搜集"],
              "优先级": ["P0 今天", "P1 高", "P2 中", "P3 低"],
              "是否需要协助": ["需要", "不需要"],
              "负责人": ["阿哲", "文文", "老徐"]},
    "logs": {"类型": ["日报", "周报", "随手记", "复盘"],
             "精力状态": ["充沛", "正常", "疲惫", "透支"],
             "提交人": ["阿哲", "文文", "老徐"]},
    "ideas": {"类型": ["学习", "副业", "项目", "职业", "生活", "健康", "兴趣"],
              "状态": ["灵感", "评估中", "已排期", "进行中", "已完成", "已放弃"],
              "价值": ["高", "中", "低"], "成本": ["高", "中", "低"],
              "时间窗": ["3 个月内", "半年内", "今年内", "明年", "说不准"],
              "提出人": ["阿哲", "文文", "老徐"]},
    "members": {"角色": ["负责人", "成员"],
                "部门": ["产品", "设计", "研发", "测试", "运营", "市场", "其他"],
                "状态": ["在职", "离职"]},
    "projects": {"负责人": ["阿哲", "文文", "老徐"],
                 "状态": ["规划中", "进行中", "已交付", "已暂停"]},
}


def sqlite_schema():
    """把 FIELDS 翻成建库用的字段表：{kind: {中文列名: (类型, 默认选项)}}。
    类型沿用飞书那套编号：1 文本 / 2 数字 / 3 单选 / 5 日期。"""
    out = {}
    for kind, m in FIELDS.items():
        per = {}
        for key, fname in m.items():
            if key in SEL_KEYS.get(kind, ()):
                opts = list((MOCK_OPTIONS.get(kind) or {}).get(fname) or [])
                per[fname] = (3, opts)
            elif key in DATE_KEYS.get(kind, ()):
                per[fname] = (5, [])
            elif key in NUM_KEYS.get(kind, ()):
                per[fname] = (2, [])
            else:
                per[fname] = (1, [])
        out[kind] = per
    return out


def store_mode(conf=None):
    """数据存哪：sqlite（本地数据库）还是 feishu（多维表格）。
    优先级：命令行 --store > 环境变量 LYMTRIX_STORE > 配置里的 store > 默认 sqlite。"""
    if STORE_MODE:
        return STORE_MODE
    v = (os.environ.get("LYMTRIX_STORE") or "").strip().lower()
    if v in ("sqlite", "feishu"):
        return v
    v = str((conf or {}).get("store") or "").strip().lower()
    if v in ("sqlite", "feishu"):
        return v
    return "sqlite"


DEFAULT_ADMIN_USER = "admin"
DEFAULT_ADMIN_PWD = "admin123"
DEFAULT_ADMIN_NAME = "管理员"


def crypto_key(conf=None, create=True):
    """返回 32 字节密钥；None = 不加密。

    优先级：环境变量 LYMTRIX_KEY（口令） > config.json 的 crypto.key（base64）
    > 首次自动生成并写回 config.json。想关掉：config.json 写 "crypto":{"enabled": false}

    create=False 时**不会**自动生成（给 digest.py / check.py 这类命令行工具用：
    否则在没配密钥的环境里会自作主张生成一把新密钥、把配置写脏）。
    """
    if CRY is None:
        return None
    conf = conf if conf is not None else (load_conf() or {})
    env = (os.environ.get("LYMTRIX_KEY") or "").strip()
    if env:
        return CRY.derive_key(env)
    cfg = conf.get("crypto") or {}
    if cfg.get("enabled") is False:
        return None
    text = (cfg.get("key") or "").strip()
    if text:
        try:
            return CRY.key_from_text(text)
        except Exception as e:
            print("!! config.json 里的 crypto.key 不可用（%s），本次不加密" % e)
            return None
    if not create:
        # 命令行工具（digest/check）：没有密钥就明说，不要偷偷生成新的
        print("!! 找不到数据加密密钥：请设置环境变量 LYMTRIX_KEY，"
              "或在 config.json 的 crypto.key 里给出")
        return None
    # 首次：生成一把写回配置，并提醒备份
    key = CRY.new_key()
    try:
        save_conf({"crypto": dict(cfg, enabled=True, key=CRY.key_to_text(key))})
        print("!! 已生成数据加密密钥，写入 config.json → crypto.key")
        print("!! 这把密钥丢了就打不开 工作台.db，请把它和备份一起另外存一份")
    except Exception as e:
        print("!! 生成密钥后写不回 config.json（%s），本次仅内存生效" % e)
    return key


def seed_default_admin():
    """首次启动时建一个初始超级管理员。

    只在「账号表是空的 + 这个库还没播种过」时执行一次（标记存在库的 meta 表里），
    所以：你后来改密码、删账号、重建库都不会被这段代码覆盖或复活。
    """
    if SVC.mock or store_mode(SVC.conf) != "sqlite":
        return False
    # 标记存在**数据库里**（不是 config.json）：删了 .db 就会重新播种，
    # 而只是删掉 admin 账号、库还在时不会复活。
    try:
        store = SVC.feishu()
        flag = (store.meta_get("seeded_admin") or "") == "1"
    except Exception as e:
        print("!! 读数据库失败，跳过初始账号：%s" % e)
        return False
    if flag:
        return False
    try:
        if SVC.accounts():
            store.meta_set("seeded_admin", "1")   # 已经有账号了，不再插手
            return False
    except Exception as e:
        print("!! 检查账号表失败，跳过初始账号：%s" % e)
        return False
    try:
        salt = new_salt()
        SVC.create("accounts", internal=True, fields={
            "user": DEFAULT_ADMIN_USER, "name": DEFAULT_ADMIN_NAME, "salt": salt,
            "hash": hash_pwd(DEFAULT_ADMIN_PWD, salt), "role": SUPER, "state": "在职",
            "invite": SVC.invite(), "join": time.strftime("%Y-%m-%d"),
        }, me=DEFAULT_ADMIN_NAME)
        SVC._accounts = None
        SVC._accounts_at = 0
        try:
            if not SVC.member_names():
                SVC.create("members", internal=True, fields={
                    "name": DEFAULT_ADMIN_NAME, "role": MANAGER, "status": "在职",
                    "join": time.strftime("%Y-%m-%d"),
                }, me=DEFAULT_ADMIN_NAME)
        except Exception:
            pass
        try:
            SVC.audit("初始化", DEFAULT_ADMIN_NAME, "账号", DEFAULT_ADMIN_USER,
                      DEFAULT_ADMIN_USER, "首次启动生成的初始超级管理员")
        except Exception:
            pass
        try:
            store.meta_set("seeded_admin", "1")
        except Exception:
            pass
        return True
    except Exception as e:
        print("!! 初始账号创建失败：%s" % e)
        return False


def normalize_conf(conf):
    """本地存储模式下，config.json 里不需要 app_id/app_secret/app_token；
    这里把 tables / app_token 补成 sqlite 认的占位值，Service 层就不用分叉了。"""
    conf = dict(conf or {})
    if store_mode(conf) == "sqlite":
        conf.setdefault("app_token", "local")
        # 表名直接用 kind（本地库没有 table_id 这回事，配置里残留的飞书 id 一律不认）
        conf["tables"] = {kind: kind for kind in FIELDS}
    return conf


class FeishuError(Exception):
    pass


class Feishu:
    """极简客户端：token 缓存 + 统一报错。"""

    def __init__(self, app_id, app_secret):
        self.app_id = app_id
        self.app_secret = app_secret
        self._token = None
        self._exp = 0
        self._lock = threading.Lock()

    def token(self):
        if self._token and time.time() < self._exp - 60:
            return self._token
        with self._lock:                      # 并发拉数据时只取一次 token
            if self._token and time.time() < self._exp - 60:
                return self._token
            data = self._raw("POST", "/auth/v3/tenant_access_token/internal",
                             {"app_id": self.app_id, "app_secret": self.app_secret}, auth=False)
            tok = data.get("tenant_access_token")
            if not tok:
                raise FeishuError("拿不到 tenant_access_token（code=%s msg=%s），检查 app_id / app_secret"
                                  % (data.get("code"), data.get("msg")))
            self._token = tok
            self._exp = time.time() + int(data.get("expire", 7200))
            return tok

    def _raw(self, method, path, body=None, auth=True):
        url = OPEN_API + path
        payload = None
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if auth:
            headers["Authorization"] = "Bearer " + self.token()
        req = urllib.request.Request(url, data=payload, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                j = json.loads(raw)
            except Exception:
                raise FeishuError("HTTP %s %s" % (e.code, raw[:200]))
            raise FeishuError("%s %s (code=%s)" % (j.get("msg"), path, j.get("code")))
        except urllib.error.URLError as e:
            raise FeishuError("连不上 open.feishu.cn：%s" % e.reason)

    def call(self, method, path, body=None):
        data = self._raw(method, path, body)
        code = data.get("code", 0)
        if code not in (0, None):
            raise FeishuError("%s (code=%s, path=%s)" % (data.get("msg"), code, path))
        return data.get("data") or {}

    # ---- 记录 ----
    def list_records(self, app_token, table_id):
        items, page_token = [], None
        while True:
            q = {"page_size": 500}
            if page_token:
                q["page_token"] = page_token
            query = urllib.parse.urlencode(q)
            path = "/bitable/v1/apps/%s/tables/%s/records?%s" % (app_token, table_id, query)
            try:
                data = self.call("GET", path)          # GET 比 POST /records/search 快约 20%
            except FeishuError:
                data = self.call("POST", "/bitable/v1/apps/%s/tables/%s/records/search?%s"
                                 % (app_token, table_id, query), {"automatic_fields": False})
            items.extend(data.get("items") or [])
            if not data.get("has_more"):
                break
            page_token = data.get("page_token")
            if not page_token:
                break
        return items

    def update_record(self, app_token, table_id, record_id, fields):
        return self.call("PUT", "/bitable/v1/apps/%s/tables/%s/records/%s"
                         % (app_token, table_id, record_id), {"fields": fields})

    def create_record(self, app_token, table_id, fields):
        return self.call("POST", "/bitable/v1/apps/%s/tables/%s/records"
                         % (app_token, table_id), {"fields": fields})

    def delete_record(self, app_token, table_id, record_id):
        return self.call("DELETE", "/bitable/v1/apps/%s/tables/%s/records/%s"
                         % (app_token, table_id, record_id))

    def delete_records(self, app_token, table_id, record_ids):
        if not record_ids:
            return {"records": []}
        return self.call("POST", "/bitable/v1/apps/%s/tables/%s/records/batch_delete"
                         % (app_token, table_id), {"records": list(record_ids)})

    def get_record(self, app_token, table_id, record_id):
        data = self.call("GET", "/bitable/v1/apps/%s/tables/%s/records/%s"
                         % (app_token, table_id, record_id))
        return (data.get("record") or {})

    def list_fields(self, app_token, table_id):
        data = self.call("GET", "/bitable/v1/apps/%s/tables/%s/fields?page_size=100"
                         % (app_token, table_id))
        return data.get("items") or []

    def update_field(self, app_token, table_id, field_id, body):
        return self.call("PUT", "/bitable/v1/apps/%s/tables/%s/fields/%s"
                         % (app_token, table_id, field_id), body)


# ---------------------------------------------------------------- 值转换
def today_ms():
    """今天的 0 点，毫秒（飞书日期字段要 ms）"""
    t = time.localtime()
    return int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)) * 1000)


def days_between(a, b):
    """两个 YYYY-MM-DD 之间差几天（a - b）"""
    try:
        ta = time.strptime(str(a)[:10], "%Y-%m-%d")
        tb = time.strptime(str(b)[:10], "%Y-%m-%d")
        return int((time.mktime(ta) - time.mktime(tb)) / 86400)
    except Exception:
        return 0


def to_ymd(v):
    if v is None or v == "":
        return ""
    if isinstance(v, (int, float)):
        return time.strftime("%Y-%m-%d", time.localtime(v / 1000.0))
    return str(v)[:10]


def to_ms(ymd):
    if not ymd:
        return None
    try:
        t = time.strptime(str(ymd)[:10], "%Y-%m-%d")
    except ValueError:
        return None
    return int(time.mktime(t) * 1000)


def pick(v):
    """单选可能给字符串、也可能给 ["xxx"]、数字选项给 int。"""
    if isinstance(v, list):
        v = v[0] if v else ""
    if isinstance(v, dict):
        v = v.get("text") or v.get("name") or ""
    return "" if v is None else v


def plain(v):
    if isinstance(v, list):
        return "".join(pick(x) if isinstance(x, dict) else str(x) for x in v)
    if isinstance(v, dict):
        return v.get("text") or v.get("link") or ""
    return "" if v is None else v


def decode(kind, rec):
    """飞书 record -> 前端对象"""
    f = rec.get("fields") or {}
    m = FIELDS[kind]
    out = {"id": rec.get("record_id")}
    for key, fname in m.items():
        raw = f.get(fname)
        if key in DATE_KEYS[kind]:
            out[key] = to_ymd(raw)
        elif key in NUM_KEYS[kind]:
            try:
                out[key] = float(raw or 0)
            except (TypeError, ValueError):
                out[key] = 0
        else:
            out[key] = plain(raw)
    if kind == "todos":
        out["done"] = out.get("status") == DONE_ON
        out["pri"] = out.get("pri") or "P3 低"
    if kind == "board":
        out["pct"] = int(out.get("pct") or 0)
    if kind == "logs":
        out["hours"] = out.get("hours") or 0
    return out


def encode(kind, fields, current=None):
    """前端 patch -> 飞书 fields"""
    m = FIELDS[kind]
    out = {}
    RESERVED = {"deleted_at", "creator", "editor", "edited_at"}
    for key, val in (fields or {}).items():
        if key in RESERVED:
            continue                        # 这三个由服务端自己写，客户端改不了
        if key == "done" and kind == "todos":
            out[m["status"]] = DONE_ON if val else DONE_OFF
            # 完成就打点，取消就清掉（飞书清空字段要显式传 None）
            out[m["done_at"]] = int(time.time() * 1000) if val else None
            continue
        fname = m.get(key)
        if not fname:
            continue
        if key in DATE_KEYS[kind]:
            if val in (None, ""):
                out[fname] = None           # 显式清空（否则飞书那边永远留着旧值）
                continue
            ms = to_ms(val)
            if ms is None:
                raise ValueError("日期看不懂：%s" % val)
            out[fname] = ms
        elif key in NUM_KEYS[kind]:
            try:
                out[fname] = int(val) if float(val).is_integer() else float(val)
            except (TypeError, ValueError):
                continue
        else:
            out[fname] = "" if val is None else str(val)
    return out


# ---------------------------------------------------------------- 配置与数据
def load_conf():
    global CONF_PATH
    if not os.path.exists(CONF_PATH):
        alt = _pick_conf()
        if os.path.exists(alt):
            CONF_PATH = alt          # 运行中补传了 config.json 也能直接认到
        else:
            return None
    with open(CONF_PATH, "r", encoding="utf-8-sig") as f:
        return normalize_conf(json.load(f))


def save_conf(patch):
    """把 patch 合并进 飞书配置.json（保留其它键），原子写回。"""
    conf = load_conf() or {}
    conf.update(patch or {})
    tmp = CONF_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(conf, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONF_PATH)
    return conf


# 日志提交时段：HH:MM，默认 21:30 开、24:00 截止（24:00 = 到当天结束）
DEFAULT_SETTINGS = {"log_start": "21:30", "log_end": "23:59", "strict": "1"}



class _Bus(object):
    """极简发布/订阅：每条 SSE 连接一个 Queue，任何写操作后广播一次。

    只用来看「有变化了，去拉一次」，不传数据本体——前端收到就 reload，
    这样不用维护增量协议，也不会因为一条脏事件把界面弄乱。
    """
    def __init__(self):
        self._lock = threading.Lock()
        self._subs = set()
        self.seq = 0

    def sub(self):
        q = queue.Queue(maxsize=128)
        with self._lock:
            self._subs.add(q)
        return q

    def unsub(self, q):
        with self._lock:
            self._subs.discard(q)

    def publish(self, kind="data", who=""):
        with self._lock:
            self.seq += 1
            msg = {"t": kind, "n": self.seq, "by": who}
            dead = []
            for q in self._subs:
                try:
                    q.put_nowait(msg)
                except Exception:
                    dead.append(q)
            for q in dead:
                self._subs.discard(q)


BUS = _Bus()


class _BusStore(object):
    """套在存储客户端外面：增删改之后广播一次，其余方法原样转发。"""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def _wrap(self, name, *a, **k):
        r = getattr(self._inner, name)(*a, **k)
        try:
            BUS.publish("data")
        except Exception:
            pass
        return r

    def create_record(self, *a, **k):
        return self._wrap("create_record", *a, **k)

    def update_record(self, *a, **k):
        return self._wrap("update_record", *a, **k)

    def delete_record(self, *a, **k):
        return self._wrap("delete_record", *a, **k)


class Service:
    def __init__(self, mock=False):
        self.mock = mock
        self.client = None
        self.conf = None
        self.err = ""
        self._fmap = {}
        self._members = []
        self._members_at = 0
        self._accounts = None
        self._accounts_at = 0
        self._boot_at = 0
        self._boot_data = None
        self._ver = 0
        self.last_seen = 0
        self.mock_settings = {}
        self.mock_invite = ""
        self.noauth = False
        self.mock_data = mock_seed() if mock else None

    def preview_name(self):
        """--noauth 预览模式下默认当成谁：账号表第一个，其次成员表第一个。"""
        for a in self.accounts():
            if a.get("name"):
                return a["name"]
        for m in self.members():
            if m.get("name"):
                return m["name"]
        return "阿哲"

    def ready(self):
        if self.mock:
            return True, ""
        if self.conf is None:
            self.conf = load_conf()
        if self.conf is None:                 # 本地存储模式下，没有配置文件也能跑（邀请码用默认的）
            self.conf = normalize_conf({})
        if store_mode(self.conf) == "sqlite":
            try:
                self.feishu()                 # 建库 + 建字段
            except Exception as e:
                return False, "数据库打不开（%s）：%s" % (DB_PATH, e)
            return True, ""
        need = ["app_id", "app_secret", "app_token"]
        miss = [k for k in need if not self.conf.get(k)]
        if miss:
            return False, "配置缺字段：" + ", ".join(miss)
        if not self.conf.get("tables"):
            return False, "配置里没有 tables（先跑 setup_bitable.py 建表）"
        return True, ""

    def feishu(self):
        """返回「存储客户端」。sqlite 模式和飞书模式的接口一模一样，Service 层不用知道区别。"""
        if self.client is None:
            self.conf = self.conf if self.conf is not None else (load_conf() or normalize_conf({}))
            if store_mode(self.conf) == "sqlite":
                if SqliteStore is None:
                    raise FeishuError("本地存储模块 store_sqlite.py 不在程序目录里")
                key = crypto_key(self.conf)
                self.client = _BusStore(SqliteStore(DB_PATH, sqlite_schema(), FeishuError, key=key))
                if key is not None:
                    try:
                        n = self.client.migrate()
                        if n:
                            print("数据加密：已把 %d 条历史明文记录就地加密" % n)
                    except Exception as e:
                        print("!! 加密历史数据失败：%s" % e)
            else:
                self.client = _BusStore(Feishu(self.conf["app_id"], self.conf["app_secret"]))
        return self.client

    def bootstrap(self, me=""):
        if self.mock:
            self.mock_data["options"] = MOCK_OPTIONS
            self.mock_data["me"] = me
            self.mock_data["role"] = self.role_of(me)
            self.mock_data["avatar"] = self.avatar_of(me)
            self.mock_data["settings"] = dict(DEFAULT_SETTINGS, **(self.mock_settings or {}))
            self.mock_data["invite"] = self.invite()
            out = dict(self.mock_data)
            for k in TRASH_KINDS:               # mock：软删的不露出来（不改原数据，否则恢复不了）
                out[k] = [r for r in (self.mock_data.get(k) or [])
                          if not r.get("deleted_at")]
            return out
        # 20 秒内的重复请求直接吃缓存；所有写操作都会立刻 invalidate
        now = time.time()
        self.last_seen = now
        if self._boot_data and now - self._boot_at < 20:
            hit = dict(self._boot_data)
            hit["me"] = me
            hit["role"] = self.role_of(me)
            hit["avatar"] = self.avatar_of(me)
            hit["settings"] = self.settings()
            hit["invite"] = self.invite()
            return hit
        app_token = self.conf["app_token"]
        tables = self.conf["tables"]
        kinds = ("todos", "board", "logs", "ideas", "members", "projects")
        out = {}
        ver = self._ver                      # 记下版本：拉取期间有人写过，就别把旧数据写进缓存
        self.feishu().token()                 # 先把 token 拿好，避免多线程抢
        with ThreadPoolExecutor(max_workers=8) as pool:
            # 记录和字段同时拉（两批互不依赖），总耗时 ≈ 较慢的那一批
            rec_futs = {k: pool.submit(self._rows, k, app_token, tables[k])
                        for k in kinds if tables.get(k)}
            opt_fut = pool.submit(self.options)
            for k in kinds:
                try:
                    out[k] = rec_futs[k].result() if k in rec_futs else []
                except FeishuError:
                    out[k] = []
            try:
                out["options"] = opt_fut.result()
            except FeishuError:
                out["options"] = {}
        out["tables"] = {"app_token": app_token}
        out["tables"].update(tables)
        out["me"] = me
        out["role"] = self.role_of(me)
        out["avatar"] = self.avatar_of(me)
        out["settings"] = self.settings()
        out["invite"] = self.invite()
        if self._ver == ver:                 # 期间没写过才缓存
            self._boot_data, self._boot_at = out, time.time()
        return out

    def _rows(self, kind, app_token, table_id):
        rows = [decode(kind, r) for r in self.feishu().list_records(app_token, table_id)]
        if kind in TRASH_KINDS:                 # 回收站里的不进主视图
            rows = [r for r in rows if not r.get("deleted_at")]
        return rows

    def invalidate(self):
        """写完立刻让缓存失效，下一次读到的是新数据。"""
        self._boot_at = 0
        self._boot_data = None
        self._accounts = None          # 账号也要失效，否则 5 秒内能重复注册同一个账号
        self._accounts_at = 0
        self._ver = getattr(self, "_ver", 0) + 1

    # ---- 成员 / 角色
    def role_of(self, name):
        """先看账号表（超级管理员 / 成员），再看成员表（老口径负责人 / 成员）。"""
        name = (name or "").strip()
        if not name:
            return ""
        acc = self.account_by_name(name)
        if acc:
            if (acc.get("state") or "在职") == "停用":
                return ""
            return SUPER if acc.get("role") == SUPER else ROLE_MEMBER
        for m in self.members():
            if (m.get("name") or "").strip() == name:
                return m.get("role") or ROLE_MEMBER
        return ""

    def members(self):
        """在职成员（姓名 → 角色）。5 秒缓存，避免每次请求都拉一遍。"""
        now = time.time()
        if self._members and now - self._members_at < 5:
            return self._members
        if self.mock:
            rows = self.mock_data.get("members") or []
        else:
            tid = (self.conf.get("tables") or {}).get("members")
            rows = []
            if tid:
                try:
                    rows = [decode("members", r) for r in
                            self.feishu().list_records(self.conf["app_token"], tid)]
                except FeishuError:
                    if self._members:
                        return self._members
                    raise
        rows = [r for r in rows if (r.get("status") or "在职") != "离职"]
        rows.sort(key=lambda r: (0 if r.get("role") == MANAGER else 1,
                                 r.get("name") or ""))
        self._members, self._members_at = rows, now
        return rows

    def member_names(self):
        return [m.get("name") for m in self.members() if m.get("name")]

    # ---- 账号（登录用）
    def invite(self):
        if self.mock and self.mock_invite:
            return self.mock_invite
        conf = self.conf if self.conf is not None else ({} if self.mock else load_conf()) or {}
        return ((conf.get("auth") or {}).get("invite") or "LYMTRIX").strip()

    def accounts(self):
        now = time.time()
        if self._accounts is not None and now - self._accounts_at < 5:
            return self._accounts
        if self.mock:
            rows = self.mock_data.get("accounts") or []
        else:
            tid = (self.conf.get("tables") or {}).get("accounts")
            rows = None
            if tid:
                try:
                    rows = [decode("accounts", r) for r in
                            self.feishu().list_records(self.conf["app_token"], tid)]
                except FeishuError:
                    rows = None                      # 读失败：不要当成「一个账号都没有」
            if rows is None:
                if self._accounts:
                    return self._accounts            # 用上一次成功的结果顶着
                raise FeishuError("账号表读不出来，稍后再试")
        self._accounts, self._accounts_at = rows, now
        return rows

    def account_by_user(self, user):
        user = (user or "").strip().lower()
        for a in self.accounts():
            if (a.get("user") or "").strip().lower() == user:
                return a
        return None

    def account_by_name(self, name):
        name = (name or "").strip()
        for a in self.accounts():
            if (a.get("name") or "").strip() == name:
                return a
        return None

    def register(self, username, password, name, invite, ip=""):
        # 查重和建账号必须原子：两个人同时点注册时，不能都判成「第一个」
        with REG_LOCK:
            return self._register(username, password, name, invite, ip)

    def _register(self, username, password, name, invite, ip=""):
        username = (username or "").strip()
        name = (name or "").strip()
        invite = (invite or "").strip()
        if not USERNAME_RE.match(username):
            raise ValueError("登录账号只能英文开头、英文+数字，3–20 位（可以纯英文，不能纯数字）")
        if len(password or "") < 6:
            raise ValueError("密码至少 6 位")
        if not name or len(name) > 20:
            raise ValueError("真实姓名要填，别超过 20 个字")
        if invite != self.invite():
            raise ValueError("邀请码不对")
        if self.account_by_user(username):
            raise ValueError("这个登录账号已经被注册了")
        if self.account_by_name(name):
            raise ValueError("这个姓名已经注册过账号 —— 姓名要能对上真人，重名请加区分")
        first = not self.accounts()
        role = SUPER if first else ROLE_MEMBER
        salt = new_salt()
        self.create("accounts", internal=True, fields={
            "user": username, "name": name, "salt": salt,
            "hash": hash_pwd(password, salt), "role": role, "state": "在职",
            "invite": invite, "join": time.strftime("%Y-%m-%d"),
        }, me=name)
        self._accounts = None
        self._accounts_at = 0
        # 名册是空的时候（全新部署），把首位注册者自动加进成员表并标成负责人，
        # 否则他登录后「负责人」下拉里没有自己，建任务还得先去管理页加人。
        try:
            if first and not self.member_names():
                self.create("members", internal=True, fields={
                    "name": name, "role": MANAGER, "status": "在职",
                    "join": time.strftime("%Y-%m-%d"),
                }, me=name)
        except Exception:
            pass                     # 名册加失败不影响注册
        self.audit("注册", name, "账号", name, username,
                   "第一个账号，自动成为超级管理员" if first else "角色 %s" % role, ip)
        return {"ok": True, "user": username, "name": name, "role": role, "first": first}

    def login(self, username, password, ip=""):
        acc = self.account_by_user(username)
        if not acc:
            raise ValueError("没有这个账号")
        if (acc.get("state") or "在职") == "停用":
            raise PermissionError("这个账号已停用，找超级管理员")
        if not verify_pwd(password or "", acc.get("salt"), acc.get("hash")):
            raise ValueError("密码不对")
        name = (acc.get("name") or "").strip()
        role = SUPER if acc.get("role") == SUPER else ROLE_MEMBER
        try:
            self._write_account(acc, {"last": time.strftime("%Y-%m-%d")})
        except Exception:
            pass
        self.audit("登录", name, "账号", name, acc.get("user"), "", ip)
        return {"ok": True, "user": acc.get("user"), "name": name, "role": role}

    def change_password(self, me, old, new):
        acc = self.account_by_name(me)
        if not acc:
            return {"ok": False, "error": "没找到你的账号"}
        if not verify_pwd(old or "", acc.get("salt"), acc.get("hash")):
            raise ValueError("原密码不对")
        if len(new or "") < 6:
            raise ValueError("新密码至少 6 位")
        salt = new_salt()
        self._write_account(acc, {"salt": salt, "hash": hash_pwd(new, salt)})
        sess_drop_user(acc.get("user"))          # 改密码后其它设备上的会话全部失效
        self.audit("账号", me, "账号", me, acc.get("user"), "改了自己的密码")
        return {"ok": True}

    def avatar_of(self, name):
        """这个人选的头像（emoji）；没设就返回空串。"""
        try:
            acc = self.account_by_name(name)
        except Exception:
            acc = None
        return (acc or {}).get("avatar") or ""

    def change_profile(self, me, name=None, avatar=None):
        """改自己的显示名 / 头像。登录账号（用户名）不允许改。"""
        acc = self.account_by_name(me)
        if not acc:
            return {"ok": False, "error": "没找到你的账号"}
        patch = {}
        old_name = (acc.get("name") or "").strip()
        if name is not None:
            name = str(name).strip()
            if not name:
                raise ValueError("名字不能空")
            if len(name) > 24:
                raise ValueError("名字太长（24 字以内）")
            if name != old_name:
                if self.account_by_name(name) and self.account_by_name(name).get("user") != acc.get("user"):
                    raise ValueError("已经有同名的人了，换一个")
                patch["name"] = name
        if avatar is not None:
            av = str(avatar).strip()[:4]
            patch["avatar"] = av
        if not patch:
            return {"ok": True, "name": old_name, "avatar": acc.get("avatar") or ""}
        self._write_account(acc, patch)
        if patch.get("name") and old_name:
            try:
                self.rename_member(old_name, patch["name"], me)
            except Exception:
                pass
        self.audit("修改", patch.get("name") or old_name, "账号", patch.get("name") or old_name,
                   acc.get("user"), "改了自己的" + ("名字" if patch.get("name") else "头像"))
        return {"ok": True, "name": patch.get("name") or old_name,
                "avatar": patch.get("avatar", acc.get("avatar") or "")}

    def list_comments(self, log_id):
        log_id = (log_id or "").strip()
        if not log_id:
            raise ValueError("要哪条日志的评论？")
        if self.mock:
            rows = [r for r in (self.mock_data.get("comments") or [])
                    if (r.get("log") or "") == log_id]
        else:
            tid = (self.conf.get("tables") or {}).get("comments")
            rows = []
            if tid:
                rows = [decode("comments", r) for r in
                        self.feishu().list_records(self.conf["app_token"], tid)]
                rows = [r for r in rows if (r.get("log") or "") == log_id]
        rows.sort(key=lambda r: str(r.get("at") or ""))
        return {"ok": True, "rows": rows}

    def add_comment(self, log_id, text, me):
        log_id = (log_id or "").strip()
        text = (text or "").strip()
        if not log_id:
            raise ValueError("要哪条日志的评论？")
        if not text:
            raise ValueError("写点什么再发")
        if len(text) > 1000:
            raise ValueError("一条评论最多 1000 字")
        at = time.strftime("%Y-%m-%d %H:%M")
        fields = {"log": log_id, "body": text, "author": me or "某人", "at": at}
        if self.mock:
            rec = {"id": "mock_c%d" % int(time.time() * 1000)}
            rec.update(fields)
            self.mock_data.setdefault("comments", []).append(rec)
        else:
            tid = (self.conf.get("tables") or {}).get("comments")
            body = encode("comments", fields)
            got = self.feishu().create_record(self.conf["app_token"], tid, body)
            g = got or {}
            if isinstance(g.get("record"), dict):        # sqlite：{"record": {...}}
                g = g["record"]
            rid = g.get("record_id") or g.get("id")
            rec = decode("comments", g if "fields" in g else {"fields": body, "record_id": rid})
            if not rec.get("id"):
                rec["id"] = rid
        self.audit("评论", me, "日志", log_id, log_id, text[:40])
        return {"ok": True, "row": rec}

    # ------------------------------------------------ 聊天（1 对 1 + 公共频道）
    def _msg_rows(self):
        if self.mock:
            return list(self.mock_data.get("messages") or [])
        tid = (self.conf.get("tables") or {}).get("messages")
        return [decode("messages", r) for r in
                self.feishu().list_records(self.conf["app_token"], tid)]

    def list_inbox(self, me, limit=40):
        """我收到的消息：公共频道 + 发给我的私聊（不含自己发的）。给右上角弹提醒用。"""
        me = (me or "").strip()
        out = []
        for r in self._msg_rows():
            a = (r.get("from") or "").strip()
            b = (r.get("to") or "").strip()
            if a == me:
                continue
            if b and b != me:
                continue
            out.append(r)
        out.sort(key=lambda r: (r.get("at") or "", r.get("id") or ""))
        return out[-int(limit or 40):]

    def list_messages(self, me, peer="", since=0, limit=200):
        """peer 为空 = 公共频道；否则只取我和这个人之间的。"""
        me = (me or "").strip()
        peer = (peer or "").strip()
        rows = self._msg_rows()
        out = []
        for r in rows:
            a = (r.get("from") or "").strip()
            b = (r.get("to") or "").strip()
            if peer:
                if not ((a == me and b == peer) or (a == peer and b == me)):
                    continue
            else:
                if b:
                    continue                    # 私聊不进公共频道
            out.append(r)
        out.sort(key=lambda r: (r.get("at") or "", r.get("id") or ""))
        if since:
            out = [r for r in out if (r.get("at") or "") > since]
        return out[-int(limit or 200):]

    def add_message(self, me, to, body):
        me = (me or "").strip()
        to = (to or "").strip()
        body = (body or "").strip()
        if not me:
            raise PermissionError("先登录")
        if not body:
            raise ValueError("写点什么再发")
        if len(body) > 500:
            raise ValueError("一条消息最多 500 字")
        _t = time.time()
        at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(_t)) + ".%03d" % int((_t % 1) * 1000)
        fields = {"from": me, "to": to, "body": body, "at": at}
        if self.mock:
            rec = {"id": "mock_m%d" % int(time.time() * 1000)}
            rec.update(fields)
            self.mock_data.setdefault("messages", []).append(rec)
            return {"ok": True, "row": rec}
        tid = (self.conf.get("tables") or {}).get("messages")
        got = self.feishu().create_record(self.conf["app_token"], tid, encode("messages", fields))
        g = got or {}
        if isinstance(g.get("record"), dict):
            g = g["record"]
        rec = dict(fields, id=g.get("record_id") or g.get("id"))
        return {"ok": True, "row": rec}

    def chat_peers(self, me):
        """跟我聊过的人 + 所有成员，给「选聊天对象」用。"""
        me = (me or "").strip()
        seen = {}
        for r in self._msg_rows():
            a = (r.get("from") or "").strip()
            b = (r.get("to") or "").strip()
            other = b if a == me else (a if b == me else "")
            if not other or not b:
                continue
            last = r.get("at") or ""
            if other not in seen or last > seen[other]:
                seen[other] = last
        people = {n: "" for n in self.people_names()}
        people.update(seen)
        return [{"name": n, "last": t} for n, t in
                sorted(people.items(), key=lambda kv: kv[1], reverse=True)]

    # ------------------------------------------------ 茶水间（吐槽 / 建议）
    def list_posts(self, kind=""):
        rows = (self.mock_data.get("posts") or []) if self.mock else [
            decode("posts", r) for r in self.feishu().list_records(
                self.conf["app_token"], (self.conf.get("tables") or {}).get("posts"))]
        if kind:
            rows = [r for r in rows if (r.get("kind") or "") == kind]
        rows.sort(key=lambda r: (r.get("at") or "", r.get("id") or ""), reverse=True)
        return rows

    def add_post(self, me, kind, body):
        me = (me or "").strip()
        kind = (kind or "吐槽").strip()
        body = (body or "").strip()
        if not me:
            raise PermissionError("先登录")
        if not body:
            raise ValueError("写点什么再发")
        if len(body) > 800:
            raise ValueError("最多 800 字")
        at = time.strftime("%Y-%m-%d %H:%M")
        fields = {"kind": kind, "body": body, "author": me, "at": at, "likes": 0}
        if self.mock:
            rec = {"id": "mock_p%d" % int(time.time() * 1000)}
            rec.update(fields)
            self.mock_data.setdefault("posts", []).append(rec)
            return {"ok": True, "row": rec}
        tid = (self.conf.get("tables") or {}).get("posts")
        got = self.feishu().create_record(self.conf["app_token"], tid, encode("posts", fields))
        g = got or {}
        if isinstance(g.get("record"), dict):
            g = g["record"]
        rid = g.get("record_id") or g.get("id")
        self.audit("发茶水间", me, "posts", "", rid or "", (kind + "：" + body)[:40])
        return {"ok": True, "row": dict(fields, id=rid)}

    def del_post(self, pid, me):
        if not pid:
            raise ValueError("删哪条？")
        if not is_manager(self.role_of(me)):
            rows = [r for r in self.list_posts() if r.get("id") == pid]
            if rows and (rows[0].get("author") or "") != me:
                raise PermissionError("只能删自己的")
        if self.mock:
            self.mock_data["posts"] = [r for r in (self.mock_data.get("posts") or [])
                                       if r.get("id") != pid]
            return {"ok": True}
        tid = (self.conf.get("tables") or {}).get("posts")
        self.feishu().delete_record(self.conf["app_token"], tid, pid)
        return {"ok": True}

    def like_post(self, pid, me):
        if not pid:
            raise ValueError("点哪条？")
        tid = (self.conf.get("tables") or {}).get("posts")
        rows = [r for r in self.list_posts() if r.get("id") == pid]
        if not rows:
            raise ValueError("这条不在了")
        n = int(rows[0].get("likes") or 0) + 1
        if self.mock:
            rows[0]["likes"] = n
        else:
            self.feishu().update_record(self.conf["app_token"], tid, pid, encode("posts", {"likes": n}))
        return {"ok": True, "likes": n}

    def del_comment(self, cid, me):
        if not cid:
            raise ValueError("要删哪条评论？")
        if not is_manager(self.role_of(me)):
            rows = self.list_comments_all()
            mine = [r for r in rows if r.get("id") == cid]
            if mine and (mine[0].get("author") or "") != me:
                raise PermissionError("只能删自己的评论")
        if self.mock:
            self.mock_data["comments"] = [r for r in (self.mock_data.get("comments") or [])
                                          if r.get("id") != cid]
        else:
            tid = (self.conf.get("tables") or {}).get("comments")
            self.feishu().delete_record(self.conf["app_token"], tid, cid)
        return {"ok": True}

    def list_comments_all(self):
        if self.mock:
            return list(self.mock_data.get("comments") or [])
        tid = (self.conf.get("tables") or {}).get("comments")
        if not tid:
            return []
        return [decode("comments", r) for r in
                self.feishu().list_records(self.conf["app_token"], tid)]

    def rename_member(self, old, new, me=None):
        """成员表里跟着改名（找不到就算了）。"""
        for m in self.members():
            if (m.get("name") or "").strip() == old:
                if self.mock:
                    m["name"] = new
                    return True
                body = encode("members", {"name": new})
                self.feishu().update_record(self.conf["app_token"],
                                            self.conf["tables"]["members"], m.get("id"), body)
                self._members, self._members_at = None, 0
                return True
        return False

    def _write_account(self, acc, patch):
        """直接改「账号」表一行。账号不走业务的 check_write / patch 通道。"""
        patch = dict(patch or {})
        if self.mock:
            acc.update(patch)
            return acc
        body = encode("accounts", patch)
        self.feishu().update_record(self.conf["app_token"],
                                    (self.conf.get("tables") or {}).get("accounts"),
                                    acc.get("id"), body)
        self._accounts = None
        self._accounts_at = 0
        acc.update(patch)
        return acc

    def save_account(self, body, me):
        self.check_manager(me)
        f = dict((body or {}).get("fields") or {})
        user = (f.get("user") or "").strip()
        if not user:
            raise ValueError("要改哪个账号？")
        acc = self.account_by_user(user)
        my_role = self.role_of(me)
        if not acc:
            # 管理后台的「新建账号」也走这里：账号不存在就创建
            if my_role != SUPER:
                raise PermissionError("新建账号需要超级管理员")
            if not USERNAME_RE.match(user):
                raise ValueError("登录账号只能英文开头、英文+数字，3–20 位（可以纯英文，不能纯数字）")
            pwd = f.get("password") or ""
            if len(pwd) < 6:
                raise ValueError("初始密码至少 6 位")
            nm = (f.get("name") or "").strip()
            if not nm or len(nm) > 20:
                raise ValueError("姓名要填，别超过 20 个字")
            if self.account_by_name(nm):
                raise ValueError("这个姓名已经有账号了 —— 姓名要能对上真人，重名请加区分")
            salt = new_salt()
            self.create("accounts", internal=True, fields={
                "user": user, "name": nm, "salt": salt,
                "hash": hash_pwd(pwd, salt),
                "role": f.get("role") or ROLE_MEMBER,
                "state": f.get("state") or "在职",
                "invite": self.invite(),
                "join": time.strftime("%Y-%m-%d"),
            }, me=me)
            self._accounts, self._accounts_at = None, 0
            self.audit("账号", me, "账号", nm, user, "新建账号")
            return {"ok": True, "created": True, "user": user}
        target_is_super = acc.get("role") == SUPER
        # 改别人的密码/角色/状态 = 可能接管对方权限，只有超管能做；超管不能被负责人动
        touching = bool(f.get("password") or f.get("role") or f.get("state"))
        if touching and acc.get("user") != (self.account_by_name(me) or {}).get("user"):
            if target_is_super and my_role != SUPER:
                raise PermissionError("超级管理员的账号只有超级管理员能改")
            if my_role != SUPER:
                raise PermissionError("改别人的账号需要超级管理员")
        patch = {}
        nm_new = (f.get("name") or "").strip()
        if nm_new and nm_new != (acc.get("name") or ""):
            if len(nm_new) > 20:
                raise ValueError("姓名别超过 20 个字")
            other = self.account_by_name(nm_new)
            if other and other.get("user") != user:
                raise ValueError("这个姓名已经有账号了 —— 姓名要能对上真人，重名请加区分")
            patch["name"] = nm_new
        if f.get("role"):
            patch["role"] = f["role"]
            patch["state"] = f.get("state") or acc.get("state")
        if f.get("state"):
            patch["state"] = f["state"]
        if f.get("password"):
            if len(f["password"]) < 6:
                raise ValueError("新密码至少 6 位")
            salt = new_salt()
            patch["salt"] = salt
            patch["hash"] = hash_pwd(f["password"], salt)
        if not patch:
            return {"ok": True, "skipped": True}
        self._write_account(acc, patch)
        if patch.get("hash") or patch.get("state") == "停用":
            sess_drop_user(user)
        self.audit("账号", me, "账号", acc.get("name"), user,
                   "、".join("%s→%s" % (k, ("******" if k == "hash" else v))
                            for k, v in patch.items() if k != "salt"))
        return {"ok": True}

    def delete_account(self, user, me):
        """删账号（真删）。只有超管能删；不能删自己；不能删掉最后一个超管。"""
        self.check_manager(me)
        if self.role_of(me) != SUPER:
            raise PermissionError("删账号需要超级管理员")
        user = (user or "").strip()
        if not user:
            raise ValueError("要删哪个账号？")
        acc = self.account_by_user(user)
        if not acc:
            raise ValueError("没有这个账号：" + user)
        my_acc = self.account_by_name(me) or {}
        if acc.get("user") == my_acc.get("user"):
            raise PermissionError("不能删自己正在用的账号")
        if acc.get("role") == SUPER:
            supers = [a for a in self.accounts() if a.get("role") == SUPER
                      and a.get("state") != "停用"]
            if len(supers) <= 1:
                raise PermissionError("这是最后一个超级管理员，删了没人能管了")
        self._delete_account_row(acc)
        sess_drop_user(user)          # 会话一起清掉
        self.audit("账号", me, "账号", acc.get("name") or user, user, "删除账号")
        return {"ok": True}

    def _delete_account_row(self, acc):
        tid = (self.conf.get("tables") or {}).get("accounts")
        if self.mock:
            self.mock_data["accounts"] = [a for a in self.mock_data.get("accounts", [])
                                          if a.get("user") != acc.get("user")]
            self._accounts, self._accounts_at = [], 0
            return
        rid = acc.get("id")
        if not rid:
            raise ValueError("找不到这条账号记录")
        self.feishu().delete_record(self.conf["app_token"], tid, rid)
        self._accounts, self._accounts_at = [], 0

    # ---- 审计
    def audit(self, act, who, kind, title="", obj="", change="", ip=""):
        """写一条操作记录。审计失败不影响主流程（记不下来也要让业务先跑通）。"""
        try:
            self.create("audit", internal=True, fields={
                "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "who": who or "", "act": act, "kind": kind,
                "title": (title or "")[:120], "obj": obj or "",
                "change": (change or "")[:500], "ip": ip or "",
            }, me=who)
        except Exception as e:
            sys.stderr.write("!! 审计写入失败：%s\n" % e)

    def audit_list(self, kind="", obj="", limit=100):
        if self.mock:
            rows = list(self.mock_data.get("audit") or [])
        else:
            tid = (self.conf.get("tables") or {}).get("audit")
            rows = []
            if tid:
                try:
                    rows = [decode("audit", r) for r in
                            self.feishu().list_records(self.conf["app_token"], tid)]
                except FeishuError:
                    rows = []
        if kind:
            rows = [r for r in rows if r.get("kind") == kind]
        if obj:
            rows = [r for r in rows if r.get("obj") == obj]
        rows.sort(key=lambda r: (r.get("at") or "", r.get("id") or ""), reverse=True)
        return rows[:limit]

    # ---- 权限
    def check_write(self, kind, rid, me):
        """不是负责人时，只能改「归自己」的记录。返回前会抛 PermissionError。"""
        role = self.role_of(me)
        if is_manager(role):
            return
        own_key = OWNER_KEY.get(kind)
        if not own_key:
            raise PermissionError("只有负责人能改这条")
        if not me:
            raise PermissionError("先选身份，再动手")
        if self.mock:
            rows = self.mock_data.get(kind) or []
            row = next((r for r in rows if r.get("id") == rid), None)
            owner = (row or {}).get(own_key) or ""
        else:
            tid = self.conf["tables"].get(kind)
            if not tid:
                raise PermissionError("这张表还没配 table_id")
            rec = self.feishu().get_record(self.conf["app_token"], tid, rid)
            owner = plain((rec.get("fields") or {}).get(FIELDS[kind][own_key]))
        if (owner or "").strip() != me.strip():
            raise PermissionError("只能改自己的（这条属于 %s）" % (owner or "别人"))

    def check_manager(self, me, super_only=False):
        """管理权限一律以「账号」表为准。名册空/读失败都不放行——之前那样等于谁都能自封。"""
        role = self.role_of(me)
        if super_only:
            if role != SUPER:
                raise PermissionError("这一步只有超级管理员能做")
            return
        if not is_manager(role):
            raise PermissionError("只有负责人能管理成员和项目")

    # ---- 设置：日志提交时段
    def _check_log_window(self, me=""):
        """strict=1 时，只有在 [log_start, log_end] 这个时段里才交得上去（负责人不受限，好让人补交）。
        24:00 视为「到当天结束」，永远不算过点。"""
        s = self.settings()
        if s.get("strict") != "1":
            return
        if is_manager(self.role_of(me)):
            return
        start = s.get("log_start") or "21:30"
        end = s.get("log_end") or "24:00"
        now = time.strftime("%H:%M")
        if now < start:
            raise ValueError("今天 %s 才开始收日志，现在还不到时间。" % start)
        if end != "24:00" and now > end:
            raise ValueError("今天已经过了 %s 的截止时间，现在交不上去了。要补交请负责人改一下时间。" % end)

    def settings(self):
        base = dict(DEFAULT_SETTINGS)
        if self.mock:
            base.update(self.mock_settings or {})
            return base
        if self.conf is None:
            self.conf = load_conf() or {}
        base.update(self.conf.get("settings") or {})
        return base

    def save_settings(self, body, me):
        """只允许负责人改；只认 log_start / log_end / strict 三个键。"""
        self.check_manager(me)
        cur = self.settings()
        body = body or {}

        def hhmm(v, key):
            v = str(v or "").strip()
            m = re.match(r"^(\d{1,2}):(\d{2})$", v)
            if not m:
                raise ValueError("%s 要写成 HH:MM，比如 09:00" % key)
            h, mi = int(m.group(1)), int(m.group(2))
            if h == 24 and mi == 0:                # 24:00 = 到当天结束
                return "24:00"
            if not (0 <= h <= 23 and 0 <= mi <= 59):
                raise ValueError("%s 不是有效时间：%s" % (key, v))
            return "%02d:%02d" % (h, mi)

        if "log_start" in body:
            cur["log_start"] = hhmm(body.get("log_start"), "开始时间")
        if "log_end" in body:
            cur["log_end"] = hhmm(body.get("log_end"), "截止时间")
        if "strict" in body:
            cur["strict"] = "1" if str(body.get("strict")) in ("1", "true", "True") else "0"
        new_invite = None
        if "invite" in body:
            new_invite = re.sub(r"\s+", "", str(body.get("invite") or ""))
            if not (3 <= len(new_invite) <= 32):
                raise ValueError("邀请码要 3–32 个字符")
            if not re.match(r"^[A-Za-z0-9_\-]+$", new_invite):
                raise ValueError("邀请码只能用字母、数字、下划线、短横线")
        if cur["log_start"] >= cur["log_end"]:
            raise ValueError("开始时间要早于截止时间（现在 %s → %s）" % (cur["log_start"], cur["log_end"]))
        if self.mock:
            self.mock_settings = {"log_start": cur["log_start"], "log_end": cur["log_end"],
                                  "strict": cur["strict"]}
            if new_invite:
                self.mock_invite = new_invite
        else:
            save_conf({"settings": {"log_start": cur["log_start"],
                                    "log_end": cur["log_end"],
                                    "strict": cur["strict"]}})
            if new_invite:
                save_conf({"auth": {"invite": new_invite}})
                self._accounts = None
            self.conf = load_conf()
            self.audit("设置", me, "", "邀请码", "", "改邀请码")
        out = {"ok": True, "settings": cur}
        if new_invite:
            out["settings"]["invite"] = new_invite
        return out

    def save_member(self, body, me):
        """新建或修改一个成员（仅负责人）。第一个成员自动成为负责人。"""
        f = {k: v for k, v in (body.get("fields") or {}).items() if k in FIELDS["members"]}
        name = (f.get("name") or "").strip()
        if not name:
            raise ValueError("姓名不能空")
        first = not self.member_names()
        if first:
            f["role"] = MANAGER
        else:
            self.check_manager(me)
        if not f.get("role"):
            f["role"] = "成员"
        if not f.get("status"):
            f["status"] = "在职"
        self._members, self._members_at = [], 0
        return self._upsert("members", name, f)

    def save_project(self, body, me):
        self.check_manager(me)
        f = {k: v for k, v in (body.get("fields") or {}).items() if k in FIELDS["projects"]}
        title = (f.get("title") or "").strip()
        if not title:
            raise ValueError("项目名不能空")
        return self._upsert("projects", title, f)

    def _upsert(self, kind, key, fields):
        """按第一列（主键文本）判断是新建还是更新。"""
        tid = self.conf.get("tables", {}).get(kind)
        if self.mock:
            rows = self.mock_data.setdefault(kind, [])
            for r in rows:
                if (r.get(kind == "members" and "name" or "title") or "") == key:
                    r.update(fields)
                    return {"ok": True, "id": r.get("id"), "updated": True}
            row = dict(fields, id="mock_%s_%d" % (kind, next(_MOCK_SEQ)))
            rows.append(row)
            return {"ok": True, "id": row["id"]}
        if not tid:
            raise ValueError("这张表还没配 table_id：" + kind)
        body = encode(kind, fields)
        self.ensure_option(kind, body)
        field = FIELDS[kind]["name" if kind == "members" else "title"]
        rid = ""
        for r in self.feishu().list_records(self.conf["app_token"], tid):
            if plain((r.get("fields") or {}).get(field)).strip() == key:
                rid = r.get("record_id")
                break
        if rid:
            self.feishu().update_record(self.conf["app_token"], tid, rid, body)
            self.invalidate()
            return {"ok": True, "id": rid, "updated": True}
        data = self.feishu().create_record(self.conf["app_token"], tid, body)
        self.invalidate()
        return {"ok": True, "id": (data.get("record") or {}).get("record_id") or ""}

    def delete_member(self, name, me):
        self.check_manager(me)
        if not (name or "").strip():
            raise ValueError("要删谁？没给名字")
        self._members, self._members_at = [], 0
        return self._delete_by_key("members", "name", name.strip())

    def delete_project(self, title, me):
        self.check_manager(me)
        if not (title or "").strip():
            raise ValueError("要删哪个项目？没给名字")
        return self._delete_by_key("projects", "title", title.strip())

    def _delete_by_key(self, kind, key, value):
        tid = (self.conf.get("tables") or {}).get(kind)
        if self.mock:
            k = "name" if kind == "members" else "title"
            self.mock_data[kind] = [r for r in self.mock_data.get(kind, [])
                                    if r.get(k) != value]
            return {"ok": True}
        if not tid:
            raise ValueError("这张表还没配 table_id：" + kind)
        field = FIELDS[kind][key]
        for r in self.feishu().list_records(self.conf["app_token"], tid):
            if plain((r.get("fields") or {}).get(field)).strip() == value.strip():
                self.feishu().delete_record(self.conf["app_token"], tid, r["record_id"])
                self.invalidate()
                return {"ok": True, "deleted": value}
        return {"ok": True, "skipped": "没找到 " + value}

    # ---- 字段 / 选项
    def fields_of(self, kind):
        if kind in self._fmap:
            return self._fmap[kind]
        fmap = {}
        tid = (self.conf.get("tables") or {}).get(kind)
        if tid and not self.mock:
            try:
                fmap = {f.get("field_name"): f
                        for f in self.feishu().list_fields(self.conf["app_token"], tid)}
            except FeishuError:
                fmap = {}
        self._fmap[kind] = fmap
        return fmap

    def options(self):
        """给前端渲染下拉用：{kind: {字段名: [选项]}}"""
        if self.mock:
            return MOCK_OPTIONS
        kinds = list(FIELDS)
        with ThreadPoolExecutor(max_workers=6) as pool:   # 字段也并发拉
            maps = dict(zip(kinds, pool.map(self.fields_of, kinds)))
        out = {}
        for kind in kinds:
            per = {}
            for fname, f in (maps.get(kind) or {}).items():
                if f.get("type") == 3:
                    prop = f.get("property") or {}
                    per[fname] = [o.get("name") for o in (prop.get("options") or [])]
            out[kind] = per
        # 人员字段：把当前成员 + 账号姓名合并进去，新加的人立刻能选
        try:
            people = self.people_names()
        except Exception:
            people = []
        if people:
            for kind, keys in PERSON_KEYS.items():
                if kind not in out:
                    continue
                for k in keys:
                    fname = FIELDS[kind].get(k)
                    if not fname:
                        continue
                    cur = out[kind].get(fname) or []
                    merged = list(cur) + [n for n in people if n not in cur]
                    out[kind][fname] = merged
        return out

    def people_names(self):
        """人名单：成员表姓名 + 账号姓名（去重，负责人排前面）。"""
        names = []
        try:
            for m in self.members():
                n = (m.get("name") or "").strip()
                if n and n not in names:
                    names.append(n)
        except Exception:
            pass
        try:
            for a in self.accounts():
                n = (a.get("name") or "").strip()
                if n and n not in names:
                    names.append(n)
        except Exception:
            pass
        return names

    def ensure_option(self, kind, body):
        """单选值不在选项里就先把选项补上，再写记录。"""
        if self.mock or not body:
            return
        fmap = self.fields_of(kind)
        sel_names = {FIELDS[kind][k] for k in SEL_KEYS.get(kind, ())}
        tid = (self.conf.get("tables") or {}).get(kind)
        for fname, val in list(body.items()):
            if fname not in sel_names:
                continue
            f = fmap.get(fname)
            if not f or f.get("type") != 3:
                continue
            prop = f.get("property") or {}
            opts = [o.get("name") for o in (prop.get("options") or [])]
            add = [v for v in ([val] if isinstance(val, str) else val) if v and str(v) not in opts]
            if not add:
                continue
            opts = opts + [str(v) for v in add]
            prop = dict(prop)
            prop["options"] = [{"name": n, "color": i % 54} for i, n in enumerate(opts)]
            self.feishu().update_field(self.conf["app_token"], tid, f["field_id"],
                                       {"field_name": fname, "type": 3, "property": prop})
            f["property"] = prop

    def create(self, kind, fields, me="", internal=False):
        if kind not in FIELDS:
            raise ValueError("kind 不认识：" + str(kind))
        if kind not in TRASH_KINDS and not internal:
            # accounts / members / projects / audit 只能走 /api/account、/api/member …
            raise PermissionError("这张表不能这样新建：" + kind)
        fields = dict(fields or {})
        # 成员只能给自己建记录；负责人可以替任何人建
        own_key = OWNER_KEY.get(kind)
        if own_key and not is_manager(self.role_of(me)):
            if not me:
                raise PermissionError("先登录，再动手")
            fields[own_key] = me
        if kind in TRACE_KINDS and me:
            fields.setdefault("creator", me)
            fields.setdefault("editor", me)
            fields.setdefault("edited_at", time.strftime("%Y-%m-%d"))
        if kind == "logs":
            self._check_log_window(me)          # 和 /api/log 同一套时段规则
            fields.setdefault("date", time.strftime("%Y-%m-%d"))
            if not (fields.get("type") or "").strip():
                fields["type"] = "日报"
        if kind == "logs" and not (fields.get("title") or "").strip():
            # 日志标题是第一列（主键），空着在飞书里会显示成「未命名」
            who = (fields.get("submitter") or "").strip()
            day = (fields.get("date") or "")[:10][5:].replace("-", "/")
            first = (fields.get("done") or fields.get("help") or "").strip()
            first = first.splitlines()[0][:18] if first else "日志"
            fields["title"] = " ".join(x for x in (day, who, first) if x)
        body = encode(kind, fields)
        if not body:
            return {"ok": True, "skipped": True}
        if self.mock:
            row = {"id": "mock_%s_%d" % (kind, next(_MOCK_SEQ))}
            for k, v in (fields or {}).items():
                row[k] = v
            if kind == "todos":
                row["done"] = (row.get("status") == DONE_ON)
            self.mock_data.setdefault(kind, []).insert(0, row)
            self._audit_create(kind, fields, me, row["id"])
            return {"ok": True, "id": row["id"], "mock": True}
        tid = (self.conf.get("tables") or {}).get(kind)
        if not tid:
            raise ValueError("这张表还没配 table_id：" + kind)
        self.ensure_option(kind, body)
        data = self.feishu().create_record(self.conf["app_token"], tid, body)
        rec = (data.get("record") or {})
        self.invalidate()
        self._audit_create(kind, fields, me, rec.get("record_id") or "")
        return {"ok": True, "id": rec.get("record_id") or ""}

    def _audit_create(self, kind, fields, me, rid):
        if kind in ("audit", "accounts"):      # 账号相关的留痕由 register/login/save_account 自己写
            return
        act = "提交日志" if kind == "logs" else "新建"
        title = fields.get("title") or fields.get("name") or fields.get("user") or ""
        extra = {"logs": "提交了 %s 的日志" % (fields.get("date") or ""),
                 "todos": "建了一条待办", "board": "建了一个工作项",
                 "ideas": "记了一条想法"}.get(kind, "")
        self.audit(act, me, kind, title, rid, extra)

    def delete(self, kind, rid, me="", hard=False):
        """软删除：打上「删除时间」进回收站（14 天内可恢复）。hard=True 才是真删。"""
        if kind not in FIELDS:
            raise ValueError("kind 不认识：" + str(kind))
        if kind not in TRASH_KINDS:
            raise PermissionError("这个不能删（账号请改成「停用」）")
        if str(rid or "").startswith("tmp_"):
            raise ValueError("这条还在保存中，等一下再点一次")
        self.check_write(kind, rid, me)
        soft = (kind in TRASH_KINDS) and not hard
        if self.mock:
            rows = self.mock_data.get(kind, [])
            if soft:
                for r in rows:
                    if r.get("id") == rid:
                        r["deleted_at"] = time.strftime("%Y-%m-%d")
                        r["editor"] = me
                        r["edited_at"] = time.strftime("%Y-%m-%d")
            else:
                self.mock_data[kind] = [r for r in rows if r.get("id") != rid]
            self.audit("删除" if soft else "清空", me, kind, "", rid,
                       "移入回收站" if soft else "彻底删除")
            return {"ok": True, "mock": True, "soft": soft}
        tid = (self.conf.get("tables") or {}).get(kind)
        if not tid:
            raise ValueError("这张表还没配 table_id：" + kind)
        if soft:
            self.feishu().update_record(self.conf["app_token"], tid, rid, {
                "删除时间": today_ms(),
                "最后修改人": me,
                "最后修改时间": today_ms(),
            })
            self.audit("删除", me, kind, "", rid, "移入回收站")
        else:
            self.feishu().delete_record(self.conf["app_token"], tid, rid)
            self.audit("清空", me, kind, "", rid, "彻底删除")
        self.invalidate()
        return {"ok": True, "soft": soft}

    # ---- 回收站 ----
    def trash(self, me=""):
        """回收站：14 天内软删掉的记录。管理者看全部，其他人只看自己删的。"""
        mgr = is_manager(self.role_of(me))
        out = []
        for kind in TRASH_KINDS:
            rows = []
            if self.mock:
                rows = [r for r in (self.mock_data.get(kind) or []) if r.get("deleted_at")]
            else:
                tid = (self.conf.get("tables") or {}).get(kind)
                if tid:
                    try:
                        rows = [decode(kind, r) for r in
                                self.feishu().list_records(self.conf["app_token"], tid)]
                    except FeishuError:
                        rows = []
                rows = [r for r in rows if r.get("deleted_at")]
            for r in rows:
                d = str(r.get("deleted_at") or "")[:10]
                left = max(0, 14 + days_between(d, time.strftime("%Y-%m-%d")))
                r = dict(r)
                r["kind"] = kind
                r["days_left"] = left
                r["deleter"] = r.get("editor") or ""
                if mgr or (r["deleter"] == me):
                    out.append(r)
        out.sort(key=lambda r: str(r.get("deleted_at") or ""), reverse=True)
        return {"rows": out}

    def _trash_row(self, kind, rid):
        """取回收站里那条记录（不存在返回 None）。"""
        if self.mock:
            for r in self.mock_data.get(kind, []):
                if r.get("id") == rid:
                    return r
            return None
        tid = (self.conf.get("tables") or {}).get(kind)
        if not tid:
            return None
        try:
            return decode(kind, self.feishu().get_record(self.conf["app_token"], tid, rid))
        except FeishuError:
            return None

    def _check_trash_owner(self, kind, rid, me):
        """能操作这条吗：管理者随便，其他人只能动自己删的。"""
        if kind not in TRASH_KINDS:
            raise ValueError("这张表不进回收站：" + str(kind))
        if is_manager(self.role_of(me)):
            return
        row = self._trash_row(kind, rid)
        if not row:
            raise ValueError("回收站里没有这条（可能已经被清了）")
        if not row.get("deleted_at"):
            raise ValueError("这条不在回收站里")
        if (row.get("editor") or "") != me:
            raise PermissionError("这是「%s」删的，只有他本人或负责人能操作" % (row.get("editor") or "别人"))

    def restore(self, kind, rid, me=""):
        self._check_trash_owner(kind, rid, me)
        if kind not in TRASH_KINDS:
            raise ValueError("这张表不进回收站：" + str(kind))
        if self.mock:
            for r in self.mock_data.get(kind, []):
                if r.get("id") == rid:
                    r.pop("deleted_at", None)
        else:
            tid = (self.conf.get("tables") or {}).get(kind)
            if not tid:
                raise ValueError("这张表还没配 table_id：" + kind)
            self.feishu().update_record(self.conf["app_token"], tid, rid, {"删除时间": None})
        self.audit("恢复", me, kind, "", rid)
        self.invalidate()
        return {"ok": True}

    def purge(self, kind, rid, me=""):
        if kind not in TRASH_KINDS:
            raise PermissionError("这个不能彻底删（账号请改成「停用」）")
        self._check_trash_owner(kind, rid, me)
        return self.delete(kind, rid, me, hard=True)

    def purge_old(self, days=14):
        """把回收站里超过 14 天的真删掉。返回清了几个。"""
        if self.mock:
            return 0
        cut = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
        n = 0
        for kind in TRASH_KINDS:
            tid = (self.conf.get("tables") or {}).get(kind)
            if not tid:
                continue
            try:
                rows = [decode(kind, r) for r in
                        self.feishu().list_records(self.conf["app_token"], tid)]
            except FeishuError:
                continue
            old = [r for r in rows if str(r.get("deleted_at") or "")[:10]
                   and str(r.get("deleted_at"))[:10] <= cut]
            if not old:
                continue
            self.feishu().delete_records(self.conf["app_token"], tid, [r["id"] for r in old])
            n += len(old)
        if n:
            self.invalidate()
        return n

    def patch(self, kind, rid, fields, me=""):
        if kind not in FIELDS:
            raise ValueError("kind 不认识：" + str(kind))
        if str(rid or "").startswith("tmp_"):
            raise ValueError("这条还在保存中，等一下再点一次")
        self.check_write(kind, rid, me)
        own_key = OWNER_KEY.get(kind)
        if own_key and not is_manager(self.role_of(me)) and fields:
            fields = {k: v for k, v in fields.items() if k != own_key}
        fields = dict(fields or {})
        if kind in TRACE_KINDS and me:
            fields["editor"] = me
            fields["edited_at"] = time.strftime("%Y-%m-%d")
        body = encode(kind, fields)
        if not body:
            return {"ok": True, "skipped": True}
        if self.mock:
            for row in self.mock_data.get(kind, []):
                if row["id"] == rid:
                    row.update(fields)
                    break
            self._audit_patch(kind, fields, me, rid)
            return {"ok": True, "mock": True}
        tid = self.conf["tables"].get(kind)
        if not tid:
            raise ValueError("这张表还没配 table_id：" + kind)
        self.ensure_option(kind, body)
        self.feishu().update_record(self.conf["app_token"], tid, rid, body)
        self.invalidate()
        self._audit_patch(kind, fields, me, rid)
        return {"ok": True}

    def _audit_patch(self, kind, fields, me, rid):
        if kind in ("audit", "accounts"):
            return
        skip = {"editor", "edited_at", "creator"}
        cn = dict(FIELDS.get(kind) or {})
        cn.update({"done": "状态", "done_at": "完成日期", "pct": "进度"})
        diff = "、".join("%s → %s" % (cn.get(k, k), v) for k, v in fields.items()
                         if k not in skip and v not in (None, ""))
        if not diff:
            return
        self.audit("修改", me, kind, "", rid, diff)

    def create_log(self, rec, me=""):
        rec = dict(rec or {})
        if not is_manager(self.role_of(me)):
            if not me:
                raise PermissionError("先登录，再写日志")
            rec["submitter"] = me
        elif not rec.get("submitter"):
            rec["submitter"] = me
        rec.setdefault("creator", rec.get("submitter") or me)
        rec.setdefault("editor", rec.get("submitter") or me)
        rec.setdefault("edited_at", time.strftime("%Y-%m-%d"))
        rec.setdefault("date", time.strftime("%Y-%m-%d"))
        if not (rec.get("type") or "").strip():
            rec["type"] = "日报"
        self._check_log_window(me)
        if self.mock:
            rec = dict(rec)
            rec["id"] = rec.get("id") or ("mock%d" % int(time.time() * 1000))
            self.mock_data["logs"].insert(0, rec)
            self.audit("提交日志", rec.get("submitter") or me, "logs",
                       rec.get("title") or "", rec["id"],
                       (rec.get("done") or "")[:80])
            return {"ok": True, "id": rec["id"], "mock": True}
        tid = self.conf["tables"].get("logs")
        if not tid:
            raise ValueError("日志表还没配 table_id")
        body = encode("logs", rec)
        self.ensure_option("logs", body)
        data = self.feishu().create_record(self.conf["app_token"], tid, body)
        rec_obj = data.get("record") or {}
        self.invalidate()
        self.audit("提交日志", rec.get("submitter") or me, "logs",
                   rec.get("title") or "", rec_obj.get("record_id") or "",
                   (rec.get("done") or "")[:80])
        return {"ok": True, "id": rec_obj.get("record_id") or ""}


DIGEST_DIR = os.path.join(ROOT, "日报")


def list_digests(limit=60):
    """读「日报/YYYY-MM-DD.md」，按日期倒序返回 [{date, text, size}]。"""
    out = []
    if not os.path.isdir(DIGEST_DIR):
        return out
    for fn in sorted(os.listdir(DIGEST_DIR), reverse=True):
        if not fn.endswith(".md"):
            continue
        stem = fn[:-3]
        if len(stem) != 10 or stem[4] != "-" or stem[7] != "-":
            continue
        p = os.path.join(DIGEST_DIR, fn)
        try:
            with io.open(p, encoding="utf-8") as f:
                text = f.read()
        except Exception:
            continue
        out.append({"date": stem, "text": text, "size": len(text)})
        if len(out) >= limit:
            break
    return out


def mock_seed():
    """--mock 用的假数据：直接读 种子数据.json，字段与真表一致。"""
    base = {"todos": [], "board": [], "logs": [], "ideas": [], "members": [], "projects": []}
    path = ""
    for n in ("种子数据.json", "seed.json"):     # seed.json 是打包到服务器时用的英文名
        p = os.path.join(ROOT, n)
        if os.path.exists(p):
            path = p
            break
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                seed = json.load(f)
        except Exception:
            seed = {}
        for kind in ("todos", "board", "logs", "ideas", "members", "projects"):
            for i, row in enumerate(seed.get(kind) or []):
                row = dict(row)
                row["id"] = "mock_%s_%d" % (kind, i)
                if kind == "todos":
                    row["done"] = (row.get("status") == DONE_ON)
                base[kind].append(row)
    base["tables"] = {"app_token": "mock_app_token", "todos": "mock_tbl_todo",
                      "board": "mock_tbl_board", "logs": "mock_tbl_log",
                      "ideas": "mock_tbl_idea"}
    base["accounts"] = mock_accounts()
    base["audit"] = []
    return base


import itertools
import queue
_MOCK_SEQ = itertools.count(int(time.time() * 1000))

MOCK_USERS = [("azhe", "阿哲", SUPER), ("wenwen", "文文", ROLE_MEMBER),
              ("laoxu", "老徐", ROLE_MEMBER)]


def mock_accounts():
    """预览实例的演示账号：密码统一 123456。"""
    out = []
    for user, name, role in MOCK_USERS:
        salt = new_salt()
        out.append({"id": "mock_acc_" + user, "user": user, "name": name,
                    "salt": salt, "hash": hash_pwd("123456", salt),
                    "role": role, "state": "在职", "invite": "LYMTRIX",
                    "join": "2026-11-01", "last": ""})
    return out


SVC = None

MIME = {
    ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg",
    ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml",
    ".md": "text/plain; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "FeishuWorkbench/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s  %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # ---- helpers
    def _cors(self):
        """跨域部署（前端与 API 不同源）时放行来源；同源部署时 Origin 为空，什么都不加。"""
        origin = self.headers.get("Origin")
        if not origin:
            return
        allow = CORS_ORIGINS
        if "*" in allow or origin in allow:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_json(self, obj, status=200, headers=None):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        for k, v in (headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def send_file(self, path):
        if not os.path.isfile(path):
            self.send_error(404, "not found")
            return
        ext = os.path.splitext(path)[1].lower()
        with open(path, "rb") as f:
            raw = f.read()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(raw)))
        self._cors()
        # 页面和脚本不许缓存：改完刷新就能看到新版本
        if ext in (".html", ".js", ".css"):
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
        else:
            self.send_header("Cache-Control", "max-age=600")
        self.end_headers()
        self.wfile.write(raw)

    def body_json(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            return {}
        if n < 0 or n > 2 * 1024 * 1024:      # 2MB 上限，正常表单远小于此
            return {}
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def cookie_token(self):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "wb_sess":
                return v
        return ""

    def session(self):
        s = sess_get(self.cookie_token())
        if s:
            return s
        if SVC.noauth:                     # 仅 --mock --noauth 的预览实例用
            return {"user": "preview", "name": SVC.preview_name(), "role": SUPER}
        return None

    def me(self):
        """当前登录的人（显示名 = 真实姓名）。没登录就是空字符串。"""
        s = self.session()
        return (s or {}).get("name") or ""

    def ip(self):
        return self.client_address[0] if self.client_address else ""

    # ---- routes
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path in ("/", "/index.html", "/工作台.html"):
            for name in INDEX_NAMES:
                fp = os.path.join(WEB_DIR, name)
                if os.path.isfile(fp):
                    return self.send_file(fp)
            return self.send_error(404, "no index.html")
        if path in ("/admin", "/admin/", "/管理后台.html"):
            for name in ADMIN_NAMES:
                fp = os.path.join(WEB_DIR, name)
                if os.path.isfile(fp):
                    return self.send_file(fp)
            return self.send_error(404, "还没装管理后台.html")
        if path == "/frame":
            # 截图用：把工作台塞进指定宽度的 iframe（headless 的窗口最小宽度约 500px）
            qs = dict(urllib.parse.parse_qsl(parsed.query))
            def _num(v, lo, hi, dft):
                try:
                    return max(lo, min(hi, int(float(v))))
                except (TypeError, ValueError):
                    return dft
            w = _num(qs.pop("w", None), 240, 2400, 430)
            h = _num(qs.pop("h", None), 300, 6000, 1600)
            src = "/?" + urllib.parse.urlencode(qs)
            html = ("<!doctype html><html><head><meta charset='utf-8'></head>"
                    "<body style='margin:0;background:#f4f5f7;overflow:hidden'>"
                    "<iframe src='%s' style='width:%spx;height:%spx;border:0;display:block' "
                    "scrolling='no'></iframe></body></html>" % (src, w, h))
            raw = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return self.wfile.write(raw)
        if path == "/api/events":
            # SSE：一条长连接，服务器一有写入就推一条 {"t":"data"}，前端据此 reload
            sess = self.session()
            if not sess:
                return self.send_json(self.unauth_payload(), 401)
            q = BUS.sub()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                self._cors()
                self.end_headers()
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=20)
                        payload = "data: " + json.dumps(msg, ensure_ascii=False) + "\n\n"
                    except queue.Empty:
                        payload = ": ping\n\n"
                    self.wfile.write(payload.encode("utf-8"))
                    self.wfile.flush()
            except Exception:
                pass
            finally:
                BUS.unsub(q)
            return
        if path == "/api/inbox":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json({"ok": True, "rows": SVC.list_inbox(self.me())})
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
        if path == "/api/digests":
            # 历史日报：digest.py 落盘的「日报/YYYY-MM-DD.md」，只读
            try:
                return self.send_json({"ok": True, "rows": list_digests()})
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/commentsall":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json({"ok": True, "rows": SVC.list_comments_all()})
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/comments":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                _q = dict(urllib.parse.parse_qsl(parsed.query))
                return self.send_json(SVC.list_comments(_q.get("log")))
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/me":
            s = self.session()
            if not s:
                p = self.unauth_payload()
                p["accounts"] = len(SVC.accounts())
                return self.send_json(p, 401)
            return self.send_json({"ok": True, "user": s.get("user"), "name": s.get("name"),
                                   "role": s.get("role"), "avatar": SVC.avatar_of(s.get("name"))})
        if path == "/api/audit":
            _s = self.session()
            if not _s:
                return self.send_json(self.unauth_payload(), 401)
            _qs = dict(urllib.parse.parse_qsl(parsed.query))
            if not (_qs.get("kind") and _qs.get("id")):     # 只查某一条的流水：团队成员都能看
                try:
                    SVC.check_manager(_s.get("name"))
                except PermissionError as e:
                    return self.send_json({"ok": False, "error": str(e)}, 403)
            s = self.session()
            if not s:
                return self.send_json(self.unauth_payload(), 401)
            qs = dict(urllib.parse.parse_qsl(parsed.query))
            try:
                return self.send_json({"ok": True, "rows": SVC.audit_list(
                    qs.get("kind") or "", qs.get("id") or "", int(qs.get("limit") or 100))})
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
        if path == "/api/trash":
            s = self.session()
            if not s:
                return self.send_json(self.unauth_payload(), 401)
            try:
                return self.send_json({"ok": True, **SVC.trash(s.get("name"))})
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
        if path == "/api/accounts":
            s = self.session()
            if not s:
                return self.send_json(self.unauth_payload(), 401)
            if not is_manager(SVC.role_of(s.get("name"))):
                return self.send_json({"ok": False, "error": "只有超级管理员能看账号"}, 403)
            rows = [{"user": a.get("user"), "name": a.get("name"), "role": a.get("role"),
                     "state": a.get("state"), "invite": a.get("invite"),
                     "join": a.get("join"), "last": a.get("last")} for a in SVC.accounts()]
            return self.send_json({"ok": True, "rows": rows, "invite": SVC.invite()})
        if path == "/api/status":
            ok, err = SVC.ready()
            payload = {"ok": ok, "error": err, "mock": SVC.mock}
            # 表 id / app_token 只在登录后才给（未登录看一眼就够判断服务活没活）
            if ok and not SVC.mock and self.session():
                payload["tables"] = dict(SVC.conf.get("tables") or {},
                                         app_token=SVC.conf.get("app_token"))
            return self.send_json(payload)
        if path == "/api/bootstrap":
            if not self.session():
                return self.send_json(self.unauth_payload(), 401)
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.bootstrap(self.me()))
            except FeishuError as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        # 静态文件：只放行图片/文档这类，绝不吐 .json（配置里有 app_secret）和 .py
        safe = os.path.normpath(path.lstrip("/"))
        full = os.path.abspath(os.path.join(WEB_DIR, safe))
        ext = os.path.splitext(full)[1].lower()
        ALLOW = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".svg",
                 ".md", ".txt", ".pdf", ".css", ".js", ".woff2"}
        inside = os.path.commonpath([WEB_DIR, full]) == WEB_DIR
        if inside and ext in ALLOW and os.path.isfile(full):
            return self.send_file(full)
        self.send_error(404, "not found")

    def unauth_payload(self):
        """没会话时回的东西：区分「登录过期」和「被别处登录顶下线」。"""
        if was_kicked(self.cookie_token()):
            return {"ok": False, "need_login": True, "kicked": True,
                    "error": "这个账号刚刚在别的地方登录了，这台已经下线"}
        return {"ok": False, "error": "未登录", "need_login": True}

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        body = self.body_json()

        # ---- 登录 / 注册：不需要会话
        if path == "/api/login":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                r = SVC.login(body.get("username"), body.get("password"), self.ip())
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
            tok = sess_open(r["user"], r["name"], r["role"])
            kicked = sess_drop_user(r["user"], keep=tok)   # 一个账号只留一台在线
            if kicked:
                r = dict(r, kicked=kicked)
            return self.send_json(r, headers=[(
                "Set-Cookie", "wb_sess=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Lax"
                % (tok, SESSION_DAYS * 86400))])
        if path == "/api/register":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                r = SVC.register(body.get("username"), body.get("password"),
                                 body.get("name"), body.get("invite"), self.ip())
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
            tok = sess_open(r["user"], r["name"], r["role"])
            kicked = sess_drop_user(r["user"], keep=tok)   # 一个账号只留一台在线
            if kicked:
                r = dict(r, kicked=kicked)
            return self.send_json(r, headers=[(
                "Set-Cookie", "wb_sess=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Lax"
                % (tok, SESSION_DAYS * 86400))])
        if path == "/api/logout":
            sess_drop(self.cookie_token())
            return self.send_json({"ok": True}, headers=[
                ("Set-Cookie", "wb_sess=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")])

        # ---- 其余接口都要登录
        sess = self.session()
        if not sess:
            return self.send_json(self.unauth_payload(), 401)
        me = sess.get("name") or ""

        if path == "/api/online":
            try:
                rows = sess_online(int((body or {}).get("within") or 300))
            except Exception:
                rows = []
            return self.send_json({"ok": True, "rows": rows, "me": me})
        if path == "/api/profile":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                r = SVC.change_profile(me, (body or {}).get("name"), (body or {}).get("avatar"))
                with SESS_LOCK:
                    sess = SESSIONS.get(self.cookie_token())
                    if sess and r.get("name"):
                        sess["name"] = r["name"]
                return self.send_json(r)
            except ValueError as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/comments":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.list_comments(body.get("log")))
            except ValueError as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/commentsall":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json({"ok": True, "rows": SVC.list_comments_all()})
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/comment":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.add_comment(body.get("log"), body.get("body"), me))
            except ValueError as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/messages":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                me2 = self.me()
                return self.send_json({"ok": True, "me": me2,
                                       "rows": SVC.list_messages(me2, body.get("peer") or "",
                                                                 body.get("since") or 0,
                                                                 body.get("limit") or 200)})
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
        if path == "/api/message":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.add_message(self.me(), body.get("to") or "",
                                                      body.get("body") or ""))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
        if path == "/api/peers":
            return self.send_json({"ok": True, "rows": SVC.chat_peers(self.me())})
        if path == "/api/posts":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json({"ok": True, "me": self.me(),
                                       "rows": SVC.list_posts(body.get("kind") or "")})
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
        if path == "/api/post":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.add_post(self.me(), body.get("kind") or "吐槽",
                                                   body.get("body") or ""))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
        if path == "/api/postdel":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.del_post(body.get("id"), self.me()))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
        if path == "/api/postlike":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.like_post(body.get("id"), self.me()))
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
        if path == "/api/commentdel":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.del_comment(body.get("id"), me))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/password":
            try:
                return self.send_json(SVC.change_password(me, body.get("old"), body.get("new")))
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/account":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                if body.get("action") == "delete":
                    u = (body.get("user") or (body.get("fields") or {}).get("user") or "").strip()
                    return self.send_json(SVC.delete_account(u, me))
                return self.send_json(SVC.save_account(body, me))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/member":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                if body.get("action") == "delete":
                    nm = body.get("name") or (body.get("fields") or {}).get("name")
                    return self.send_json(SVC.delete_member(nm, self.me()))
                return self.send_json(SVC.save_member(body, self.me()))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/settings":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.save_settings(body.get("settings") or body, self.me()))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/project":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                if body.get("action") == "delete":
                    nm = body.get("title") or (body.get("fields") or {}).get("title")
                    return self.send_json(SVC.delete_project(nm, self.me()))
                return self.send_json(SVC.save_project(body, self.me()))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
            except Exception as e:
                return self.send_json({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}, 500)
        if path == "/api/patch":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.patch(body.get("kind"), body.get("id"), body.get("fields"), self.me()))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
        if path == "/api/log":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.create_log(body, self.me()))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
        if path == "/api/create":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.create(body.get("kind"), body.get("fields"), self.me()))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
        if path == "/api/delete":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.delete(body.get("kind"), body.get("id"), self.me()))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
        if path == "/api/restore":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.restore(body.get("kind"), body.get("id"), self.me()))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
        if path == "/api/purge":
            ok, err = SVC.ready()
            if not ok:
                return self.send_json({"ok": False, "error": err}, 503)
            try:
                return self.send_json(SVC.purge(body.get("kind"), body.get("id"), self.me()))
            except PermissionError as e:
                return self.send_json({"ok": False, "error": str(e)}, 403)
            except (FeishuError, ValueError) as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
        self.send_json({"ok": False, "error": "no such route"}, 404)


def main():
    _sess_load()
    global WEB_DIR, CORS_ORIGINS
    global SVC
    port = 8787
    host = "127.0.0.1"
    mock = False
    noauth = False
    args = sys.argv[1:]
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--mock":
            mock = True
        elif a == "--noauth":
            noauth = True
        elif a == "--port" and i + 1 < len(args):
            port = int(args[i + 1]); i += 1
        elif a == "--host" and i + 1 < len(args):
            host = args[i + 1]; i += 1
        elif a == "--web" and i + 1 < len(args):
            globals()["WEB_DIR"] = os.path.abspath(args[i + 1]); i += 1
        elif a == "--cors" and i + 1 < len(args):
            globals()["CORS_ORIGINS"] = [x.strip() for x in args[i + 1].split(",") if x.strip()]; i += 1
        elif a == "--no-static":
            globals()["WEB_DIR"] = os.path.join(ROOT, "__no_web__"); i += 0
        elif a == "--conf" and i + 1 < len(args):
            globals()["CONF_PATH"] = os.path.abspath(args[i + 1]); i += 1
        elif a == "--db" and i + 1 < len(args):
            globals()["DB_PATH"] = os.path.abspath(args[i + 1]); i += 1
        elif a == "--store" and i + 1 < len(args):
            v = str(args[i + 1]).strip().lower()
            if v not in ("sqlite", "feishu"):
                print("--store 只能是 sqlite 或 feishu")
                return 1
            globals()["STORE_MODE"] = v; i += 1
        elif a.lower().endswith(".json"):
            globals()["CONF_PATH"] = os.path.abspath(a)
        elif a.lower().endswith(".db"):
            globals()["DB_PATH"] = os.path.abspath(a)
        i += 1

    SVC = Service(mock=mock)
    if noauth and host not in ("127.0.0.1", "localhost", "::1"):
        sys.stderr.write("!! --noauth 只允许配合 --host 127.0.0.1（免密实例不能被局域网访问），已忽略\n")
        noauth = False
    SVC.noauth = bool(noauth and mock)
    ok, err = SVC.ready()
    url = "http://%s:%d/" % ("127.0.0.1" if host in ("0.0.0.0", "::") else host, port)
    seeded = False
    if ok and not mock:
        try:
            seeded = seed_default_admin()
        except Exception as e:
            print("!! 初始账号步骤异常：%s" % e)

    print("=" * 58)
    print("  飞书工作台   " + url)
    if host in ("0.0.0.0", "::"):
        import socket
        try:
            s_ = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s_.connect(("8.8.8.8", 80))
            lan = s_.getsockname()[0]
            s_.close()
            print("  手机同 WiFi 打开  http://%s:%d/" % (lan, port))
        except Exception:
            pass
    print("  网页目录  %s" % WEB_DIR)
    print("  配置文件  %s%s" % (CONF_PATH, "" if os.path.exists(CONF_PATH) else "   ← 不存在（本地存储模式不需要）"))
    if mock:
        print("  模式：MOCK（假数据，不连飞书，改完即弃）")
    elif ok and store_mode(SVC.conf) == "sqlite":
        print("  存储：本地数据库  %s" % DB_PATH)
        store_obj = SVC.feishu()
        enc = bool(getattr(store_obj, "encrypted", False))
        print("  加密：%s" % ("开（内容加密存库，密钥见 config.json 的 crypto.key 或 LYMTRIX_KEY）"
                            if enc else "关（config.json 里 crypto.enabled=false）"))
        print("  数据：%d 条记录，全部在这一个 .db 文件里（备份就是复制它）"
              % (store_obj.count() if hasattr(store_obj, "count") else 0))
        if seeded:
            print("  初始账号  %s / %s   ← 登录后请立刻改密码"
                  % (DEFAULT_ADMIN_USER, DEFAULT_ADMIN_PWD))
    elif ok:
        print("  存储：飞书多维表格 · app_token=%s" % SVC.conf.get("app_token"))
    if not os.path.isdir(WEB_DIR):
        print("  !! 网页目录不存在（路径里有空格要加引号）：%s" % WEB_DIR)
        print("  !! 暂时回退到程序目录 %s" % ROOT)
        globals()["WEB_DIR"] = ROOT
    if CORS_ORIGINS:
        print("  跨域白名单  %s" % ", ".join(CORS_ORIGINS))
    if not mock and not ok:
        print("  模式：未就绪 —— %s" % err)
        print("  页面仍可打开，会以本地数据运行。")
    print("=" * 58)
    try:
        httpd = ThreadingHTTPServer((host, port), Handler)
    except OSError as e:
        print("端口 %d 起不来：%s（换一个：--port 8788）" % (port, e))
        return 1

    # 后台保温：最近 3 分钟有人用过，就每 15 秒刷一次缓存
    def _warm():
        last_purge = 0
        while True:
            time.sleep(15)
            try:
                if not ok or mock:
                    continue
                # 每天清一次回收站里过期的（14 天）
                if time.time() - last_purge > 6 * 3600:
                    last_purge = time.time()
                    try:
                        n = SVC.purge_old(14)
                        if n:
                            print("回收站清理：删掉 %d 条超过 14 天的记录" % n)
                    except Exception as e:
                        print("回收站清理失败：%s" % e)
                if time.time() - SVC.last_seen > 180:
                    continue
                SVC.invalidate()
                SVC.bootstrap("")
            except Exception:
                pass
    threading.Thread(target=_warm, daemon=True).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    return 0


if __name__ == "__main__":
    sys.exit(main())
