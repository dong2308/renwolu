"""直播平台工厂与识别。"""

from .base import BasePlatform, LiveUser, pick_stream
from .douyin import Douyin
from .huya import Huya
from .kuaishou import KuaiShou

PLATFORMS: dict[str, type[BasePlatform]] = {
    "douyin": Douyin,
    "kuaishou": KuaiShou,
    "huya": Huya,
}

PLATFORM_NAMES = {
    "douyin": "抖音",
    "kuaishou": "快手",
    "huya": "虎牙",
}


def detect_platform(url: str) -> str | None:
    url = (url or "").strip().lower()
    if "douyin.com" in url:
        return "douyin"
    if "kuaishou.com" in url:
        return "kuaishou"
    if "huya.com" in url:
        return "huya"
    return None


def create_platform(platform: str, config) -> BasePlatform:
    cls = PLATFORMS.get(platform)
    if not cls:
        raise ValueError(f"未知平台：{platform}")
    cookie = getattr(config.cookies, platform, "") or ""
    return cls(cookie=cookie, proxy=config.proxy_url())


__all__ = [
    "BasePlatform", "LiveUser", "pick_stream", "PLATFORMS",
    "PLATFORM_NAMES", "detect_platform", "create_platform",
]
