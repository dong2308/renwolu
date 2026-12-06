"""录制线程：监控开播、拉流下载、分段与收尾。"""

import threading
import time
from pathlib import Path

from PyQt5.QtCore import QThread, pyqtSignal

from .platforms import PLATFORM_NAMES, create_platform, pick_stream
from .transcribe import Transcriber
from .utils import (apply_rename_rule, find_ffmpeg, mono_sleep, now_str,
                    remux_to_mp4, safe_filename)


class ConcurrencyGate:
    """限制同时录制的任务数（与原版 concurrencyTask 一致）。"""

    def __init__(self, limit: int = 5) -> None:
        self.limit = max(1, int(limit))
        self.active = 0
        self._cond = threading.Condition()

    def set_limit(self, limit: int) -> None:
        with self._cond:
            self.limit = max(1, int(limit))
            self._cond.notify_all()

    def acquire(self, stop_event: threading.Event) -> bool:
        with self._cond:
            while self.active >= self.limit:
                if stop_event.is_set():
                    return False
                self._cond.wait(0.5)
            self.active += 1
            return True

    def release(self) -> None:
        with self._cond:
            self.active = max(0, self.active - 1)
            self._cond.notify_all()


class RecorderThread(QThread):
    item_update = pyqtSignal(int, dict)
    log_event = pyqtSignal(str, dict)
    open_live = pyqtSignal(int, str)
    transcribe_text = pyqtSignal(int, str, str)  # uid, text, state
    done = pyqtSignal(int)

    def __init__(self, user: dict, config, db, gate: ConcurrencyGate,
                 transcribe_enabled: threading.Event, parent=None) -> None:
        super().__init__(parent)
        self.user = dict(user)
        self.uid = int(user["id"])
        self.config = config
        self.db = db
        self.gate = gate
        self.transcribe_enabled = transcribe_enabled
        self.platform = create_platform(user["platform"], config)
        self._stop_event = threading.Event()
        self._recording = False
        self._current_url: str | None = None
        self._transcriber: Transcriber | None = None

    # ---------- 对外 ----------
    def stop(self) -> None:
        self._stop_event.set()

    def is_recording(self) -> bool:
        return self._recording

    def _status(self, text: str, state: str = "monitor") -> None:
        self.item_update.emit(self.uid, {"status": text, "state": state})

    # ---------- 主循环 ----------
    def run(self) -> None:
        fail_count = 0
        self._status("监控中...", "monitor")
        try:
            while not self._stop_event.is_set():
                info, err = self._safe_fetch()
                if info is None:
                    fail_count += 1
                    self._status(err or f"获取用户信息失败{fail_count}", "error")
                    if fail_count >= 3:
                        break
                    mono_sleep(self.config.basic.checkSpan, self._stop_event)
                    continue

                fail_count = 0
                self._apply_info(info)

                if info.is_live:
                    self.open_live.emit(self.uid, info.nickname)
                    self._status("等待录制位...", "monitor")
                    if not self.gate.acquire(self._stop_event):
                        break
                    try:
                        self._recording = True
                        self._record(info)
                    finally:
                        self._recording = False
                        self.gate.release()
                    if not self.config.basic.contMonitor or self._stop_event.is_set():
                        break
                    self._status("等待下次开播", "monitor")
                else:
                    self._status("未开播", "idle")

                mono_sleep(self.config.basic.checkSpan, self._stop_event)
        finally:
            self._recording = False
            self._stop_transcribe()
            self._status("已停止", "idle")
            self.done.emit(self.uid)

    def _safe_fetch(self):
        try:
            return self.platform.fetch(self.user)
        except Exception as exc:
            return None, f"获取失败：{exc}"

    def _apply_info(self, info) -> None:
        changed = {}
        for key in ("nickname", "avatar_url", "room_title", "web_rid",
                    "sec_uid", "unique_id"):
            value = getattr(info, key, "")
            if value and str(self.user.get(key) or "") != str(value):
                self.user[key] = value
                changed[key] = value
        if changed:
            try:
                self.db.update_user(self.uid, **changed)
            except Exception:
                pass
            payload = {"status": None}
            if "nickname" in changed:
                payload["nickname"] = changed["nickname"]
            if "avatar_url" in changed:
                payload["avatar_url"] = changed["avatar_url"]
            payload.pop("status", None)
            if payload:
                self.item_update.emit(self.uid, payload)

    # ---------- 录制 ----------
    def _record(self, info) -> None:
        segment = 0
        private_limit = max(1, int(self.config.video_split.maxSplitCount))
        while not self._stop_event.is_set():
            url = pick_stream(info.flv_pull_url, self.config.basic.resolution)
            if not url:
                self._status("未获取到可用流地址", "error")
                return

            segment += 1
            base_name = apply_rename_rule(
                self.config.basic.renameRule, self.user.get("nickname", ""),
                self.user.get("room_title", ""),
            )
            if segment > 1:
                base_name = f"{base_name}_{segment}"

            log_id = 0
            begin_time = now_str()
            try:
                log_id = self.db.create_log(
                    self.user["platform"], self.uid,
                    self.user.get("nickname", ""), self.user.get("user_id", ""),
                )
                self.log_event.emit("create", {
                    "id": log_id,
                    "platform": self.user["platform"],
                    "nickname": self.user.get("nickname", ""),
                    "userid": self.user.get("user_id", ""),
                    "begin_time": begin_time,
                    "filename": "",
                    "filesize": 0,
                    "duration": 0,
                    "status": 0,
                    "path": "",
                })
            except Exception:
                log_id = 0

            self._status("正在录制", "recording")
            self._current_url = url
            if self.transcribe_enabled.is_set():
                self._start_transcribe(url)
            ok, path, size, duration, split_hit = self._download_stream(
                url, base_name, log_id,
            )
            self._stop_transcribe()

            status = 1 if size > 0 else 2
            end_time = now_str()
            if log_id:
                try:
                    self.db.update_log(
                        log_id,
                        path=str(Path(path).parent) if path else "",
                        filename=Path(path).name if path else "",
                        filesize=size,
                        status=status,
                        end_time=end_time,
                        duration=duration,
                    )
                    self.log_event.emit("update", {
                        "id": log_id,
                        "platform": self.user["platform"],
                        "nickname": self.user.get("nickname", ""),
                        "userid": self.user.get("user_id", ""),
                        "path": str(Path(path).parent) if path else "",
                        "filename": Path(path).name if path else "",
                        "filesize": size,
                        "status": status,
                        "begin_time": begin_time,
                        "end_time": end_time,
                        "duration": duration,
                    })
                except Exception:
                    pass

            if self._stop_event.is_set():
                break
            if status == 2:
                self._status("录制失败（无数据）", "error")
                break
            if split_hit and self.config.video_split.videoSplitType != 0 \
                    and segment >= private_limit:
                break

            # 流结束后重新检查直播状态，继续下一段
            next_info, _ = self._safe_fetch()
            if not next_info or not next_info.is_live:
                break
            self._apply_info(next_info)
            info = next_info
            mono_sleep(1, self._stop_event)

        self._status("等待下次开播", "monitor")

    # ---------- 转写 ----------
    def ensure_transcribe(self) -> None:
        """转写开关打开时，为正在进行的录制补启转写（幂等）。"""
        if not self._recording or self._transcriber is not None:
            return
        if not self.transcribe_enabled.is_set() or not self._current_url:
            return
        self._start_transcribe(self._current_url)

    def pause_transcribe(self) -> None:
        """转写开关关闭时停止转写（录制继续）。"""
        self._stop_transcribe()

    def _start_transcribe(self, url: str) -> None:
        """对当前拉流地址启动实时转写（幂等）。"""
        if self._transcriber is not None:
            return
        headers = {}
        try:
            headers = self.platform.stream_headers()
        except Exception:
            pass

        def on_text(text: str, state: str) -> None:
            self.transcribe_text.emit(self.uid, text, state)

        engine = "local"
        try:
            engine = self.config.basic.transcribeEngine
        except Exception:
            pass
        self._transcriber = Transcriber(url, headers, on_text, engine=engine)
        self._transcriber.start()

    def _stop_transcribe(self) -> None:
        """停止并回收当前转写任务。"""
        transcriber, self._transcriber = self._transcriber, None
        if transcriber is None:
            return
        try:
            transcriber.stop()
        except Exception:
            pass

    def _need_split(self, elapsed: int, size: int) -> bool:
        split = self.config.video_split
        if split.videoSplitType == 1:
            return elapsed >= split.videoSplitTime * 60
        if split.videoSplitType == 2:
            return size >= split.videoSplitFileSize * 1024 * 1024
        return False

    def _download_stream(self, url: str, base_name: str, log_id: int):
        platform_dir = Path(self.config.basic.savePath) / PLATFORM_NAMES.get(
            self.user["platform"], self.user["platform"])
        platform_dir.mkdir(parents=True, exist_ok=True)
        base_name = safe_filename(base_name, "live")
        temp_path = platform_dir / f".{base_name}.part"

        size = 0
        start = time.time()
        split_hit = False
        response = None
        try:
            response = self.platform.session.get(
                url, headers=self.platform.stream_headers(), stream=True,
                timeout=(10, 30), allow_redirects=True,
            )
            if response.status_code != 200:
                self._status(f"拉流失败 HTTP {response.status_code}", "error")
                return False, "", 0, 0, False

            with open(temp_path, "wb") as fp:
                last_emit = 0.0
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if self._stop_event.is_set():
                        break
                    if not chunk:
                        continue
                    fp.write(chunk)
                    size += len(chunk)
                    now = time.time()
                    elapsed = int(now - start)
                    # 每秒向界面推送一次大小和已录时长
                    if log_id and now - last_emit >= 1:
                        last_emit = now
                        self.log_event.emit("progress", {
                            "id": log_id,
                            "filesize": size,
                            "duration": elapsed,
                        })
                    if self._need_split(elapsed, size):
                        split_hit = True
                        break
        except Exception as exc:
            self._status(f"拉流异常：{exc}", "error")
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass

        duration = int(time.time() - start)
        if size <= 0:
            try:
                temp_path.unlink(missing_ok=True)
            except Exception:
                pass
            return False, "", 0, duration, split_hit

        final_path = self._finalize(temp_path, platform_dir, base_name)
        try:
            final_size = Path(final_path).stat().st_size
        except Exception:
            final_size = size
        return True, str(final_path), final_size, duration, split_hit

    def _finalize(self, temp_path: Path, directory: Path, base_name: str) -> Path:
        file_type = (self.config.basic.saveFileType or "mp4").lower()
        if file_type == "mp4" and find_ffmpeg():
            target = directory / f"{base_name}.mp4"
            if remux_to_mp4(str(temp_path), str(target)):
                try:
                    temp_path.unlink(missing_ok=True)
                except Exception:
                    pass
                return target
        suffix = "flv" if file_type == "mp4" else file_type
        target = directory / f"{base_name}.{suffix}"
        try:
            temp_path.replace(target)
        except Exception:
            return temp_path
        return target
