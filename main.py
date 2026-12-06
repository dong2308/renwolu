"""任我录 启动入口。"""

import ctypes
import os
import sys
import tempfile
import traceback


def _debug_log(msg: str) -> None:
    try:
        with open(os.path.join(tempfile.gettempdir(), "renwolu_debug.log"),
                  "a", encoding="utf-8") as f:
            import datetime
            f.write(f"[{datetime.datetime.now():%H:%M:%S}] {msg}\n")
    except Exception:
        pass


from PyQt5.QtCore import Qt, qInstallMessageHandler
from PyQt5.QtWidgets import QApplication

from app.config import Config
from app.database import Database
from app.ui.main_window import MainWindow
from app.ui.theme import QSS, make_app_icon
from app.utils import ensure_dirs


def _qt_message_handler(mode, context, message):
    _debug_log(f"QT[{mode}] {message} ({context.file}:{context.line})")


def main() -> None:
    _debug_log("main() enter")
    ensure_dirs()

    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "RenWoLu.1"
            )
        except Exception:
            pass

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName("任我录")
    app.setWindowIcon(make_app_icon())
    app.setStyleSheet(QSS)

    config = Config()
    database = Database()
    window = MainWindow(config, database)
    window.show()
    app.aboutToQuit.connect(window.shutdown)
    _debug_log("event loop starting")

    # 心跳：每 10 秒记录一次，用于定位静默退出时间点
    from PyQt5.QtCore import QTimer
    beat = {"n": 0}

    def _beat():
        beat["n"] += 1
        _debug_log(f"heartbeat {beat['n']}")

    heart = QTimer()
    heart.setInterval(10000)
    heart.timeout.connect(_beat)
    heart.start()

    qInstallMessageHandler(_qt_message_handler)
    sys.exit(app.exec_())


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        _debug_log("SystemExit (normal)")
        raise
    except BaseException:
        _debug_log("EXCEPTION:\n" + traceback.format_exc())
        raise
