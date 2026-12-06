"""配置管理：YAML 持久化，字段与原版保持一致。"""

from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml

from .utils import CONFIG_FILE, DATA_DIR, ensure_dirs


@dataclass
class BasicSetting:
    checkSpan: int = 20
    savePath: str = ""
    resolution: str = "蓝光"
    concurrencyTask: int = 5
    saveFileType: str = "mp4"
    renameRule: str = "$date_$time"
    closeType: int = 0
    contMonitor: bool = True
    transcribeOn: bool = False   # 实时转写总开关（在转写页切换）
    transcribeEngine: str = "local"  # 转写引擎：local=本地 SenseVoice / hex=Hex·Qwen3-ASR


@dataclass
class ReminderSetting:
    soundReminder: bool = True
    liveReminder: bool = True


@dataclass
class ProxySetting:
    enabled: bool = False
    proxyHost: str = ""
    proxyPort: int = 8080
    proxyType: str = "HTTPS"


@dataclass
class VideoSplit:
    videoSplitType: int = 1          # 0 不分段 1 按时间 2 按大小
    videoSplitTime: int = 10         # 分钟
    videoSplitFileSize: int = 100    # MB
    maxSplitCount: int = 10


@dataclass
class CookieSetting:
    douyin: str = ""
    kuaishou: str = ""
    huya: str = ""


@dataclass
class WindowPos:
    width: int = 1048
    height: int = 680
    isMaximized: bool = False


def _build(cls, data: Any):
    """按已知字段构造 dataclass，忽略多余键，缺失键用默认值。"""
    if not isinstance(data, dict):
        return cls()
    valid = {f.name for f in fields(cls)}
    kwargs = {k: v for k, v in data.items() if k in valid}
    try:
        return cls(**kwargs)
    except Exception:
        return cls()


class Config:
    def __init__(self) -> None:
        ensure_dirs()
        self.basic = BasicSetting()
        self.reminder = ReminderSetting()
        self.proxy = ProxySetting()
        self.video_split = VideoSplit()
        self.cookies = CookieSetting()
        self.window = WindowPos()
        self.load()

    def load(self) -> None:
        data: dict = {}
        try:
            if CONFIG_FILE.exists():
                with open(CONFIG_FILE, "r", encoding="utf-8") as fp:
                    loaded = yaml.safe_load(fp)
                    if isinstance(loaded, dict):
                        data = loaded
        except Exception:
            data = {}

        self.basic = _build(BasicSetting, data.get("basic"))
        self.reminder = _build(ReminderSetting, data.get("reminder"))
        self.proxy = _build(ProxySetting, data.get("proxy"))
        self.video_split = _build(VideoSplit, data.get("videoSplit"))
        self.cookies = _build(CookieSetting, data.get("cookies"))
        self.window = _build(WindowPos, data.get("window"))

        # 约束与默认值
        self.basic.checkSpan = max(15, int(self.basic.checkSpan or 20))
        self.basic.concurrencyTask = max(1, min(10, int(self.basic.concurrencyTask or 5)))
        if not self.basic.savePath:
            self.basic.savePath = str(DATA_DIR / "downloads")
        if self.basic.saveFileType not in ("mp4", "flv", "ts"):
            self.basic.saveFileType = "mp4"
        if self.basic.resolution not in ("蓝光", "超清", "高清", "标清"):
            self.basic.resolution = "蓝光"
        self.video_split.videoSplitType = int(self.video_split.videoSplitType or 0)
        self.video_split.videoSplitTime = max(1, int(self.video_split.videoSplitTime or 10))
        self.video_split.videoSplitFileSize = max(10, int(self.video_split.videoSplitFileSize or 100))
        self.video_split.maxSplitCount = max(1, int(self.video_split.maxSplitCount or 10))

        try:
            Path(self.basic.savePath).mkdir(parents=True, exist_ok=True)
        except Exception:
            self.basic.savePath = str(DATA_DIR / "downloads")
            Path(self.basic.savePath).mkdir(parents=True, exist_ok=True)

    def to_dict(self) -> dict:
        return {
            "basic": asdict(self.basic),
            "reminder": asdict(self.reminder),
            "proxy": asdict(self.proxy),
            "videoSplit": asdict(self.video_split),
            "cookies": asdict(self.cookies),
            "window": asdict(self.window),
        }

    def save(self) -> None:
        ensure_dirs()
        with open(CONFIG_FILE, "w", encoding="utf-8") as fp:
            yaml.safe_dump(self.to_dict(), fp, allow_unicode=True, sort_keys=False)

    def proxy_url(self) -> str:
        """返回 requests 可用的代理地址，未启用时返回空字符串。"""
        if not self.proxy.enabled or not self.proxy.proxyHost:
            return ""
        scheme = (self.proxy.proxyType or "HTTPS").lower()
        return f"{scheme}://{self.proxy.proxyHost}:{self.proxy.proxyPort}"
