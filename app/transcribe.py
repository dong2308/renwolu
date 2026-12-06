"""实时语音转写：ffmpeg 拉取音频 + Silero VAD 按句切分 + 主播声纹过滤 + SenseVoice 识别。

流水线（说完一句即出文本，延迟约 1 秒）：
  1. ffmpeg 把拉流地址转为 16kHz 单声道 PCM；
  2. Silero VAD 检测语音段，静音后按句切出（长句在能量最低处强制切分）；
  3. ERes2Net 声纹提取与主播音色比对，非主播语音（音乐、其他人声）丢弃；
  4. 主播语音交给 SenseVoice 离线识别（自带标点），结果即时推送。
"""

import os
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

try:
    import sherpa_onnx
except Exception:  # 依赖缺失时降级，不阻断录制
    sherpa_onnx = None

from .utils import find_ffmpeg


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        # 单文件模式下 PyInstaller 解压后放在 _MEIPASS，模型也打包在那里
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


# ---------- 模型目录 ----------
ASR_MODEL_DIR = _app_dir() / "models" / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
VAD_MODEL_FILE = _app_dir() / "models" / "silero-vad" / "silero_vad.onnx"
SV_MODEL_FILE = _app_dir() / "models" / "3dspeaker-speech-eres2net-base-sv-zh-cn-16k-common" / "model.onnx"

# ---------- 参数 ----------
SAMPLE_RATE = 16000
MAX_SPEECH_SECONDS = 10.0    # 单句最长时长，超出在安静处强制切分
MIN_SILENCE_SECONDS = 0.3    # 静音多久判定一句话结束
INTERIM_INTERVAL = 2.5       # 草稿（边说边转）刷新间隔秒
HOST_THRESHOLD = 0.45        # 声纹余弦相似度阈值，达到才算主播
HOST_COMMIT = 0.55           # 相似度达到该值才更新声纹基准
BOOTSTRAP_SPEECH = 6.0       # 前 N 秒语音全部视为主播，用于建立声纹基准
EMA = 0.15                   # 声纹基准滑动更新系数
REJECT_STREAK_RESET = 2      # 连续 N 段判定非主播则重置声纹基准


def asr_model_available() -> bool:
    """检查识别 / VAD / 声纹模型文件是否齐全。"""
    if sherpa_onnx is None:
        return False
    return (
        (ASR_MODEL_DIR / "model.int8.onnx").exists()
        and (ASR_MODEL_DIR / "tokens.txt").exists()
        and VAD_MODEL_FILE.exists()
    )


model_available = asr_model_available  # 兼容旧名


def _load_recognizer():
    """构造 SenseVoice 离线识别器；失败返回 None。"""
    if sherpa_onnx is None or not (ASR_MODEL_DIR / "model.int8.onnx").exists():
        return None
    try:
        return sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(ASR_MODEL_DIR / "model.int8.onnx"),
            tokens=str(ASR_MODEL_DIR / "tokens.txt"),
            num_threads=min(4, os.cpu_count() or 2),
            use_itn=True,
        )
    except Exception:
        return None


def _load_vad():
    """构造 Silero VAD；失败返回 None。"""
    if sherpa_onnx is None or not VAD_MODEL_FILE.exists():
        return None
    try:
        cfg = sherpa_onnx.VadModelConfig()
        cfg.silero_vad.model = str(VAD_MODEL_FILE)
        cfg.silero_vad.min_speech_duration = 0.25
        cfg.silero_vad.min_silence_duration = MIN_SILENCE_SECONDS
        cfg.silero_vad.max_speech_duration = MAX_SPEECH_SECONDS
        cfg.sample_rate = SAMPLE_RATE
        return sherpa_onnx.VadModel.create(cfg)
    except Exception:
        return None


def _load_speaker():
    """构造声纹提取器；失败返回 None。"""
    if sherpa_onnx is None or not SV_MODEL_FILE.exists():
        return None
    try:
        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(SV_MODEL_FILE), num_threads=1, provider="cpu")
        return sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
    except Exception:
        return None


def _decode(recognizer, audio: np.ndarray) -> str:
    """离线识别一段音频，返回带标点文本；失败返回空串。"""
    try:
        stream = recognizer.create_stream()
        stream.accept_waveform(SAMPLE_RATE, audio)
        recognizer.decode_stream(stream)
        return (stream.result.text or "").strip()
    except Exception:
        return ""


# ---------- Hex 引擎（Qwen3-ASR，准确率更高） ----------
HEX_ROOT = Path.home() / "AppData" / "Roaming" / "hex"
HEX_DEFAULT_MODEL = "custom-f081b2d5e23bd669"


def find_hex_cli() -> str:
    """定位 Hex CLI：优先最新版本目录，其次 PATH 上的 hex。"""
    try:
        versions = sorted((HEX_ROOT / "versions").glob("*/hex.com"))
        if versions:
            return str(versions[-1])
    except OSError:
        pass
    return "hex"


def hex_engine_available() -> bool:
    try:
        return any((HEX_ROOT / "versions").glob("*/hex.com"))
    except OSError:
        return False


def hex_app_running() -> bool:
    """检查 Hex 桌面应用是否正在运行（未运行时 CLI 每次都要冷启动模型，极慢）。"""
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq hex.exe"],
                           capture_output=True, timeout=10)
        return "hex.exe" in r.stdout.decode("utf-8", "replace").lower()
    except Exception:
        return False


def ensure_hex_running(wait_seconds: int = 40) -> bool:
    """确保 Hex 应用在运行；未运行则静默拉起并等待就绪。"""
    if not hex_engine_available():
        return False
    if hex_app_running():
        return True
    try:
        subprocess.Popen([find_hex_cli(), "start"],
                         creationflags=0x08000000 if sys.platform == "win32" else 0)
    except Exception:
        return False
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        time.sleep(2)
        if hex_app_running():
            time.sleep(3)  # 再给模型加载留一点时间
            return True
    return False


def hex_model_id() -> str:
    """模型 id 可在 data/hex_model.txt 覆盖（首行），默认已导入的 Qwen3-ASR。"""
    from .utils import DATA_DIR
    try:
        text = (DATA_DIR / "hex_model.txt").read_text(encoding="utf-8")
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                return line
    except Exception:
        pass
    return HEX_DEFAULT_MODEL


def _hex_decode(wav_path: Path, model_id: str) -> str:
    """调用 Hex CLI 转写一个 wav，返回文本；失败返回空串。"""
    import json as _json
    try:
        r = subprocess.run(
            [find_hex_cli(), "transcribe", str(wav_path), "--model", model_id,
             "--language", "zh", "--json"],
            capture_output=True, timeout=120,
            creationflags=0x08000000 if sys.platform == "win32" else 0)
        reply = _json.loads(r.stdout.decode("utf-8", "replace"))
        return (reply.get("text") or "").strip()
    except Exception:
        return ""


# ---------- 错词热替换 ----------
def _load_replacements() -> dict[str, str]:
    """读取 data/replace.txt（每行 `错词=正词`），构建替换表。"""
    from .utils import DATA_DIR
    mapping: dict[str, str] = {}
    path = DATA_DIR / "replace.txt"
    if not path.exists():
        try:
            path.write_text(
                "# 错词纠正表：每行一条，格式：错词=正词\n"
                "# 转写结果中的「错词」会自动替换为「正词」，保存后重启录制生效。\n"
                "# 例如：\n# 耐燥=耐造\n",
                encoding="utf-8",
            )
        except Exception:
            pass
        return mapping
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                wrong, right = line.split("=", 1)
                wrong, right = wrong.strip(), right.strip()
                if wrong and right:
                    mapping[wrong] = right
    except Exception:
        pass
    return mapping


def _apply_replacements(text: str, mapping: dict[str, str]) -> str:
    if not text or not mapping:
        return text
    for wrong, right in mapping.items():
        if wrong in text:
            text = text.replace(wrong, right)
    return text


# ---------- VAD 按句切分 ----------
class VadSegmenter:
    """持续喂入音频，静音后按句产出语音段；长句在能量最低处切分。"""

    def __init__(self, vad) -> None:
        self.vad = vad
        self.window = vad.window_size()
        self.min_speech = vad.min_speech_duration_samples()
        self.min_silence = vad.min_silence_duration_samples()
        self.max_speech = int(MAX_SPEECH_SECONDS * SAMPLE_RATE)
        self._buf = []          # 当前语音段的窗口列表
        self._samples = 0       # 缓冲样本数
        self._silence = 0       # 连续静音样本数
        self._in_speech = False
        self._start_idx = 0     # 当前语音段起始（绝对样本位置）
        self._carry = np.empty(0, dtype=np.float32)   # 不足一个窗口的尾部样本
        self._consumed = 0      # 已处理的累计样本数

    def feed(self, audio: np.ndarray):
        """喂入任意长度音频，产出已结束的语音段 [(start_sec, samples), ...]。"""
        if self._carry.size:
            audio = np.concatenate([self._carry, audio])
        self._carry = np.empty(0, dtype=np.float32)
        out = []
        for i in range(0, len(audio) - self.window + 1, self.window):
            w = audio[i:i + self.window]
            if self.vad.is_speech(w):
                if not self._in_speech:
                    self._in_speech = True
                    self._start_idx = self._consumed + i
                    self._buf, self._silence, self._samples = [], 0, 0
                self._buf.append(w)
                self._samples += self.window
                self._silence = 0
                if self._samples >= self.max_speech:
                    seg, rest = self._split_at_quiet(np.concatenate(self._buf))
                    out.append((self._start_idx / SAMPLE_RATE, seg))
                    if rest is not None:
                        self._buf, self._samples = [rest], len(rest)
                        self._silence = 0
                    else:
                        self._buf, self._samples, self._in_speech = [], 0, False
            elif self._in_speech:
                self._buf.append(w)
                self._samples += self.window
                self._silence += self.window
                if self._silence >= self.min_silence:
                    merged = np.concatenate(self._buf)
                    keep = merged[:len(merged) - self.min_silence]
                    if len(keep) >= self.min_speech:
                        out.append((self._start_idx / SAMPLE_RATE, keep))
                    self._buf, self._samples, self._silence, self._in_speech = [], 0, 0, False
        used = ((len(audio) - self.window) // self.window + 1) * self.window if len(audio) >= self.window else 0
        self._carry = audio[used:]
        self._consumed += used
        return out

    def pending(self):
        """当前进行中的语音段（样本数组），没有则返回 None。"""
        if not self._in_speech or self._samples <= 0:
            return None
        return np.concatenate(self._buf)

    def flush(self):
        """流结束时取出未关闭的语音段。"""
        if not self._in_speech or self._samples < self.min_speech:
            return []
        merged = np.concatenate(self._buf)
        self._buf, self._samples, self._in_speech = [], 0, False
        return [(self._start_idx / SAMPLE_RATE, merged)]

    def _split_at_quiet(self, audio: np.ndarray):
        """在末尾 3 秒内找能量最低的 0.3 秒处切分：返回 (切出段, 剩余段或 None)。"""
        back = min(len(audio), int(3.0 * SAMPLE_RATE))
        win = int(0.3 * SAMPLE_RATE)
        tail = audio[len(audio) - back:]
        if back > win * 2:
            rms = np.array([np.sqrt(np.mean(tail[j:j + win] ** 2))
                            for j in range(0, back - win + 1, win // 4)])
            cut_rel = int(np.argmin(rms)) * (win // 4) + win
            cut = len(audio) - back + cut_rel
            seg, rest = audio[:cut], audio[cut:]
            if len(rest) >= self.min_speech:
                return seg, rest
        return audio, None


# ---------- 主播声纹过滤 ----------
class HostFilter:
    """以滑动质心锁定主播音色；引导期（前 BOOTSTRAP_SPEECH 秒语音）全收。

    质心只用 >=1 秒的语音段建立（短句声纹噪声大）；连续 3 段被判定为
    非主播时自动重置质心重新引导，避免首句噪声导致永久误杀。
    """

    def __init__(self, speaker) -> None:
        self.speaker = speaker
        self.centroid = None
        self.speech_seen = 0.0
        self._reject_streak = 0

    def is_host(self, utt: np.ndarray) -> bool:
        """返回 True 表示判定为主播语音。声纹不可用时始终返回 True。"""
        if self.speaker is None:
            return True
        try:
            st = self.speaker.create_stream()
            st.accept_waveform(SAMPLE_RATE, utt)
            emb = np.array(self.speaker.compute(st))
        except Exception:
            return True
        duration = len(utt) / SAMPLE_RATE
        if self.centroid is None or self.speech_seen < BOOTSTRAP_SPEECH:
            if duration >= 1.0:
                self.speech_seen += duration
                if self.centroid is None:
                    self.centroid = emb.copy()
                else:
                    self.centroid = self.centroid * 0.7 + emb * 0.3
            return True
        norm = np.linalg.norm(self.centroid) * np.linalg.norm(emb)
        sim = float(np.dot(self.centroid, emb) / norm) if norm else 0.0
        if sim >= HOST_THRESHOLD:
            self._reject_streak = 0
            if sim >= HOST_COMMIT:
                # 相似度足够高才吸收进基准，避免边缘样本污染
                self.centroid = self.centroid * (1 - EMA) + emb * EMA
                self.centroid /= np.linalg.norm(self.centroid)
            return True
        self._reject_streak += 1
        if self._reject_streak >= REJECT_STREAK_RESET:
            # 基准疑似失真（开头引导被音乐/他人占据等），重新引导
            self.centroid = None
            self.speech_seen = 0.0
            self._reject_streak = 0
        return False


# ---------- Transcriber ----------
class Transcriber:
    """单主播实时转写：VAD 按句切分 + 主播声纹过滤 + SenseVoice 识别。"""

    def __init__(self, url: str, headers: dict, on_text,
                 sample_rate: int = SAMPLE_RATE, engine: str = "local") -> None:
        self.url = url
        self.headers = headers or {}
        self.on_text = on_text
        self.sample_rate = sample_rate
        self.engine = "hex" if engine == "hex" else "local"
        self._stop = threading.Event()
        self._decode_q = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        # Hex 解码队列立即放行结束标记，避免切换引擎时旧任务滞留
        if self._decode_q is not None:
            try:
                self._decode_q.put_nowait(None)
            except Exception:
                pass

    def is_running(self) -> bool:
        return self._thread.is_alive()

    def _run(self) -> None:
        import queue as _queue

        if self.engine == "hex":
            recognizer = None
            if not hex_engine_available():
                self._emit("", "Hex 未安装（需安装 Hex 并导入转写模型），无法转写")
                return
            model_id = hex_model_id()
            self._emit("", "正在启动 Hex…")
            if not ensure_hex_running():
                self._emit("", "Hex 未能启动，无法转写（可手动打开 Hex 后重试）")
                return
            status = "开始转写（Hex 引擎·锁定主播人声）"
        else:
            model_id = ""
            recognizer = _load_recognizer()
            if recognizer is None:
                self._emit("", "模型不可用，无法转写")
                return
            status = "开始转写（锁定主播人声）"
        vad = _load_vad()
        if vad is None:
            self._emit("", "VAD 模型不可用，无法转写")
            return
        speaker = _load_speaker()
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            self._emit("", "未找到 ffmpeg，无法转写")
            return
        self._emit("", status)

        # ffmpeg 参数：-vn 丢弃视频，输出 16kHz 单声道 s16le 原始 PCM
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error",
            "-headers", self._header_string(),
            "-i", self.url,
            "-vn", "-acodec", "pcm_s16le", "-ar", str(SAMPLE_RATE),
            "-ac", "1", "-f", "s16le", "-",
        ]
        try:
            creationflags = 0x08000000 if sys.platform == "win32" else 0
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=creationflags, bufsize=0,
            )
        except Exception as exc:
            self._emit("", f"启动 ffmpeg 失败：{exc}")
            return

        segmenter = VadSegmenter(vad)
        host = HostFilter(speaker)
        replaces = _load_replacements()
        pending = b""
        last_interim = 0.0
        last_interim_len = 0

        # Hex 引擎：解码走独立队列（CLI 调用约 1 秒/句，不能阻塞拉流读取）
        self._decode_q = _queue.Queue()
        decode_q = self._decode_q
        decode_thread = None
        if self.engine == "hex":
            decode_thread = threading.Thread(
                target=self._hex_worker, args=(decode_q, replaces, model_id),
                daemon=True)
            decode_thread.start()

        try:
            while not self._stop.is_set():
                raw = proc.stdout.read(6400)  # 200ms @16k s16le 单声道
                if not raw:
                    break
                pending += raw
                n = len(pending) - len(pending) % 2  # 对齐 int16
                if n <= 0:
                    continue
                samples = np.frombuffer(pending[:n], dtype=np.int16).astype(np.float32) / 32768.0
                pending = pending[n:]
                for _, utt in segmenter.feed(samples):
                    self._dispatch_utterance(decode_q, recognizer, host, utt, replaces)
                # 边说边出草稿：仅本地引擎（Hex 为逐句批量解码）
                if recognizer is None:
                    continue
                draft = segmenter.pending()
                now = time.monotonic()
                if draft is not None and now - last_interim >= INTERIM_INTERVAL \
                        and len(draft) - last_interim_len >= int(1.2 * SAMPLE_RATE):
                    text = _apply_replacements(_decode(recognizer, draft), replaces)
                    if text:
                        self._emit(text, "interim")
                    last_interim = now
                    last_interim_len = len(draft)
            for _, utt in segmenter.flush():
                self._dispatch_utterance(decode_q, recognizer, host, utt, replaces)
        finally:
            if decode_q is not None:
                try:
                    decode_q.put_nowait(None)  # 通知解码线程收尾
                    decode_thread.join(timeout=30)
                except Exception:
                    pass
            try:
                proc.stdout.close()
            except Exception:
                pass
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            self._emit("", "转写结束")

    def _dispatch_utterance(self, decode_q, recognizer, host, utt: np.ndarray,
                            replaces: dict[str, str]) -> None:
        """一句话结束：声纹判定通过后送解码；未通过则清掉草稿。"""
        if not host.is_host(utt):
            self._emit("", "drop")
            return
        if recognizer is None:  # Hex 引擎：入队解码
            decode_q.put(utt)
        else:
            text = _apply_replacements(_decode(recognizer, utt), replaces)
            if text:
                self._emit(text, "final")

    def _hex_worker(self, decode_q, replaces: dict[str, str], model_id: str) -> None:
        """Hex 引擎解码线程：逐句写 wav → 调 CLI → 推送文本。"""
        import uuid
        from .utils import DATA_DIR
        tmp_dir = DATA_DIR / "hex_tmp"
        try:
            tmp_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        prefix = uuid.uuid4().hex[:8]  # 多房间/重启实例间防文件名冲突
        n = 0
        empty_streak = 0
        while True:
            item = decode_q.get()
            if item is None:
                break
            n += 1
            wav = tmp_dir / f"{prefix}_{n:04d}.wav"
            try:
                with wave.open(str(wav), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(SAMPLE_RATE)
                    w.writeframes((np.clip(item, -1, 1) * 32767).astype(np.int16).tobytes())
                self._emit("", "识别中…")
                text = _apply_replacements(_hex_decode(wav, model_id), replaces)
                if text:
                    empty_streak = 0
                    self._emit(text, "final")
                else:
                    empty_streak += 1
                    if empty_streak == 5:
                        self._emit("", "Hex 持续无结果：请确认 Hex 里已导入转写模型")
            except Exception:
                pass
            finally:
                try:
                    wav.unlink(missing_ok=True)
                except Exception:
                    pass

    def _header_string(self) -> str:
        parts = [f"{k}: {v}" for k, v in self.headers.items() if k and v]
        return "".join(p + "\r\n" for p in parts)

    def _emit(self, text: str, state: str) -> None:
        try:
            self.on_text(text, state)
        except Exception:
            pass


# ---------- 自检 ----------
def _self_test() -> None:
    """命令行自检：对给定 wav 跑一遍完整流水线（VAD + 声纹 + 识别）。"""
    import wave
    paths = sys.argv[1:]
    if not paths:
        print("usage: python transcribe.py a.wav [b.wav ...]")
        return
    rec = _load_recognizer()
    vad = _load_vad()
    if rec is None or vad is None:
        print("NO_ASR_MODEL")
        return
    speaker = _load_speaker()
    host = HostFilter(speaker)
    seg = VadSegmenter(vad)
    for path in paths:
        with wave.open(path, "rb") as w:
            sr = w.getframerate()
            data = np.frombuffer(w.readframes(w.getnframes()),
                                 dtype=np.int16).astype(np.float32) / 32768.0
        if sr != SAMPLE_RATE:
            print(f"SKIP {path} (sample rate {sr})")
            continue
        print(f"--- {path}")
        for start, utt in seg.feed(data):
            dur = len(utt) / SAMPLE_RATE
            if host.is_host(utt):
                print(f"[{start:6.1f}s {dur:4.1f}s KEEP] {_decode(rec, utt)}")
            else:
                print(f"[{start:6.1f}s {dur:4.1f}s DROP]")
        for start, utt in seg.flush():
            if host.is_host(utt):
                print(f"[{start:6.1f}s {len(utt)/SAMPLE_RATE:4.1f}s KEEP] {_decode(rec, utt)}")


if __name__ == "__main__":
    _self_test()
