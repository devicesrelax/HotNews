import argparse
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Optional

from app.collector import set_hot_alert_callback
from app.config import DATA_DIR, ICON_PATH
from app.database import get_settings
from app.server import scheduler, start_local_server


def find_edge_executable() -> Optional[str]:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("LocalAppData", ""))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return None


class DesktopWindowLauncher:
    """Manages the standalone Windows Edge WebView App window."""

    def __init__(self, app_url: str) -> None:
        self.app_url = app_url
        self.edge_path = find_edge_executable()
        self.profile_dir = DATA_DIR / "edge_app_profile"
        self.proc: Optional[subprocess.Popen] = None

    def open_window(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            # Launch app URL into same profile to bring existing app window to foreground
            if self.edge_path:
                subprocess.Popen(
                    [
                        self.edge_path,
                        f"--app={self.app_url}",
                        f"--user-data-dir={self.profile_dir}",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            return

        if self.edge_path:
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            self.proc = subprocess.Popen(
                [
                    self.edge_path,
                    f"--app={self.app_url}",
                    f"--user-data-dir={self.profile_dir}",
                    "--window-size=1420,880",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-features=Translate",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            webbrowser.open(self.app_url)

    def is_running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def close_window(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass


def build_qt_icon():
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPixmap

    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    grad = QLinearGradient(0, 0, 64, 64)
    grad.setColorAt(0.0, QColor("#f97316"))
    grad.setColorAt(1.0, QColor("#dc2626"))

    painter.setBrush(grad)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(4, 4, 56, 56), 14, 14)

    painter.setPen(QColor("#ffffff"))
    font = QFont("Segoe UI", 22, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(QRectF(4, 4, 56, 56), Qt.AlignmentFlag.AlignCenter, "HN")
    painter.end()

    if not ICON_PATH.exists():
        pix.save(str(ICON_PATH), "ICO")

    return QIcon(pix)


def run_desktop_app(port: int) -> int:
    from PySide6.QtCore import QObject, QTimer, Signal
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

    app_url = f"http://127.0.0.1:{port}"
    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName("HotNews")
    qt_app.setQuitOnLastWindowClosed(False)

    icon = build_qt_icon()
    qt_app.setWindowIcon(icon)

    launcher = DesktopWindowLauncher(app_url)

    class AlertBridge(QObject):
        notify_signal = Signal(str, str)

    bridge = AlertBridge()

    tray = QSystemTrayIcon(icon, qt_app)
    tray.setToolTip("HotNews — Theo dõi & Đọc tin nóng hàng ngày")

    menu = QMenu()
    act_open = QAction("🔥 Mở cửa sổ HotNews", menu)
    act_sync = QAction("🔄 Cập nhật tin mới ngay", menu)
    act_browser = QAction("🌐 Mở trên trình duyệt mặc định", menu)
    menu.addSeparator()
    act_quit = QAction("❌ Thoát hoàn toàn HotNews", menu)

    act_open.triggered.connect(launcher.open_window)
    act_sync.triggered.connect(lambda: scheduler.trigger_now())
    act_browser.triggered.connect(lambda: webbrowser.open(app_url))

    def quit_all() -> None:
        scheduler.stop()
        launcher.close_window()
        tray.hide()
        qt_app.quit()

    act_quit.triggered.connect(quit_all)

    menu.addAction(act_open)
    menu.addAction(act_sync)
    menu.addAction(act_browser)
    menu.addSeparator()
    menu.addAction(act_quit)
    tray.setContextMenu(menu)

    def on_tray_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            launcher.open_window()

    tray.activated.connect(on_tray_activated)
    tray.messageClicked.connect(launcher.open_window)

    def show_toast(title: str, message: str) -> None:
        tray.showMessage(title, message, icon, 7000)

    bridge.notify_signal.connect(show_toast)
    set_hot_alert_callback(lambda t, m: bridge.notify_signal.emit(t, m))

    tray.show()
    launcher.open_window()

    # Monitor window close if minimize_to_tray is disabled, or show one-time tray hint
    state = {"was_open": True, "shown_tray_hint": False}

    def check_window() -> None:
        running = launcher.is_running()
        if state["was_open"] and not running:
            settings = get_settings()
            if settings.get("minimize_to_tray", "true") != "true":
                quit_all()
                return
            if not state["shown_tray_hint"]:
                state["shown_tray_hint"] = True
                tray.showMessage(
                    "HotNews vẫn đang chạy ngầm",
                    "Ứng dụng tiếp tục theo dõi tin nóng dưới khay hệ thống. Nhấp biểu tượng HN để mở lại.",
                    icon,
                    4500,
                )
        state["was_open"] = running

    monitor_timer = QTimer()
    monitor_timer.timeout.connect(check_window)
    monitor_timer.start(1500)

    return qt_app.exec()


def main() -> None:
    parser = argparse.ArgumentParser(description="HotNews Desktop Application")
    parser.add_argument("--port", type=int, default=18765, help="Local server port")
    parser.add_argument("--headless", action="store_true", help="Run server without opening desktop UI")
    args = parser.parse_args()

    httpd, actual_port = start_local_server(preferred_port=args.port, start_scheduler=True)
    if args.headless:
        print(f"HotNews server running at http://127.0.0.1:{actual_port}", flush=True)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            scheduler.stop()
            httpd.shutdown()
        return

    try:
        sys.exit(run_desktop_app(actual_port))
    finally:
        scheduler.stop()
        httpd.shutdown()


if __name__ == "__main__":
    main()
