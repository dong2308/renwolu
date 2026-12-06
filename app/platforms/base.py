"""直播平台抽象基类。"""

from dataclasses import dataclass, field

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")

QUALITY_ORDER = ["蓝光", "超清", "高清", "标清"]


@dataclass
class LiveUser:
    platform: str
    web_rid: str = ""
    sec_uid: str = ""
    unique_id: str = ""
    user_id: str = ""
    nickname: str = ""
    avatar_url: str = ""
    room_title: str = ""
    flv_pull_url: dict = field(default_factory=dict)
    is_live: bool = False

    def quality_list(self) -> list[str]:
        return list(self.flv_pull_url.keys())


class BasePlatform:
    platform = ""
    referer = ""

    def __init__(self, cookie: str = "", proxy: str = "") -> None:
        self.cookie = cookie or ""
        self.session = requests.Session()
        self.session.trust_env = False
        if proxy:
            self.session.proxies = {"http": proxy, "https": proxy}

    # ---------- HTTP ----------
    def headers(self, extra: dict | None = None) -> dict:
        headers = {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "sec-ch-ua": '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        }
        if self.referer:
            headers["Referer"] = self.referer
        if self.cookie:
            headers["Cookie"] = self.cookie
        if extra:
            headers.update(extra)
        return headers

    def get(self, url: str, headers: dict | None = None, timeout=(8, 8),
            allow_redirects: bool = True, **kwargs):
        return self.session.get(
            url, headers=self.headers(headers), timeout=timeout,
            allow_redirects=allow_redirects, **kwargs
        )

    def stream_headers(self) -> dict:
        return self.headers({"Accept": "*/*"})

    # ---------- 接口 ----------
    def fetch(self, user: dict) -> tuple[LiveUser | None, str]:
        """按已保存的主播资料刷新直播状态。"""
        raise NotImplementedError

    def fetch_by_url(self, url: str) -> tuple[LiveUser | None, str]:
        """按用户输入的链接解析主播资料。"""
        raise NotImplementedError

    def fetch_room(self, room_id: str) -> tuple[LiveUser | None, str]:
        raise NotImplementedError

    def fetch_homepage(self, sec_uid: str) -> tuple[LiveUser | None, str]:
        return None, "暂不支持主页链接"


def map_quality(urls: dict, mapping: dict[str, str]) -> dict:
    """把平台原始清晰度键映射为 蓝光/超清/高清/标清。"""
    result = {}
    for raw_key, name in mapping.items():
        if raw_key in urls and urls[raw_key]:
            result[name] = urls[raw_key]
    # 未识别的键原样保留，便于录制时兜底
    for key, value in urls.items():
        if key not in mapping and value and not key.startswith("_"):
            result.setdefault(key, value)
    return result


def pick_stream(url_map: dict, preferred: str) -> str | None:
    if not url_map:
        return None
    if preferred in url_map and url_map[preferred]:
        return url_map[preferred]
    for key in QUALITY_ORDER:
        if url_map.get(key):
            return url_map[key]
    for value in url_map.values():
        if value:
            return value
    return None
