import subprocess
import sys
from pathlib import Path
from PySide6.QtCore import QObject, Signal, QThread


class ProcessWorker(QObject):
    output = Signal(str)
    finished = Signal(int)

    def __init__(self, command, cwd):
        super().__init__()
        self.command = command
        self.cwd = cwd
        self.process = None
        self._stop_requested = False

    def run(self):
        try:
            self.process = subprocess.Popen(
                self.command,
                cwd=str(self.cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                encoding="utf-8",
                errors="replace",
            )
            for line in self.process.stdout:
                if self._stop_requested:
                    break
                self.output.emit(line.rstrip())
            code = self.process.wait()
        except Exception as exc:
            self.output.emit(f"[ERROR] {exc}")
            code = -1
        self.finished.emit(code)

    def stop(self):
        self._stop_requested = True
        if self.process and self.process.poll() is None:
            try:
                self.process.terminate()
            except Exception:
                pass


class ProcessController(QObject):
    output = Signal(str)
    finished = Signal(int)

    def __init__(self, cwd: Path):
        super().__init__()
        self.cwd = cwd
        self.thread = None
        self.worker = None

    def is_running(self):
        return self.thread is not None and self.thread.isRunning()

    def start(self, command):
        if self.is_running():
            self.output.emit("[WARN] Ya existe un proceso en ejecución.")
            return False
        self.thread = QThread()
        self.worker = ProcessWorker(command, self.cwd)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.output.connect(self.output)
        self.worker.finished.connect(self._on_finished)
        self.thread.start()
        return True

    def stop(self):
        if self.worker:
            self.worker.stop()
            self.output.emit("[INFO] Solicitud de detención enviada.")

    def _on_finished(self, code):
        self.finished.emit(code)
        if self.thread:
            self.thread.quit()
            self.thread.wait()
        self.thread = None
        self.worker = None


def python_executable():
    return sys.executable
