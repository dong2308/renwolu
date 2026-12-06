"""添加主播、设置对话框与解析线程。"""

from pathlib import Path

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                             QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                             QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                             QPushButton, QRadioButton, QSpinBox, QTabWidget,
                             QVBoxLayout, QWidget)

from ..platforms import PLATFORM_NAMES, create_platform, detect_platform
from ..utils import extract_url, find_ffmpeg
from .theme import placeholder_avatar, rounded_pixmap


class FetchThread(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, url: str, config, parent=None) -> None:
        super().__init__(parent)
        self.url = url
        self.config = config

    def run(self) -> None:
        platform = detect_platform(self.url)
        if not platform:
            self.failed.emit("仅支持抖音、快手、虎牙的直播/主页/分享链接")
            return
        try:
            live_platform = create_platform(platform, self.config)
            user, err = live_platform.fetch_by_url(self.url)
            if user:
                self.succeeded.emit(user)
            else:
                self.failed.emit(err or "解析失败，请检查链接或 Cookie")
        except Exception as exc:
            self.failed.emit(f"解析异常：{exc}")


class AddDialog(QDialog):
    def __init__(self, config, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.result_user = None
        self._thread = None
        self.setWindowTitle("添加主播")
        self.setFixedWidth(520)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        title = QLabel("粘贴直播间 / 主页 / APP 分享链接")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://live.douyin.com/123456789")
        self.url_edit.returnPressed.connect(self._parse)
        self.parse_btn = QPushButton("解析")
        self.parse_btn.setObjectName("primary")
        self.parse_btn.clicked.connect(self._parse)
        row.addWidget(self.url_edit, 1)
        row.addWidget(self.parse_btn)
        layout.addLayout(row)

        hint = QLabel("支持：live.douyin.com / douyin.com/user / v.douyin.com / "
                      "live.kuaishou.com/u / v.kuaishou.com / www.huya.com")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.preview = QWidget()
        preview_layout = QHBoxLayout(self.preview)
        preview_layout.setContentsMargins(0, 6, 0, 0)
        preview_layout.setSpacing(12)
        self.avatar_label = QLabel()
        self.avatar_label.setFixedSize(56, 56)
        self.avatar_label.setPixmap(placeholder_avatar("?", 56))
        info_layout = QVBoxLayout()
        info_layout.setSpacing(4)
        self.name_label = QLabel("等待解析...")
        self.name_label.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.detail_label = QLabel("")
        self.detail_label.setObjectName("hint")
        self.detail_label.setWordWrap(True)
        info_layout.addWidget(self.name_label)
        info_layout.addWidget(self.detail_label)
        preview_layout.addWidget(self.avatar_label)
        preview_layout.addLayout(info_layout, 1)
        layout.addWidget(self.preview)

        self.error_label = QLabel("")
        self.error_label.setObjectName("errorText")
        self.error_label.setWordWrap(True)
        layout.addWidget(self.error_label)

        buttons = QDialogButtonBox()
        self.ok_btn = buttons.addButton("添加并监控", QDialogButtonBox.AcceptRole)
        self.ok_btn.setObjectName("primary")
        self.ok_btn.setEnabled(False)
        cancel_btn = buttons.addButton("取消", QDialogButtonBox.RejectRole)
        cancel_btn.setObjectName("ghost")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _parse(self) -> None:
        url = extract_url(self.url_edit.text())
        if not url:
            self.error_label.setText("请先输入链接")
            return
        self.error_label.setText("")
        self.ok_btn.setEnabled(False)
        self.name_label.setText("正在解析...")
        self.detail_label.setText("")
        self.parse_btn.setEnabled(False)
        self._thread = FetchThread(url, self.config, self)
        self._thread.succeeded.connect(self._on_success)
        self._thread.failed.connect(self._on_failed)
        self._thread.finished.connect(lambda: self.parse_btn.setEnabled(True))
        self._thread.start()

    def _on_success(self, user) -> None:
        self.result_user = user
        self.name_label.setText(user.nickname or user.web_rid or "未知主播")
        platform_name = PLATFORM_NAMES.get(user.platform, user.platform)
        state = "直播中" if user.is_live else "未开播"
        qualities = "、".join(user.quality_list()) if user.flv_pull_url else "暂无"
        self.detail_label.setText(
            f"{platform_name} · {state} · 清晰度：{qualities}"
        )
        if user.avatar_url:
            self._load_avatar(user.avatar_url)
        else:
            self.avatar_label.setPixmap(placeholder_avatar(user.nickname, 56))
        self.ok_btn.setEnabled(True)

    def _on_failed(self, message: str) -> None:
        self.result_user = None
        self.name_label.setText("解析失败")
        self.detail_label.setText("")
        self.error_label.setText(message)
        self.avatar_label.setPixmap(placeholder_avatar("?", 56))
        self.ok_btn.setEnabled(False)

    def _load_avatar(self, url: str) -> None:
        from PyQt5.QtNetwork import QNetworkAccessManager, QNetworkRequest
        from PyQt5.QtCore import QUrl

        manager = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent", b"Mozilla/5.0")
        reply = manager.get(request)

        def on_finished() -> None:
            data = reply.readAll()
            pixmap = QPixmap()
            if pixmap.loadFromData(data):
                self.avatar_label.setPixmap(rounded_pixmap(pixmap, 56))
            reply.deleteLater()

        reply.finished.connect(on_finished)


class SettingsDialog(QDialog):
    def __init__(self, config, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("设置")
        self.setMinimumWidth(580)
        self._build_ui()
        self._load_values()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 12)
        tabs = QTabWidget()
        tabs.addTab(self._build_basic_tab(), "基础")
        tabs.addTab(self._build_record_tab(), "录制")
        tabs.addTab(self._build_advanced_tab(), "高级")
        layout.addWidget(tabs)

        buttons = QDialogButtonBox()
        save_btn = buttons.addButton("保存", QDialogButtonBox.AcceptRole)
        save_btn.setObjectName("primary")
        cancel_btn = buttons.addButton("取消", QDialogButtonBox.RejectRole)
        cancel_btn.setObjectName("ghost")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _build_basic_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(12)

        path_row = QHBoxLayout()
        self.save_path_edit = QLineEdit()
        browse_btn = QPushButton("浏览")
        browse_btn.clicked.connect(self._choose_dir)
        path_row.addWidget(self.save_path_edit, 1)
        path_row.addWidget(browse_btn)
        form.addRow("保存目录", path_row)

        self.check_span_spin = QSpinBox()
        self.check_span_spin.setRange(15, 600)
        self.check_span_spin.setSuffix(" 秒")
        form.addRow("检测间隔", self.check_span_spin)

        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setRange(1, 10)
        form.addRow("同时录制数", self.concurrency_spin)

        self.cont_monitor_check = QCheckBox("录制结束后继续监控，等待下次开播")
        form.addRow("", self.cont_monitor_check)

        self.close_to_tray_check = QCheckBox("关闭窗口时最小化到托盘")
        form.addRow("", self.close_to_tray_check)

        self.live_reminder_check = QCheckBox("开播时弹出托盘提醒")
        self.sound_reminder_check = QCheckBox("开播时播放提示音")
        form.addRow("", self.live_reminder_check)
        form.addRow("", self.sound_reminder_check)
        return page

    def _build_record_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(12)

        self.resolution_combo = QComboBox()
        self.resolution_combo.addItems(["蓝光", "超清", "高清", "标清"])
        form.addRow("清晰度", self.resolution_combo)

        self.file_type_combo = QComboBox()
        self.file_type_combo.addItems(["mp4", "flv", "ts"])
        form.addRow("文件格式", self.file_type_combo)

        ffmpeg_path = find_ffmpeg()
        ffmpeg_hint = QLabel(
            f"已检测到 ffmpeg：{ffmpeg_path}" if ffmpeg_path
            else "未检测到 ffmpeg，mp4 将自动保存为 flv（可放入程序目录或加入 PATH）"
        )
        ffmpeg_hint.setObjectName("hint")
        ffmpeg_hint.setWordWrap(True)
        form.addRow("", ffmpeg_hint)

        self.rename_edit = QLineEdit()
        form.addRow("命名规则", self.rename_edit)
        rename_hint = QLabel("可用变量：$nickname 主播名  $date 日期  $time 时间  $title 标题")
        rename_hint.setObjectName("hint")
        form.addRow("", rename_hint)

        split_group = QGroupBox("录制分段")
        split_layout = QVBoxLayout(split_group)
        split_layout.setSpacing(8)
        self.split_none_radio = QRadioButton("不分段")
        self.split_time_radio = QRadioButton("按时间分段")
        self.split_size_radio = QRadioButton("按大小分段")
        split_layout.addWidget(self.split_none_radio)

        time_row = QHBoxLayout()
        time_row.addWidget(self.split_time_radio)
        self.split_time_spin = QSpinBox()
        self.split_time_spin.setRange(1, 240)
        self.split_time_spin.setSuffix(" 分钟")
        time_row.addWidget(self.split_time_spin)
        time_row.addStretch(1)
        split_layout.addLayout(time_row)

        size_row = QHBoxLayout()
        size_row.addWidget(self.split_size_radio)
        self.split_size_spin = QSpinBox()
        self.split_size_spin.setRange(10, 4096)
        self.split_size_spin.setSuffix(" MB")
        size_row.addWidget(self.split_size_spin)
        size_row.addStretch(1)
        split_layout.addLayout(size_row)

        max_row = QHBoxLayout()
        max_row.addWidget(QLabel("最多分段数"))
        self.max_split_spin = QSpinBox()
        self.max_split_spin.setRange(1, 99)
        max_row.addWidget(self.max_split_spin)
        max_row.addStretch(1)
        split_layout.addLayout(max_row)
        form.addRow(split_group)

        self.split_time_radio.toggled.connect(self._sync_split_enabled)
        self.split_size_radio.toggled.connect(self._sync_split_enabled)
        self.split_none_radio.toggled.connect(self._sync_split_enabled)
        return page

    def _build_advanced_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        proxy_group = QGroupBox("代理")
        proxy_form = QFormLayout(proxy_group)
        self.proxy_check = QCheckBox("启用代理")
        proxy_form.addRow("", self.proxy_check)
        self.proxy_host_edit = QLineEdit()
        self.proxy_host_edit.setPlaceholderText("127.0.0.1")
        proxy_form.addRow("地址", self.proxy_host_edit)
        self.proxy_port_spin = QSpinBox()
        self.proxy_port_spin.setRange(1, 65535)
        proxy_form.addRow("端口", self.proxy_port_spin)
        self.proxy_type_combo = QComboBox()
        self.proxy_type_combo.addItems(["HTTP", "HTTPS", "SOCKS5"])
        proxy_form.addRow("类型", self.proxy_type_combo)
        layout.addWidget(proxy_group)

        cookie_group = QGroupBox("Cookie（自备，登录网页版后复制）")
        cookie_form = QFormLayout(cookie_group)
        self.douyin_cookie_edit = QPlainTextEdit()
        self.douyin_cookie_edit.setPlaceholderText("抖音 Cookie，可留空")
        self.douyin_cookie_edit.setFixedHeight(56)
        cookie_form.addRow("抖音", self.douyin_cookie_edit)
        self.kuaishou_cookie_edit = QPlainTextEdit()
        self.kuaishou_cookie_edit.setPlaceholderText("快手 Cookie，可留空")
        self.kuaishou_cookie_edit.setFixedHeight(56)
        cookie_form.addRow("快手", self.kuaishou_cookie_edit)
        self.huya_cookie_edit = QPlainTextEdit()
        self.huya_cookie_edit.setPlaceholderText("虎牙 Cookie，可留空")
        self.huya_cookie_edit.setFixedHeight(56)
        cookie_form.addRow("虎牙", self.huya_cookie_edit)
        layout.addWidget(cookie_group)

        hint = QLabel("本工具不会从任何服务器下发 Cookie，请使用自己的账号 Cookie。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    # ---------- 数据 ----------
    def _load_values(self) -> None:
        basic = self.config.basic
        split = self.config.video_split
        proxy = self.config.proxy
        cookies = self.config.cookies

        self.save_path_edit.setText(basic.savePath)
        self.check_span_spin.setValue(basic.checkSpan)
        self.concurrency_spin.setValue(basic.concurrencyTask)
        self.cont_monitor_check.setChecked(basic.contMonitor)
        self.close_to_tray_check.setChecked(basic.closeType == 0)
        self.live_reminder_check.setChecked(self.config.reminder.liveReminder)
        self.sound_reminder_check.setChecked(self.config.reminder.soundReminder)

        self.resolution_combo.setCurrentText(basic.resolution)
        self.file_type_combo.setCurrentText(basic.saveFileType)
        self.rename_edit.setText(basic.renameRule)

        if split.videoSplitType == 1:
            self.split_time_radio.setChecked(True)
        elif split.videoSplitType == 2:
            self.split_size_radio.setChecked(True)
        else:
            self.split_none_radio.setChecked(True)
        self.split_time_spin.setValue(split.videoSplitTime)
        self.split_size_spin.setValue(split.videoSplitFileSize)
        self.max_split_spin.setValue(split.maxSplitCount)
        self._sync_split_enabled()

        self.proxy_check.setChecked(proxy.enabled)
        self.proxy_host_edit.setText(proxy.proxyHost)
        self.proxy_port_spin.setValue(proxy.proxyPort)
        self.proxy_type_combo.setCurrentText(proxy.proxyType)

        self.douyin_cookie_edit.setPlainText(cookies.douyin)
        self.kuaishou_cookie_edit.setPlainText(cookies.kuaishou)
        self.huya_cookie_edit.setPlainText(cookies.huya)

    def _sync_split_enabled(self) -> None:
        self.split_time_spin.setEnabled(self.split_time_radio.isChecked())
        self.split_size_spin.setEnabled(self.split_size_radio.isChecked())

    def _choose_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "选择保存目录", self.save_path_edit.text() or str(Path.home())
        )
        if directory:
            self.save_path_edit.setText(directory)

    def _on_accept(self) -> None:
        save_path = self.save_path_edit.text().strip()
        if not save_path:
            QMessageBox.warning(self, "提示", "请设置保存目录")
            return
        try:
            Path(save_path).mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            QMessageBox.warning(self, "提示", f"保存目录不可用：{exc}")
            return
        self.apply_to_config()
        self.accept()

    def apply_to_config(self) -> None:
        basic = self.config.basic
        basic.savePath = self.save_path_edit.text().strip()
        basic.checkSpan = self.check_span_spin.value()
        basic.concurrencyTask = self.concurrency_spin.value()
        basic.contMonitor = self.cont_monitor_check.isChecked()
        basic.closeType = 0 if self.close_to_tray_check.isChecked() else 1
        basic.resolution = self.resolution_combo.currentText()
        basic.saveFileType = self.file_type_combo.currentText()
        basic.renameRule = self.rename_edit.text().strip() or "$date_$time"

        split = self.config.video_split
        if self.split_time_radio.isChecked():
            split.videoSplitType = 1
        elif self.split_size_radio.isChecked():
            split.videoSplitType = 2
        else:
            split.videoSplitType = 0
        split.videoSplitTime = self.split_time_spin.value()
        split.videoSplitFileSize = self.split_size_spin.value()
        split.maxSplitCount = self.max_split_spin.value()

        self.config.reminder.liveReminder = self.live_reminder_check.isChecked()
        self.config.reminder.soundReminder = self.sound_reminder_check.isChecked()

        proxy = self.config.proxy
        proxy.enabled = self.proxy_check.isChecked()
        proxy.proxyHost = self.proxy_host_edit.text().strip()
        proxy.proxyPort = self.proxy_port_spin.value()
        proxy.proxyType = self.proxy_type_combo.currentText()

        self.config.cookies.douyin = self.douyin_cookie_edit.toPlainText().strip()
        self.config.cookies.kuaishou = self.kuaishou_cookie_edit.toPlainText().strip()
        self.config.cookies.huya = self.huya_cookie_edit.toPlainText().strip()
