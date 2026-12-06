"""快手直播：直播页 / 主页 API / 分享链接解析。"""

import re

from ..utils import loads_loose, slice_balanced
from .base import BasePlatform, LiveUser, map_quality

QUALITY_MAP = {
    "蓝光 4M": "蓝光",
    "超清": "超清",
    "高清": "高清",
    "标清": "标清",
}


class KuaiShou(BasePlatform):
    platform = "kuaishou"
    referer = "https://live.kuaishou.com/"

    def fetch(self, user: dict) -> tuple[LiveUser | None, str]:
        principal_id = (user.get("web_rid") or user.get("sec_uid") or "").strip()
        if not principal_id:
            return None, "缺少快手用户标识"
        return self.fetch_room(principal_id)

    def fetch_by_url(self, url: str) -> tuple[LiveUser | None, str]:
        url = url.strip()
        if "v.kuaishou.com" in url:
            try:
                resp = self.get(url, allow_redirects=True, timeout=(6, 6))
                url = resp.url
            except Exception as exc:
                return None, f"分享链接解析失败：{exc}"
        match = re.search(r"live\.kuaishou\.com/(?:u|profile)/([^/?#]+)", url)
        if match:
            return self.fetch_room(match.group(1))
        return None, "无法识别的快手链接"

    def fetch_room(self, principal_id: str) -> tuple[LiveUser | None, str]:
        principal_id = str(principal_id).strip()
        live_user, err = self._from_profile_api(principal_id)
        if live_user:
            return live_user, ""
        page_user, page_err = self._from_live_page(principal_id)
        if page_user:
            return page_user, ""
        return None, page_err or err or "未获取到快手直播信息"

    # ---------- 主页接口 ----------
    def _from_profile_api(self, principal_id: str) -> tuple[LiveUser | None, str]:
        params = {
            "count": "6",
            "pcursor": "",
            "principalId": principal_id,
            "hasMore": "true",
        }
        try:
            resp = self.get(
                "https://live.kuaishou.com/live_api/profile/public",
                params=params,
                headers={"Referer": f"https://live.kuaishou.com/profile/{principal_id}",
                         "Accept": "application/json, text/plain, */*"},
                timeout=(6, 6),
            )
            if resp.status_code != 200:
                return None, f"主页接口 HTTP {resp.status_code}"
            payload = resp.json() or {}
            live = ((payload.get("data") or {}).get("live")) or {}
            author = live.get("author") or {}
            if not author:
                return None, "未开播"
            return self._build_from_author(author, live.get("playUrls") or []), ""
        except Exception as exc:
            return None, f"主页接口异常：{exc}"

    # ---------- 直播页 ----------
    def _from_live_page(self, principal_id: str) -> tuple[LiveUser | None, str]:
        try:
            resp = self.get(f"https://live.kuaishou.com/u/{principal_id}",
                            headers={"Referer": "https://live.kuaishou.com/"})
            if resp.status_code != 200:
                return None, f"直播页 HTTP {resp.status_code}"
            html = resp.text
            index = html.find("playList")
            if index < 0:
                return None, "未在页面中找到直播数据"
            arr_index = html.find("[", index)
            if arr_index < 0:
                return None, "未在页面中找到直播数据"
            raw = slice_balanced(html, arr_index)
            if not raw:
                return None, "直播数据解析失败"
            items = loads_loose(raw)
            if not isinstance(items, list) or not items:
                return None, "直播数据为空"
            data = items[0] if isinstance(items[0], dict) else {}
            if "errorType" in data:
                title = ((data.get("errorType") or {}).get("title")) or "触发风控"
                return None, str(title)
            author = data.get("author") or {}
            if not author:
                return None, "未获取到主播信息"
            live_stream = data.get("liveStream") or {}
            play_urls = (live_stream.get("playUrls") or []) if isinstance(live_stream, dict) else []
            live_user = self._build_from_author(author, play_urls)
            live_user.is_live = bool(data.get("isLiving")) and bool(live_user.flv_pull_url)
            return live_user, ""
        except Exception as exc:
            return None, f"直播页异常：{exc}"

    def _build_from_author(self, author: dict, play_urls: list) -> LiveUser:
        live_user = LiveUser(platform=self.platform)
        live_user.web_rid = str(author.get("id") or "")
        live_user.sec_uid = str(author.get("id") or "")
        live_user.nickname = author.get("name") or ""
        live_user.user_id = str(author.get("originUserId") or live_user.web_rid)
        live_user.unique_id = str(author.get("originUserId") or "")
        live_user.avatar_url = author.get("avatar") or ""
        live_user.room_title = author.get("description") or ""
        if play_urls:
            try:
                representations = (play_urls[0].get("adaptationSet") or {}).get("representation") or []
            except Exception:
                representations = []
            raw_map = {}
            for item in representations:
                name = item.get("name") or ""
                url = item.get("url") or ""
                if name and url:
                    raw_map[name] = url
            live_user.flv_pull_url = map_quality(raw_map, QUALITY_MAP)
            live_user.is_live = bool(live_user.flv_pull_url)
        return live_user
