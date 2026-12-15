# ============================================================
# main.py - 入口（静默启动：商店python.exe，无 shell 重定向）
#
# DSE 环境三条铁律：
#   A. vbs 必须 ASCII（wscript 按 GBK 解析，UTF-8 中文注释会弄死解析）
#   B. 禁用 cmd >> 重定向（cmd.exe 非白名单打不开加密日志，python 不启动）
#   C. 一切落盘由本进程写（python.exe 白名单）；
#      但 DSE 偶发把"读源文件"搞坏（SyntaxError: NUL bytes），此时
#      python 直接崩、excepthook 都来不及装 —— 所以启动第一步先装
#      崩溃捕获（只依赖内建模块，不 import 任何项目/第三方模块），
#      崩溃写"新文件"而非追加（追加到被加密的旧日志会失败）。
# ============================================================
import os
import sys
import time
import traceback

# DSE 会把新写的 .pyc 加密，下次启动读到 NUL 字节 -> SyntaxError。
# 进程内禁用字节码落盘（vbs 里也设了环境变量，这里双保险）。
sys.dont_write_bytecode = True

# ---------- 第一步：崩溃捕获（先于一切项目 import） ----------
_PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))

def _emergency_log(tag, text):
    """崩溃落盘：每次写独立文件，避开被 DSE 加密的旧日志的追加问题"""
    try:
        p = os.path.join(_PROJECT_DIR,
                         f"_crash_{time.strftime('%Y%m%d_%H%M%S')}.txt")
        with open(p, "w", encoding="utf-8", errors="replace") as f:
            f.write(f"[{time.strftime('%Y/%m/%d %H:%M:%S')}] {tag}\n{text}\n")
    except Exception:
        pass

def _early_excepthook(tp, val, tb):
    _emergency_log("CRASH", "".join(traceback.format_exception(tp, val, tb)))

sys.excepthook = _early_excepthook

# ---------- 第二步：路径与黑窗隐藏 ----------
sys.path.insert(0, _PROJECT_DIR)

try:
    import ctypes
    _hwnd = ctypes.windll.kernel32.GetConsoleWindow()
    if _hwnd:
        _buf = ctypes.create_unicode_buffer(256)
        ctypes.windll.user32.GetWindowTextW(_hwnd, _buf, 256)
        if _buf.value.startswith("CODEVConsoleHide"):
            ctypes.windll.user32.ShowWindow(_hwnd, 0)  # SW_HIDE
except Exception:
    pass

# ---------- 第三步：项目配置 ----------
try:
    import config
    try:
        os.makedirs(config.OUTPUT_DIR, exist_ok=True)
        os.makedirs(config.LENS_DIR, exist_ok=True)
    except Exception:
        pass
except Exception:
    _emergency_log("config import failed", traceback.format_exc())
    raise

# ---------- 第四步：单实例锁 ----------
import tempfile
try:
    _lock_path = os.path.join(tempfile.gettempdir(), "codev_console.lock")
    _lock = open(_lock_path, "w")
    import msvcrt
    msvcrt.locking(_lock.fileno(), msvcrt.LK_NBLCK, 1)
except OSError:
    # 已有实例：拉到前台后退出
    try:
        import ctypes
        _hwnd = ctypes.windll.user32.FindWindowW(
            None, "CODE V 优化控制台 v2.0  |  自动优化")
        if _hwnd:
            ctypes.windll.user32.ShowWindow(_hwnd, 9)   # SW_RESTORE
            ctypes.windll.user32.SetForegroundWindow(_hwnd)
    except Exception:
        pass
    sys.exit(0)

# ---------- 第五步：启动留痕 + 崩溃捕获升级到正式日志 ----------
_START_LOG = os.path.join(_PROJECT_DIR, "_start_log.txt")

def _write_start_log(text):
    try:
        with open(_START_LOG, "a", encoding="utf-8", errors="replace") as f:
            f.write(text)
    except Exception:
        # 正式日志被 DSE 加密打不开时退回独立崩溃文件
        _emergency_log("start-log append failed", text)

def _full_excepthook(tp, val, tb):
    text = "".join(traceback.format_exception(tp, val, tb))
    _write_start_log(f"[{time.strftime('%Y/%m/%d %H:%M:%S')}] CRASH\n" + text + "\n")
    _emergency_log("CRASH", text)

sys.excepthook = _full_excepthook

_write_start_log(f"[{time.strftime('%Y/%m/%d %H:%M:%S')}] "
                 f"main.py start, python={sys.executable}\n")

# ---------- 第六步：导入 GUI（.pyc 污染自愈） ----------
def _import_gui():
    try:
        from gui import CodeVGUI
        return CodeVGUI
    except SyntaxError:
        import shutil
        pc = os.path.join(_PROJECT_DIR, "__pycache__")
        try:
            shutil.rmtree(pc, ignore_errors=True)
        except Exception:
            pass
        from gui import CodeVGUI
        return CodeVGUI

try:
    _GUI = _import_gui()
except Exception:
    _emergency_log("GUI import failed", traceback.format_exc())
    _write_start_log("GUI import failed:\n" + traceback.format_exc() + "\n")
    raise

# ---------- 第七步：组件接口库启动期导入（允许失败） ----------
# 本机许可证只允许后台计算模式，组件接口库导入失败不影响使用；
# 只有真的切到组件接口时才需要它。这里失败只记日志，不再中止启动。
try:
    from cv_session import import_win32com
    _w32 = import_win32com()
    if _w32 is None:
        _write_start_log("组件接口库导入失败（不影响后台计算模式）\n")
except Exception:
    _write_start_log("组件接口库导入失败（不影响后台计算模式）：\n"
                     + traceback.format_exc() + "\n")

if __name__ == "__main__":
    try:
        _GUI().run()
    except Exception:
        text = traceback.format_exc()
        _emergency_log("GUI runtime error", text)
        _write_start_log("GUI runtime error:\n" + text + "\n")
        raise
