from datetime import datetime
from PySide6.QtWidgets import QTextEdit


class LogConsole(QTextEdit):
    def __init__(self):
        super().__init__()
        self.setReadOnly(True)

    def write(self, text: str):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.append(f"[{timestamp}] {text}")

    def clear_log(self):
        self.clear()
