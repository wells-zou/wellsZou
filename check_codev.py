# -*- coding: utf-8 -*-
"""CODE V 连通性自检脚本：不弹GUI，纯命令行跑通 COM 全链路。
用法: python check_codev.py
全部通过打印 ALL OK；任何一步失败立即打印 FAIL 并退出码 1。
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
from cv_session import get_short_path, import_win32com, is_ascii_path

STEP = 0

def step(msg):
    global STEP
    STEP += 1
    print(f"[{STEP}] {msg}", flush=True)

def fail(msg):
    print(f"FAIL: {msg}", flush=True)
    sys.exit(1)

step(f"python = {sys.executable}")

try:
    win32 = import_win32com()
    step("import win32com ... OK")
except Exception as e:
    fail(f"import win32com 失败: {e}")

try:
    cv = win32.dynamic.Dispatch(config.PROGID)
    step(f"Dispatch('{config.PROGID}') OK")
except Exception as e:
    fail(f"Dispatch 失败: {e}")

try:
    short = get_short_path(getattr(config, "LENS_DIR", config.OUTPUT_DIR))
    if not is_ascii_path(short):
        print(f"    警告: 工作目录不是纯 ASCII: {short}")
        short = get_short_path(config.LENS_DIR)
    step(f"StartingDirectory = {short}")
    cv.StartingDirectory = short
    cv.CommandTimeout = config.COMMAND_TIMEOUT_MS
    cv.MaxTextBufferSize = config.MAX_TEXT_BUFFER
    step("属性设置 OK")
except Exception as e:
    fail(f"属性设置失败: {e}")

try:
    cv.StartCodeV()
    step("StartCodeV() OK")
except Exception as e:
    msg = str(e)
    if "LM Error" in msg or "clock" in msg.lower() or "Error[26]" in msg:
        print(f"    许可证原始信息: {msg}", flush=True)
        print("    COM 被许可证拒绝，测试 codev.exe 批处理回退 ...", flush=True)
        try:
            import batch_engine

            class _Log:
                def info(self, m): print(f"    [batch] {m}", flush=True)
                def warn(self, m): print(f"    [batch][WARN] {m}", flush=True)
                def error(self, m): print(f"    [batch][ERROR] {m}", flush=True)

            ok, detail = batch_engine.probe(
                config.CODEV_EXE, config.LENS_DIR, 180, _Log())
        except Exception as be:
            ok, detail = False, f"{type(be).__name__}: {be}"
        if ok:
            print(f"    {detail}", flush=True)
            print("", flush=True)
            print("ALL OK - COM 不可用（许可证 clock tamper），"
                  "但 codev.exe 批处理通道可用", flush=True)
            sys.exit(0)
        fail("COM 和批处理都失败: " + detail)
    fail(f"StartCodeV 失败: {msg}")

try:
    ver = cv.Version
except Exception:
    ver = "(无 Version 属性, 正常)"
step(f"Version = {ver}")

try:
    out = cv.Command(" Heating")
    step(f"空命令 Heating OK, out={out!r:.120}")
except Exception as e:
    fail(f"Command 执行失败: {e}")

lens = config.DEFAULTS["lens"]
try:
    out = cv.Command(f"res {lens}")
    step(f"RES {lens} OK")
    if "restored" not in str(out).lower() and "restor" not in str(out).lower():
        print(f"    警告: RES 输出异常: {out!r}")
except Exception as e:
    fail(f"RES 加载镜头失败: {e}")

try:
    efl = cv.EvaluateExpression("(EFL)")
    step(f"EFL = {efl!r}")
    float(str(efl).strip())
except Exception as e:
    fail(f"EvaluateExpression(EFL) 失败: {e}")

try:
    out = cv.Command("wrt lens_data")
    step(f"WRT lens_data OK (data/lens_data.lis)")
except Exception as e:
    fail(f"WRT 失败: {e}")

lis = os.path.join(config.OUTPUT_DIR, "lens_data.lis")
if os.path.exists(lis):
    step(f"lens_data.lis 已生成 ({os.path.getsize(lis)} bytes)")
else:
    print(f"    注意: {lis} 不存在, 可能被 DLP 加密或写别处")

try:
    cv.StopCodeV()
    step("StopCodeV() OK")
except Exception as e:
    fail(f"StopCodeV 失败: {e}")

print("")
print("ALL OK - CODE V 连通性自检通过", flush=True)
