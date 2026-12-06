"""虎牙直播：直播间页面解析（TT_ROOM_DATA / hyPlayerConfig）。"""

import html as html_lib
import re

from .base import BasePlatform, LiveUser

QUALITY_LABELS = ["蓝光", "超清", "高清", "标清"]


class Huya(BasePlatform):
    platform = "huya"
    referer = "https://www.huya.com/"

    def fetch(self, user: dict) -> tuple[LiveUser | None, str]:
        room_id = (user.get("web_rid") or "").strip()
        if not room_id:
            return None, "缺少虎牙房间号"
        return self.fetch_room(room_id)

    def fetch_by_url(self, url: str) -> tuple[LiveUser | None, str]:
        match = re.search(r"huya\.com/([^/?#]+)", url)
        if match:
            room_id = match.group(1)
            if room_id in ("", "index", "live"):
                return None, "请在链接中带上房间号"
            return self.fetch_room(room_id)
        return None, "无法识别的虎牙链接"

    def fetch_room(self, room_id: str) -> tuple[LiveUser | None, str]:
        room_id = str(room_id).strip()
        try:
            resp = self.get(f"https://www.huya.com/{room_id}")
            if resp.status_code != 200:
                return None, f"直播间请求失败 HTTP {resp.status_code}"
            return self._parse_page(resp.text, room_id)
        except Exception as exc:
            return None, f"请求直播间异常：{exc}"

    def _parse_page(self, page: str, room_id: str) -> tuple[LiveUser | None, str]:
        from ..utils import embedded_json

        room_data = embedded_json(page, ["TT_ROOM_DATA"])
        if not isinstance(room_data, dict):
            room_data = {}

        state = str(room_data.get("state") or "").upper()
        live_status = room_data.get("liveStatus")
        is_live = state == "ON" or live_status == 1

        profile = room_data.get("profileInfo") or {}
        room_info = room_data.get("roomInfo") or {}
        nickname = profile.get("nick") or ""
        avatar = profile.get("avatar") or ""
        title = room_info.get("name") or room_data.get("title") or ""

        if not nickname:
            match = re.search(r'"sNick"\s*:\s*"([^"]+)"', page) or \
                re.search(r'"nick"\s*:\s*"([^"]+)"', page)
            nickname = match.group(1) if match else ""
        if not avatar:
            match = re.search(r'"sAvatar"\s*:\s*"([^"]+)"', page) or \
                re.search(r'"avatar"\s*:\s*"([^"]+)"', page)
            avatar = match.group(1).replace("\\/", "/") if match else ""
        if not title:
            match = re.search(r'"sRoomName"\s*:\s*"([^"]+)"', page) or \
                re.search(r"<title>([^<]+)</title>", page)
            title = match.group(1).strip() if match else ""

        if not nickname and not room_data:
            return None, "未获取到虎牙直播数据"

        live_user = LiveUser(platform=self.platform)
        live_user.web_rid = room_id
        live_user.user_id = room_id
        live_user.nickname = nickname or room_id
        live_user.avatar_url = avatar
        live_user.room_title = title
        live_user.is_live = is_live
        if is_live:
            live_user.flv_pull_url = self._parse_streams(page)
        return live_user, ""

    def _parse_streams(self, page: str) -> dict:
        from ..utils import embedded_json, slice_balanced, loads_loose

        config = embedded_json(page, ["hyPlayerConfig", "playerConfig"])
        if not isinstance(config, dict):
            # 页面为 JS 对象字面量（键未加引号，如 html5: 1），
            # 整体解析会失败，改为直接截取 stream: 后面的纯 JSON
            import re as _re
            match = _re.search(r"stream:\s*\{", page)
            if match:
                snippet = slice_balanced(page, match.end() - 1)
                if snippet:
                    config = loads_loose(snippet)
        if not isinstance(config, dict):
            return {}
        streams = {}
        infos = []
        for item in config.get("data") or []:
            if isinstance(item, dict):
                infos.extend(item.get("gameStreamInfoList") or [])
        for index, info in enumerate(infos):
            base_url = info.get("sFlvUrl") or ""
            stream_name = info.get("sStreamName") or ""
            suffix = info.get("sFlvUrlSuffix") or "flv"
            anti_code = html_lib.unescape(info.get("sFlvAntiCode") or "")
            if not base_url or not stream_name:
                continue
            url = f"{base_url.rstrip('/')}/{stream_name}.{suffix}"
            if anti_code:
                url = f"{url}?{anti_code}"
            label = QUALITY_LABELS[index] if index < len(QUALITY_LABELS) else f"线路{index + 1}"
            streams.setdefault(label, url)
        return streams
