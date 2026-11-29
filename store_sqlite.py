"""LYMTRIX 团队工作台 · 本地 SQLite 存储

不依赖飞书多维表格：所有记录都存在一个 .db 文件里。

对外接口和 server.Feishu 完全一致，所以 Service 层一行都不用改：
    token()
    list_records(app_token, table)          -> [{"record_id","fields":{中文名:值}}]
    get_record(app_token, table, rid)
    create_record(app_token, table, fields) -> {"record": {...}}
    update_record(app_token, table, rid, fields)
    delete_record(app_token, table, rid)
    delete_records(app_token, table, [rid])
    list_fields(app_token, table)           -> [{"field_id","field_name","type","property"}]
    update_field(app_token, table, field, body)

其中 table 直接用 kind 名（todos / board / logs / ideas / members / projects / accounts / audit），
fields 是「中文列名 -> 值」，和飞书那一套保持一致（日期是毫秒整数，数值是数字，单选是字符串）。

两处与飞书不同、但对我们更友好的地方：
  1. update_record 的字段是「合并」语义：值给 None 表示清空该列。
  2. 单选选项可以随时新增（ensure_option 那条路径仍然可用），不会报 UserFieldConvFail。
"""

import json
import os
import sqlite3
import threading
import time
import uuid

try:
    import crypto_store as CRY            # 同目录；缺了就当没加密
except Exception:                         # pragma: no cover
    CRY = None

ENC_PREFIX = "E1:"                       # 数据库里密文的标记前缀（明文行没有这个前缀）
SCHEMA_VERSION = 1


class StoreError(Exception):
    """对齐 FeishuError 的异常类型（构造时会把真正的异常类传进来）。"""


class _Tx(object):
    """把 sqlite3 连接包一层：`with self._conn() as c:` 结束时**提交并关闭**。

    直接用 sqlite3 的 `with conn as c` 只提交事务、不关连接；
    长时间运行会攒下一堆没关的句柄（还会拖住 WAL checkpoint）。
    """

    __slots__ = ("conn", "close")

    def __init__(self, conn, close=True):
        self.conn = conn
        self.close = close

    def __enter__(self):
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.conn.commit()
            else:
                self.conn.rollback()
        finally:
            if self.close:
                try:
                    self.conn.close()
                except Exception:
                    pass
        return False


class SqliteStore:
    def __init__(self, path, schema, err_cls=None, key=None):
        self.path = os.path.abspath(path)
        self.schema = schema or {}
        self.err = err_cls or StoreError
        self.key = key if (key and CRY) else None     # 32 字节密钥；None = 不加密
        self._lock = threading.RLock()
        d = os.path.dirname(self.path)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        self._init()

    # ---------------------------------------------------------------- 连接 / 建表
    def _conn(self):
        """返回常驻连接（整个进程一条），并发的请求靠 self._lock 串行化。

        不要把 connect + `PRAGMA journal_mode=WAL` 放在每次调用里：
        切换日志模式需要短暂排他锁，多个请求同时切换时会互相等待，
        表现就是「注册转圈十几秒」。
        """
        if getattr(self, "_db", None) is None:
            d = sqlite3.connect(self.path, timeout=8, check_same_thread=False)
            d.row_factory = sqlite3.Row
            d.execute("PRAGMA journal_mode=WAL")
            d.execute("PRAGMA synchronous=NORMAL")
            d.execute("PRAGMA busy_timeout=8000")
            self._db = d
        return _Tx(self._db, close=False)

    def _init(self):
        self._lock.acquire()
        try:
            self._conn()          # 先建连接
        finally:
            self._lock.release()
        with self._lock, self._conn() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS rec (
                    id      TEXT PRIMARY KEY,
                    tbl     TEXT NOT NULL,
                    data    TEXT NOT NULL,          -- {中文列名: 值} 的 JSON
                    created REAL NOT NULL,
                    updated REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS rec_tbl ON rec(tbl, created);

                CREATE TABLE IF NOT EXISTS fld (
                    tbl   TEXT NOT NULL,
                    name  TEXT NOT NULL,
                    type  INTEGER NOT NULL,         -- 1 文本 / 2 数字 / 3 单选 / 5 日期
                    opts  TEXT NOT NULL DEFAULT '[]',
                    PRIMARY KEY (tbl, name)
                );

                CREATE TABLE IF NOT EXISTS meta (
                    k TEXT PRIMARY KEY,
                    v TEXT NOT NULL
                );
                """
            )
            for tbl, per in self.schema.items():
                for name, spec in per.items():
                    typ, opts = spec if isinstance(spec, (tuple, list)) else (spec, [])
                    c.execute(
                        "INSERT INTO fld(tbl,name,type,opts) VALUES(?,?,?,?)"
                        " ON CONFLICT(tbl,name) DO UPDATE SET"
                        "   type=CASE WHEN fld.type<>excluded.type THEN excluded.type ELSE fld.type END,"
                        "   opts=CASE WHEN fld.opts='[]' THEN excluded.opts ELSE fld.opts END",
                        (tbl, name, int(typ), json.dumps(list(opts or []), ensure_ascii=False)),
                    )
            c.execute("INSERT INTO meta(k,v) VALUES('schema_version',?)"
                      " ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(SCHEMA_VERSION),))

    # ---------------------------------------------------------------- 基础信息
    def token(self):
        return "local"

    def tables(self):
        with self._conn() as c:
            return [r["tbl"] for r in c.execute("SELECT DISTINCT tbl FROM rec ORDER BY tbl")]

    def count(self, tbl=""):
        with self._conn() as c:
            if tbl:
                return c.execute("SELECT COUNT(*) n FROM rec WHERE tbl=?", (tbl,)).fetchone()["n"]
            return c.execute("SELECT COUNT(*) n FROM rec").fetchone()["n"]

    def path_of(self):
        return self.path

    # ---------------------------------------------------------------- 元数据
    def meta_get(self, k, default=None):
        with self._conn() as c:
            r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return r["v"] if r else default

    def meta_set(self, k, v):
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO meta(k,v) VALUES(?,?)"
                      " ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))
        return True

    # ---------------------------------------------------------------- 加解密
    @property
    def encrypted(self):
        return self.key is not None

    def _pack(self, fields):
        """dict → 落库的字符串（有密钥就整段加密）。"""
        text = json.dumps(fields or {}, ensure_ascii=False)
        if self.key is None:
            return text
        return ENC_PREFIX + CRY.seal_text(text, self.key)

    def _unpack(self, raw):
        """落库的字符串 → dict；兼容没加密的老行。"""
        raw = raw or "{}"
        if raw.startswith(ENC_PREFIX):
            if self.key is None:
                raise self.err("数据库是加密的，但没有密钥 —— 检查 config.json 的 crypto.key"
                               "（或环境变量 LYMTRIX_KEY）")
            try:
                raw = CRY.unseal_text(raw[len(ENC_PREFIX):], self.key)
            except ValueError as e:
                raise self.err("解密失败：%s" % e)
        try:
            return json.loads(raw)
        except Exception:
            return {}

    def migrate(self):
        """把历史明文行就地加密；返回改了几行。"""
        if self.key is None:
            return 0
        n = 0
        with self._lock, self._conn() as c:
            rows = list(c.execute("SELECT id,data FROM rec"))
            for r in rows:
                if not (r["data"] or "").startswith(ENC_PREFIX):
                    c.execute("UPDATE rec SET data=? WHERE id=?",
                              (self._pack(self._unpack(r["data"])), r["id"]))
                    n += 1
        return n

    # ---------------------------------------------------------------- 记录
    def _row(self, r):
        return {"record_id": r["id"], "fields": self._unpack(r["data"])}

    def list_records(self, app_token=None, table=None):
        if not table:
            raise self.err("list_records 缺少表名")
        try:
            with self._conn() as c:
                rows = list(c.execute(
                    "SELECT id,data FROM rec WHERE tbl=? ORDER BY created, id", (table,)))
        except sqlite3.Error as e:
            raise self.err("读数据库失败（%s）：%s" % (e, self.path))
        return [self._row(r) for r in rows]

    def get_record(self, app_token=None, table=None, record_id=None):
        with self._conn() as c:
            r = c.execute("SELECT id,data FROM rec WHERE id=? AND tbl=?",
                          (record_id or "", table or "")).fetchone()
        if not r:
            raise self.err("记录不存在：%s" % record_id)
        return self._row(r)

    def create_record(self, app_token=None, table=None, fields=None):
        if not table:
            raise self.err("create_record 缺少表名")
        rid = "rec_" + uuid.uuid4().hex[:16]
        data = self._pack(fields or {})
        now = time.time()
        try:
            with self._lock, self._conn() as c:
                c.execute("INSERT INTO rec(id,tbl,data,created,updated) VALUES(?,?,?,?,?)",
                          (rid, table, data, now, now))
        except sqlite3.Error as e:
            raise self.err("写数据库失败（%s）：%s" % (e, self.path))
        return {"record": {"record_id": rid, "fields": dict(fields or {})}}

    def update_record(self, app_token=None, table=None, record_id=None, fields=None):
        rid = record_id or ""
        with self._lock, self._conn() as c:
            r = c.execute("SELECT data FROM rec WHERE id=? AND tbl=?",
                          (rid, table or "")).fetchone()
            if not r:
                raise self.err("记录不存在：%s" % rid)
            data = self._unpack(r["data"])
            for k, v in (fields or {}).items():
                if v is None:
                    data.pop(k, None)          # None = 清空这一列（和飞书一致）
                else:
                    data[k] = v
            c.execute("UPDATE rec SET data=?, updated=? WHERE id=?",
                      (self._pack(data), time.time(), rid))
        return {"record": {"record_id": rid, "fields": data}}

    def delete_record(self, app_token=None, table=None, record_id=None):
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM rec WHERE id=? AND tbl=?", (record_id or "", table or ""))
        return True

    def delete_records(self, app_token=None, table=None, record_ids=None):
        ids = [i for i in (record_ids or []) if i]
        if not ids:
            return True
        with self._lock, self._conn() as c:
            c.executemany("DELETE FROM rec WHERE id=? AND tbl=?",
                          [(i, table or "") for i in ids])
        return True

    # ---------------------------------------------------------------- 字段 / 选项
    def list_fields(self, app_token=None, table=None):
        with self._conn() as c:
            rows = list(c.execute(
                "SELECT name,type,opts FROM fld WHERE tbl=? ORDER BY rowid", (table or "",)))
        out = []
        for r in rows:
            try:
                opts = json.loads(r["opts"] or "[]")
            except Exception:
                opts = []
            f = {"field_id": r["name"], "field_name": r["name"], "type": int(r["type"])}
            if int(r["type"]) == 3:
                f["property"] = {"options": [{"name": n, "color": i % 54}
                                             for i, n in enumerate(opts)]}
            out.append(f)
        return out

    def update_field(self, app_token=None, table=None, field_id=None, body=None):
        body = body or {}
        name = body.get("field_name") or field_id
        typ = int(body.get("type") or 3)
        prop = body.get("property") or {}
        opts = [o.get("name") for o in (prop.get("options") or []) if o.get("name")]
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO fld(tbl,name,type,opts) VALUES(?,?,?,?)"
                      " ON CONFLICT(tbl,name) DO UPDATE SET type=excluded.type, opts=excluded.opts",
                      (table or "", name, typ, json.dumps(opts, ensure_ascii=False)))
        return {"field": {"field_name": name, "type": typ}}

    # ---------------------------------------------------------------- 维护
    def purge_table(self, table):
        """只给重置脚本用：清空某张表。"""
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM rec WHERE tbl=?", (table,))
        return True

    def vacuum(self):
        with self._lock, self._conn() as c:
            c.execute("VACUUM")
        return True

    def backup_to(self, dest):
        """热备份到另一个文件（sqlite 官方 backup API，运行中也能用）。"""
        dest = os.path.abspath(dest)
        with self._lock:
            src = self._conn()
            try:
                dst = sqlite3.connect(dest)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
        return dest
