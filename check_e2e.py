# -*- coding: utf-8 -*-
"""端到端验证：走 Optimizer.job_full_run 完整跑一轮 AUT 优化。
不经过 GUI,直接模拟 COM 线程里的执行路径。
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
from cv_session import CVSession, get_short_path
from optimizer import Optimizer

class ConsoleLogger:
    def info(self, m): print(f"[INFO] {m}", flush=True)
    def warn(self, m): print(f"[WARN] {m}", flush=True)
    def error(self, m): print(f"[ERROR] {m}", flush=True)

log = ConsoleLogger()
session = CVSession(config.PROGID, config.LENS_DIR,
                    config.COMMAND_TIMEOUT_MS, config.MAX_TEXT_BUFFER, log,
                    ascii_fallback_dir=config.LENS_DIR,
                    batch_exe=config.CODEV_EXE,
                    batch_timeout_s=config.COMMAND_TIMEOUT_MS // 1000,
                    prefer_batch=getattr(config, "PREFER_BATCH", False))

start_state = {}

def on_start(ok, msg):
    start_state["ok"] = ok
    start_state["msg"] = msg
    print(f"start -> ok={ok} msg={msg}", flush=True)

session.start(on_start)

# 等连接完成（start 是异步投递的）
import time
for _ in range(120):
    if start_state:
        break
    time.sleep(1)
else:
    print("FAIL: 连接超时", flush=True)
    sys.exit(1)
if not start_state.get("ok"):
    print(f"FAIL: 连接失败: {start_state.get('msg')}", flush=True)
    sys.exit(1)
print("connected", flush=True)

opt = Optimizer(session, log)
params = dict(config.DEFAULTS)
params["mxc"] = "10"     # 快速验证用小循环数
params["mnc"] = "2"
params["save_name"] = "e2e_test"   # 不覆盖 cooke1_opt.len

result_box = {}

def on_run(ok, result):
    result_box["ok"] = ok
    result_box["result"] = result

session.submit(opt.job_full_run(params), on_run)

for _ in range(600):
    if result_box:
        break
    time.sleep(1)
else:
    print("FAIL: 优化超时 (10分钟)", flush=True)
    sys.exit(1)

if not result_box["ok"]:
    print(f"FAIL: 优化失败: {result_box['result']}", flush=True)
    sys.exit(1)

r = result_box["result"]
print(f"ERF  = {r['erf']}", flush=True)
print(f"EFL  = {r['efl']}", flush=True)
print(f"耗时 = {r['elapsed']}s", flush=True)
print(f"len  = {r['len_file']}  存在={os.path.exists(r['len_file'])}", flush=True)

session.stop(lambda ok, msg: print(f"stop -> {msg}", flush=True))
time.sleep(2)
print("E2E ALL OK", flush=True)
