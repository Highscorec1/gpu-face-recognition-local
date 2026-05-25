import os
import sys
from pathlib import Path
from PySide6.QtWidgets import QApplication

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

from app.settings import ensure_project_dirs
from app_ui.windows.main_window import MainWindow


def cargar_estilo(app: QApplication):
    project_root = Path(__file__).resolve().parents[1]
    qss_path = project_root / "app_ui" / "styles" / "theme.qss"
    if qss_path.exists():
        app.setStyleSheet(qss_path.read_text(encoding="utf-8"))


def main():
    ensure_project_dirs()
    app = QApplication(sys.argv)
    app.setApplicationName("FaceNVR Local Monitor")
    cargar_estilo(app)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
