# ============================================================
# logger.py - 统一日志：写文件 + 回调给 GUI
# ============================================================
import os
import time
import threading


class Logger:
    def __init__(self, log_file, gui_callback=None):
        self.log_file = log_file
        self.gui_callback = gui_callback   # GUI 传一个 queue.put 或直接 after 投递
        self._lock = threading.Lock()

    def log(self, msg, level="信息"):
        line = f"[{time.strftime('%H:%M:%S')}] [{level}] {msg}"
        with self._lock:
            try:
                os.makedirs(os.path.dirname(self.log_file), exist_ok=True)
                with open(self.log_file, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except Exception:
                pass
        if self.gui_callback:
            try:
                self.gui_callback(line)
            except Exception:
                pass
        print(line)

    def info(self, msg):
        self.log(msg, "信息")

    def warn(self, msg):
        self.log(msg, "警告")

    def error(self, msg):
        self.log(msg, "错误")
