"""主窗口：主播列表、录制日志、历史记录、托盘与调度。"""

import threading
from pathlib import Path

from PyQt5.QtCore import QSize, Qt, QTimer, QUrl
from PyQt5.QtGui import QBrush, QColor, QDesktopServices, QPixmap
from PyQt5.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PyQt5.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog,
                             QHBoxLayout, QHeaderView, QLabel, QListWidget,
                             QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                             QPlainTextEdit, QPushButton, QSplitter,
                             QSystemTrayIcon, QTableWidget, QTableWidgetItem,
                             QTabWidget, QVBoxLayout, QWidget)

from ..config import Config
from ..database import Database
from ..platforms import PLATFORM_NAMES
from ..recorder import ConcurrencyGate, RecorderThread
from ..utils import human_duration, human_size
from .dialogs import AddDialog, SettingsDialog
from .theme import make_app_icon, placeholder_avatar, rounded_pixmap

STATE_COLORS = {
    "recording": "#52c41a",
    "monitor": "#4c9ffe",
    "idle": "#8a8f98",
    "error": "#ff6b6e",
}

LOG_STATUS = {0: ("录制中", "#4c9ffe"), 1: ("已完成", "#52c41a"), 2: ("失败", "#ff6b6e")}


class UserItemWidget(QWidget):
    def __init__(self, user: dict, parent=None) -> None:
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")
        self.platform = user.get("platform", "")
        self.nickname = user.get("nickname") or "未知主播"
        self.room_title = user.get("room_title") or ""

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 12, 8)
        layout.setSpacing(10)

        self.avatar_label = QLabel()
        self.avatar_label.setFixedSize(40, 40)
        self.avatar_label.setPixmap(placeholder_avatar(self.nickname, 40))
        layout.addWidget(self.avatar_label)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(2)
        self.name_label = QLabel(self.nickname)
        self.name_label.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.status_label = QLabel("准备就绪")
        self.status_label.setStyleSheet("font-size: 12px; color: #8a8f98;")
        info_layout.addWidget(self.name_label)
        info_layout.addWidget(self.status_label)
        layout.addLayout(info_layout, 1)

        self.dot_label = QLabel("●")
        self.dot_label.setStyleSheet("color: #8a8f98; font-size: 12px;")
        layout.addWidget(self.dot_label)
        self.set_status("未开始", "idle")

    def set_status(self, text: str, state: str = "monitor") -> None:
        color = STATE_COLORS.get(state, "#8a8f98")
        platform_name = PLATFORM_NAMES.get(self.platform, self.platform)
        self.status_label.setText(f"{platform_name} · {text}")
        self.status_label.setStyleSheet(f"font-size: 12px; color: {color};")
        self.dot_label.setStyleSheet(f"color: {color}; font-size: 12px;")

    def set_nickname(self, nickname: str) -> None:
        if not nickname:
            return
        self.nickname = nickname
        self.name_label.setText(nickname)
        self.setToolTip(nickname)

    def set_avatar(self, pixmap: QPixmap) -> None:
        self.avatar_label.setPixmap(rounded_pixmap(pixmap, 40))


class MainWindow(QMainWindow):
    def __init__(self, config: Config, db: Database) -> None:
        super().__init__()
        self.config = config
        self.db = db
        self.gate = ConcurrencyGate(config.basic.concurrencyTask)
        self.threads: dict[int, RecorderThread] = {}
        self.widgets: dict[int, UserItemWidget] = {}
        self.items: dict[int, QListWidgetItem] = {}
        self.log_rows: dict[int, int] = {}
        self.history_rows: dict[int, int] = {}
        self.transcribe_pages: dict[int, dict] = {}   # uid -> {"page","edit","draft"}
        self.transcribe_enabled = threading.Event()
        if config.basic.transcribeOn:
            self.transcribe_enabled.set()
        self._avatar_cache: dict[str, QPixmap] = {}
        self._avatar_replies = []
        self._really_quit = False
        self._shutdown_done = False

        self.setWindowTitle("任我录")
        self.setWindowIcon(make_app_icon())
        self.resize(config.window.width, config.window.height)
        self.network = QNetworkAccessManager(self)

        self._build_ui()
        self._load_users()
        self._load_history()
        self._setup_tray()

        self.counter_timer = QTimer(self)
        self.counter_timer.timeout.connect(self._refresh_counters)
        self.counter_timer.start(1000)
        self._refresh_counters()

        if config.window.isMaximized:
            self.showMaximized()

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 8)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("任我录")
        title.setObjectName("appTitle")
        header.addWidget(title)
        header.addStretch(1)

        add_btn = QPushButton("添加主播")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._on_add)
        start_btn = QPushButton("全部开始")
        start_btn.setObjectName("ghost")
        start_btn.clicked.connect(self._start_all)
        stop_btn = QPushButton("全部停止")
        stop_btn.setObjectName("ghost")
        stop_btn.clicked.connect(self._stop_all)
        settings_btn = QPushButton("设置")
        settings_btn.setObjectName("ghost")
        settings_btn.clicked.connect(self._on_settings)
        for button in (add_btn, start_btn, stop_btn, settings_btn):
            header.addWidget(button)
        root.addLayout(header)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)
        list_header = QHBoxLayout()
        list_title = QLabel("主播列表")
        list_title.setObjectName("sectionTitle")
        self.user_count_label = QLabel("0")
        self.user_count_label.setObjectName("hint")
        list_header.addWidget(list_title)
        list_header.addStretch(1)
        list_header.addWidget(self.user_count_label)
        left_layout.addLayout(list_header)

        self.user_list = QListWidget()
        self.user_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.user_list.customContextMenuRequested.connect(self._show_user_menu)
        left_layout.addWidget(self.user_list, 1)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_log_tab(), "录制日志")
        self.tabs.addTab(self._build_history_tab(), "历史记录")
        self.tabs.addTab(self._build_transcribe_tab(), "实时转写")
        right_layout.addWidget(self.tabs)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([320, 720])
        root.addWidget(splitter, 1)

        self.status_label = QLabel("")
        self.statusBar().addPermanentWidget(self.status_label)
        self.statusBar().showMessage("就绪")

    def _build_log_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 6, 6, 6)
        self.log_table = self._make_table(
            ["时间", "平台", "主播", "状态", "文件", "大小", "时长"],
            [130, 55, 100, 65, 170, 75, 65],
        )
        self._tune_columns(self.log_table, stretch_column=4)
        layout.addWidget(self.log_table)
        return page

    def _build_transcribe_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        toolbar = QHBoxLayout()
        self.transcribe_toggle = QPushButton("转写：关")
        self.transcribe_toggle.setCheckable(True)
        self.transcribe_toggle.setChecked(self.transcribe_enabled.is_set())
        self._sync_transcribe_toggle()
        self.transcribe_toggle.clicked.connect(self._on_toggle_transcribe)
        toolbar.addWidget(self.transcribe_toggle)
        toolbar.addWidget(QLabel("引擎"))
        self.engine_combo = QComboBox()
        self.engine_combo.addItem("本地", "local")
        self.engine_combo.addItem("Hex（更准）", "hex")
        self.engine_combo.setCurrentIndex(1 if self.config.basic.transcribeEngine == "hex" else 0)
        self.engine_combo.currentIndexChanged.connect(self._on_engine_changed)
        toolbar.addWidget(self.engine_combo)
        clear_btn = QPushButton("清空")
        clear_btn.setObjectName("ghost")
        clear_btn.clicked.connect(self._clear_transcribe)
        toolbar.addWidget(clear_btn)
        toolbar.addStretch(1)
        self.transcribe_status = QLabel("开启转写后，录制中的主播语音将实时转为文字")
        self.transcribe_status.setObjectName("hint")
        toolbar.addWidget(self.transcribe_status)
        layout.addLayout(toolbar)

        # 每个主播一个独立页：完成句列表 + 正在说的草稿行
        self.transcribe_tabs = QTabWidget()
        self.transcribe_tabs.setDocumentMode(True)
        layout.addWidget(self.transcribe_tabs, 1)
        return page

    def _sync_transcribe_toggle(self) -> None:
        on = self.transcribe_toggle.isChecked()
        self.transcribe_toggle.setText("转写：开" if on else "转写：关")

    def _on_toggle_transcribe(self, checked: bool) -> None:
        # 复用同一个 Event 对象：录制线程持有它的引用
        if checked:
            self.transcribe_enabled.set()
        else:
            self.transcribe_enabled.clear()
        self.config.basic.transcribeOn = checked
        try:
            self.config.save()
        except Exception:
            pass
        self._sync_transcribe_toggle()
        for thread in list(self.threads.values()):
            if checked:
                thread.ensure_transcribe()
            else:
                thread.pause_transcribe()
        self.transcribe_status.setText(
            "转写已开启" if checked else "转写已关闭")

    def _on_engine_changed(self, _index: int) -> None:
        """切换转写引擎：保存配置；转写开着时重启所有转写线程以生效。"""
        engine = self.engine_combo.currentData() or "local"
        self.config.basic.transcribeEngine = engine
        try:
            self.config.save()
        except Exception:
            pass
        if self.transcribe_enabled.is_set():
            for thread in list(self.threads.values()):
                thread.pause_transcribe()
                thread.ensure_transcribe()
        self.transcribe_status.setText(
            "已切换 Hex 引擎（需安装 Hex 并导入模型）" if engine == "hex"
            else "已切换本地引擎")

    def _ensure_transcribe_page(self, uid: int, name: str) -> dict:
        info = self.transcribe_pages.get(uid)
        if info is not None:
            return info
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setPlaceholderText(f"{name} 的说话内容将实时显示在这里。")
        layout.addWidget(edit, 1)
        draft = QPlainTextEdit()
        draft.setReadOnly(True)
        draft.setFixedHeight(46)
        draft.setPlaceholderText("（草稿区：说话时会显示预览文字）")
        layout.addWidget(draft)
        index = self.transcribe_tabs.addTab(page, name)
        info = {"page": page, "edit": edit, "draft": draft, "index": index}
        self.transcribe_pages[uid] = info
        return info

    def _on_transcribe_text(self, uid: int, text: str, state: str) -> None:
        widget = self.widgets.get(uid)
        name = widget.nickname if widget else f"主播#{uid}"
        if state in ("interim", "final", "drop"):
            info = self._ensure_transcribe_page(uid, name)
            if state == "interim":
                info["draft"].setPlainText(text)
                self.transcribe_status.setText(f"{name}：正在说话")
            elif state == "final":
                info["edit"].appendPlainText(text)
                info["draft"].clear()
                sb = info["edit"].verticalScrollBar()
                sb.setValue(sb.maximum())
                self.transcribe_status.setText(f"{name}：已转写")
            else:  # drop：草稿清空（非主播语音）
                info["draft"].clear()
            return
        if text:
            info = self._ensure_transcribe_page(uid, name)
            info["edit"].appendPlainText(f"[{name}] {text}")
        elif state == "转写结束":
            info = self.transcribe_pages.get(uid)
            if info:
                info["draft"].clear()
            self.transcribe_status.setText(f"{name}：{state}")
        else:
            self.transcribe_status.setText(f"{name}：{state}")

    def _clear_transcribe(self) -> None:
        for info in self.transcribe_pages.values():
            info["edit"].clear()
            info["draft"].clear()
        self.transcribe_status.setText("等待录制开始")

    def _build_history_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        actions = QHBoxLayout()
        open_dir_btn = QPushButton("打开保存目录")
        open_dir_btn.setObjectName("ghost")
        open_dir_btn.clicked.connect(self._open_save_dir)
        refresh_btn = QPushButton("刷新")
        refresh_btn.setObjectName("ghost")
        refresh_btn.clicked.connect(self._load_history)
        actions.addWidget(open_dir_btn)
        actions.addWidget(refresh_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.history_table = self._make_table(
            ["平台", "主播", "文件名", "大小", "时长", "状态", "开始时间", "结束时间"],
            [50, 90, 140, 60, 55, 50, 110, 110],
        )
        history_header = self.history_table.horizontalHeader()
        history_header.setStretchLastSection(False)
        for index in range(self.history_table.columnCount()):
            history_header.setSectionResizeMode(index, QHeaderView.ResizeToContents)
        self.history_table.doubleClicked.connect(self._open_selected_file)
        self.history_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.history_table.customContextMenuRequested.connect(self._show_history_menu)
        layout.addWidget(self.history_table, 1)
        return page

    def _make_table(self, headers: list[str], widths: list[int]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.setWordWrap(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        for index, width in enumerate(widths):
            table.setColumnWidth(index, width)
        return table

    def _tune_columns(self, table: QTableWidget, stretch_column: int) -> None:
        """内容自适应列宽，文件名列占满剩余空间。"""
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        for index in range(table.columnCount()):
            if index == stretch_column:
                header.setSectionResizeMode(index, QHeaderView.Stretch)
            else:
                header.setSectionResizeMode(index, QHeaderView.ResizeToContents)

    def _setup_tray(self) -> None:
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(make_app_icon(), self)
        menu = QMenu()
        show_action = menu.addAction("显示主窗口")
        show_action.triggered.connect(self._show_from_tray)
        menu.addSeparator()
        stop_action = menu.addAction("全部停止")
        stop_action.triggered.connect(self._stop_all)
        menu.addSeparator()
        quit_action = menu.addAction("退出")
        quit_action.triggered.connect(self._quit_app)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("任我录")
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    # ---------------- 主播 ----------------
    def _load_users(self) -> None:
        for user in self.db.list_users():
            self._add_user_row(user)
        self._refresh_user_count()

    def _add_user_row(self, user: dict) -> None:
        item = QListWidgetItem()
        item.setSizeHint(QSize(0, 64))
        item.setData(Qt.UserRole, int(user["id"]))
        widget = UserItemWidget(user)
        widget.setToolTip(user.get("nickname", ""))
        self.user_list.addItem(item)
        self.user_list.setItemWidget(item, widget)
        self.items[int(user["id"])] = item
        self.widgets[int(user["id"])] = widget
        self._load_avatar(int(user["id"]), user.get("avatar_url", ""))

    def _refresh_user_count(self) -> None:
        self.user_count_label.setText(f"{len(self.items)} 位")

    def _show_user_menu(self, pos) -> None:
        item = self.user_list.itemAt(pos)
        if not item:
            return
        uid = int(item.data(Qt.UserRole))
        menu = QMenu(self)
        if uid in self.threads:
            action = menu.addAction("停止监控")
            action.triggered.connect(lambda: self._stop_user(uid))
        else:
            action = menu.addAction("开始监控")
            action.triggered.connect(lambda: self._start_user(uid))
        menu.addSeparator()
        delete_action = menu.addAction("删除主播")
        delete_action.triggered.connect(lambda: self._delete_user(uid))
        menu.exec_(self.user_list.mapToGlobal(pos))

    def _on_add(self) -> None:
        dialog = AddDialog(self.config, self)
        if dialog.exec_() != QDialog.Accepted or not dialog.result_user:
            return
        info = dialog.result_user
        existing = self.db.find_user(
            info.platform, user_id=info.user_id,
            web_rid=info.web_rid, sec_uid=info.sec_uid,
        )
        if existing:
            QMessageBox.information(self, "提示", "该主播已在列表中")
            return
        uid = self.db.add_user(
            platform=info.platform,
            user_id=info.user_id,
            web_rid=info.web_rid,
            sec_uid=info.sec_uid,
            unique_id=info.unique_id,
            nickname=info.nickname,
            avatar_url=info.avatar_url,
            room_title=info.room_title,
        )
        user = self.db.get_user(uid)
        if not user:
            return
        self._add_user_row(user)
        self._refresh_user_count()
        self._start_user(uid)

    def _delete_user(self, uid: int) -> None:
        answer = QMessageBox.question(
            self, "删除主播", "确定要从列表中删除该主播吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        thread = self.threads.pop(uid, None)
        if thread:
            thread.stop()
            thread.wait(2000)
        self.db.delete_user(uid)
        widget = self.widgets.pop(uid, None)
        item = self.items.pop(uid, None)
        if item is not None:
            row = self.user_list.row(item)
            self.user_list.takeItem(row)
        if widget is not None:
            widget.deleteLater()
        self._refresh_user_count()

    # ---------------- 调度 ----------------
    def _start_all(self) -> None:
        for user in self.db.list_users():
            self._start_user(int(user["id"]))
        self.statusBar().showMessage("已开始监控全部主播", 3000)

    def _start_user(self, uid: int) -> None:
        if uid in self.threads:
            return
        user = self.db.get_user(uid)
        if not user:
            return
        thread = RecorderThread(user, self.config, self.db, self.gate,
                                self.transcribe_enabled, self)
        thread.item_update.connect(self._on_item_update)
        thread.log_event.connect(self._on_log_event)
        thread.open_live.connect(self._on_open_live)
        thread.transcribe_text.connect(self._on_transcribe_text)
        thread.done.connect(self._on_thread_done)
        self.threads[uid] = thread
        widget = self.widgets.get(uid)
        if widget:
            widget.set_status("监控中...", "monitor")
        thread.start()

    def _stop_user(self, uid: int) -> None:
        thread = self.threads.get(uid)
        if not thread:
            return
        widget = self.widgets.get(uid)
        if widget:
            widget.set_status("正在停止...", "monitor")
        thread.stop()

    def _stop_all(self) -> None:
        for thread in list(self.threads.values()):
            thread.stop()
        for uid in self.threads:
            widget = self.widgets.get(uid)
            if widget:
                widget.set_status("正在停止...", "monitor")
        self.statusBar().showMessage("正在停止全部监控...", 3000)

    def _on_thread_done(self, uid: int) -> None:
        self.threads.pop(uid, None)
        widget = self.widgets.get(uid)
        if widget:
            widget.set_status("已停止", "idle")
        self._refresh_counters()

    # ---------------- 事件 ----------------
    def _on_item_update(self, uid: int, data: dict) -> None:
        widget = self.widgets.get(uid)
        if not widget:
            return
        if data.get("nickname"):
            widget.set_nickname(data["nickname"])
        if data.get("avatar_url"):
            self._load_avatar(uid, data["avatar_url"])
        if data.get("status"):
            widget.set_status(data["status"], data.get("state", "monitor"))

    def _on_open_live(self, uid: int, nickname: str) -> None:
        if self.config.reminder.soundReminder:
            QApplication.beep()
        if self.tray and self.config.reminder.liveReminder:
            self.tray.showMessage(
                "开播提醒", f"{nickname or '主播'} 正在直播",
                QSystemTrayIcon.Information, 4000,
            )

    # ---------------- 日志 ----------------
    def _on_log_event(self, kind: str, data: dict) -> None:
        if kind == "create":
            self._insert_log_row(data)
        elif kind == "progress":
            self._update_log_progress(data)
        else:
            self._update_log_row(data)

    def _set_cell(self, table, row: int, column: int, text: str) -> None:
        item = table.item(row, column)
        if item is None:
            item = QTableWidgetItem()
            table.setItem(row, column, item)
        item.setText(str(text))
        item.setToolTip(str(text))

    def _update_log_progress(self, data: dict) -> None:
        """录制过程中刷新文件大小与已录时长。"""
        log_id = int(data.get("id") or 0)
        if not log_id:
            return
        filesize = int(data.get("filesize") or 0)
        duration = human_duration(int(data.get("duration") or 0))
        size_text = human_size(filesize) if filesize else "-"
        row = self.log_rows.get(log_id)
        if row is not None:
            self._set_cell(self.log_table, row, 5, size_text)
            self._set_cell(self.log_table, row, 6, duration)
        row = self.history_rows.get(log_id)
        if row is not None:
            self._set_cell(self.history_table, row, 3, size_text)
            self._set_cell(self.history_table, row, 4, duration)

    def _insert_log_row(self, data: dict) -> None:
        log_id = int(data.get("id") or 0)
        if not log_id:
            return
        self.log_table.insertRow(0)
        for key, row in list(self.log_rows.items()):
            self.log_rows[key] = row + 1
        self.log_rows[log_id] = 0
        self._fill_log_row(0, data)

    def _update_log_row(self, data: dict) -> None:
        log_id = int(data.get("id") or 0)
        if not log_id:
            return
        row = self.log_rows.get(log_id)
        if row is None:
            self._insert_log_row(data)
            row = self.log_rows.get(log_id)
        if row is not None:
            self._fill_log_row(row, data)
        self._update_history_row(data)

    def _fill_log_row(self, row: int, data: dict) -> None:
        status = int(data.get("status") or 0)
        status_text, status_color = LOG_STATUS.get(status, ("未知", "#8a8f98"))
        values = [
            data.get("begin_time", ""),
            PLATFORM_NAMES.get(data.get("platform", ""), data.get("platform", "")),
            data.get("nickname", ""),
            status_text,
            data.get("filename", "") or "-",
            human_size(int(data.get("filesize") or 0)) if data.get("filesize") else "-",
            human_duration(int(data.get("duration") or 0)),
        ]
        for column, value in enumerate(values):
            item = self.log_table.item(row, column)
            if item is None:
                item = QTableWidgetItem()
                self.log_table.setItem(row, column, item)
            item.setText(str(value))
            item.setToolTip(str(value))
            if column == 3:
                item.setForeground(QBrush(QColor(status_color)))

    def _load_history(self) -> None:
        self.history_table.setRowCount(0)
        self.history_rows.clear()
        for log in self.db.list_logs(300):
            self._append_history_row(log)

    def _append_history_row(self, data: dict) -> None:
        self.history_table.insertRow(0)
        for key, row in list(self.history_rows.items()):
            self.history_rows[key] = row + 1
        log_id = int(data.get("id") or 0)
        self.history_rows[log_id] = 0
        self._fill_history_row(0, data)

    def _update_history_row(self, data: dict) -> None:
        log_id = int(data.get("id") or 0)
        if not log_id:
            return
        row = self.history_rows.get(log_id)
        if row is None:
            self._append_history_row(data)
            row = self.history_rows.get(log_id)
        if row is not None:
            self._fill_history_row(row, data)

    def _fill_history_row(self, row: int, data: dict) -> None:
        status = int(data.get("status") or 0)
        status_text, status_color = LOG_STATUS.get(status, ("未知", "#8a8f98"))
        values = [
            PLATFORM_NAMES.get(data.get("platform", ""), data.get("platform", "")),
            data.get("nickname", ""),
            data.get("filename", "") or "-",
            human_size(int(data.get("filesize") or 0)) if data.get("filesize") else "-",
            human_duration(int(data.get("duration") or 0)),
            status_text,
            data.get("begin_time", ""),
            data.get("end_time", "") or "-",
        ]
        for column, value in enumerate(values):
            item = self.history_table.item(row, column)
            if item is None:
                item = QTableWidgetItem()
                self.history_table.setItem(row, column, item)
            item.setText(str(value))
            item.setToolTip(str(value))
            if column == 5:
                item.setForeground(QBrush(QColor(status_color)))

    def _open_selected_file(self) -> None:
        row = self.history_table.currentRow()
        if row < 0:
            return
        file_item = self.history_table.item(row, 2)
        if not file_item:
            return
        filename = file_item.text()
        if filename and filename != "-":
            path = Path(self.config.basic.savePath)
            for sub in PLATFORM_NAMES.values():
                candidate = path / sub / filename
                if candidate.exists():
                    QDesktopServices.openUrl(QUrl.fromLocalFile(str(candidate)))
                    return
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.config.basic.savePath))

    def _open_save_dir(self) -> None:
        Path(self.config.basic.savePath).mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.config.basic.savePath))

    # ---------------- 历史记录右键菜单 ----------------
    @staticmethod
    def _row_log_id(mapping: dict[int, int], row: int) -> int:
        for log_id, value in mapping.items():
            if value == row:
                return log_id
        return 0

    def _show_history_menu(self, pos) -> None:
        row = self.history_table.rowAt(pos.y())
        if row < 0:
            return
        self.history_table.selectRow(row)
        log_id = self._row_log_id(self.history_rows, row)
        if not log_id:
            return
        menu = QMenu(self)
        delete_action = menu.addAction("删除记录")
        action = menu.exec_(self.history_table.viewport().mapToGlobal(pos))
        if action == delete_action:
            self._delete_history_record(log_id)

    def _delete_history_record(self, log_id: int) -> None:
        log = self.db.get_log(log_id)
        if not log:
            return
        if int(log.get("status") or 0) == 0:
            QMessageBox.warning(self, "无法删除", "该记录仍在录制中，请先停止录制。")
            return
        answer = QMessageBox.question(
            self, "删除记录",
            f"确定删除这条记录吗？\n{log.get('nickname', '')}  {log.get('begin_time', '')}\n"
            "仅删除记录，不删除已保存的视频文件。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.db.delete_log(log_id)
        self._remove_row(self.history_table, self.history_rows, log_id)
        self._remove_row(self.log_table, self.log_rows, log_id)

    @staticmethod
    def _remove_row(table: QTableWidget, mapping: dict[int, int], log_id: int) -> None:
        row = mapping.pop(log_id, None)
        if row is None:
            return
        table.removeRow(row)
        for key, value in list(mapping.items()):
            if value > row:
                mapping[key] = value - 1

    # ---------------- 头像 ----------------
    def _load_avatar(self, uid: int, url: str) -> None:
        if not url:
            return
        widget = self.widgets.get(uid)
        if not widget:
            return
        if url in self._avatar_cache:
            widget.set_avatar(self._avatar_cache[url])
            return
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent", b"Mozilla/5.0")
        reply = self.network.get(request)
        self._avatar_replies.append(reply)

        def on_finished() -> None:
            try:
                data = reply.readAll()
                pixmap = QPixmap()
                if pixmap.loadFromData(data) and not pixmap.isNull():
                    self._avatar_cache[url] = pixmap
                    current = self.widgets.get(uid)
                    if current:
                        current.set_avatar(pixmap)
            finally:
                if reply in self._avatar_replies:
                    self._avatar_replies.remove(reply)
                reply.deleteLater()

        reply.finished.connect(on_finished)

    # ---------------- 其他 ----------------
    def _refresh_counters(self) -> None:
        self.status_label.setText(
            f"录制中 {self.gate.active} / {self.gate.limit}    "
            f"监控中 {len(self.threads)}    "
            f"保存目录：{self.config.basic.savePath}"
        )

    def _on_settings(self) -> None:
        dialog = SettingsDialog(self.config, self)
        if dialog.exec_() == QDialog.Accepted:
            self.config.save()
            self.gate.set_limit(self.config.basic.concurrencyTask)
            self.statusBar().showMessage("设置已保存", 3000)

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger):
            self._show_from_tray()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_app(self) -> None:
        self._really_quit = True
        self.close()
        QApplication.instance().quit()

    def _save_window_state(self) -> None:
        self.config.window.isMaximized = self.isMaximized()
        if not self.isMaximized():
            self.config.window.width = self.width()
            self.config.window.height = self.height()
        self.config.save()

    def closeEvent(self, event) -> None:
        self._save_window_state()
        if (not self._really_quit and self.config.basic.closeType == 0
                and self.tray is not None):
            event.ignore()
            self.hide()
            self.tray.showMessage(
                "仍在后台运行", "录制任务会继续执行，双击托盘图标可恢复窗口",
                QSystemTrayIcon.Information, 3000,
            )
            return
        self.shutdown()
        event.accept()

    def shutdown(self) -> None:
        if self._shutdown_done:
            return
        self._shutdown_done = True
        self.counter_timer.stop()
        for thread in list(self.threads.values()):
            thread.stop()
        for thread in list(self.threads.values()):
            thread.wait(3000)
        if self.tray:
            self.tray.hide()
