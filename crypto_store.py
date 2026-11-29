"""把每条记录的内容加密后再存进数据库。

为什么不用 AES 库：服务器上不装任何第三方包（`pip install` 常有网络/权限问题），
所以这里只用 Python 标准库实现：

    keystream = SHAKE-256(key ‖ nonce)      —— 当作流密码
    ciphertext = plaintext XOR keystream
    tag = HMAC-SHA256(key, "E1" ‖ nonce ‖ ciphertext) 的前 16 字节
    存储格式 = b"E1" ‖ nonce(16) ‖ tag(16) ‖ ciphertext

SHAKE-256 是 NIST 标准的可扩展输出函数，当 PRF 用没问题；配合 HMAC 保证完整性：
密钥不对或文件被改过，解密时会报「数据校验失败」，不会静默返回垃圾。

密钥从哪来：
  1. 环境变量 LYMTRIX_KEY（口令字符串，用 PBKDF2 派生）——最推荐，重启不丢、也不在文件里
  2. config.json 的 crypto.key（base64 的 32 字节随机密钥，首次启动自动生成并写回）
  3. 想关掉加密：config.json 里写 "crypto": {"enabled": false}
"""

import base64
import hashlib
import hmac
import os

PREFIX = "E1"
NONCE = 16
TAG = 16
KEY_LEN = 32
KDF_SALT = b"lymtrix-store-v1"
KDF_ROUNDS = 200_000


def derive_key(passphrase):
    """把口令变成 32 字节密钥（PBKDF2-HMAC-SHA256）。"""
    return hashlib.pbkdf2_hmac("sha256", str(passphrase).encode("utf-8"),
                               KDF_SALT, KDF_ROUNDS, KEY_LEN)


def new_key():
    return os.urandom(KEY_LEN)


def key_to_text(key):
    return base64.b64encode(key).decode("ascii")


def key_from_text(text):
    raw = base64.b64decode((text or "").strip())
    if len(raw) != KEY_LEN:
        raise ValueError("密钥长度不对（应为 32 字节）")
    return raw


def _xor(data, keystream):
    return bytes(a ^ b for a, b in zip(data, keystream))


def seal(plain, key):
    """加密任意 bytes，返回「E1 + nonce + tag + 密文」。"""
    plain = bytes(plain or b"")
    nonce = os.urandom(NONCE)
    ks = hashlib.shake_256(key + nonce).digest(len(plain))
    ct = _xor(plain, ks)
    tag = hmac.new(key, PREFIX.encode() + nonce + ct, hashlib.sha256).digest()[:TAG]
    return PREFIX.encode() + nonce + tag + ct


def unseal(blob, key):
    """解密 seal() 的结果；格式不对或校验失败会抛 ValueError。"""
    blob = bytes(blob or b"")
    head = PREFIX.encode()
    if not blob.startswith(head) or len(blob) < len(head) + NONCE + TAG:
        raise ValueError("不是加密数据")
    i = len(head)
    nonce = blob[i:i + NONCE]
    tag = blob[i + NONCE:i + NONCE + TAG]
    ct = blob[i + NONCE + TAG:]
    want = hmac.new(key, head + nonce + ct, hashlib.sha256).digest()[:TAG]
    if not hmac.compare_digest(tag, want):
        raise ValueError("数据校验失败（密钥不对，或文件被改过）")
    ks = hashlib.shake_256(key + nonce).digest(len(ct))
    return _xor(ct, ks)


# ---------------------------------------------------------------- 文本便捷封装
def seal_text(text, key):
    """str → 可直接塞进数据库 TEXT 列的字符串（base64）。"""
    return key_to_text(seal(str(text).encode("utf-8"), key))


def unseal_text(blob, key):
    """数据库 TEXT 列里的值 → str；手工解密失败时就抛异常，由调用方决定怎么办。"""
    return unseal(base64.b64decode((blob or "").encode("ascii")), key).decode("utf-8")
