"""Entry point aplikasi ProcessMiningAnalyzer.

Jalankan: python main.py
"""

import os

# Progress bar tqdm PM4Py (mis. "parsing log, completed traces") hanya tampilan terminal: matikan
# sedini mungkin, sebelum PM4Py ter-import pertama kali. Diwarisi juga oleh proses anak evaluasi.
os.environ["PM4PY_SHOW_PROGRESS_BAR"] = "False"

import sys  # noqa: E402
import warnings  # noqa: E402

warnings.filterwarnings("ignore", category=UserWarning, module="pm4py")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def force_light_theme(app):
    """Selalu pakai tema terang agar tampilan konsisten walau Windows memakai dark mode."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPalette

    try:  # Qt >= 6.8: abaikan color scheme sistem operasi
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    except AttributeError:
        pass
    app.setStyle("Fusion")
    p = QPalette()
    white, text = QColor("#ffffff"), QColor("#1f1f1f")
    p.setColor(QPalette.Window, QColor("#f0f0f0"))
    p.setColor(QPalette.WindowText, text)
    p.setColor(QPalette.Base, white)
    p.setColor(QPalette.AlternateBase, QColor("#f5f7f7"))
    p.setColor(QPalette.Text, text)
    p.setColor(QPalette.Button, QColor("#e8e8e8"))
    p.setColor(QPalette.ButtonText, text)
    p.setColor(QPalette.ToolTipBase, white)
    p.setColor(QPalette.ToolTipText, text)
    p.setColor(QPalette.PlaceholderText, QColor("#888888"))
    p.setColor(QPalette.Highlight, QColor("#2f80c4"))
    p.setColor(QPalette.HighlightedText, white)
    p.setColor(QPalette.Link, QColor("#0b5e8a"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor("#9a9a9a"))
    app.setPalette(p)


def main():
    from PySide6.QtWidgets import QApplication

    from gui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("ProcessMiningAnalyzer")
    force_light_theme(app)
    win = MainWindow()
    win.show()
    code = app.exec()
    # pengaman: MainWindow.closeEvent sudah menunggu semua job; jangan biarkan worker masih
    # meng-emit sinyal saat objek Qt dihapus (RuntimeError: Signal source has been deleted)
    from PySide6.QtCore import QThreadPool
    QThreadPool.globalInstance().waitForDone()
    sys.exit(code)


if __name__ == "__main__":
    main()
