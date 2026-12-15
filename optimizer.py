# ============================================================
# optimizer.py - 优化流程编排：生成命令 -> 分段执行 -> 读结果 -> 落盘
# 全部以任务形式投到专用线程执行，界面只负责显示和收结果。
#
# 重要改动（v2.0）：
#   1. 优化按“段”执行，每段最多 MAX_CYCLES_PER_BLOCK 次循环，
#      每段结束立即保存镜头。这样即使 CODE V 中途被许可证/加密狗
#      中断，前面已经算好的结果也不会丢。
#   2. 优化完成的镜头会复制到“输出目录\lens”，并生成一份
#      可直接双击用浏览器打开的优化报告。
#   3. 界面和日志全部使用完整中文名称。
# ============================================================
import os
import csv
import html
import math
import re
import shutil
import time

import config
import seq_builder
import batch_engine


class Optimizer:
    def __init__(self, session, logger, out_dir=None):
        self.session = session
        self.log = logger
        self.out_dir = out_dir or config.OUTPUT_DIR
        # 镜头交换目录 = C:\CVUSER（纯英文路径，CODE V 可读可写）
        self.lens_dir = getattr(config, "LENS_DIR", "C:\\CVUSER")
        # 结果镜头副本目录（中文路径也没关系，CODE V 不读它）
        self.result_lens_dir = getattr(
            config, "OUTPUT_LENS_DIR", os.path.join(self.out_dir, "lens"))

    # ---------- 小工具 ----------

    @staticmethod
    def _safe_save_name(name):
        """保存文件名：去掉 .len 后缀，非英文字符/非法字符换成 _。"""
        name = str(name or "").strip()
        if name.lower().endswith(".len"):
            name = name[:-4]
        name = "".join(
            c if (33 <= ord(c) < 127 and c not in '\\/:*?"<>|') else "_"
            for c in name)
        return name or "opt_result"

    @staticmethod
    def _display_name(name):
        """给人看的名称：保留中文，只去掉 Windows 文件名非法字符。"""
        name = str(name or "").strip()
        if name.lower().endswith(".len"):
            name = name[:-4]
        name = "".join(
            c for c in name if c not in '\\/:*?"<>|').strip()
        return name or "优化结果"

    @staticmethod
    def _to_float(raw):
        try:
            return float(str(raw).strip())
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _to_int(value, default):
        try:
            return int(float(str(value).strip()))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _truthy(value):
        return str(value).strip().lower() in (
            "1", "true", "yes", "y", "on", "是", "开")

    @staticmethod
    def _fmt(value, digits=6):
        if value is None or value == "":
            return "—"
        try:
            return f"{float(value):.{digits}g}"
        except (TypeError, ValueError):
            return str(value)

    def _chunk_plan(self, params):
        """把总循环次数拆成若干段，每段不超过单段上限。"""
        total = max(1, self._to_int(params.get("mxc"), 50))
        min_cycles = max(1, self._to_int(params.get("mnc"), 2))
        cap = max(1, self._to_int(
            getattr(config, "MAX_CYCLES_PER_BLOCK", 10), 10))
        block = self._to_int(params.get("chunk_cycles"), cap)
        block = max(1, min(block, cap, total))
        chunks = []
        done = 0
        while done < total:
            n = min(block, total - done)
            chunks.append(n)
            done += n
        return chunks, min_cycles

    def _apply_image_height_fields(self, params, field_count):
        """把“全视场像高”转成 CODE V 的“真实像高”视场。

        CODE V 里像高不是 AUT 的约束项，而是视场类型：
        用“YRI 0 ... 最大值”把各视场设成真实像高，优化时
        主光线就会稳定落在指定像高上。
        """
        image_height = str(params.get("img_height", "")).strip()
        if not image_height:
            return params
        # 用户已经在“视场与主光线”页显式填了视场值，优先用用户的
        if (params.get("field_enable") == "1"
                and params.get("field_values")):
            return params
        try:
            max_height = float(image_height)
        except (TypeError, ValueError):
            return params
        count = max(1, self._to_int(field_count, 3))
        values = seq_builder.auto_image_height_values(
            max_height, count)
        if not values:
            return params
        result = dict(params)
        result["field_enable"] = "1"
        result["field_type"] = "真实像高"
        result["field_values"] = " ".join(
            f"{v:.8g}" for v in values)
        self.log.info(
            "已按真实像高等间隔重设视场："
            + "、".join(f"{v:.4g}" for v in values)
            + " 毫米")
        return result

    # ---------- 对外任务 ----------

    def job_full_run(self, params):
        def _run(cv, session):
            if getattr(session, "mode", "com") == "batch":
                return self._full_run_batch(params, session)
            return self._full_run_com(params, cv)
        return _run

    # ---------- 后台计算（codev.exe -b） ----------

    def _batch_run(self, session, seq_lines, tag):
        return batch_engine.run_seq(
            session.batch_exe, session.batch_work_dir,
            seq_lines, tag, session.batch_timeout_s, self.log)

    @staticmethod
    def _lis_table(text):
        """取 .lis 里最后一条 LIS 之后的镜头表。"""
        marker = "CODE V> LIS"
        idx = text.rfind(marker)
        if idx < 0:
            return text[-10000:] if text else ""
        return text[idx + len(marker):].strip()

    def _prepare_lens_batch(self, lens):
        """把镜头参数换成后台计算能吃的形式（英文绝对路径 + 可定位）。"""
        lens = str(lens or "").strip()
        if not lens:
            return lens
        # 相对路径（含分隔符）按项目目录解析成绝对路径
        if (("/" in lens or "\\" in lens) and not os.path.isabs(lens)
                and ":" not in lens):
            cand = os.path.join(config.PROJECT_DIR, lens.replace("/", "\\"))
            if os.path.exists(cand):
                lens = cand
        # 裸文件名：后台计算不会在工作目录里找，必须给绝对路径
        if ":" not in lens and "/" not in lens and "\\" not in lens:
            cand = os.path.join(self.lens_dir, lens)
            if not os.path.exists(cand) and not lens.lower().endswith(".len"):
                if os.path.exists(cand + ".len"):
                    cand = cand + ".len"
            if os.path.exists(cand):
                return cand.replace("\\", "/")
        # 中文路径/文件名会被 CODE V 截断，复制到 CVUSER 改英文名
        if any(ord(c) > 127 for c in lens):
            import shutil as _shutil
            src = lens.replace("/", "\\")
            if os.path.exists(src):
                base = os.path.basename(src)
                if any(ord(c) > 127 for c in base):
                    base = "picked_lens.len"
                dst = os.path.join(self.lens_dir, base)
                try:
                    _shutil.copy2(src, dst)
                    return dst.replace("\\", "/")
                except Exception as e:
                    self.log.warn(f"复制镜头到 C:\\CVUSER 失败：{e}")
        return lens

    def _validate_lens_batch(self, session, lens):
        """优化前先单独载入一次，加载失败立刻报错，避免在空系统上假优化。

        同时读取镜头视场数量，像高/主光线角约束会自动按最后一场计算。
        """
        text = self._batch_run(
            session, [f"RES {lens}", "EVA (EFL)", "EVA (NUM F)"],
            "_py_res")
        low = text.lower()
        ok = ("has been restored" in low)
        if not ok or "unrecognized file specifier" in low:
            errs = batch_engine.error_lines(text) or [text.strip()[:200]]
            raise RuntimeError(
                f"镜头载入失败：{lens} | " + " | ".join(errs[:3]))
        efl = batch_engine.last_number(
            text, r"\(EFL\)\s*=\s*([-+0-9.eE]+)")
        numf = batch_engine.last_number(
            text, r"\(NUM F\)\s*=\s*([0-9]+)")
        self.log.info(f"镜头载入成功：{lens}（当前有效焦距 {self._fmt(efl)} 毫米）")
        return text, (int(numf) if numf else 0)

    def _full_run_batch(self, params, session):
        t0 = time.time()
        raw_save = str(params.get("save_name", "")).strip()
        save_name = self._safe_save_name(raw_save)
        display_name = self._display_name(raw_save)
        if save_name != raw_save:
            self.log.warn(
                f"保存名称 {raw_save!r} 含中文或特殊字符，"
                f"改用英文名称 {save_name!r}（输出目录里仍会保留该名称）")

        lens = self._prepare_lens_batch(params.get("lens"))
        if not lens:
            raise RuntimeError("没有指定要优化的镜头文件")

        chunks, min_cycles = self._chunk_plan(params)
        runid = time.strftime("%Y%m%d_%H%M%S")

        self.log.info("=" * 58)
        self.log.info(f"开始优化：{lens}")
        self.log.info(
            f"目标有效焦距：{params.get('efl_target')} 毫米；"
            f"最大循环：{params.get('mxc')} 次；"
            f"最小循环：{params.get('mnc')} 次；"
            f"分 {len(chunks)} 段执行（每段最多 {max(chunks)} 次）")
        # 视场数量：优先用“视场设置”列表，否则用镜头实际视场数
        _, detected_fields = self._validate_lens_batch(session, lens)
        params = dict(params)
        if (params.get("field_enable") == "1"
                and params.get("field_values")):
            field_count = len(seq_builder._parse_values(
                params.get("field_values")))
        else:
            field_count = detected_fields or self._to_int(
                params.get("field_count"), 3)
        params["field_count"] = str(max(1, field_count))
        self.log.info(
            f"本次按第 {params['field_count']} 视场（最大视场）"
            f"计算像高和主光线角")
        params = self._apply_image_height_fields(
            params, params["field_count"])

        input_lens = lens
        saved_path = ""
        last_text = ""
        last_lines = []
        erf = efl = fno = None
        img_height = cra = None
        table = ""
        cycles_done = 0
        records = []
        warning = ""
        ray_error_total = 0
        ray_surfaces = []
        warned_no_aperture = False

        for index, cycles in enumerate(chunks, 1):
            this_min = min(min_cycles, cycles)
            tag = f"_py_opt_p{index:02d}"
            save_base = f"C:/CVUSER/{save_name}_p{index:02d}_{runid}"
            out_lis = f"C:/CVUSER/{tag}.lis"
            lines = seq_builder.build_chunk_lines(
                params, input_lens, out_lis, save_base,
                cycles, this_min, include_fields=True)
            last_lines = lines

            self.log.info(
                f"第 {index}/{len(chunks)} 段开始："
                f"计划执行 {cycles} 次循环（最少 {this_min} 次）")
            try:
                text = self._batch_run(session, lines, tag)
            except Exception as e:
                warning = f"第 {index} 段执行中断：{e}"
                self.log.error(warning)
                if saved_path:
                    self.log.warn(
                        f"已保留第 {index - 1} 段结果：{saved_path}")
                break

            last_text = text
            chunk_ray_lines = batch_engine.ray_error_lines(text)
            chunk_ray_surfaces = batch_engine.ray_error_surfaces(text)
            chunk_ray_count = len(chunk_ray_lines)
            ray_error_total += chunk_ray_count
            for surf in chunk_ray_surfaces:
                if surf not in ray_surfaces:
                    ray_surfaces.append(surf)
            surf_text = ("、".join(str(s) for s in chunk_ray_surfaces)
                         if chunk_ray_surfaces else "未标明")
            if chunk_ray_count:
                self.log.warn(
                    f"第 {index} 段出现 {chunk_ray_count} 条光线缺失"
                    f"（面 {surf_text}）。CODE V 会把这些光线从误差函数里"
                    f"剔除，误差函数可能被“美化”，请复核结果。")
            if (not warned_no_aperture
                    and "No apertures have been entered" in text):
                warned_no_aperture = True
                self.log.warn(
                    "CODE V 提示：镜头没有显式通光口径，SET VIG 只能按光阑"
                    "直径计算渐晕。若要在优化中把光线真正限制在镜片口径内，"
                    "请先在 CODE V 里用 SET CAP 生成各面通光口径，再运行优化。")
            match = re.search(r"saved in file\s+(\S+)", text, re.I)
            if not match:
                errs = batch_engine.error_lines(text) or [
                    "没有找到“已保存”提示"]
                warning = (
                    f"第 {index} 段没有保存结果："
                    + " | ".join(errs[:3]))
                self.log.error(warning)
                if saved_path:
                    self.log.warn(
                        f"已保留第 {index - 1} 段结果：{saved_path}")
                break

            chunk_saved = match.group(1).replace("\\", "/")
            c_erf = batch_engine.last_number(
                text, r"\(AUT\.ERF\)\s*=\s*([-+0-9.eE]+)")
            c_efl = batch_engine.last_number(
                text, r"\(EFL\)\s*=\s*([-+0-9.eE]+)")
            c_fno = batch_engine.last_number(
                text, r"\(FNO\)\s*=\s*([-+0-9.eE]+)")
            c_img = batch_engine.last_number(
                text, r"\(Y R1 SI F\d+\)\s*=\s*([-+0-9.eE]+)")
            if c_img is None:
                c_img = batch_engine.last_number(
                    text, r"\(YIM F\d+\)\s*=\s*([-+0-9.eE]+)")
            c_cra = batch_engine.last_number(
                text, r"\(AOI R1 SI F\d+\)\s*=\s*([-+0-9.eE]+)")
            c_cycles = max(0, text.upper().count("CYCLE NUMBER") - 1)
            if c_cycles == 0:
                c_cycles = cycles

            cycles_done += c_cycles
            if c_erf is not None:
                erf = c_erf
            if c_efl is not None:
                efl = c_efl
            if c_fno is not None:
                fno = c_fno
            if c_img is not None:
                img_height = c_img
            if c_cra is not None:
                cra = c_cra
            table = self._lis_table(text) or table
            input_lens = chunk_saved
            saved_path = chunk_saved
            records.append({
                "段": index,
                "计划循环": cycles,
                "实际循环": c_cycles,
                "误差函数": c_erf,
                "有效焦距": c_efl,
                "F数": c_fno,
                "像高": c_img,
                "主光线角": c_cra,
                "光线错误": chunk_ray_count,
                "缺失面": surf_text if chunk_ray_count else "",
                "保存文件": chunk_saved,
            })
            self.log.info(
                f"第 {index} 段完成：实际执行 {c_cycles} 次循环，"
                f"误差函数 {self._fmt(c_erf)}，"
                f"有效焦距 {self._fmt(c_efl)} 毫米，"
                f"像高 {self._fmt(c_img)} 毫米，"
                f"主光线角 {self._fmt(c_cra)} 度")
            self.log.info(f"第 {index} 段已保存：{chunk_saved}")

            if (self._truthy(params.get("ray_stop"))
                    and chunk_ray_count):
                warning = (
                    f"第 {index} 段出现 {chunk_ray_count} 条光线缺失"
                    f"（面 {surf_text}），已按设置停止后续分段。"
                    f"误差函数可能被缺失光线美化，请复核结果。")
                self.log.warn(warning)
                break

            if c_cycles < cycles:
                self.log.info("本段提前收敛，停止后续分段")
                break

        # ---- 复制结果 + 写报告 ----
        out_len = ""
        out_lis = ""
        if saved_path and os.path.exists(saved_path):
            out_len, out_lis = self._copy_result(
                saved_path, display_name, runid, last_text)
        elif saved_path:
            warning = (warning + "；" if warning else "") + \
                "报告已保存提示，但在磁盘上没有找到结果镜头文件"

        if ray_error_total and not warning:
            surf_note = ("、".join(str(s) for s in ray_surfaces)
                         if ray_surfaces else "未标明")
            warning = (
                f"本次共出现 {ray_error_total} 条光线缺失（面 {surf_note}）。"
                f"CODE V 会把缺失光线从误差函数中剔除，误差函数可能偏乐观，"
                f"请复核结果镜头的光线位置。")
            self.log.warn(warning)

        result = {
            "erf": erf,
            "efl": efl,
            "fno": fno,
            "img_height": img_height,
            "cra": cra,
            "len_file": out_len or saved_path,
            "raw_len_file": saved_path,
            "seq_file": seq_builder.write_seq(params, self.out_dir),
            "report": "",
            "lis_file": out_lis,
            "elapsed": round(time.time() - t0, 1),
            "len_exists": bool(out_len and os.path.exists(out_len)),
            "table": table,
            "records": records,
            "cycles_done": cycles_done,
            "chunk_count": len(records),
            "ray_errors": ray_error_total,
            "ray_surfaces": ray_surfaces,
            "warning": warning,
            "raw_output": (last_text or "")[-6000:],
            "save_name": save_name,
            "display_name": display_name,
        }
        result["report"] = self._write_report(
            params, result, last_text, last_lines, records, runid)
        if warning:
            self.log.warn(warning)
        if not saved_path:
            self.log.error("本次优化没有生成任何结果镜头文件")
        self._save_csv(result, params)
        return result

    def _copy_result(self, saved_path, save_name, runid, lis_text):
        """把结果镜头和输出文本复制到界面上能直接打开的目录。"""
        os.makedirs(self.result_lens_dir, exist_ok=True)
        base = f"{save_name}_{runid}"
        dest_len = os.path.join(self.result_lens_dir, base + ".len")
        dest_lis = os.path.join(self.result_lens_dir, base + ".lis")
        try:
            shutil.copy2(saved_path, dest_len)
        except Exception as e:
            self.log.warn(f"复制结果镜头到输出目录失败：{e}")
            dest_len = ""
        try:
            with open(dest_lis, "w", encoding="utf-8",
                      errors="replace") as f:
                f.write(lis_text or "")
        except Exception as e:
            self.log.warn(f"写结果文本失败：{e}")
            dest_lis = ""
        if dest_len:
            self.log.info(f"结果镜头已复制到：{dest_len}")
        if dest_lis:
            self.log.info(f"结果文本已复制到：{dest_lis}")
        return dest_len, dest_lis

    def _write_report(self, params, result, text, lines, records, runid):
        """生成可直接双击打开的优化报告（网页格式）。"""
        save_name = (result.get("display_name")
                     or result.get("save_name")
                     or self._safe_save_name(params.get("save_name")))
        report_path = os.path.join(
            self.out_dir, f"{save_name}_优化报告_{runid}.html")
        rows = [
            ("生成时间", time.strftime("%Y-%m-%d %H:%M:%S")),
            ("源镜头", str(params.get("lens", ""))),
            ("保存名称", save_name),
            ("目标有效焦距", f"{params.get('efl_target', '')} 毫米"),
            ("目标 F 数", str(params.get("fno") or "不约束")),
            ("全视场像高", str(params.get("img_height") or "不约束")),
            ("主光线角上限", str(params.get("cra_max") or "不约束")),
            ("后截距下限", str(params.get("bfl_min") or "不约束")),
            ("系统总长上限", str(params.get("oal_max") or "不约束")),
            ("全视场畸变上限",
             str(params.get("dist_max_pct") or "不约束")),
            ("误差函数", self._fmt(result.get("erf"))),
            ("优化后有效焦距", self._fmt(result.get("efl"))),
            ("优化后 F 数", self._fmt(result.get("fno"))),
            ("优化后全视场像高",
             self._fmt(result.get("img_height"))),
            ("优化后主光线角",
             self._fmt(result.get("cra")) + " 度"),
            ("光线缺失",
             ("无" if not result.get("ray_errors") else
              f"{result.get('ray_errors')} 条"
              + ("（面 " + "、".join(
                  str(s) for s in (result.get("ray_surfaces") or []))
                 + "）" if result.get("ray_surfaces") else ""))),
            ("实际执行循环", f"{result.get('cycles_done', 0)} 次"),
            ("分段数量", f"{result.get('chunk_count', 0)} 段"),
            ("耗时", f"{result.get('elapsed', 0)} 秒"),
            ("CODE V 载入路径",
             result.get("raw_len_file") or "未生成"),
            ("结果镜头（备份副本）",
             result.get("len_file") or "未生成"),
            ("提示", result.get("warning") or "无"),
        ]

        def esc(v):
            return html.escape(str(v), quote=True)

        summary = "\n".join(
            f"<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>"
            for k, v in rows)

        record_rows = "\n".join(
            "<tr>"
            f"<td>{esc(r.get('段'))}</td>"
            f"<td>{esc(r.get('计划循环'))}</td>"
            f"<td>{esc(r.get('实际循环'))}</td>"
            f"<td>{esc(self._fmt(r.get('误差函数')))}</td>"
            f"<td>{esc(self._fmt(r.get('有效焦距')))}</td>"
            f"<td>{esc(self._fmt(r.get('像高')))}</td>"
            f"<td>{esc(self._fmt(r.get('主光线角')))}</td>"
            f"<td>{esc(r.get('光线错误', 0))}</td>"
            f"<td>{esc(r.get('缺失面') or '—')}</td>"
            f"<td>{esc(r.get('保存文件'))}</td>"
            "</tr>"
            for r in records) or \
            "<tr><td colspan='10'>没有成功执行的分段</td></tr>"

        links = []
        if result.get("len_file"):
            name = os.path.basename(result["len_file"])
            links.append(
                f'<li>优化后镜头：<a href="lens/{esc(name)}">{esc(name)}</a>'
                f'<span class="path">（{esc(result["len_file"])}）</span></li>')
        if result.get("lis_file"):
            name = os.path.basename(result["lis_file"])
            links.append(
                f'<li>CODE V 输出文本：'
                f'<a href="lens/{esc(name)}">{esc(name)}</a></li>')
        if result.get("seq_file"):
            links.append(
                f'<li>优化宏存档：{esc(result["seq_file"])}</li>')
        if not links:
            links.append("<li>本次没有生成结果文件</li>")

        page = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{esc(save_name)} 优化报告</title>
<style>
  body {{ font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
         margin: 28px auto; max-width: 1180px; color: #201f1e;
         background: #fafafa; line-height: 1.55; }}
  h1 {{ color: #0067b8; margin-bottom: 4px; }}
  h2 {{ color: #0067b8; margin-top: 28px;
        border-left: 5px solid #0067b8; padding-left: 10px; }}
  .sub {{ color: #605e5c; margin-top: 0; }}
  table {{ border-collapse: collapse; width: 100%; background: #fff;
           margin-top: 8px; }}
  th, td {{ border: 1px solid #d9d9d9; padding: 8px 10px;
            text-align: left; vertical-align: top; }}
  th {{ background: #eef6fd; width: 190px; font-weight: 600; }}
  tr:nth-child(even) td {{ background: #fcfcfc; }}
  pre {{ background: #fff; border: 1px solid #d9d9d9;
         padding: 12px; overflow-x: auto; font-size: 12px;
         font-family: Consolas, "Courier New", monospace; }}
  a {{ color: #0067b8; }}
  .path {{ color: #605e5c; font-size: 12px; margin-left: 8px; }}
  .note {{ background: #fff8e1; border-left: 4px solid #ffb900;
           padding: 10px 14px; }}
</style>
</head>
<body>
<h1>{esc(save_name)} 优化报告</h1>
<p class="sub">CODE V 自动优化结果 · {esc(time.strftime('%Y-%m-%d %H:%M:%S'))}</p>

<h2>一、优化结果</h2>
<table>
{summary}
</table>

<h2>二、分段执行记录</h2>
<table>
<tr><th style="width:70px">段</th><th>计划循环</th><th>实际循环</th>
<th>误差函数</th><th>有效焦距</th><th>像高</th>
<th>主光线角</th><th>光线错误</th><th>缺失面</th>
<th>本段保存文件</th></tr>
{record_rows}
</table>

<h2>三、结果文件</h2>
<ul>
{''.join(links)}
</ul>
<p class="note">结果镜头已经复制一份到本报告旁边的 lens 文件夹，方便双击查看和备份；
原文件同时保留在 C:\\CVUSER（CODE V 载入镜头时请用这个英文路径，
中文路径 CODE V 读不了）。</p>

<h2>四、完整优化命令</h2>
<p class="sub">以下是实际执行的 CODE V 命令（软件规定使用英文关键字），便于复现。</p>
<pre>{esc(chr(10).join(str(x) for x in lines))}</pre>

<h2>五、镜头数据表</h2>
<pre>{esc(text or '(没有返回镜头数据)')}</pre>
</body>
</html>
"""
        try:
            with open(report_path, "w", encoding="utf-8") as f:
                f.write(page)
            self.log.info(f"优化报告已生成：{report_path}")
        except Exception as e:
            self.log.error(f"写优化报告失败：{e}")
            return ""
        return report_path

    # ---------- 组件接口路径（本机通常不可用） ----------

    def _full_run_com(self, params, cv):
        t0 = time.time()
        raw_save = str(params.get("save_name", "")).strip()
        save_name = self._safe_save_name(raw_save)
        display_name = self._display_name(raw_save)
        if save_name != raw_save:
            self.log.warn(
                f"保存名称 {raw_save!r} 含中文或特殊字符，"
                f"改用 {save_name!r}")
        lens = str(params.get("lens", "")).strip()
        if not lens:
            raise RuntimeError("没有指定要优化的镜头文件")

        chunks, min_cycles = self._chunk_plan(params)
        runid = time.strftime("%Y%m%d_%H%M%S")
        self.log.info(f"开始优化：{lens}（共 {len(chunks)} 段）")

        # 先载入一次，读取实际视场数量（像高/主光线角按最后一场计算）
        try:
            cv.Command(f"RES {lens}")
            numf = self._to_int(cv.EvaluateExpression("(NUM F)"), 0)
        except Exception:
            numf = 0
        if numf > 0:
            params = dict(params)
            params["field_count"] = str(numf)
            self.log.info(f"镜头共有 {numf} 个视场，像高和主光线角按第 {numf} 视场计算")
            params = self._apply_image_height_fields(params, numf)

        input_lens = lens
        saved_path = ""
        last_text = ""
        last_lines = []
        erf = efl = fno = None
        img_height = cra = None
        table = ""
        cycles_done = 0
        records = []
        ray_error_total = 0
        ray_surfaces = []
        warning = ""

        for index, cycles in enumerate(chunks, 1):
            this_min = min(min_cycles, cycles)
            self.log.info(
                f"第 {index}/{len(chunks)} 段："
                f"计划执行 {cycles} 次循环")
            for cmd in [f"RES {input_lens}"]:
                cv.Command(cmd)
            for cmd in seq_builder.build_lens_setup_cmds(params):
                cv.Command(cmd)
            cv.Command(f"DEF VAR {params['var_range']}")
            for cmd in seq_builder.build_aut_body(
                    params, cycles=cycles, min_cycles=this_min):
                cv.Command(cmd)
            go_text = str(cv.Command("GO") or "")
            erf = self._to_float(cv.EvaluateExpression("(AUT.ERF)"))
            efl = self._to_float(cv.EvaluateExpression("(EFL)"))
            fno = self._to_float(cv.EvaluateExpression("(FNO)"))
            field_count = params.get("field_count", "3")
            img_height = self._to_float(cv.EvaluateExpression(
                f"(Y R1 SI F{field_count})"))
            if img_height is None:
                img_height = self._to_float(cv.EvaluateExpression(
                    f"(YIM F{field_count})"))
            cra = self._to_float(cv.EvaluateExpression(
                f"(AOI R1 SI F{field_count})"))
            save_base = f"C:/CVUSER/{save_name}_p{index:02d}_{runid}"
            sav_out = str(cv.Command(f"SAV {save_base}") or "")
            match = re.search(r"saved in file\s+(\S+)", sav_out, re.I)
            chunk_saved = (match.group(1).replace("\\", "/")
                           if match else save_base + ".len")
            if self._truthy(params.get("ray_vig", "1")):
                # 优化后镜头变了，重新对齐渐晕并保存（第一次 SAV 已落盘）
                try:
                    cv.Command("SET VIG")
                    cv.Command(f"SAV {save_base}")
                except Exception as e:
                    self.log.warn(f"优化后重置渐晕失败（结果已保存）：{e}")
            table = str(cv.Command("LIS") or "")
            last_text = table
            last_lines = seq_builder.build_chunk_lines(
                params, input_lens,
                f"C:/CVUSER/_py_opt_p{index:02d}.lis",
                save_base, cycles, this_min)
            input_lens = chunk_saved
            saved_path = chunk_saved
            cycles_done += cycles
            chunk_ray_lines = batch_engine.ray_error_lines(go_text)
            chunk_ray_surfaces = batch_engine.ray_error_surfaces(go_text)
            chunk_ray_count = len(chunk_ray_lines)
            ray_error_total += chunk_ray_count
            for surf in chunk_ray_surfaces:
                if surf not in ray_surfaces:
                    ray_surfaces.append(surf)
            surf_text = ("、".join(str(s) for s in chunk_ray_surfaces)
                         if chunk_ray_surfaces else "未标明")
            if chunk_ray_count:
                self.log.warn(
                    f"第 {index} 段出现 {chunk_ray_count} 条光线缺失"
                    f"（面 {surf_text}）。误差函数可能被“美化”，请复核结果。")
            records.append({
                "段": index, "计划循环": cycles, "实际循环": cycles,
                "误差函数": erf, "有效焦距": efl, "F数": fno,
                "像高": img_height, "主光线角": cra,
                "光线错误": chunk_ray_count,
                "缺失面": surf_text if chunk_ray_count else "",
                "保存文件": chunk_saved,
            })
            self.log.info(
                f"第 {index} 段完成：误差函数 {self._fmt(erf)}，"
                f"有效焦距 {self._fmt(efl)} 毫米，"
                f"像高 {self._fmt(img_height)} 毫米，"
                f"主光线角 {self._fmt(cra)} 度，已保存：{chunk_saved}")

            if (self._truthy(params.get("ray_stop"))
                    and chunk_ray_count):
                warning = (
                    f"第 {index} 段出现 {chunk_ray_count} 条光线缺失"
                    f"（面 {surf_text}），已按设置停止后续分段。"
                    f"误差函数可能被缺失光线美化，请复核结果。")
                self.log.warn(warning)
                break

        if ray_error_total and not warning:
            surf_note = ("、".join(str(s) for s in ray_surfaces)
                         if ray_surfaces else "未标明")
            warning = (
                f"本次共出现 {ray_error_total} 条光线缺失（面 {surf_note}）。"
                f"CODE V 会把缺失光线从误差函数中剔除，误差函数可能偏乐观，"
                f"请复核结果镜头的光线位置。")
            self.log.warn(warning)

        out_len, out_lis = self._copy_result(
            saved_path, display_name, runid, last_text)
        result = {
            "erf": erf, "efl": efl, "fno": fno,
            "img_height": img_height, "cra": cra,
            "len_file": out_len or saved_path,
            "raw_len_file": saved_path,
            "seq_file": seq_builder.write_seq(params, self.out_dir),
            "report": "", "lis_file": out_lis,
            "elapsed": round(time.time() - t0, 1),
            "len_exists": bool(out_len and os.path.exists(out_len)),
            "table": table, "records": records,
            "cycles_done": cycles_done,
            "chunk_count": len(records),
            "ray_errors": ray_error_total,
            "ray_surfaces": ray_surfaces,
            "warning": warning,
            "raw_output": (last_text or "")[-6000:],
            "save_name": save_name,
            "display_name": display_name,
        }
        result["report"] = self._write_report(
            params, result, last_text, last_lines, records, runid)
        self._save_csv(result, params)
        return result

    # ---------- 读取当前结果 ----------

    def _read_status_batch(self, params, session):
        lens = self._prepare_lens_batch((params or {}).get("lens"))
        if not lens:
            return {"error": "没有指定镜头文件"}
        text = self._batch_run(
            session, [f"RES {lens}", "EVA (EFL)", "LIS"], "_py_read")
        low = text.lower()
        if ("unable to restore" in low or "restore operation failed" in low
                or "unrecognized file specifier" in low):
            errs = batch_engine.error_lines(text) or ["载入失败"]
            return {"error": f"载入镜头失败：{lens} | " + " | ".join(errs[:3])}
        efl = batch_engine.last_number(
            text, r"\(EFL\)\s*=\s*([-+0-9.eE]+)")
        return {"table": self._lis_table(text), "efl": efl}

    def job_read_status(self, params=None):
        def _run(cv, session):
            if getattr(session, "mode", "com") == "batch":
                return self._read_status_batch(params, session)
            # 读取前先载入镜头，否则读到的是空白系统
            if params and params.get("lens"):
                lens = str(params["lens"]).strip()
                if (not os.path.isabs(lens) and "/" not in lens
                        and "\\" not in lens and ":" not in lens):
                    lens = f"C:/CVUSER/{lens}"
                if any(ord(c) > 127 for c in lens):
                    import shutil as _shutil
                    src = lens.replace("/", "\\")
                    base = os.path.basename(src)
                    if any(ord(c) > 127 for c in base):
                        base = "picked_lens.len"
                    dst = os.path.join(self.lens_dir, base)
                    try:
                        _shutil.copy2(src, dst)
                        lens = "C:/CVUSER/" + base
                    except Exception as e:
                        self.log.warn(f"复制镜头到 C:\\CVUSER 失败：{e}")
                out = cv.Command(f"RES {lens}")
                out_s = str(out or "")
                if "restored" not in out_s.lower():
                    return {"error": f"载入镜头失败：{lens} | {out_s[:200]}"}
                session._lens_loaded = lens
            table = cv.Command("LIS")
            return {
                "table": str(table or ""),
                "efl": cv.EvaluateExpression("(EFL)"),
            }
        return _run

    # ---------- 公差分析 ----------

    def job_tolerance(self, params):
        """默认公差分析：自动生成容差 + 离焦补偿。"""
        def _run(cv, session):
            t0 = time.time()
            lens = self._prepare_lens_batch((params or {}).get("lens"))
            if not lens:
                raise RuntimeError("没有指定镜头文件")
            work = (session.batch_work_dir
                    or getattr(config, "LENS_DIR", "C:\\CVUSER"))
            exe = session.batch_exe or config.CODEV_EXE
            nrd = str((params or {}).get("tor_nrd") or "16").strip()
            self.log.info(f"开始公差分析：{lens}（光线数 {nrd}）")
            text = batch_engine.run_seq(
                exe, work,
                [f"RES {lens}", "TOR", f"  NRD {nrd}", "GO"],
                "_py_tor", session.batch_timeout_s or 600, self.log)
            low = text.lower()
            if "has been restored" not in low:
                errs = batch_engine.error_lines(text) or ["载入失败"]
                raise RuntimeError(
                    "公差分析前载入镜头失败：" + " | ".join(errs[:3]))
            nominal = batch_engine.last_number(
                text, r"NOMINAL RMS\s*=\s*([-+0-9.eE]+)")
            n_tol = batch_engine.last_number(
                text, r"([0-9]+)\s+tolerances and compensators")
            self.log.info(
                f"公差分析完成：标称均方根 {self._fmt(nominal)}，"
                f"容差/补偿项 {n_tol} 个，"
                f"用时 {time.time() - t0:.1f} 秒")
            return {
                "text": text,
                "lis_file": os.path.join(work, "_py_tor.lis"),
                "lens": lens,
                "nominal_rms": nominal,
                "n_tol": n_tol,
                "elapsed": round(time.time() - t0, 1),
            }
        return _run

    # ---------- 结果表 ----------

    def _save_csv(self, result, params):
        header = ["时间", "源镜头", "保存名称", "目标有效焦距",
                  "目标F数", "目标像高", "目标主光线角",
                  "误差函数", "有效焦距", "F数",
                  "优化后像高", "优化后主光线角",
                  "实际循环", "分段数", "耗时秒",
                  "结果镜头", "优化报告"]
        header_str = ",".join(header)
        csv_path = os.path.join(self.out_dir, "优化结果.csv")
        try:
            if os.path.exists(csv_path):
                with open(csv_path, "r", encoding="utf-8-sig") as f:
                    first = f.readline().strip()
                if first != header_str:
                    backup = os.path.join(
                        self.out_dir,
                        "优化结果_旧格式_"
                        + time.strftime("%Y%m%d_%H%M%S") + ".csv")
                    os.replace(csv_path, backup)
                    self.log.info(
                        f"旧格式结果表已备份到：{backup}")
        except OSError as e:
            # 文件被 Excel 占用时退回另一个文件名
            self.log.warn(f"旧结果表无法改名，改用新文件：{e}")
            csv_path = os.path.join(
                self.out_dir, "优化结果_详细.csv")
        new_file = not os.path.exists(csv_path)
        try:
            with open(csv_path, "a", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                if new_file:
                    writer.writerow(header)
                writer.writerow([
                    time.strftime("%Y-%m-%d %H:%M:%S"),
                    params.get("lens", ""),
                    result.get("display_name")
                    or result.get("save_name", ""),
                    params.get("efl_target", ""),
                    params.get("fno", ""),
                    params.get("img_height", ""),
                    params.get("cra_max", ""),
                    self._fmt(result.get("erf")),
                    self._fmt(result.get("efl")),
                    self._fmt(result.get("fno")),
                    self._fmt(result.get("img_height")),
                    self._fmt(result.get("cra")),
                    result.get("cycles_done", 0),
                    result.get("chunk_count", 0),
                    result.get("elapsed", 0),
                    result.get("len_file", ""),
                    result.get("report", ""),
                ])
            self.log.info(f"结果已追加到：{csv_path}")
        except Exception as e:
            self.log.error(f"写结果表失败：{e}")
