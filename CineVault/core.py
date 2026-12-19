# -*- coding: utf-8 -*-
"""影匣 CineVault · 核心：密码学、容器格式、封装与还原。

容器布局（全部附加在外壳视频的字节之后，画面本身一个字节都不改）：

    [外壳视频原始字节]
    [uuid box 头 32 字节]        size=1 + 'uuid' + largesize + usertype
    [payload]                    各条目的 AES-256-GCM 密文，按 offset 顺序拼接
    [manifest JSON]              清单：条目偏移/长度/盐值/nonce/密码封装/签名
    [footer 76 字节]             magic + 版本 + 偏移 + manifest 的 SHA-256

footer 固定在文件末尾 76 字节，读文件尾部即可毫秒级定位。
"""
from __future__ import annotations

import base64
import hashlib
import itertools
import json
import os
import secrets
import shutil
import struct
import time
import zipfile
from datetime import datetime
from pathlib import Path

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import mldsa, mlkem
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

# ---------------------------------------------------------------- 常量

CHUNK = 4 * 1024 * 1024  # 流式读写的块大小（4 MB）

VERSION = 1  # 旧版容器 footer 版本（uuid 签名帧，保留以兼容旧片）
FREE_BOX_VER = 2  # 低调容器 footer 版本（标准 free 盒，无品牌标识）
MANIFEST_VERSION = 3  # 清单版本：1=经典；2=后量子混合；3=后量子混合 + 清单元数据加密（隐藏条目数量/大小/封装时间）
WRAP_INFO_V1 = b"cinevault-wrap-v1"
WRAP_INFO_V2 = b"cinevault-wrap-v2"
MAGIC = b"CVLTVID1"  # 旧 uuid 容器标记
MAGIC_FREE = bytes.fromhex("9c4f2a7d1e8b6350")  # 低调容器尾部标记（无可读品牌字样）
FOOTER_STRUCT = struct.Struct("<8sIQQQQ32s")  # magic, ver, manifest_off, manifest_len, payload_off, payload_len, sha256(manifest)
FOOTER_SIZE = FOOTER_STRUCT.size  # 76
BOX_HEADER_SIZE = 32  # 旧 uuid 签名帧头
BOX_USERTYPE = b"CINEVAULT-SIGN1\x00"  # 16 bytes（仅旧片使用）
BOX_HEADER = struct.Struct(">I4sQ16s")  # size=1, 'uuid', largesize, usertype
FREE_HEADER_SIZE = 16
FREE_HEADER = struct.Struct(">I4sQ")  # size=1, 'free', largesize

KDF_N, KDF_R, KDF_P = 16384, 8, 1
SHELL_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford Base32，去掉易混的 I L O U
PW_GROUPS = 6
PW_GROUP_LEN = 4
PW_CHARS = PW_GROUPS * PW_GROUP_LEN  # 24 位 = 120 bit 熵


# ---------------------------------------------------------------- 异常

class StegoError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- 编码工具

def b64e(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def b64d(s: str) -> bytes:
    return base64.b64decode(s.encode("ascii"))


def b32e(b: bytes) -> str:
    return base64.b32encode(b).decode("ascii").rstrip("=")


def b32d(s: str) -> bytes:
    pad = "=" * (-len(s) % 8)
    return base64.b32decode(s + pad)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


# ---------------------------------------------------------------- 密码与签名身份

def gen_password() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(PW_CHARS))
    return "-".join(raw[i:i + PW_GROUP_LEN] for i in range(0, PW_CHARS, PW_GROUP_LEN))


def normalize_password(pw: str):
    """把用户输入规整为 Crockford 大写串；出现非法字符返回 None。"""
    if not isinstance(pw, str):
        return None
    out = []
    for ch in pw.strip().upper():
        if ch in " -\t\r\n":
            continue
        if ch == "O":
            ch = "0"
        elif ch in ("I", "L"):
            ch = "1"
        elif ch not in ALPHABET:
            return None
        out.append(ch)
    return "".join(out)


def seed_to_key(seed: bytes) -> str:
    body = b32e(seed)  # 52 chars
    chk = b32e(hashlib.sha256(b"cinevault-key-v1" + seed).digest()[:2])  # 4 chars
    groups = [body[i:i + 4] for i in range(0, len(body), 4)] + [chk]
    return "SGK1-" + "-".join(groups)


def key_to_seed(text: str) -> bytes:
    t = "".join(str(text).split()).upper()
    if t.startswith("SGK1-"):
        t = t[5:]
    t = t.replace("-", "")
    if len(t) != 56:
        raise StegoError("bad_key", "签名密钥格式不正确：应为 SGK1- 开头的 56 位字符")
    body, chk = t[:52], t[52:]
    try:
        seed = b32d(body)
    except Exception:
        raise StegoError("bad_key", "签名密钥格式不正确：包含无法识别的字符")
    if len(seed) != 32:
        raise StegoError("bad_key", "签名密钥格式不正确")
    if b32e(hashlib.sha256(b"cinevault-key-v1" + seed).digest()[:2]) != chk:
        raise StegoError("bad_key_checksum", "签名密钥校验失败：可能抄错或漏了一位")
    return seed


def ed_from_seed(seed: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(seed)


def x_from_seed(seed: bytes) -> X25519PrivateKey:
    # 与 Ed25519 同一粒种子的 Curve25519 私钥派生（libsodium 同款做法）
    h = bytearray(hashlib.sha512(seed).digest()[:32])
    h[0] &= 248
    h[31] &= 127
    h[31] |= 64
    return X25519PrivateKey.from_private_bytes(bytes(h))


def mlkem_from_seed(seed: bytes):
    """由签名种子的同一粒种子派生 ML-KEM-768 私钥（确定性，不改变指纹/密钥串）。"""
    ks = HKDF(algorithm=hashes.SHA256(), length=64, salt=b"cinevault-mlkem-v1", info=b"cinevault-mlkem-key").derive(seed)
    return mlkem.MLKEM768PrivateKey.from_seed_bytes(ks)


def mldsa_from_seed(seed: bytes):
    """由签名种子派生 ML-DSA-65 私钥（确定性）。"""
    ds = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"cinevault-mldsa-v1", info=b"cinevault-mldsa-key").derive(seed)
    return mldsa.MLDSA65PrivateKey.from_seed_bytes(ds)


def pub_raw(key) -> bytes:
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def fingerprint(ed_pub: bytes, x_pub: bytes) -> str:
    h = hashlib.sha256(b"cinevault-fp-v1" + ed_pub + x_pub).hexdigest().upper()[:16]
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def make_identity(seed: bytes | None = None) -> dict:
    seed = seed or os.urandom(32)
    ed_pub = pub_raw(ed_from_seed(seed))
    x_pub = pub_raw(x_from_seed(seed))
    return {
        "v": 1,
        "seed": b64e(seed),
        "ed_pub": b64e(ed_pub),
        "x_pub": b64e(x_pub),
        "mlkem_pub": b64e(mlkem_from_seed(seed).public_key().public_bytes_raw()),
        "mldsa_pub": b64e(mldsa_from_seed(seed).public_key().public_bytes_raw()),
        "fp": fingerprint(ed_pub, x_pub),
        "created": now_iso(),
    }


def derive_key(password_norm: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password_norm.encode("ascii"), salt=salt,
        n=KDF_N, r=KDF_R, p=KDF_P, maxmem=64 * 1024 * 1024, dklen=32,
    )


def _encaps_mlkem(kem_pub_raw: bytes):
    """ML-KEM-768 封装，返回 (shared_secret 32B, ciphertext 1088B)。

    不同 cryptography 构建的 encapsulate() 返回顺序可能是 (ss, ct) 或 (ct, ss)，这里按长度归一。
    """
    out = mlkem.MLKEM768PublicKey.from_public_bytes(kem_pub_raw).encapsulate()
    a, b = out
    if len(a) == 32:
        return a, b
    return b, a


def wrap_secret(x_pub_raw: bytes, plaintext: bytes, aad: bytes) -> dict:
    """经典 v1 封装：X25519 临时密钥 + HKDF + AES-256-GCM（保留用于兼容旧胶片）。"""
    eph = X25519PrivateKey.generate()
    shared = eph.exchange(X25519PublicKey.from_public_bytes(x_pub_raw))
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=WRAP_INFO_V1).derive(shared)
    ct = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    ct.authenticate_additional_data(aad)
    body = ct.update(plaintext)
    ct.finalize()
    body += ct.tag
    return {
        "epk": b64e(eph.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)),
        "salt": b64e(salt),
        "nonce": b64e(nonce),
        "ct": b64e(body),
    }


def wrap_secret_v2(x_pub_raw: bytes, kem_pub_raw: bytes, plaintext: bytes, aad: bytes) -> dict:
    """后量子混合封装（v2）：X25519 临时密钥 + ML-KEM-768 封装，两个共享秘密一起经 HKDF-SHA256
    派生 AES-256-GCM 密钥。任何一层被攻破（包括未来量子计算机破解 X25519），另一层仍保护密码。"""
    eph = X25519PrivateKey.generate()
    x_ss = eph.exchange(X25519PublicKey.from_public_bytes(x_pub_raw))
    k_ss, kct = _encaps_mlkem(kem_pub_raw)
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=WRAP_INFO_V2).derive(x_ss + k_ss)
    ct = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    ct.authenticate_additional_data(aad)
    body = ct.update(plaintext)
    ct.finalize()
    body += ct.tag
    return {
        "v": 2,
        "epk": b64e(eph.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)),
        "kct": b64e(kct),
        "salt": b64e(salt),
        "nonce": b64e(nonce),
        "ct": b64e(body),
    }


def unwrap_secret(x_priv: X25519PrivateKey, wrap: dict, aad: bytes, mlkem_priv=None) -> bytes:
    """解开 wrap；v2 混合封装需要同时传入 ML-KEM-768 私钥，v1 旧胶片只走 X25519。"""
    x_ss = x_priv.exchange(X25519PublicKey.from_public_bytes(b64d(wrap["epk"])))
    salt = b64d(wrap["salt"])
    if int(wrap.get("v", 1)) >= 2:
        if mlkem_priv is None:
            raise ValueError("缺少 ML-KEM-768 私钥")
        k_ss = mlkem_priv.decapsulate(b64d(wrap["kct"]))
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=WRAP_INFO_V2).derive(x_ss + k_ss)
    else:
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=WRAP_INFO_V1).derive(x_ss)
    dec = Cipher(algorithms.AES(key), modes.GCM(b64d(wrap["nonce"]))).decryptor()
    dec.authenticate_additional_data(aad)
    ct = b64d(wrap["ct"])
    if len(ct) < 16:
        raise ValueError("bad wrap")
    pt = dec.update(ct[:-16])
    dec.finalize_with_tag(ct[-16:])
    return pt


def wrap_aad(archive: str, item_id: str) -> bytes:
    return f"{archive}|{item_id}|wrap".encode("utf-8")


def data_aad(archive: str, item_id: str) -> bytes:
    return f"{archive}|{item_id}|data".encode("utf-8")


# ---------------------------------------------------------------- 清单元数据加密（v3）

META_AAD_PREFIX = b"cinevault-meta-v3|"


def _meta_key(seed: bytes) -> bytes:
    """由签名种子派生「胶片清单元数据」加密密钥；只有持同一签名密钥的人能解开条目数量/大小/时间。"""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"cinevault-meta-salt", info=b"cinevault-meta-key-v3").derive(seed)


def encrypt_meta(seed: bytes, fp: str, meta: dict) -> dict:
    key = _meta_key(seed)
    nonce = os.urandom(12)
    enc = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    enc.authenticate_additional_data(META_AAD_PREFIX + fp.encode("ascii"))
    body = enc.update(json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    enc.finalize()
    body += enc.tag
    return {"alg": "AES-256-GCM", "nonce": b64e(nonce), "ct": b64e(body)}


def decrypt_meta(seed: bytes, fp: str, blob: dict) -> dict:
    key = _meta_key(seed)
    dec = Cipher(algorithms.AES(key), modes.GCM(b64d(blob["nonce"]))).decryptor()
    dec.authenticate_additional_data(META_AAD_PREFIX + fp.encode("ascii"))
    raw = b64d(blob["ct"])
    if len(raw) < 16:
        raise ValueError("bad meta")
    pt = dec.update(raw[:-16])
    dec.finalize_with_tag(raw[-16:])
    return json.loads(pt.decode("utf-8"))


# ---------------------------------------------------------------- 视频外壳检查

def mp4_info(path: str) -> dict:
    info = {"width": None, "height": None, "duration": None, "brand": None}
    size = os.path.getsize(path)

    with open(path, "rb") as f:
        def boxes(start: int, end: int):
            pos = start
            while pos + 8 <= end:
                f.seek(pos)
                hdr = f.read(16)
                if len(hdr) < 8:
                    break
                bsize, btype = struct.unpack(">I4s", hdr[:8])
                hl = 8
                if bsize == 1:
                    if len(hdr) < 16:
                        break
                    bsize = struct.unpack(">Q", hdr[8:16])[0]
                    hl = 16
                elif bsize == 0:
                    bsize = end - pos
                if bsize < hl or pos + bsize > end:
                    break
                yield btype, pos + hl, pos + bsize
                pos += bsize

        for btype, s1, e1 in boxes(0, size):
            if btype == b"ftyp":
                f.seek(s1)
                info["brand"] = f.read(4).decode("latin-1", "ignore")
            elif btype == b"moov":
                for t2, s2, e2 in boxes(s1, e1):
                    if t2 == b"mvhd":
                        f.seek(s2)
                        d = f.read(min(40, e2 - s2))
                        if len(d) >= 20:
                            ver = d[0]
                            if ver == 1 and len(d) >= 32:
                                ts, du = struct.unpack(">IQ", d[20:32])
                            else:
                                ts, du = struct.unpack(">II", d[12:20])
                            if ts:
                                info["duration"] = du / float(ts)
                    elif t2 == b"trak":
                        w = h = 0.0
                        for t3, s3, e3 in boxes(s2, e2):
                            if t3 == b"tkhd" and e3 - s3 >= 8:
                                f.seek(e3 - 8)
                                wb, hb = struct.unpack(">II", f.read(8))
                                w, h = wb / 65536.0, hb / 65536.0
                        if w > 0 and info["width"] is None:
                            info["width"], info["height"] = int(round(w)), int(round(h))
                break
    return info


def locate_trailer(video_path: str):
    """从文件尾部定位签名帧。找不到返回 None。

    同时支持两种容器：
      - 旧版（footer ver=1, magic CVLTVID1）：32 字节 uuid 签名帧头，usertype CINEVAULT-SIGN1
      - 低调（footer ver=2, magic MAGIC_FREE）：16 字节标准 free 盒头（size=1, 'free', largesize），无品牌字样
    """
    try:
        size = os.path.getsize(video_path)
    except OSError:
        return None
    if size < FOOTER_SIZE + FREE_HEADER_SIZE:
        return None
    try:
        with open(video_path, "rb") as f:
            f.seek(size - FOOTER_SIZE)
            foot = f.read(FOOTER_SIZE)
            if len(foot) != FOOTER_SIZE:
                return None
            magic, ver, moff, mlen, poff, plen, mhash = FOOTER_STRUCT.unpack(foot)
            if ver == VERSION and magic == MAGIC:
                hdr_size = BOX_HEADER_SIZE
                container = "uuid"
            elif ver == FREE_BOX_VER and magic == MAGIC_FREE:
                hdr_size = FREE_HEADER_SIZE
                container = "free"
            else:
                return None
            if moff + mlen + FOOTER_SIZE != size:
                return None
            if poff + plen != moff:
                return None
            if poff - hdr_size < 0:
                return None
            box_offset = poff - hdr_size
            f.seek(box_offset)
            bh = f.read(hdr_size)
            if len(bh) != hdr_size:
                return None
            if container == "uuid":
                bsize, btype, largesize, utype = BOX_HEADER.unpack(bh)
                if btype != b"uuid" or utype != BOX_USERTYPE or bsize != 1:
                    return None
            else:
                bsize, btype, largesize = FREE_HEADER.unpack(bh)
                if btype != b"free" or bsize != 1:
                    return None
            if largesize != size - box_offset:
                return None
            f.seek(moff)
            mbytes = f.read(mlen)
            if len(mbytes) != mlen:
                return None
            if hashlib.sha256(mbytes).digest() != mhash:
                return None
            manifest = json.loads(mbytes.decode("utf-8"))
            if not isinstance(manifest, dict):
                return None
    except Exception:
        return None
    return {
        "manifest": manifest,
        "manifest_bytes": mbytes,
        "manifest_offset": moff,
        "manifest_len": mlen,
        "payload_offset": poff,
        "payload_len": plen,
        "file_size": size,
        "box_offset": box_offset,
        "container": container,
    }


def inspect_shell(path: str) -> dict:
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise StegoError("shell_missing", "找不到外壳视频文件")
    ext = p.suffix.lower()
    if ext not in SHELL_EXTS:
        raise StegoError("shell_type", "不支持的外壳格式：请使用 MP4 / MOV / M4V / MKV / WebM 视频")
    size = p.stat().st_size
    if size < 1024:
        raise StegoError("shell_small", "这个文件太小了，不像一段可用的视频")
    with open(p, "rb") as f:
        head = f.read(16)
    if len(head) >= 12 and head[4:8] == b"ftyp":
        container = "MP4"
        try:
            stats = mp4_info(str(p))
        except Exception:
            stats = {}
    elif head[:4] == b"\x1a\x45\xdf\xa3":
        container = "MKV"
        stats = {}
    else:
        raise StegoError("shell_invalid", "这不是有效的 MP4 / MKV 视频，无法作为外壳")
    return {
        "ok": True,
        "path": str(p),
        "name": p.name,
        "ext": ext,
        "size": size,
        "container": container,
        "width": stats.get("width"),
        "height": stats.get("height"),
        "duration": stats.get("duration"),
        "has_trailer": locate_trailer(str(p)) is not None,
    }


def describe_item(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        raise StegoError("item_missing", f"找不到条目：{path}")
    if p.is_dir():
        count = 0
        size = 0
        for dirpath, dirnames, filenames in os.walk(p):
            dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
            for fn in filenames:
                fp = os.path.join(dirpath, fn)
                try:
                    if os.path.islink(fp) or not os.path.isfile(fp):
                        continue
                    size += os.path.getsize(fp)
                    count += 1
                except OSError:
                    continue
        return {"path": str(p), "name": p.name, "kind": "folder", "size": size, "count": count}
    return {"path": str(p), "name": p.name, "kind": "file", "size": p.stat().st_size, "count": 1}


# ---------------------------------------------------------------- 打包与解包

def _folder_entries(root: Path):
    base = root.name
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not os.path.islink(os.path.join(dirpath, d)))
        rel = os.path.relpath(dirpath, root)
        for fn in sorted(filenames):
            ap = os.path.join(dirpath, fn)
            if os.path.islink(ap) or not os.path.isfile(ap):
                continue
            if rel == ".":
                arc = base + "/" + fn
            else:
                arc = base + "/" + rel.replace("\\", "/") + "/" + fn
            yield ap, arc


def _build_zip(item: dict, zpath: Path, compress: bool, on_bytes, cancelled):
    comp = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    wrote = 0
    with zipfile.ZipFile(zpath, "w", compression=comp, compresslevel=1 if compress else None, allowZip64=True) as zf:
        if item["kind"] == "file":
            zf.write(item["path"], arcname=item["name"])
            wrote += 1
            on_bytes(os.path.getsize(item["path"]))
        else:
            for ap, arc in _folder_entries(Path(item["path"])):
                if cancelled():
                    raise Cancelled()
                zf.write(ap, arcname=arc)
                wrote += 1
                on_bytes(os.path.getsize(ap))
            if wrote == 0:
                # 空文件夹：写一个目录条目，还原时才能知道它叫什么
                zf.writestr(item["name"].rstrip("/") + "/", b"")


def _safe_parts(name: str):
    parts = []
    for p in str(name).replace("\\", "/").split("/"):
        if p in ("", ".", ".."):
            continue
        if ":" in p:
            p = p.replace(":", "_")
        parts.append(p)
    return parts


def _unique_name(out_root: Path, name: str, is_dir: bool) -> str:
    if not (out_root / name).exists():
        return name
    stem, ext = (name, "") if is_dir else os.path.splitext(name)
    for n in itertools.count(1):
        cand = f"{stem} ({n}){ext}"
        if not (out_root / cand).exists():
            return cand


def _extract_zip(zpath: Path, out_root: Path) -> dict:
    with zipfile.ZipFile(zpath) as zf:
        infos = zf.infolist()
        tops = []
        for info in infos:
            parts = _safe_parts(info.filename)
            if parts:
                tops.append(parts[0])
        if not tops:
            raise StegoError("empty_item", "条目包里没有内容")
        top = tops[0]
        top_is_dir = any(info.is_dir() or len(_safe_parts(info.filename)) > 1 for info in infos)
        final_top = _unique_name(out_root, top, top_is_dir)
        files = 0
        nbytes = 0
        for info in infos:
            parts = _safe_parts(info.filename)
            if not parts:
                continue
            parts[0] = final_top
            target = out_root.joinpath(*parts)
            try:
                target.resolve().relative_to(out_root.resolve())
            except ValueError:
                continue
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst, CHUNK)
            files += 1
            nbytes += info.file_size
            try:
                ts = time.mktime(tuple(info.date_time) + (0, 0, -1))
                os.utime(target, (ts, ts))
            except Exception:
                pass
        return {
            "name": final_top,
            "kind": "folder" if top_is_dir else "file",
            "path": str(out_root / final_top),
            "files": files,
            "bytes": nbytes,
        }


# ---------------------------------------------------------------- 清单签名

def verify_manifest(manifest: dict):
    """校验清单：v1 只需 Ed25519；v2 需 Ed25519 与 ML-DSA-65 双签名同时通过。"""
    try:
        version = int(manifest.get("v", 1))
        if version not in (1, 2, 3):
            raise InvalidSignature()
        signer = manifest["signer"]
        ed_pub = b64d(signer["ed25519"])
        x_pub = b64d(signer["x25519"])
        sig = b64d(manifest["sig"])
        if fingerprint(ed_pub, x_pub) != signer["fp"]:
            raise InvalidSignature()
        body = {k: v for k, v in manifest.items() if k not in ("sig", "sig_pq")}
        msg = canonical(body)
        Ed25519PublicKey.from_public_bytes(ed_pub).verify(sig, msg)
        if version >= 2:
            pq_pub = mldsa.MLDSA65PublicKey.from_public_bytes(b64d(signer["mldsa65"]))
            pq_pub.verify(b64d(manifest["sig_pq"]), msg)
    except StegoError:
        raise
    except Exception:
        raise StegoError("bad_signature", "签名校验失败：胶片清单可能被篡改，已拒绝解析")


# ---------------------------------------------------------------- 封装

class _CipherSink:
    """把 zipfile 连续写出的明文字节直接喂给 AES-GCM，并落盘为密文；对 zipfile 表现为不可 seek 的流。"""

    def __init__(self, fout, cipher, cancelled, on_bytes):
        self.fout = fout
        self.cipher = cipher
        self.cancelled = cancelled
        self.on_bytes = on_bytes
        self.n = 0

    def write(self, data):
        if self.cancelled():
            raise Cancelled()
        if data:
            out = self.cipher.update(data)
            if out:
                self.fout.write(out)
            self.n += len(data)
            self.on_bytes(len(data))
        return len(data)

    def tell(self):
        return self.n

    def flush(self):
        pass

    def seekable(self):
        return False

    def writable(self):
        return True


def _zip_add_file(zf, src_path: str, arcname: str, on_src, cancelled):
    """把一个文件按块写入 ZIP（支持 ZIP_STORED / ZIP_DEFLATED），同时报告未压缩字节进度。"""
    zi = zipfile.ZipInfo.from_file(src_path, arcname)
    zi.compress_type = zf.compression
    with open(src_path, "rb") as src, zf.open(zi, "w") as dst:
        while True:
            if cancelled():
                raise Cancelled()
            chunk = src.read(CHUNK)
            if not chunk:
                break
            dst.write(chunk)
            on_src(len(chunk))


def seal(shell_path: str, items: list[dict], output_path: str, compress: bool, ident: dict,
         work_dir: str, on_progress, cancelled, legacy: bool = False, version: int | None = None) -> dict:
    """把 items 封进外壳视频。on_progress(step 0..3, frac 0..1, text)。

    流式实现：复制外壳 → 逐条把「ZIP 明文流」直接加密写入成品 → 清单双签名 → 回填 uuid box 长度。
    全程不落中间 zip / payload 临时文件，大文件只需读一遍源、写一遍成品。
    默认输出 v3：后量子混合 + 清单元数据加密（条目数量、每条大小、封装时间只对签名密钥可见）。
    legacy=True 生成 v1 经典胶片；version=2 生成 v2（二者仅供自测验证旧片兼容）。
    """
    fmt = 1 if legacy else (version if version is not None else 3)
    if fmt not in (1, 2, 3):
        raise StegoError("bad_format", "不支持的胶片格式版本")
    shell = inspect_shell(shell_path)
    if shell["has_trailer"]:
        raise StegoError("shell_is_stego", "这段视频本身已经是影匣胶片，请换一段干净的外壳")
    if not items:
        raise StegoError("no_items", "至少需要一个要封存的条目")

    out = Path(output_path)
    if not out.suffix:
        raise StegoError("bad_output", "输出文件需要带扩展名（例如 .mp4）")
    shell_abs = os.path.normcase(os.path.abspath(shell_path))
    out_abs = os.path.normcase(os.path.abspath(str(out)))
    if out_abs == shell_abs:
        raise StegoError("output_conflict", "输出胶片不能覆盖外壳视频本身")
    for it in items:
        if os.path.normcase(os.path.abspath(it["path"])) == out_abs:
            raise StegoError("output_conflict", f"输出胶片不能覆盖条目「{it['name']}」")
    out.parent.mkdir(parents=True, exist_ok=True)

    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)

    seed = b64d(ident["seed"])
    ed = ed_from_seed(seed)
    x = x_from_seed(seed)
    ed_pub = pub_raw(ed)
    x_pub = pub_raw(x)
    fp = fingerprint(ed_pub, x_pub)
    kem_pub = mlkem_from_seed(seed).public_key().public_bytes_raw()
    mldsa_priv = mldsa_from_seed(seed)
    mldsa_pub = mldsa_priv.public_key().public_bytes_raw()

    archive = "CV-" + "".join(secrets.choice(ALPHABET) for _ in range(4)) + "-" + "".join(secrets.choice(ALPHABET) for _ in range(4))
    created = now_iso()

    part = out.with_name(out.name + ".part")
    shell_size = max(1, Path(shell_path).stat().st_size)
    total_in = sum(max(1, it["size"]) for it in items) or 1
    done_in = 0
    payload_off = 0
    payload_bytes = 0
    entries = []
    tickets = []
    comp = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED

    try:
        with open(part, "wb") as fout:
            # ---- 0 复制外壳；紧跟一个 uuid box 头，largesize 先占位、收尾回填
            copied = 0
            with open(shell_path, "rb") as fin:
                while True:
                    if cancelled():
                        raise Cancelled()
                    chunk = fin.read(CHUNK)
                    if not chunk:
                        break
                    fout.write(chunk)
                    copied += len(chunk)
                    on_progress(0, min(1.0, copied / shell_size), "写入胶片 · 复制外壳…")
            on_progress(0, 1.0, "外壳已就位 · 原画未改")
            box_offset = fout.tell()
            if fmt >= 2:
                # 低调容器：用标准 free 盒包住尾部数据，不写任何品牌/工具标识
                fout.write(FREE_HEADER.pack(1, b"free", 0))
            else:
                fout.write(BOX_HEADER.pack(1, b"uuid", 0, BOX_USERTYPE))
            payload_off = fout.tell()

            # ---- 1 逐条：ZIP 打包流 → 独立密码加密 → 直接写入片尾
            for i, it in enumerate(items):
                if cancelled():
                    raise Cancelled()
                item_id = f"{i + 1:02d}"
                password = gen_password()
                salt = os.urandom(16)
                nonce = os.urandom(12)
                key = derive_key(normalize_password(password), salt)
                wrap_plain = json.dumps(
                    {"p": password, "n": it["name"], "t": it["kind"], "s": it["size"], "c": it["count"]},
                    ensure_ascii=False,
                ).encode("utf-8")
                if fmt == 1:
                    wrap = wrap_secret(x_pub, wrap_plain, wrap_aad(archive, item_id))
                else:
                    wrap = wrap_secret_v2(x_pub, kem_pub, wrap_plain, wrap_aad(archive, item_id))

                offset = fout.tell() - payload_off

                def on_src(n, _i=i, _name=it["name"]):
                    nonlocal done_in
                    done_in += n
                    on_progress(1, min(0.999, done_in / total_in), f"打包并加密「{_name}」 {_i + 1}/{len(items)}")

                cipher = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
                cipher.authenticate_additional_data(data_aad(archive, item_id))
                sink = _CipherSink(fout, cipher, cancelled, on_src)
                with zipfile.ZipFile(sink, "w", compression=comp, compresslevel=1 if compress else None, allowZip64=True) as zf:
                    if it["kind"] == "file":
                        _zip_add_file(zf, it["path"], it["name"], on_src, cancelled)
                    else:
                        wrote = 0
                        for ap, arc in _folder_entries(Path(it["path"])):
                            if cancelled():
                                raise Cancelled()
                            _zip_add_file(zf, ap, arc, on_src, cancelled)
                            wrote += 1
                        if wrote == 0:
                            # 空文件夹：写一个目录条目，还原时才能知道它叫什么
                            zf.writestr(it["name"].rstrip("/") + "/", b"")
                cipher.finalize()
                fout.write(cipher.tag)  # GCM 认证标签追加在密文末尾
                ct_size = sink.n + 16
                entries.append({
                    "id": item_id,
                    "offset": offset,
                    "size": ct_size,
                    "salt": b64e(salt),
                    "nonce": b64e(nonce),
                    "wrap": wrap,
                })
                tickets.append({
                    "id": item_id, "name": it["name"], "kind": it["kind"],
                    "size": it["size"], "count": it["count"], "password": password,
                })
                payload_bytes = fout.tell() - payload_off
            on_progress(1, 1.0, "全部条目已打包并逐条加密")

            # ---- 2 清单签名（v2/v3：Ed25519 + ML-DSA-65 双签名；v3：条目元数据整体加密）
            signer = {"ed25519": b64e(ed_pub), "x25519": b64e(x_pub), "fp": fp}
            manifest = {
                "v": fmt,
                "cipher": "AES-256-GCM",
                "kdf": {"alg": "scrypt", "n": KDF_N, "r": KDF_R, "p": KDF_P},
                "signer": signer,
            }
            if fmt == 3:
                # 明文清单里只剩版本、算法、验签公钥与一段不透明密文：
                # 条目数量、每条密文大小/偏移、封装时间、档案号都在密文里。
                signer["mlkem768"] = b64e(kem_pub)
                signer["mldsa65"] = b64e(mldsa_pub)
                meta = {"archive": archive, "created": created, "wrap": "X25519+ML-KEM-768", "items": entries}
                manifest["enc"] = encrypt_meta(seed, fp, meta)
            elif fmt == 2:
                signer["mlkem768"] = b64e(kem_pub)
                signer["mldsa65"] = b64e(mldsa_pub)
                manifest.update({
                    "archive": archive, "created": created,
                    "wrap": "X25519+ML-KEM-768", "items": entries,
                })
            else:
                manifest.update({"archive": archive, "created": created, "items": entries})
            msg = canonical(manifest)
            manifest["sig"] = b64e(ed.sign(msg))
            if fmt >= 2:
                manifest["sig_pq"] = b64e(mldsa_priv.sign(msg))
            mbytes = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            on_progress(2, 1.0, f"清单已由身份 {fp} 签名")

            # ---- 3 写入清单 + footer，回填 box 长度，原子落盘
            manifest_off = fout.tell()
            if manifest_off != payload_off + payload_bytes:
                raise StegoError("internal", "胶片偏移不一致")
            fout.write(mbytes)
            if fmt >= 2:
                foot_magic, foot_ver, hdr_size = MAGIC_FREE, FREE_BOX_VER, FREE_HEADER_SIZE
            else:
                foot_magic, foot_ver, hdr_size = MAGIC, VERSION, BOX_HEADER_SIZE
            footer = FOOTER_STRUCT.pack(
                foot_magic, foot_ver, manifest_off, len(mbytes), payload_off, payload_bytes, hashlib.sha256(mbytes).digest(),
            )
            fout.write(footer)
            largesize = hdr_size + payload_bytes + len(mbytes) + FOOTER_SIZE
            fout.seek(box_offset + 8)
            fout.write(struct.pack(">Q", largesize))
            on_progress(3, 0.6, "写入清单与签名帧…")
            fout.flush()
            os.fsync(fout.fileno())
        os.replace(part, out)
    except BaseException:
        try:
            part.unlink()
        except OSError:
            pass
        raise

    on_progress(3, 1.0, "胶片封装完成")
    return {
        "archive": archive,
        "created": created,
        "output": str(out),
        "output_size": out.stat().st_size,
        "payload_size": payload_bytes,
        "signer_fp": fp,
        "manifest_v": fmt,
        "container": "free" if fmt >= 2 else "uuid",
        "pq": fmt >= 2,
        "items": tickets,
    }


# ---------------------------------------------------------------- 解析与还原

def analyze(video_path: str, ident: dict | None) -> dict:
    p = Path(video_path)
    if not p.exists() or not p.is_file():
        raise StegoError("video_missing", "找不到这段视频")
    loc = locate_trailer(str(p))
    if loc is None:
        raise StegoError("not_stego", "这段视频里没有影匣签名帧：它可能不是影匣封装的胶片，或者文件被改动过")
    manifest = loc["manifest"]
    verify_manifest(manifest)
    version = int(manifest.get("v", 1))
    signer = manifest["signer"]
    key_match = bool(ident and ident.get("fp") == signer["fp"])
    archive = None
    created = None
    meta_locked = False
    meta_error = None
    entries = []
    items = []

    if version >= 3:
        # v3：清单里只有密文。没有对应签名密钥时，连条目数量、每条大小、封装时间都看不到。
        if key_match:
            try:
                meta = decrypt_meta(b64d(ident["seed"]), signer["fp"], manifest["enc"])
                archive = meta.get("archive")
                created = meta.get("created")
                entries = meta.get("items") or []
            except Exception:
                meta_locked = True
                meta_error = "无法解密胶片清单：签名密钥不匹配或胶片数据已损坏"
        else:
            meta_locked = True
        if not meta_locked:
            seed = b64d(ident["seed"])
            x_priv = x_from_seed(seed)
            kem_priv = mlkem_from_seed(seed)
            for it in entries:
                base = {"id": it["id"], "ct_size": it["size"], "unlocked": False}
                try:
                    raw = unwrap_secret(x_priv, it["wrap"], wrap_aad(archive, it["id"]), kem_priv)
                    d = json.loads(raw.decode("utf-8"))
                    base.update({
                        "unlocked": True,
                        "name": d.get("n", f"条目 {it['id']}"),
                        "kind": d.get("t", "file"),
                        "size": d.get("s", 0),
                        "count": d.get("c", 1),
                        "password": d.get("p", ""),
                    })
                except Exception:
                    pass
                items.append(base)
    else:
        archive = manifest["archive"]
        created = manifest.get("created")
        entries = manifest.get("items") or []
        if key_match:
            seed = b64d(ident["seed"])
            x_priv = x_from_seed(seed)
            kem_priv = mlkem_from_seed(seed) if version >= 2 else None
            for it in entries:
                base = {"id": it["id"], "ct_size": it["size"], "unlocked": False}
                try:
                    raw = unwrap_secret(x_priv, it["wrap"], wrap_aad(archive, it["id"]), kem_priv)
                    d = json.loads(raw.decode("utf-8"))
                    base.update({
                        "unlocked": True,
                        "name": d.get("n", f"条目 {it['id']}"),
                        "kind": d.get("t", "file"),
                        "size": d.get("s", 0),
                        "count": d.get("c", 1),
                        "password": d.get("p", ""),
                    })
                except Exception:
                    pass
                items.append(base)
        else:
            for it in entries:
                items.append({"id": it["id"], "ct_size": it["size"], "unlocked": False})

    return {
        "archive": archive,
        "created": created,
        "signer_fp": signer["fp"],
        "key_match": key_match,
        "manifest_v": version,
        "meta_locked": meta_locked,
        "meta_error": meta_error,
        "video_name": p.name,
        "video_size": p.stat().st_size,
        "video_path": str(p),
        "payload_size": None if meta_locked else loc["payload_len"],
        "suggested_out_dir": str(p.with_name(secrets.token_hex(8))),
        "items": items,
    }


def reveal(video_path: str, output_dir: str, manual: dict, ident: dict | None,
           work_dir: str, on_progress, cancelled) -> dict:
    """on_progress(step 0..2, frac, text)"""
    p = Path(video_path)
    if not p.exists() or not p.is_file():
        raise StegoError("video_missing", "找不到这段视频")
    loc = locate_trailer(str(p))
    if loc is None:
        raise StegoError("not_stego", "这段视频里没有影匣签名帧：它可能不是影匣封装的胶片，或者文件被改动过")
    manifest = loc["manifest"]
    verify_manifest(manifest)
    on_progress(0, 1.0, "签名校验通过")

    version = int(manifest.get("v", 1))
    signer = manifest["signer"]
    key_match = bool(ident and ident.get("fp") == signer["fp"])
    if version >= 3:
        if not key_match:
            raise StegoError("need_key", "这是一张 v3 隐私胶片：条目清单已用签名密钥加密。请先导入封装它的签名密钥，再还原。")
        try:
            meta = decrypt_meta(b64d(ident["seed"]), signer["fp"], manifest["enc"])
        except Exception:
            raise StegoError("meta_fail", "无法解密胶片清单：签名密钥不匹配或胶片数据已损坏")
        archive = meta["archive"]
        entries = meta["items"]
    else:
        archive = manifest["archive"]
        entries = manifest["items"]
    passwords = {}
    infos = {}
    if key_match:
        seed = b64d(ident["seed"])
        x_priv = x_from_seed(seed)
        kem_priv = mlkem_from_seed(seed) if version >= 2 else None
        for it in entries:
            try:
                d = json.loads(unwrap_secret(x_priv, it["wrap"], wrap_aad(archive, it["id"]), kem_priv).decode("utf-8"))
                passwords[it["id"]] = d.get("p", "")
                infos[it["id"]] = d
            except Exception:
                pass
    manual = manual or {}
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)

    payload_base = loc["payload_offset"]
    total_ct = sum(it["size"] for it in entries) or 1
    done_ct = 0
    results = []
    video_size = loc["file_size"]

    for idx, it in enumerate(entries):
        if cancelled():
            raise Cancelled()
        iid = it["id"]
        meta = infos.get(iid, {})
        disp_name = meta.get("n") or f"条目 {iid}"
        raw_pw = passwords.get(iid) or (manual.get(iid) or "").strip()
        if not raw_pw:
            results.append({
                "id": iid, "ok": False, "name": disp_name, "kind": meta.get("t"),
                "error": "缺少这把密码：请在视频对应条目里填入它的独立密码",
            })
            done_ct += it["size"]
            on_progress(1, min(1.0, done_ct / total_ct), f"跳过「{disp_name}」")
            continue
        pw_norm = normalize_password(raw_pw)
        if not pw_norm:
            results.append({
                "id": iid, "ok": False, "name": disp_name, "kind": meta.get("t"),
                "error": "密码格式不正确：应为 24 位字母数字（形如 K7QM-3XPA-…）",
            })
            done_ct += it["size"]
            on_progress(1, min(1.0, done_ct / total_ct), f"「{disp_name}」密码格式有误")
            continue

        zpath = work / f"dec_{iid}.zip"
        try:
            key = derive_key(pw_norm, b64d(it["salt"]))
            ct_len = it["size"]
            if ct_len < 16 or payload_base + it["offset"] + ct_len > loc["manifest_offset"]:
                raise StegoError("corrupt", "密文位置越界，胶片可能已损坏")
            dec = Cipher(algorithms.AES(key), modes.GCM(b64d(it["nonce"]))).decryptor()
            dec.authenticate_additional_data(data_aad(archive, iid))
            body_len = ct_len - 16
            with open(p, "rb") as fin, open(zpath, "wb") as fout:
                fin.seek(payload_base + it["offset"])
                left = body_len
                while left > 0:
                    if cancelled():
                        raise Cancelled()
                    chunk = fin.read(min(CHUNK, left))
                    if not chunk:
                        raise StegoError("corrupt", "胶片数据不完整")
                    fout.write(dec.update(chunk))
                    left -= len(chunk)
                    done_ct += len(chunk)
                    on_progress(1, min(1.0, done_ct / total_ct), f"解密「{disp_name}」 {idx + 1}/{len(entries)}")
                tag = fin.read(16)
                if len(tag) != 16:
                    raise StegoError("corrupt", "胶片数据不完整")
                dec.finalize_with_tag(tag)
            extracted = _extract_zip(zpath, out_root)
            results.append({
                "id": iid, "ok": True, "name": extracted["name"], "kind": extracted["kind"],
                "path": extracted["path"], "files": extracted["files"], "bytes": extracted["bytes"], "error": None,
            })
            on_progress(2, min(1.0, (idx + 1) / len(entries)), f"还原「{extracted['name']}」")
        except InvalidTag:
            results.append({
                "id": iid, "ok": False, "name": disp_name, "kind": meta.get("t"),
                "error": "密码不正确，或这一条的数据已被改动",
            })
        except StegoError as e:
            results.append({"id": iid, "ok": False, "name": disp_name, "kind": meta.get("t"), "error": e.message})
        except Cancelled:
            raise
        except Exception as e:
            results.append({"id": iid, "ok": False, "name": disp_name, "kind": meta.get("t"), "error": f"还原失败：{type(e).__name__}: {e}"})
        finally:
            try:
                zpath.unlink()
            except OSError:
                pass
        done_ct += 16

    on_progress(2, 1.0, "还原完成")
    ok_count = sum(1 for r in results if r["ok"])
    return {
        "archive": archive,
        "output_dir": str(out_root),
        "video_path": str(p),
        "key_match": key_match,
        "ok_count": ok_count,
        "fail_count": len(results) - ok_count,
        "items": results,
    }
