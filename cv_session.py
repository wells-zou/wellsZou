# ============================================================
# cv_session.py - CODE V COM 会话（专用 COM 线程 + 任务队列）
#
# 关键设计：COM 对象不能跨线程乱用，所以所有 CODE V 命令都投递到
# 一个专职 COM 线程串行执行。GUI 线程只管 submit / 查状态。
# ============================================================
import os
import queue
import sys
import threading
import importlib
import importlib.util
import ctypes
from pickle import UnpicklingError


# ------------------------------------------------------------
# win32com 导入：绕开 DSE 透明加密弄坏的 gen_py 缓存
#
# pywin32 的 gencache 在 import 时无条件读取
# %TEMP%\gen_py\<ver>\dicts.dat。本机 DSE 会把这个文件写成
# 密文/半截文件，于是抛 UnpicklingError / EOFError，整个
# win32com.client 都 import 失败。gencache 自身只捕获 OSError，
# 所以必须在 import 之前把这个文件删掉，让它走 Rebuild 分支。
# ------------------------------------------------------------

def _reset_gencache():
    """删除可能被 DSE 加密/截断的 dicts.dat（下次 import 会重建）。"""
    ver = "%d.%d" % sys.version_info[:2]
    candidates = []
    for env in ("TEMP", "TMP"):
        base = os.environ.get(env)
        if base:
            candidates.append(os.path.join(base, "gen_py", ver, "dicts.dat"))
    # 如果 gen_py 被放进了 site-packages\win32com\gen_py 也要清
    try:
        spec = importlib.util.find_spec("win32com")
        if spec and spec.origin:
            candidates.append(os.path.join(
                os.path.dirname(spec.origin), "gen_py", "dicts.dat"))
    except Exception:
        pass
    for p in candidates:
        try:
            if os.path.isfile(p):
                os.remove(p)
        except OSError:
            pass   # 被占用/没权限就算了，import 失败还有重试


def _purge_win32com_modules():
    """清掉半途导入的 win32com 模块，保证下次是干净导入。"""
    for name in [m for m in list(sys.modules)
                 if m == "win32com" or m.startswith("win32com.")]:
        sys.modules.pop(name, None)
    importlib.invalidate_caches()


def import_win32com(retries=5):
    """启动期导入 win32com.client（带自愈重试）。

    本机 DSE 透明加密会搞坏两类东西：
    1. gen_py\\dicts.dat 被加密或截断 -> UnpicklingError / EOFError
       对策：import 前删掉它，失败后清模块再重试
    2. 偶发把读 .py 的字节流搞坏 -> SyntaxError: null bytes
       对策：清 __pycache__ 后小睡重试（文件本身是好的）
    """
    if "win32com.client" in sys.modules:
        return sys.modules["win32com.client"]

    for i in range(retries):
        _reset_gencache()
        try:
            import win32com.client
            return sys.modules["win32com.client"]
        except ImportError as e:
            # 真没装 pywin32 / pyd 缺失：重试无用
            raise RuntimeError(f"组件接口库导入失败（pywin32 未正确安装）：{e}")
        except (UnpicklingError, EOFError, ValueError, OSError):
            # 缓存被 DSE 弄坏：清模块，下一轮 import 前会再删缓存
            _purge_win32com_modules()
        except SyntaxError:
            # DSE 瞬时读坏源文件（NUL bytes）：清 pyc 再读
            for m in [k for k in list(sys.modules) if k.startswith("win32com")]:
                sys.modules.pop(m, None)
            importlib.invalidate_caches()
        except Exception:
            # 其它怪错也清干净重试，最后一次仍然失败就抛出去
            _purge_win32com_modules()
            if i == retries - 1:
                raise
        import time
        time.sleep(0.5)

    raise RuntimeError(
        "组件接口库导入失败（已重试 %d 次，加密缓存反复损坏）。"
        "请关闭本程序后重新启动。" % retries)


def is_ascii_path(path):
    return bool(path) and all(ord(c) < 128 for c in str(path))


def get_short_path(path):
    """转 8.3 短路径（CODE V 老程序不吃中文/空格路径）。

    注意：本机可能关闭了 8.3 名称生成，GetShortPathName 会原样返回
    中文长路径。调用方必须再用 is_ascii_path 检查一次。
    """
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, 1024)
    return buf.value if n else path


class CVSession:
    def __init__(self, progid, starting_dir, command_timeout_ms,
                 max_text_buffer, logger, ascii_fallback_dir=None,
                 batch_exe=None, batch_timeout_s=None, prefer_batch=False):
        self.progid = progid
        self.starting_dir = starting_dir
        self.command_timeout_ms = command_timeout_ms
        self.max_text_buffer = max_text_buffer
        self.log = logger
        # StartingDirectory 只能给 CODE V 纯 ASCII 路径。
        # 8.3 短路径不可用时退回到这个目录（通常是 C:\CVUSER）。
        self.ascii_fallback_dir = ascii_fallback_dir
        # COM 被许可证拒绝时，改走 codev.exe -b 批处理
        self.batch_exe = batch_exe
        self.batch_timeout_s = batch_timeout_s or (command_timeout_ms // 1000)
        self.batch_work_dir = None
        self.prefer_batch = prefer_batch

        self._jobs = queue.Queue()
        self._thread = None
        self._cv = None            # 只在 COM 线程内访问
        self._running = False
        self._connected = False
        self.mode = "com"          # "com" | "batch"
        self._com_blocked = False  # COM 确认被许可证挡住后不再重试

    # ---------- 对外（GUI 线程调用） ----------

    @property
    def is_connected(self):
        # 批处理模式没有 COM 对象，_cv 为 None，但连接是有效的
        return self._connected

    def start(self, on_done=None):
        """启动 COM 线程并连接 CODE V。on_done(ok, msg) 回调。"""
        if self.is_connected:
            if on_done:
                on_done(True, "已连接")
            return
        # 刚点过"断开"时旧线程可能还在退出，等它收尾，别把新任务塞进旧队列
        if self._thread is not None and self._thread.is_alive() and not self._running:
            self._thread.join(2.0)
        # 上一次连接失败时线程可能还活着，直接复用，不要开第二条
        if self._thread is None or not self._thread.is_alive():
            self._jobs = queue.Queue()      # 丢弃旧队列里的残留任务
            self._thread = threading.Thread(target=self._worker, daemon=True)
            self._running = True
            self._thread.start()
        self.submit(self._job_start, on_done)

    def stop(self, on_done=None):
        if not self._running:
            self._connected = False
            if on_done:
                on_done(True, "未连接")
            return
        self.submit(self._job_stop, on_done)
        self._running = False
        self._connected = False
        self._jobs.put(None)       # 让线程退出

    def submit(self, job, on_done=None):
        """job(cv, session) 在 COM 线程里执行，返回值/异常交给 on_done"""
        if not self.is_connected and job not in (self._job_start, self._job_stop):
            if on_done:
                on_done(False, "未连接 CODE V")
            return
        self._jobs.put((job, on_done))

    # ---------- COM 线程内部 ----------

    def _worker(self):
        while True:
            item = self._jobs.get()
            if item is None:
                break
            job, on_done = item
            ok, result = True, None
            try:
                result = job(self._cv, self)
            except Exception as e:
                # 带完整堆栈：DSE 加密环境下的 SyntaxError 等怪错必须能定位文件
                import traceback
                ok, result = False, (
                    f"{type(e).__name__}: {e}\n"
                    f"--- traceback ---\n{traceback.format_exc()}")
                if job == self._job_start:
                    self._connected = False
                self.log.error(str(result))
            if on_done:
                try:
                    on_done(ok, result)
                except Exception:
                    pass

    def _pick_starting_dir(self):
        """返回 CODE V 能接受的纯 ASCII 工作目录。"""
        short = get_short_path(self.starting_dir)
        if is_ascii_path(short):
            return short
        fb = self.ascii_fallback_dir
        if fb:
            fb_short = get_short_path(fb)
            if is_ascii_path(fb_short):
                self.log.warn(
                    f"工作目录含中文且 8.3 短路径不可用，"
                    f"改用 {fb_short}")
                return fb_short
        raise RuntimeError(
            "CODE V 的工作目录只能是纯英文路径，"
            f"但 {self.starting_dir!r} 含中文，且没有可用的英文备用目录。"
            "请在 config.py 里把 LENS_DIR 设为纯英文路径（如 C:\\CVUSER）。")

    def _start_batch_mode(self):
        """切到 codev.exe -b 批处理通道。"""
        import batch_engine
        work = self.ascii_fallback_dir or self.starting_dir
        if not is_ascii_path(work):
            raise RuntimeError(
                f"批处理工作目录必须是纯 ASCII 路径: {work!r}")
        ok, detail = batch_engine.probe(
            self.batch_exe, work,
            min(self.batch_timeout_s, 180), self.log)
        if not ok:
            raise RuntimeError(f"后台计算自检失败：{detail}")
        self.mode = "batch"
        self.batch_work_dir = work
        self._cv = None
        self._connected = True
        self.log.info(detail + " | 已连接（后台计算模式）")
        return "已连接（后台计算模式）"

    def _job_start(self, cv, session):
        # 本机 COM 已被许可证锁死：优先走批处理，避免每次连接都撞 COM
        # （每次都会让 codevm.exe 崩溃一次并生成 ~180MB 转储）
        if self.batch_exe and self.prefer_batch:
            try:
                return self._start_batch_mode()
            except Exception as be:
                self.log.warn(f"后台计算优先失败，尝试组件接口：{be}")

        # 已经确认组件接口被许可证挡住时，不再反复启动 codevm
        # （每次都会崩溃转储）
        if self._com_blocked and self.batch_exe:
            self.log.info("组件接口已标记不可用，直接使用后台计算模式")
            return self._start_batch_mode()

        # 运行期才 import 会踩 DSE 瞬时读坏文件的坑；这里复用启动期模块
        win32 = import_win32com()
        if win32 is None:
            raise RuntimeError("组件接口库导入失败（文件被 DSE 偶发损坏）。")
        # dynamic Dispatch 绕开 gen_py 缓存（早绑定缓存曾导致属性缺失）
        cv = win32.dynamic.Dispatch(self.progid)
        short = self._pick_starting_dir()
        cv.StartingDirectory = short
        cv.CommandTimeout = self.command_timeout_ms
        cv.MaxTextBufferSize = self.max_text_buffer
        try:
            cv.StartCodeV()
        except Exception as e:
            msg = str(e)
            is_lm = ("LM Error" in msg or "clock tamper" in msg.lower()
                     or "Error[26]" in msg)
            if not self.batch_exe:
                if is_lm:
                    self.log.error(
                        "CODE V 许可证拒绝启动：检测到系统时钟异常"
                        "（clock tamper detection）。这不是脚本问题，"
                        "需要向 Synopsys 申请补丁码。")
                raise
            if is_lm:
                self.log.warn(
                    "组件接口被许可证拒绝（检测到系统时钟异常），"
                    "自动改用 CODE V 后台计算模式")
            else:
                self.log.warn(
                    f"组件接口启动失败（{type(e).__name__}），"
                    "尝试 CODE V 后台计算模式")
            self._com_blocked = True
            return self._start_batch_mode()
        self._cv = cv
        self._connected = True
        # Version 属性不一定存在，读不到不阻塞连接
        try:
            ver = cv.Version
        except Exception:
            ver = "11.4"
        self.log.info(f"CODE V 已连接：{ver} ｜ 工作目录：{short}")
        return f"已连接 {ver}"

    def _job_stop(self, cv, session):
        try:
            if cv is not None:
                cv.StopCodeV()
        except Exception as e:
            self.log.warn(f"断开连接时出现异常：{e}")
        self._cv = None
        self._connected = False
        return "已断开"

    # ---------- 常用任务（供 optimizer / GUI 直接 submit） ----------

    def job_command(self, cmd):
        def _f(cv, session):
            return cv.Command(cmd)
        return _f

    def job_evaluate(self, expr):
        def _f(cv, session):
            return cv.EvaluateExpression(expr)
        return _f

    def job_run_seq(self, seq_name):
        def _f(cv, session):
            return cv.Command(f"in {seq_name}")
        return _f
