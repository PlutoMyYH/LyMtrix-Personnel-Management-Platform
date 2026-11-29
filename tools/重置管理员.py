# -*- coding: utf-8 -*-
"""把超级管理员重置成指定的账号密码。用法：
   python 重置管理员.py yuhang666 12345678 [--dry]
"""
import io, json, sys, time
import server as SV

NEW_USER = sys.argv[1] if len(sys.argv) > 1 else "yuhang666"
NEW_PWD  = sys.argv[2] if len(sys.argv) > 2 else "12345678"
DRY = "--dry" in sys.argv

conf = json.load(io.open("飞书配置.json", encoding="utf-8"))
tid  = conf["tables"]["accounts"]
tok  = conf["app_token"]
SVC  = SV.Service()
F    = SVC.feishu()

rows = F.list_records(tok, tid)
print("现在账号表 %d 行" % len(rows))
for r in rows:
    f = r.get("fields") or {}
    # 单选/文本取值helper
    def val(k):
        v = f.get(k)
        if isinstance(v, list): return "".join(x.get("text","") if isinstance(x,dict) else str(x) for x in v)
        return v
    print("  - 用户名=%s 姓名=%s 角色=%s 状态=%s" % (val("用户名"), val("姓名"), val("角色"), val("状态")))

target = None
for r in rows:
    f = r.get("fields") or {}
    u = f.get("用户名")
    if isinstance(u, list):
        u = "".join(x.get("text","") if isinstance(x,dict) else str(x) for x in u)
    if (u or "").strip() in ("yuhang", NEW_USER):
        target = r; break

if not target:
    print("!! 没找到用户名 yuhang / %s，先不动" % NEW_USER); sys.exit(1)

salt = SV.new_salt()
h    = SV.hash_pwd(NEW_PWD, salt)
patch = {"用户名": NEW_USER, "密码哈希": h, "盐": salt, "状态": "在职", "角色": SV.SUPER}
print("目标记录 %s，将写入：用户名=%s 角色=%s 状态=在职（密码哈希已重算）"
      % (target.get("record_id"), NEW_USER, SV.SUPER))
if DRY:
    print("--dry，不写入"); sys.exit(0)

F.update_record(tok, tid, target["record_id"], patch)
print("已写入。等 5 秒缓存过期后用新账号登录测试…")
