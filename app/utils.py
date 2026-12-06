"""通用工具函数：路径、JSON 提取、文件名、时间格式化等。"""

import json
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path


if getattr(sys, "frozen", False):
    # 打包后以 exe 所在目录作为程序目录，避免写入临时解压目录
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = APP_DIR / "data"
CONFIG_FILE = DATA_DIR / "config.yml"
DB_FILE = DATA_DIR / "records.db"

_FFMPEG_LOCK = threading.Lock()
_FFMPEG_PATH = None


def ensure_dirs() -> None:
    """确保数据目录存在。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def safe_filename(name: str, default: str = "live") -> str:
    """去掉文件名中的非法字符，保留中英文数字。"""
    if not name:
        return default
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", name).strip(" .")
    name = re.sub(r"\s+", " ", name)
    return name[:80] or default


def human_size(size: int) -> str:
    if size <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def human_duration(seconds: int) -> str:
    seconds = int(max(0, seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def slice_balanced(text: str, start_index: int) -> str | None:
    """从 start_index 处的 { 或 [ 开始，截取括号平衡的片段。

    以简单的括号计数实现，不做字符串转义处理；直播页面中的
    roomInfo / playList / hyPlayerConfig 内容不含花括号字符，足够可靠。
    """
    if start_index < 0 or start_index >= len(text):
        return None
    opener = text[start_index]
    if opener not in "{[":
        return None
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_string = False
    escaped = False
    for i in range(start_index, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return text[start_index:i + 1]
    return None


def loads_loose(raw: str):
    """尽最大努力解析页面里嵌的 JSON（处理转义、undefined 等）。"""
    candidates = [raw]
    candidates.append(raw.replace('\\"', '"').replace("\\/", "/"))
    fixed = []
    for item in candidates:
        fixed.append(item)
        fixed.append(item.replace(":undefined,", ":null,").replace(":undefined}", ":null}"))
        fixed.append(item.replace("undefined", "null"))
    for item in fixed:
        try:
            return json.loads(item)
        except Exception:
            continue
    return None


def embedded_json(text: str, markers: list[str], open_chars: str = "{["):
    """在文本中查找标记后的第一个 JSON 对象/数组并解析。"""
    for marker in markers:
        start = 0
        while True:
            idx = text.find(marker, start)
            if idx < 0:
                break
            pos = idx + len(marker)
            # 在标记之后寻找起始括号
            open_index = -1
            for i in range(pos, min(len(text), pos + 200)):
                if text[i] in open_chars:
                    open_index = i
                    break
                if text[i] in ";\n":
                    # 允许标记本身以括号结尾，例如 roomInfo":{
                    continue
            if open_index < 0 and pos > 0 and text[pos - 1] in open_chars:
                open_index = pos - 1
            if open_index >= 0:
                snippet = slice_balanced(text, open_index)
                if snippet:
                    data = loads_loose(snippet)
                    if data is not None:
                        return data
            start = idx + len(marker)
    return None


def escaped_embedded_json(text: str, marker: str):
    """处理页面中被整体转义过的 JSON（如抖音 roomInfo）。"""
    index = text.find(marker)
    if index < 0:
        return None
    tail = text[index:]
    cleaned = tail.replace('\\"', '"').replace("\\\\", "\\")
    start = cleaned.find("{")
    if start < 0:
        return None
    snippet = slice_balanced(cleaned, start)
    if not snippet:
        return None
    return loads_loose(snippet)


def extract_url(text: str) -> str:
    """从分享文案中提取第一条 http(s) 链接，没有链接时原样返回。"""
    text = (text or "").strip()
    match = re.search(r"https?://[^\s\u4e00-\u9fff\"'<>]+", text)
    return match.group(0) if match else text


def find_ffmpeg() -> str | None:
    """查找 ffmpeg：优先程序目录，其次 PATH。"""
    global _FFMPEG_PATH
    with _FFMPEG_LOCK:
        if _FFMPEG_PATH is not None:
            return _FFMPEG_PATH or None
        candidates = [
            APP_DIR / "ffmpeg.exe",
            APP_DIR / "bin" / "ffmpeg.exe",
        ]
        # 单文件打包时 ffmpeg 会被解压到临时目录
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            candidates.append(Path(meipass) / "bin" / "ffmpeg.exe")
        candidates.append(Path(sys.executable).parent / "ffmpeg.exe")
        for path in candidates:
            if path.exists():
                _FFMPEG_PATH = str(path)
                return _FFMPEG_PATH
        found = shutil.which("ffmpeg")
        _FFMPEG_PATH = found or ""
        return found


def remux_to_mp4(src: str, dst: str) -> bool:
    """用 ffmpeg 无损转封装 flv -> mp4。"""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False
    try:
        creationflags = 0x08000000 if sys.platform == "win32" else 0
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", src,
             "-c", "copy", "-movflags", "+faststart", dst],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
            timeout=600,
        )
        return proc.returncode == 0 and Path(dst).exists() and Path(dst).stat().st_size > 0
    except Exception:
        return False


def apply_rename_rule(rule: str, nickname: str, title: str) -> str:
    """按 $nickname/$date/$time/$title 生成文件名（不含扩展名）。"""
    name = rule or "$date_$time"
    name = name.replace("$nickname", safe_filename(nickname, "主播"))
    name = name.replace("$date", today_str())
    name = name.replace("$time", datetime.now().strftime("%H%M%S"))
    name = name.replace("$title", safe_filename(title or "直播", "直播"))
    return safe_filename(name, "live")


def mono_sleep(seconds: float, stop_event) -> None:
    """可被停止事件打断的睡眠。"""
    end = time.time() + max(0.0, seconds)
    while time.time() < end:
        if stop_event.is_set():
            return
        time.sleep(min(0.5, end - time.time()))
