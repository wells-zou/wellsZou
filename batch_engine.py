# ============================================================
# batch_engine.py - CODE V 批处理(-b)通道
#
# 本机 Sentinel 许可证的 COM 路径(cvcommand.exe/codevm.exe)会被
# 拒绝（clock tamper, Error[26]），但手动 codev.exe 和它的批处理
# 模式走的是另一条许可路径，实测可用。
#
# 原理：把命令写成 .seq，用 `codev.exe -b xxx.seq` 执行，
# 结果用 OUT 重定向到 .lis，再由 python 读回。全程不碰 COM。
#
# 注意：.seq/.lis 必须放纯 ASCII 目录（C:\CVUSER），CODE V 不认
# 中文路径；python 写的 .seq 本机实测落盘是明文，CODE V 能读。
# ============================================================
import os
import re
import time
import subprocess

_RAY_ERROR_RE = re.compile(r"RAY\s+ERROR\s*:", re.I)
_RAY_MISS_SURF_RES = (
    re.compile(r"MISS\s*\(\s*(\d+)\s*\)", re.I),
    re.compile(r"MISS\s+(\d+)\b", re.I),
)


class BatchError(RuntimeError):
    pass


CREATE_NO_WINDOW = 0x08000000


def run_seq(exe, work_dir, seq_lines, tag, timeout_s, log):
    """写 <work_dir>/<tag>.seq -> codev.exe -b 执行 -> 返回 <tag>.lis 文本。"""
    os.makedirs(work_dir, exist_ok=True)
    seq_path = os.path.join(work_dir, tag + ".seq")
    lis_path = os.path.join(work_dir, tag + ".lis")
    out_arg = work_dir.replace("\\", "/") + "/" + tag + ".lis"

    lines = [f"OUT {out_arg}"] + [str(x) for x in seq_lines]
    try:
        with open(seq_path, "w", encoding="ascii", errors="replace",
                  newline="\r\n") as f:
            f.write("\n".join(lines) + "\n")
    except OSError as e:
        raise BatchError(f"写批处理文件失败: {seq_path}: {e}")

    try:
        if os.path.exists(lis_path):
            os.remove(lis_path)
    except OSError:
        pass
    # CODE V 遇到已存在的 .lis 会保留成 tag.N.lis，清掉旧编号避免堆积
    try:
        import glob
        for old in glob.glob(os.path.join(work_dir, tag + ".*.lis")):
            try:
                os.remove(old)
            except OSError:
                pass
    except Exception:
        pass

    log.info(f"后台执行：{seq_path}")
    t0 = time.time()
    try:
        p = subprocess.run(
            [exe, "-b", seq_path],
            cwd=work_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout_s,
            creationflags=CREATE_NO_WINDOW,
        )
        rc = p.returncode
    except subprocess.TimeoutExpired:
        raise BatchError(f"CODE V 后台计算超时（{timeout_s} 秒）")
    except FileNotFoundError:
        raise BatchError(f"找不到 CODE V 可执行文件：{exe}")
    except OSError as e:
        raise BatchError(f"启动 CODE V 后台计算失败：{e}")

    log.info(
        f"后台计算结束：返回码 {rc}（本机加密狗退出码，仅供参考），"
        f"用时 {time.time() - t0:.1f} 秒")
    if not os.path.exists(lis_path):
        raise BatchError(
            "CODE V 没有生成输出文件（可能是许可证或路径问题）。"
            f"可查看 {work_dir} 下的 {tag}.seq")
    with open(lis_path, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8", errors="replace")
    # CODE V 运行时会留下 tag.N.lis 编号副本，读完即清，避免堆积
    try:
        import glob
        for old in glob.glob(os.path.join(work_dir, tag + ".*.lis")):
            try:
                os.remove(old)
            except OSError:
                pass
    except Exception:
        pass
    return text


def last_number(text, pattern):
    """取文本中最后一个匹配的浮点数。"""
    ms = re.findall(pattern, text)
    if not ms:
        return None
    try:
        return float(ms[-1])
    except (TypeError, ValueError):
        return None


def ray_error_lines(text):
    """挑出 CODE V 的 RAY ERROR 行（光线缺失/追迹失败）。

    典型输出：
        RAY ERROR: MISS( 12)   1
        RAY ERROR: MISS  9
    AUT 会把缺失的光线从误差函数里剔除，所以“误差函数变小”可能只是
    光线跑丢了，必须单独提示。
    """
    return [ln.strip() for ln in (text or "").splitlines()
            if _RAY_ERROR_RE.search(ln)]


def ray_error_surfaces(text):
    """从 RAY ERROR 行里解析缺失的面号（去重、保持出现顺序）。"""
    surfaces = []
    for line in ray_error_lines(text):
        for rx in _RAY_MISS_SURF_RES:
            m = rx.search(line)
            if m:
                try:
                    s = int(m.group(1))
                except (TypeError, ValueError):
                    continue
                if s not in surfaces:
                    surfaces.append(s)
                break
    return surfaces


def error_lines(text, limit=5):
    """挑出 .lis 里的错误行。

    注意 CODE V 的 AUT 输出里有一节标题叫 "ERROR FUNCTION CONSTRUCTION"，
    它不是错误，必须排除；只认 "ERROR -" / "ERROR:" / "FATAL" 这类。
    """
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        low = s.lower()
        is_err = (re.match(r"^(?:ERROR|FATAL)\b\s*[-:]", s, re.I) is not None
                  or "unable to restore" in low
                  or "restore operation failed" in low
                  or "unrecognized file specifier" in low
                  or "ray failure" in low)
        if is_err:
            out.append(s)
            if len(out) >= limit:
                break
    return out


def probe(exe, work_dir, timeout_s, log):
    """连接前自检批处理通道。返回 (ok, detail)。"""
    try:
        text = run_seq(exe, work_dir,
                       ["RES cv_lens:cooke1", "EVA (EFL)"],
                       "_py_probe", timeout_s, log)
    except Exception as e:
        return False, str(e)
    efl = last_number(text, r"\(EFL\)\s*=\s*([-+0-9.eE]+)")
    if efl is None:
        errs = error_lines(text)
        return False, "后台计算没有返回有效焦距：" + (
            " | ".join(errs) or text[:200])
    return True, f"后台计算通道正常（测试镜头有效焦距 {efl:.6g}）"
