"""hex_live_rooms.py —— 用 Hex（Qwen3-ASR）实现多直播间实时转写。

架构：
  每个房间一个拉流线程：ffmpeg 拉直播流 → 16k 单声道 PCM → Silero VAD 按句切分
  → ERes2Net 声纹锁定主播（非主播语音丢弃）→ 句子 wav 入队；
  全局转写线程逐条调用 `hex transcribe`（Hex 内部引擎串行，队列化避免争抢）
  → 按房间打印并保存转写文本（自动应用 data/replace.txt 错词纠正）。

用法：
  python hex_live_rooms.py <直播间链接1> <直播间链接2> ...
  python hex_live_rooms.py --db              # 使用「任我录」已保存的主播
  可选：--model <hex模型id>  --language zh  --no-filter（关闭声纹过滤）
        --keep（保留临时 wav）

依赖：ds-live-rec-clone 仓（app 平台模块、bin/ffmpeg.exe、models/silero-vad、
      models/3dspeaker…）、已安装并导入模型的 Hex（hex model import / hex transcribe）。
"""

import argparse
import json
import queue
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

# 重定向到文件时保持 UTF-8 输出（避免 GBK 乱码）
for _s in (sys.stdout, sys.stderr):
    if _s is not None and hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

# 冻结模式下：代码/模型资源在 _MEIPASS，可写数据放在 exe 旁边
if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

TMP = ROOT / "data" / "hex_rooms"
HEX_ROOT = Path.home() / "AppData" / "Roaming" / "hex"


def find_ffmpeg() -> str:
    exe = ROOT / "bin" / "ffmpeg.exe"
    if exe.exists():
        return str(exe)
    return "ffmpeg"


def find_hex_cli() -> str:
    """定位 Hex CLI：优先最新版本目录，其次 PATH 上的 hex。"""
    try:
        versions = sorted((HEX_ROOT / "versions").glob("*/hex.com"))
        if versions:
            return str(versions[-1])
    except OSError:
        pass
    return "hex"


# ---------- 拉流 + VAD 切句 ----------
def resolve_huya_hls(link: str):
    """虎牙兜底：flv 会被 CDN 掐断，改用 HS 线路的 HLS。"""
    import re
    import html as html_lib
    from app.config import Config
    from app.platforms import create_platform
    from app.utils import slice_balanced, loads_loose

    hy = create_platform("huya", Config())
    resp = hy.get(link)
    m = re.search(r"stream:\s*\{", resp.text)
    cfg = loads_loose(slice_balanced(resp.text, m.end() - 1)) if m else None
    infos = []
    if isinstance(cfg, dict):
        for item in cfg.get("data", []):
            infos.extend(item.get("gameStreamInfoList") or [])
    hs = next(i for i in infos if i.get("sCdnType") == "HS" and i.get("sHlsUrl"))
    anti = html_lib.unescape(hs.get("sFlvAntiCode") or "")
    url = f"{hs.get('sHlsUrl','').rstrip('/')}/{hs.get('sStreamName')}.m3u8?{anti}"
    return url, hy.stream_headers()


def room_worker(link: str, room_name: str, out_queue: queue.Queue,
                vad, vad_lock: threading.Lock, keep: bool,
                use_filter: bool) -> None:
    from app.config import Config
    from app.platforms import create_platform
    from app.transcribe import (SAMPLE_RATE, VadSegmenter, HostFilter,
                                _load_speaker, _load_replacements,
                                _apply_replacements)
    from app.utils import slice_balanced, loads_loose
    import numpy as np

    try:
        if "huya.com" in link:
            url, headers = resolve_huya_hls(link)
        else:
            plat = create_platform("douyin", Config())
            info, err = plat.fetch_by_url(link)
            if err or not info or not info.is_live:
                raise RuntimeError(err or "未开播")
            url = next(iter(info.flv_pull_url.values()))
            headers = plat.stream_headers()
        print(f"[{room_name}] 拉流已连接", flush=True)
        hs = "".join(k + ": " + v + "\r\n" for k, v in headers.items() if k and v)
        proc = subprocess.Popen(
            [find_ffmpeg(), "-hide_banner", "-loglevel", "error",
             "-headers", hs, "-i", url,
             "-vn", "-acodec", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-f", "s16le", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    except Exception as exc:
        print(f"[{room_name}] 无法开始：{exc}", flush=True)
        return

    seg = VadSegmenter(vad)
    host = HostFilter(_load_speaker()) if use_filter else None
    counter = dropped = 0
    pending = b""
    try:
        while True:
            raw = proc.stdout.read(6400)
            if not raw:
                break
            pending += raw
            n = len(pending) - len(pending) % 2
            if n <= 0:
                continue
            samples = np.frombuffer(pending[:n], dtype=np.int16).astype(np.float32) / 32768.0
            pending = pending[n:]
            with vad_lock:  # VadModel 内部状态非线程安全，各房间轮流喂
                utts = seg.feed(samples)
            for _, utt in utts:
                if host is not None and not host.is_host(utt):
                    dropped += 1
                    if dropped % 20 == 0:
                        print(f"[{room_name}] 已过滤 {dropped} 段非主播语音", flush=True)
                    continue
                counter += 1
                wav_path = TMP / f"{room_name}_{counter:05d}.wav"
                with wave.open(str(wav_path), "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SAMPLE_RATE)
                    w.writeframes((np.clip(utt, -1, 1) * 32767).astype(np.int16).tobytes())
                out_queue.put((room_name, wav_path))
            # 句子积压过多说明转写跟不上，丢弃旧 wav 防止无限膨胀
            if out_queue.qsize() > 8:
                try:
                    _, old = out_queue.get_nowait()
                    old.unlink(missing_ok=True)
                except queue.Empty:
                    pass
    except Exception as exc:
        print(f"[{room_name}] 拉流中断：{exc}")
    finally:
        try:
            proc.terminate()
        except Exception:
            pass


# ---------- Hex 转写 ----------
def transcribe_worker(out_queue: queue.Queue, model: str, language: str, stop: threading.Event) -> None:
    from app.transcribe import _load_replacements, _apply_replacements
    replaces = _load_replacements()
    while not (stop.is_set() and out_queue.empty()):
        try:
            room, wav = out_queue.get(timeout=0.5)
        except queue.Empty:
            continue
        try:
            r = subprocess.run(
                [find_hex_cli(), "transcribe", str(wav), "--model", model,
                 "--language", language, "--json"],
                capture_output=True, timeout=120)
            reply = json.loads(r.stdout.decode("utf-8", "replace"))
            text = _apply_replacements((reply.get("text") or "").strip(), replaces)
            if text:
                print(f"[{room}] {text}", flush=True)
                with open(TMP / f"{room}.txt", "a", encoding="utf-8") as f:
                    f.write(text + "\n")
        except Exception as exc:
            print(f"[{room}] 转写失败：{exc}", flush=True)
        finally:
            wav.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="多直播间实时转写（Hex 引擎）")
    ap.add_argument("links", nargs="*", help="直播间链接")
    ap.add_argument("--db", action="store_true", help="使用任我录已保存的主播")
    ap.add_argument("--model", default="custom-f081b2d5e23bd669")
    ap.add_argument("--language", default="zh")
    ap.add_argument("--no-filter", action="store_true", help="关闭声纹过滤（保留所有语音）")
    ap.add_argument("--keep", action="store_true", help="保留句子临时 wav")
    args = ap.parse_args()

    links = list(args.links)
    if args.db:
        from app.config import Config
        from app.database import Database
        from app.platforms import create_platform
        cfg, db = Config(), Database()
        for u in db.list_users():
            plat = create_platform(u["platform"], cfg)
            info, _ = plat.fetch(u)
            if info and info.is_live:
                link = f"https://www.huya.com/{u.get('web_rid')}" if u["platform"] == "huya" \
                    else f"https://live.douyin.com/{u.get('web_rid')}"
                links.append(link)
    if not links:
        print("没有可用直播间：传链接或加 --db"); return
    if find_hex_cli() == "hex":
        print("未找到 Hex：请先安装 Hex 桌面应用并导入转写模型"); return

    from app.transcribe import _load_vad
    vad = _load_vad()
    if vad is None:
        print("VAD 模型不可用（models/silero-vad）"); return

    TMP.mkdir(parents=True, exist_ok=True)
    out_queue: queue.Queue = queue.Queue()
    vad_lock = threading.Lock()
    stop = threading.Event()

    writer = threading.Thread(target=transcribe_worker,
                              args=(out_queue, args.model, args.language, stop), daemon=True)
    writer.start()

    threads = []
    for i, link in enumerate(links, 1):
        t = threading.Thread(target=room_worker,
                             args=(link, f"房间{i}", out_queue, vad, vad_lock,
                                   args.keep, not args.no_filter),
                             daemon=True)
        t.start()
        threads.append(t)
        time.sleep(1)

    print(f"{len(links)} 个房间开始转写，Ctrl+C 退出", flush=True)
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n停止…")
        stop.set()
        writer.join(timeout=30)


if __name__ == "__main__":
    main()
