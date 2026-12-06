"""抖音直播：直播间页面 / 用户主页 / APP 分享链接解析。"""

import json
import re

from .base import BasePlatform, LiveUser, map_quality

QUALITY_MAP = {
    "FULL_HD1": "蓝光",
    "HD1": "超清",
    "SD2": "高清",
    "SD1": "标清",
}


class Douyin(BasePlatform):
    platform = "douyin"
    referer = "https://live.douyin.com/"

    def fetch(self, user: dict) -> tuple[LiveUser | None, str]:
        rid = (user.get("web_rid") or "").strip()
        if rid:
            live_user, err = self.fetch_room(rid)
            if live_user:
                live_user.sec_uid = live_user.sec_uid or user.get("sec_uid", "")
            return live_user, err
        sec_uid = (user.get("sec_uid") or "").strip()
        if sec_uid:
            return self.fetch_homepage(sec_uid)
        return None, "缺少直播间信息"

    def fetch_by_url(self, url: str) -> tuple[LiveUser | None, str]:
        url = url.strip()
        if "v.douyin.com" in url:
            return self._from_share(url)
        match = re.search(r"douyin\.com/user/([^/?#]+)", url)
        if match:
            return self.fetch_homepage(match.group(1))
        match = re.search(r"live\.douyin\.com/(\w+)", url)
        if match:
            return self.fetch_room(match.group(1))
        return None, "无法识别的抖音链接"

    # ---------- 直播间 ----------
    def fetch_room(self, room_id: str) -> tuple[LiveUser | None, str]:
        room_id = str(room_id).strip()
        if not room_id:
            return None, "直播间号为空"
        try:
            resp = self.get(f"https://live.douyin.com/{room_id}",
                            headers={"Referer": "https://www.douyin.com/"})
            if resp.status_code != 200:
                return None, f"直播间请求失败 HTTP {resp.status_code}"
            return self._parse_room_html(resp.text, room_id)
        except Exception as exc:
            return None, f"请求直播间异常：{exc}"

    def _parse_room_html(self, html: str, room_id: str) -> tuple[LiveUser | None, str]:
        room = self._extract_room_info(html)
        if not room:
            return None, "未获取到直播信息（可能触发验证或链接无效）"
        # 新版页面把直播间数据放在 roomInfo.room 下
        nested = room.get("room")
        if isinstance(nested, dict) and nested:
            room = nested
        if "status" not in room:
            # 页面没有直播状态，且没有房间号，通常是链接无效或房间不存在
            if not room.get("roomId") and not room.get("title"):
                return None, "直播间不存在或链接无效"
            room = dict(room)
            room["status"] = 4
        return self._build_user(room, room_id), ""

    @staticmethod
    def _room_candidates(text: str):
        from ..utils import loads_loose, slice_balanced

        for match in re.finditer(r'"roomInfo"\s*:\s*', text):
            start = text.find("{", match.end())
            if start < 0 or start - match.end() > 20:
                continue
            snippet = slice_balanced(text, start)
            if not snippet:
                continue
            data = loads_loose(snippet)
            if isinstance(data, dict) and data:
                yield data

    def _extract_room_info(self, html: str) -> dict | None:
        """提取 roomInfo，跳过页面中的空占位对象。"""
        candidates = list(self._room_candidates(html))
        # 抖音会把整段 JSON 放进 JS 字符串里，需反转义后再找
        unescaped = html.replace('\\"', '"').replace("\\\\", "\\")
        if unescaped != html:
            candidates.extend(self._room_candidates(unescaped))

        def score(item: dict) -> int:
            value = 0
            nested = item.get("room")
            if isinstance(nested, dict) and nested:
                value += 5
                if "status" in nested:
                    value += 4
                if nested.get("stream_url"):
                    value += 3
            if "status" in item:
                value += 4
            if item.get("stream_url"):
                value += 3
            if item.get("anchor") or item.get("owner"):
                value += 2
            if item.get("roomId") or item.get("title"):
                value += 1
            return value

        if not candidates:
            return None
        best = max(candidates, key=score)
        return best if score(best) > 0 else None

    def _build_user(self, room: dict, room_id: str) -> LiveUser:
        owner = room.get("owner") or room.get("anchor") or {}
        live_user = LiveUser(platform=self.platform)
        live_user.web_rid = str(room.get("web_rid") or owner.get("web_rid") or room_id)
        live_user.nickname = owner.get("nickname") or ""
        live_user.user_id = str(owner.get("id_str") or owner.get("id") or live_user.web_rid)
        live_user.sec_uid = owner.get("sec_uid") or ""
        avatar = (owner.get("avatar_thumb") or {}).get("url_list") or [""]
        live_user.avatar_url = avatar[0] if avatar else ""
        live_user.room_title = room.get("title") or ""
        live_user.is_live = int(room.get("status") or 0) == 2
        if live_user.is_live:
            flv = (room.get("stream_url") or {}).get("flv_pull_url") or {}
            if isinstance(flv, dict):
                live_user.flv_pull_url = map_quality(flv, QUALITY_MAP)
        return live_user

    # ---------- 用户主页 ----------
    def fetch_homepage(self, sec_uid: str) -> tuple[LiveUser | None, str]:
        sec_uid = sec_uid.strip()
        try:
            resp = self.get(f"https://www.douyin.com/user/{sec_uid}",
                            headers={"Referer": "https://www.douyin.com/"})
            if resp.status_code != 200:
                return None, f"主页请求失败 HTTP {resp.status_code}"
            text = resp.text
            match = re.search(r'"web_rid"\s*:\s*"(\d+)"', text)
            if not match:
                match = re.search(r'live\.douyin\.com/(\d{4,})', text)
            if match:
                live_user, err = self.fetch_room(match.group(1))
                if live_user:
                    live_user.sec_uid = sec_uid
                return live_user, err
            return None, "未在主页中找到直播间，请直接粘贴直播间链接"
        except Exception as exc:
            return None, f"请求主页异常：{exc}"

    # ---------- 分享链接 ----------
    def _from_share(self, url: str) -> tuple[LiveUser | None, str]:
        try:
            resp = self.get(url, allow_redirects=False, timeout=(5, 5))
            location = resp.headers.get("Location", "")
            if not location:
                resp = self.get(url, allow_redirects=True, timeout=(5, 5))
                location = resp.url
        except Exception as exc:
            return None, f"分享链接解析失败：{exc}"

        room_match = re.search(r"reflow/(\d+)", location)
        sec_match = re.search(r"sec_user_id=([^&]+)", location)
        if room_match and sec_match:
            live_user, err = self._from_reflow(room_match.group(1), sec_match.group(1))
            if live_user:
                return live_user, err
        fallback = re.search(r"live\.douyin\.com/(\w+)", location)
        if fallback:
            return self.fetch_room(fallback.group(1))
        return None, "分享链接未解析出直播间"

    def _from_reflow(self, room_id: str, sec_user_id: str) -> tuple[LiveUser | None, str]:
        params = {
            "verifyFp": "",
            "type_id": "0",
            "live_id": "1",
            "room_id": room_id,
            "sec_user_id": sec_user_id,
            "version_code": "99.99.99",
            "app_id": "1128",
            "msToken": "",
        }
        try:
            resp = self.session.get(
                "https://webcast.amemv.com/webcast/room/reflow/info/",
                params=params,
                headers=self.headers({"Referer": "https://live.douyin.com/"}),
                timeout=(6, 6),
            )
            if resp.status_code != 200:
                return None, f"分享接口 HTTP {resp.status_code}"
            payload = resp.json()
            room = ((payload or {}).get("data") or {}).get("room") or {}
            if not isinstance(room, dict) or not room:
                return None, "分享接口未返回直播间"
            if "web_rid" not in room and "owner" in room:
                room["web_rid"] = (room["owner"] or {}).get("web_rid", "")
            live_user = self._build_user(room, room_id)
            if not live_user.web_rid:
                live_user.web_rid = room_id
            return live_user, ""
        except json.JSONDecodeError:
            return None, "分享接口返回格式异常"
        except Exception as exc:
            return None, f"分享接口异常：{exc}"
