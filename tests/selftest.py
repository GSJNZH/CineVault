# -*- coding: utf-8 -*-
"""影匣核心自测：封装 → 播放校验 → 解析 → 还原 → 篡改/错误密钥/手动密码等边界。"""
import glob
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "CineVault" / "vendor"))
sys.path.insert(0, str(ROOT / "CineVault"))
import core  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
OUT = ROOT / "tests" / "out"
FFS = glob.glob(str(ROOT / "_tools" / "**" / "ffmpeg*.exe"), recursive=True)
FF = FFS[0] if FFS else None

PASS = 0
FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name} {extra}")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    work = OUT / "work"

    ident = core.make_identity()
    ident2 = core.make_identity()
    print("1) 密钥与密码")
    key = core.seed_to_key(core.b64d(ident["seed"]))
    check("密钥串格式 SGK1 + 14 组", key.startswith("SGK1-") and len(key.split("-")) == 15)
    check("密钥串往返", core.key_to_seed(key) == core.b64d(ident["seed"]))
    bad = key[:-1] + ("A" if key[-1] != "A" else "B")
    try:
        core.key_to_seed(bad)
        check("错误校验位被拒绝", False)
    except core.StegoError as e:
        check("错误校验位被拒绝", e.code == "bad_key_checksum")
    pw = core.gen_password()
    check("密码 24 位 / 6 组", len(pw) == 29 and len(pw.replace("-", "")) == 24)
    check("密码规整（小写/去横线/易混字符）", core.normalize_password(pw.lower().replace("-", " ")) == pw.replace("-", ""))
    check("密码合法字符", core.normalize_password("O1I-L") == "0111")
    check("非法字符拒绝", core.normalize_password("K7QM-3XPA-9WFD-2RTB-8HNC-5VJ€") is None)

    print("2) 外壳识别")
    cover = str(FIX / "cover.mp4")
    info = core.inspect_shell(cover)
    check("MP4 容器", info["container"] == "MP4")
    check("分辨率 640x360", info["width"] == 640 and info["height"] == 360, str(info))
    check("时长约 3 秒", abs((info["duration"] or 0) - 3.0) < 0.2, str(info))
    check("干净外壳无签名帧", info["has_trailer"] is False)
    check("封面文件 mp4_info brand", core.mp4_info(cover)["brand"] in ("isom", "iso2", "mp42"), str(core.mp4_info(cover)))
    try:
        core.inspect_shell(str(FIX / "payload" / "剧本.txt"))
        check("非视频外壳被拒绝", False)
    except core.StegoError as e:
        check("非视频外壳被拒绝", e.code == "shell_type")

    print("3) 封装（文件 + 文件夹 + 空文件夹）")
    p_txt = FIX / "payload" / "剧本.txt"
    p_dir = FIX / "payload" / "相册"
    p_empty = OUT / "empty"  # 运行时创建：Git 不跟踪空目录，避免 CI checkout 后缺失
    p_empty.mkdir(parents=True, exist_ok=True)
    items = [core.describe_item(str(p_txt)), core.describe_item(str(p_dir)), core.describe_item(str(p_empty))]
    check("条目描述", items[0]["kind"] == "file" and items[1]["kind"] == "folder" and items[1]["count"] == 3 and items[2]["count"] == 0, str(items))
    out1 = str(OUT / "胶片一.mp4")
    phases = []

    def prog(step, frac, text):
        phases.append((step, frac, text))

    t0 = time.time()
    res = core.seal(cover, items, out1, False, ident, str(work / "seal1"), prog, lambda: False)
    dt = time.time() - t0
    print(f"    seal took {dt * 1000:.0f} ms; out={Path(out1).stat().st_size} bytes; archive={res['archive']}")
    check("返回 3 张票根", len(res["items"]) == 3 and all(x["password"] for x in res["items"]))
    check("每个条目密码互不相同", len({x["password"] for x in res["items"]}) == 3)
    check("输出文件存在且体积正确", res["output_size"] == Path(out1).stat().st_size and res["output_size"] > info["size"])
    check("进度回调覆盖 4 个阶段", {p[0] for p in phases} == {0, 1, 2, 3})
    check("无残留 .part", not list(OUT.glob("*.part")))

    print("4) 封装后视频仍可正常解码（ffmpeg 全片解码）")
    if FF:
        import subprocess
        r = subprocess.run([FF, "-v", "error", "-i", out1, "-f", "null", "-"], capture_output=True, text=True)
        err = (r.stderr or "").strip()
        r2 = subprocess.run([FF, "-hide_banner", "-i", out1, "-f", "null", "-"], capture_output=True, text=True)
        dur_line = [ln for ln in r2.stderr.splitlines() if "Duration" in ln]
        print("   ", dur_line[0].strip() if dur_line else "(no duration line)")
        check("ffmpeg 解码无错误", r.returncode == 0 and err == "", err[:300])
        check("时长保持 00:00:03", any("00:00:03" in ln for ln in dur_line), str(dur_line))
    else:
        print("   (无 ffmpeg，跳过)")

    print("5) 尾部定位与签名 / 清单隐私")
    loc = core.locate_trailer(out1)
    check("能定位签名帧", loc is not None and loc["manifest"].get("v") == 3)
    man_bytes = loc["manifest_bytes"]
    check("清单中不含明文密码", all(t["password"].encode() not in man_bytes for t in res["items"]))
    check("清单中不含条目文件名", "剧本".encode("utf-8") not in man_bytes and "相册".encode("utf-8") not in man_bytes)
    check("清单中不含档案号/封装时间/条目列表", res["archive"].encode() not in man_bytes and res["created"].encode() not in man_bytes and b'"items"' not in man_bytes and b'"created"' not in man_bytes)
    core.verify_manifest(loc["manifest"])
    check("签名校验通过", True)
    man = loc["manifest"]
    check("清单为 v3 隐私后量子格式", man.get("v") == 3 and "enc" in man and "items" not in man and "mldsa65" in man["signer"] and "sig_pq" in man, str({k: man.get(k) for k in ("v", "wrap")}))
    meta = core.decrypt_meta(core.b64d(ident["seed"]), ident["fp"], man["enc"])
    check("清单元数据可用签名密钥解密出 3 个条目与时间", meta.get("created") == res["created"] and meta.get("archive") == res["archive"] and len(meta.get("items", [])) == 3)
    check("每条密码均为 X25519+ML-KEM-768 混合封装", all(it["wrap"].get("v") == 2 and len(core.b64d(it["wrap"]["kct"])) == 1088 for it in meta["items"]))
    try:
        core.decrypt_meta(core.b64d(ident2["seed"]), ident2["fp"], man["enc"])
        check("另一把签名密钥解不开清单密文", False)
    except Exception:
        check("另一把签名密钥解不开清单密文", True)
    badpq = json.loads(json.dumps(man))
    raw_sig = bytearray(core.b64d(badpq["sig_pq"]))
    raw_sig[0] ^= 0x01
    badpq["sig_pq"] = core.b64e(bytes(raw_sig))
    try:
        core.verify_manifest(badpq)
        check("篡改 ML-DSA 后量子签名被拒绝", False)
    except core.StegoError as e:
        check("篡改 ML-DSA 后量子签名被拒绝", e.code == "bad_signature", e.code)
    with open(out1, "rb") as f:
        f.seek(loc["box_offset"])
        import struct
        bsize, btype, large = struct.unpack(">I4sQ", f.read(16))
        check("尾部是标准 free 盒且覆盖到文件尾", btype == b"free" and bsize == 1 and loc.get("container") == "free" and loc["box_offset"] + large == Path(out1).stat().st_size, str((btype, bsize)))
    brand = Path(out1).read_bytes()
    check("新胶片不含 CINEVAULT / CVLTVID 品牌字样", b"CINEVAULT" not in brand and b"CVLTVID" not in brand)

    print("6) 正确密钥解析与还原")
    an = core.analyze(out1, ident)
    check("密钥匹配", an["key_match"] is True)
    check("解出 3 个条目名称与密码", [x["name"] for x in an["items"]] == ["剧本.txt", "相册", "empty"] and [x["password"] for x in an["items"]] == [t["password"] for t in res["items"]], str(an["items"]))

    out_dir = OUT / "还原1"
    p2 = []
    rv = core.reveal(out1, str(out_dir), {}, ident, str(work / "rev1"), lambda s, f, t: p2.append((s, f, t)), lambda: False)
    check("3 个条目全部还原成功", rv["ok_count"] == 3 and rv["fail_count"] == 0, json.dumps(rv, ensure_ascii=False)[:400])
    check("文件内容一致", sha(out_dir / "剧本.txt") == sha(p_txt))
    check("文件夹内文件一致", sha(out_dir / "相册" / "封面说明.md") == sha(p_dir / "封面说明.md") and sha(out_dir / "相册" / "子目录" / "blob.bin") == sha(p_dir / "子目录" / "blob.bin"))
    check("空文件保留", (out_dir / "相册" / "空文件.txt").is_file() and (out_dir / "相册" / "空文件.txt").stat().st_size == 0)
    check("空文件夹保留", (out_dir / "empty").is_dir())
    check("文件夹条目返回统计", any(x["ok"] and x["kind"] == "folder" and x["files"] == 3 for x in rv["items"]), str(rv["items"]))

    print("7) 重名自动改名")
    rv2 = core.reveal(out1, str(out_dir), {}, ident, str(work / "rev2"), lambda *a: None, lambda: False)
    check("二次还原全部成功", rv2["ok_count"] == 3)
    check("文件名加 (1)", (out_dir / "剧本 (1).txt").is_file())
    check("文件夹加 (1)", (out_dir / "相册 (1)" / "封面说明.md").is_file() and (out_dir / "empty (1)").is_dir())
    check("首次还原内容未被覆盖", sha(out_dir / "剧本.txt") == sha(p_txt))

    print("8) 隐私（另一把密钥）/ v2 兼容与手动密码")
    an2 = core.analyze(out1, ident2)
    check("v3 对另一把密钥完全不泄露条目信息", an2["key_match"] is False and an2["meta_locked"] is True and an2["archive"] is None and an2["created"] is None and an2["payload_size"] is None and an2["items"] == [], str(an2)[:300])
    out3 = OUT / "还原2"
    try:
        core.reveal(out1, str(out3), {}, ident2, str(work / "rev3"), lambda *a: None, lambda: False)
        check("v3 无对应密钥拒绝还原并说明原因", False)
    except core.StegoError as e:
        check("v3 无对应密钥拒绝还原并说明原因", e.code == "need_key" and "签名密钥" in e.message, e.code)

    # v2（后量子但不加密清单）仍兼容：支持手动密码兜底
    out_v2 = str(OUT / "胶片经典v2.mp4")
    res_v2 = core.seal(cover, items, out_v2, False, ident, str(work / "seal_v2"), lambda *a: None, lambda: False, version=2)
    man_v2 = core.locate_trailer(out_v2)["manifest"]
    check("v2 后量子格式仍可生成", man_v2.get("v") == 2 and man_v2.get("wrap") == "X25519+ML-KEM-768" and len(man_v2.get("items", [])) == 3)
    an_v2 = core.analyze(out_v2, ident)
    check("v2 胶片可用同一密钥解锁", an_v2["key_match"] is True and [x["name"] for x in an_v2["items"]] == ["剧本.txt", "相册", "empty"])
    pws = {t["id"]: t["password"] for t in res_v2["items"]}
    manual = {"01": pws["01"].lower().replace("-", " "), "02": "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF"}
    rv4 = core.reveal(out_v2, str(out3), manual, ident2, str(work / "rev4"), lambda *a: None, lambda: False)
    by = {x["id"]: x for x in rv4["items"]}
    check("手动密码：01 成功", by["01"]["ok"] and sha(out3 / "剧本.txt") == sha(p_txt), str(by["01"]))
    check("手动密码：02 错误被拒", (not by["02"]["ok"]) and "密码不正确" in by["02"]["error"], str(by["02"]))
    check("手动密码：03 缺少密码", (not by["03"]["ok"]) and "缺少" in by["03"]["error"], str(by["03"]))
    check("失败的条目未落地文件", not (out3 / "相册").exists() and not (out3 / "empty").exists())

    print("9) 篡改检测")
    tam = OUT / "篡改密文.mp4"
    shutil.copyfile(out1, tam)
    with open(tam, "r+b") as f:
        f.seek(loc["payload_offset"] + 100)
        b = f.read(1)
        f.seek(loc["payload_offset"] + 100)
        f.write(bytes([b[0] ^ 0xFF]))
    an3 = core.analyze(str(tam), ident)
    check("篡改密文后清单签名依旧有效（密文在签名范围外）", an3["key_match"] is True)
    rvt = core.reveal(str(tam), str(OUT / "还原篡改"), {}, ident, str(work / "rev5"), lambda *a: None, lambda: False)
    byt = {x["id"]: x for x in rvt["items"]}
    check("被篡改的 01 号条目解密失败", (not byt["01"]["ok"]) and ("密码不正确" in byt["01"]["error"] or "改动" in byt["01"]["error"]), str(byt["01"]))
    check("未篡改的 02/03 仍可还原", byt["02"]["ok"] and byt["03"]["ok"])

    tam2 = OUT / "篡改清单.mp4"
    shutil.copyfile(out1, tam2)
    with open(tam2, "r+b") as f:
        pos = loc["manifest_offset"] + 20
        f.seek(pos)
        b = f.read(1)
        f.seek(pos)
        f.write(bytes([b[0] ^ 0x01]))
    try:
        core.analyze(str(tam2), ident)
        check("篡改清单被拒绝", False)
    except core.StegoError as e:
        check("篡改清单被拒绝", e.code in ("not_stego", "bad_signature"), e.code)

    print("10) 边界情况")
    try:
        core.analyze(cover, ident)
        check("普通视频被识别为非影匣胶片", False)
    except core.StegoError as e:
        check("普通视频被识别为非影匣胶片", e.code == "not_stego")
    try:
        core.seal(out1, items, str(OUT / "嵌套.mp4"), False, ident, str(work / "seal2"), lambda *a: None, lambda: False)
        check("已是胶片的视频不能当外壳", False)
    except core.StegoError as e:
        check("已是胶片的视频不能当外壳", e.code == "shell_is_stego")
    try:
        core.seal(cover, items, cover, False, ident, str(work / "seal3"), lambda *a: None, lambda: False)
        check("输出不能覆盖外壳", False)
    except core.StegoError as e:
        check("输出不能覆盖外壳", e.code == "output_conflict")
    try:
        core.seal(cover, items, out1, False, ident, str(work / "seal4"), lambda *a: None, lambda: True)
        check("取消封装会中止且不留下文件", False)
    except core.Cancelled:
        check("取消封装会中止且不留下文件", True)
    # 截断尾部后的文件
    trunc = OUT / "截断.mp4"
    with open(out1, "rb") as f:
        data = f.read()
    with open(trunc, "wb") as f:
        f.write(data[:-100])
    try:
        core.analyze(str(trunc), ident)
        check("截断的胶片不被误认", False)
    except core.StegoError as e:
        check("截断的胶片不被误认", e.code == "not_stego")

    # 旧 v1 经典胶片兼容（X25519/Ed25519 单层，v1 清单）
    out_v1 = str(OUT / "胶片经典v1.mp4")
    res_v1 = core.seal(cover, items, out_v1, False, ident, str(work / "seal_v1"), lambda *a: None, lambda: False, legacy=True)
    loc_v1 = core.locate_trailer(out_v1)
    man_v1 = loc_v1["manifest"]
    check("v1 经典格式仍可生成", man_v1.get("v") == 1 and "sig_pq" not in man_v1 and "kct" not in man_v1["items"][0]["wrap"])
    check("旧 v1 胶片仍用 uuid 签名帧（兼容旧容器）", loc_v1.get("container") == "uuid" and b"CVLTVID1" in Path(out_v1).read_bytes())
    an_v1 = core.analyze(out_v1, ident)
    check("旧 v1 胶片用同一密钥可解出名称与密码", an_v1["key_match"] is True and [x["name"] for x in an_v1["items"]] == ["剧本.txt", "相册", "empty"] and [x["password"] for x in an_v1["items"]] == [t["password"] for t in res_v1["items"]], str(an_v1["items"])[:200])
    rv_v1 = core.reveal(out_v1, str(OUT / "还原v1"), {}, ident, str(work / "rev_v1"), lambda *a: None, lambda: False)
    check("旧 v1 胶片正常还原且内容一致", rv_v1["ok_count"] == 3 and sha(OUT / "还原v1" / "剧本.txt") == sha(p_txt) and (OUT / "还原v1" / "相册" / "子目录" / "blob.bin").is_file())

    # 压缩模式（ZIP_DEFLATED）
    out_c = str(OUT / "胶片紧凑.mp4")
    res_c = core.seal(cover, items, out_c, True, ident, str(work / "seal5"), lambda *a: None, lambda: False)
    rv_c = core.reveal(out_c, str(OUT / "还原紧凑"), {}, ident, str(work / "rev6"), lambda *a: None, lambda: False)
    check("紧凑模式可正常封装与还原", rv_c["ok_count"] == 3 and res_c["items"][0]["password"] != res["items"][0]["password"])
    check("紧凑模式体积更小或相当", Path(out_c).stat().st_size <= Path(out1).stat().st_size, f"{Path(out_c).stat().st_size} vs {Path(out1).stat().st_size}")

    print("11) 分卷（自动拆分 / 跨目录找齐 / 合并还原）")
    ws_root = OUT / "workshop" / "431960"
    ws_dirs = [ws_root / n for n in ("1111111111", "2222222222", "3333333333")]
    for d in ws_dirs:
        d.mkdir(parents=True, exist_ok=True)
    split_base = ws_dirs[0] / "abcdef0123456789abcdef0123456789.mp4"
    split_limit = 450000
    res_s = core.seal(cover, items, str(split_base), False, ident, str(work / "seal_split"),
                      lambda *a: None, lambda: False, split_limit=split_limit)
    parts_s = res_s["parts"]
    check("超过上限自动分成多卷（-01、-02… 且仍为 .mp4）",
          res_s["split"] is True and res_s["part_count"] >= 2 and
          [Path(x["path"]).name for x in parts_s] ==
          [f"abcdef0123456789abcdef0123456789-{i:02d}.mp4" for i in range(1, len(parts_s) + 1)],
          str([Path(x["path"]).name for x in parts_s]))
    check("每一卷都不超过分卷上限", all(x["size"] <= split_limit for x in parts_s), str([x["size"] for x in parts_s]))
    check("分卷后不残留原始单文件与临时文件", not split_base.exists() and not list(ws_dirs[0].glob("*.part*")))
    check("每一卷都是带签名帧的完整 MP4 胶片", all(core.locate_trailer(x["path"]) is not None and core.inspect_shell(x["path"])["has_trailer"] for x in parts_s))
    cover_head = Path(cover).read_bytes()[:4096]
    check("每卷外壳画面字节与原外壳一致", all(Path(x["path"]).read_bytes()[:4096] == cover_head for x in parts_s))

    # 把各卷分散到 431960 下的不同物品目录（模拟 Workshop 各物品各自一个文件夹）
    moved = []
    for i, x in enumerate(parts_s):
        src = Path(x["path"])
        dst = ws_dirs[i % 3] / src.name
        if src != dst:
            src.rename(dst)
        moved.append(str(dst))
    drag_mid = moved[1]
    an_s = core.analyze(drag_mid, ident)
    vol = an_s.get("volume") or {}
    check("从任意一卷出发，在上级根目录的其他目录里找齐全部卷",
          vol.get("complete") is True and vol.get("found") == len(parts_s) and vol.get("count") == len(parts_s) and vol.get("index") == 2,
          str({k: vol.get(k) for k in ("index", "count", "found", "complete", "missing")}))
    check("合并后的密文总量等于各卷 payload 之和",
          an_s["payload_size"] == sum(core.locate_trailer(x)["payload_len"] for x in moved))
    check("分卷解出的每个条目密码与票根一致",
          [x["password"] for x in an_s["items"]] == [t["password"] for t in res_s["items"]])
    an_s_locked = core.analyze(drag_mid, ident2)
    check("另一把密钥看分卷：清单仍加密，仅能看到分卷数量",
          an_s_locked["meta_locked"] is True and an_s_locked["items"] == [] and an_s_locked["volume"]["complete"] is True)

    rev_s_dir = OUT / "还原分卷"
    rv_s = core.reveal(drag_mid, str(rev_s_dir), {}, ident, str(work / "rev_split"), lambda *a: None, lambda: False)
    check("拖入第 2 卷也能合并还原全部条目",
          rv_s["ok_count"] == 3 and rv_s["fail_count"] == 0 and
          sha(rev_s_dir / "剧本.txt") == sha(p_txt) and
          (rev_s_dir / "相册" / "子目录" / "blob.bin").is_file(),
          str(rv_s)[:300])

    hide = Path(moved[-1])
    backup = hide.with_name("hidden-away.tmp")
    hide.rename(backup)
    an_miss = core.analyze(drag_mid, ident)
    check("缺卷时分析标记不完整并列出缺失文件名",
          an_miss["volume"]["complete"] is False and an_miss["volume"]["missing"] == [hide.name],
          str(an_miss["volume"])[:240])
    try:
        core.reveal(drag_mid, str(OUT / "还原缺卷"), {}, ident, str(work / "rev_miss"), lambda *a: None, lambda: False)
        check("缺卷时拒绝合并还原", False)
    except core.StegoError as e:
        check("缺卷时拒绝合并还原并提示缺哪卷", e.code == "missing_vol" and hide.name in e.message, e.code)
    backup.rename(hide)

    # 同名但属于另一部胶片的分卷：拒绝混用
    wrong = ws_dirs[1] / hide.name
    if wrong.exists():
        wrong.unlink()
    shutil.copyfile(out1, wrong)
    try:
        core.reveal(drag_mid, str(OUT / "还原错卷"), {}, ident, str(work / "rev_wrong"), lambda *a: None, lambda: False)
        check("混入其他胶片的同名分卷被拒绝", False)
    except core.StegoError as e:
        check("混入其他胶片的同名分卷被拒绝", e.code in ("vol_mismatch", "missing_vol"), e.code)
    wrong.unlink()

    # 未超上限仍是普通单文件（无 -01 后缀、清单无 vol）
    plain_base = str(OUT / "单卷.mp4")
    res_plain = core.seal(cover, items, plain_base, False, ident, str(work / "seal_plain"), lambda *a: None, lambda: False)
    check("未超上限不拆分，输出普通单文件且清单无 vol 字段",
          res_plain["split"] is False and res_plain["part_count"] == 1 and Path(plain_base).is_file() and
          not (OUT / "单卷-01.mp4").exists() and "vol" not in core.locate_trailer(plain_base)["manifest"])
    # 0/None 关闭分卷
    res_off = core.seal(cover, items, str(OUT / "关分卷.mp4"), False, ident, str(work / "seal_off"),
                        lambda *a: None, lambda: False, split_limit=0)
    check("分卷上限为 0 时关闭分卷", res_off["split"] is False and Path(OUT / "关分卷.mp4").is_file())

    print("12) 影匣加密容器（.dll：无外壳 / 透明加密 / 分卷）")
    dl_dir = OUT / "dl"
    dl_dir.mkdir(parents=True, exist_ok=True)
    dl_base = dl_dir / "dlbase.dll"
    dl_limit = 180000
    res_dl = core.seal_container(items, str(dl_base), False, ident, str(work / "seal_dl"),
                                 lambda *a: None, lambda: False, split_limit=dl_limit)
    parts_dl = res_dl["parts"]
    check("生成 .dll 容器且超限自动分卷（-01.dll、-02.dll…）",
          res_dl["format"] == "dl" and res_dl["container"] == "dl" and res_dl["split"] is True and
          res_dl["part_count"] >= 2 and
          [Path(x["path"]).name for x in parts_dl] ==
          [f"dlbase-{i:02d}.dll" for i in range(1, len(parts_dl) + 1)],
          str([Path(x["path"]).name for x in parts_dl]))
    check(".dll 每卷不超过分卷上限且以 CINEVDL1 文件头开头",
          all(x["size"] <= dl_limit for x in parts_dl) and
          all(Path(x["path"]).read_bytes()[:8] == b"CINEVDL1" for x in parts_dl),
          str([x["size"] for x in parts_dl]))
    check(".dll 各卷均定位为 dl 容器（无 MP4 外壳）",
          all((core.locate_trailer(x["path"]) or {}).get("container") == "dl" for x in parts_dl))
    check(".dll 体积 = 密文 + 容器头/清单/尾，不含外壳膨胀",
          res_dl["output_size"] - res_dl["payload_size"] < 90000,
          f"overhead={res_dl['output_size'] - res_dl['payload_size']}")

    # 默认上限单容器：无 -01 后缀
    dl_single = dl_dir / "single.dll"
    res_dl1 = core.seal_container(items, str(dl_single), False, ident, str(work / "seal_dl1"),
                                  lambda *a: None, lambda: False)
    check("未超上限输出单个 .dll 文件（无 -01 后缀）",
          res_dl1["format"] == "dl" and res_dl1["split"] is False and dl_single.is_file() and
          not (dl_dir / "single-01.dll").exists())

    # 平分分卷：24 MiB 输入、单卷上限 14,000,000 字节 → 应均分为 2 卷（约各 12 MB），而不是贪心 14 MB + 11 MB
    bal_in = OUT / "平衡输入.bin"
    with open(bal_in, "wb") as bf:
        blk = bytes((i * 37 + 11) & 0xFF for i in range(1 << 20))
        for _ in range(24):
            bf.write(blk)
    bal_limit = 14_000_000
    res_bal = core.seal_container([core.describe_item(str(bal_in))], str(dl_dir / "平衡.dll"), False, ident,
                                  str(work / "seal_bal"), lambda *a: None, lambda: False, split_limit=bal_limit)
    bal_sizes = [x["size"] for x in res_bal["parts"]]
    check("分卷默认按总大小平分（24 MiB / 上限 14 MB → 2 卷近各半，均不超过上限）",
          res_bal["part_count"] == 2 and all(sz <= bal_limit for sz in bal_sizes) and
          abs(bal_sizes[0] - bal_sizes[1]) < 200_000 and min(bal_sizes) > 12_000_000,
          str(bal_sizes))
    bal_rev = OUT / "还原平衡"
    rv_bal = core.reveal(str(Path(res_bal["parts"][0]["path"])), str(bal_rev), {}, ident,
                         str(work / "rev_bal"), lambda *a: None, lambda: False)
    check("平分后的 .dll 分卷可正常合并还原", rv_bal["ok_count"] == 1 and
          sha(bal_rev / "平衡输入.bin") == sha(bal_in))

    # 把分卷分散到 431960 下的不同目录，从中间卷读取并还原
    dl_ws = OUT / "dl_ws" / "431960"
    dl_dirs = [dl_ws / n for n in ("7001", "7002", "7003")]
    for d in dl_dirs:
        d.mkdir(parents=True, exist_ok=True)
    moved_dl = []
    for i, x in enumerate(parts_dl):
        src = Path(x["path"])
        dst = dl_dirs[i % 3] / src.name
        src.rename(dst)
        moved_dl.append(str(dst))
    drag_dl = moved_dl[1]
    an_dl = core.analyze(drag_dl, ident)
    check(".dll 从任意一卷跨目录找齐全部分卷",
          an_dl["container"] == "dl" and (an_dl["volume"] or {}).get("complete") is True and
          an_dl["volume"]["found"] == len(parts_dl) and
          [x["name"] for x in an_dl["items"]] == ["剧本.txt", "相册", "empty"],
          str(an_dl.get("volume"))[:260])
    check(".dll 解出的条目密码与票根一致",
          [x["password"] for x in an_dl["items"]] == [t["password"] for t in res_dl["items"]])
    an_dl_locked = core.analyze(drag_dl, ident2)
    check(".dll 无对应密钥时清单仍加密、不泄露条目",
          an_dl_locked["meta_locked"] is True and an_dl_locked["items"] == [] and
          an_dl_locked["archive"] is None and an_dl_locked["payload_size"] is None)
    rev_dl = OUT / "还原dl"
    rv_dl = core.reveal(drag_dl, str(rev_dl), {}, ident, str(work / "rev_dl"), lambda *a: None, lambda: False)
    check(".dll 拖入中间卷可合并还原全部条目",
          rv_dl["ok_count"] == 3 and rv_dl["fail_count"] == 0 and
          sha(rev_dl / "剧本.txt") == sha(p_txt) and
          (rev_dl / "相册" / "子目录" / "blob.bin").is_file(),
          str(rv_dl)[:300])
    hide_dl = Path(next(x for x in moved_dl if x != drag_dl))
    hide_bak = hide_dl.with_name("hidden-dl.tmp")
    hide_dl.rename(hide_bak)
    an_dl_miss = core.analyze(drag_dl, ident)
    check(".dll 缺卷时标记不完整并列出缺失文件名",
          an_dl_miss["volume"]["complete"] is False and an_dl_miss["volume"]["missing"] == [hide_dl.name])
    try:
        core.reveal(drag_dl, str(OUT / "还原dl缺"), {}, ident, str(work / "rev_dl_m"), lambda *a: None, lambda: False)
        check(".dll 缺卷时拒绝合并还原", False)
    except core.StegoError as e:
        check(".dll 缺卷时拒绝合并还原并提示缺哪卷", e.code == "missing_vol" and hide_dl.name in e.message, e.code)
    hide_bak.rename(hide_dl)

    print(f"\n结果：{PASS} 通过，{FAIL} 失败")
    if FAIL:
        sys.exit(1)


if __name__ == "__main__":
    main()
