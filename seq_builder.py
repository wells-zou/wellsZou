# ============================================================
# seq_builder.py - 生成 CODE V 优化命令
#
# 本机 DSE 会加密 python 落盘的文件，所以宏不再用 IN 执行，
# 而是逐条 cv.Command() 直发（组件接口）或写入 .seq 用
# codev.exe -b（后台计算）。
#
# 所有参数名、界面文字全部使用完整中文，不再用 MXC/MNC 这类
# 缩写当标题；CODE V 命令本身写在生成的宏里，界面不直接暴露。
#
# 优化目标参数：
#   目标有效焦距   EFL
#   目标 F 数       FNO
#   全视场像高     Y R1 SI F<视场数> =
#   主光线角上限   AOI R1 SI F<视场数> <
#   后截距下限     IMD >
#   系统总长上限   OAL S1..I-1 <
#   全视场畸变上限 DIY F<视场数> <
# ============================================================

import os

_TRUE = ("1", "true", "yes", "y", "on", "是", "开")

# 视场定义方式 -> CODE V 命令
FIELD_TYPE_COMMANDS = {
    "像高（近轴像高）": "YIM",
    "视场角（度）": "YAN",
    "物方高度": "YOB",
    "真实像高": "YRI",
}


def _truthy(v):
    return str(v).strip().lower() in _TRUE


def _val(params, key, default=""):
    v = params.get(key, default)
    return "" if v is None else str(v).strip()


def _parse_values(text):
    """把“0 1.5 3.0”或“0,1.5,3.0”解析成列表。"""
    text = str(text or "").replace("，", " ").replace(",", " ")
    return [x for x in text.split() if x]


def _field_count(params):
    """视场数量：优先按“视场值列表”的实际个数，否则用输入框。"""
    values = _parse_values(params.get("field_values"))
    if _truthy(params.get("field_enable")) and values:
        return len(values)
    try:
        return max(1, int(float(str(params.get("field_count", "3")).strip())))
    except (TypeError, ValueError):
        return 3


def auto_image_height_values(image_height, count):
    """把“全视场像高”拆成各视场的真实像高（0 到最大值等间隔）。"""
    try:
        max_height = float(str(image_height).strip())
    except (TypeError, ValueError):
        return []
    count = max(1, int(count))
    if count == 1:
        return [max_height]
    return [max_height * i / (count - 1) for i in range(count)]


def build_field_cmds(params):
    """优化前改写镜头视场（像高/视场角/物高/真实像高）。"""
    cmds = []
    if not _truthy(params.get("field_enable")):
        return cmds
    values = _parse_values(params.get("field_values"))
    if not values:
        return cmds
    field_type = _val(params, "field_type", "像高（近轴像高）")
    keyword = FIELD_TYPE_COMMANDS.get(field_type, "YIM")
    cmds.append(keyword + " " + " ".join(values))
    return cmds


def build_lens_setup_cmds(params):
    """优化前要改写的镜头数据：光阑（F 数）和视场。

    注意：CODE V 的 AUT 优化内部没有 F 数约束，F 数要通过
    “FNO 数值”这条镜头数据命令设置光阑来实现。

    改了 F 数/视场之后必须重新对齐渐晕（SET VIG）：AUT 默认按
    “近轴光瞳 + 渐晕因子”瞄准参考光线，渐晕若还是旧镜头的值，
    参考光线会偏到镜片或光阑外面（RAY ERROR: MISS），优化结果
    就会靠丢失的光线“变好”。SET VIG 按当前镜头的实际光阑重新
    计算渐晕，保证光线位置和镜头一致。
    """
    cmds = []
    fno = _val(params, "fno")
    if fno:
        cmds.append(f"FNO {fno}")
    cmds += build_field_cmds(params)
    if _truthy(params.get("ray_vig", "1")):
        cmds.append("SET VIG")
    return cmds


def build_imaging_cmds(params):
    """把“成像指标”面板翻译成 AUT 内部的约束命令。"""
    cmds = []
    count = _field_count(params)

    efl = _val(params, "efl_target")
    if efl:
        cmds.append(f"  EFL = {efl}")

    # 像高不在这里约束：CODE V 的像高要通过“真实像高”视场
    # （YRI）来控制，程序会按“全视场像高”自动生成视场值。

    cra = _val(params, "cra_max")
    if cra:
        scope = _val(params, "cra_scope", "最大视场")
        fields = range(1, count + 1) if scope == "全部视场" else [count]
        for k in fields:
            # 主光线在像面的入射角，平面像面上就是主光线角
            cmds.append(f"  AOI R1 SI F{k} < {cra}")

    bfl = _val(params, "bfl_min")
    if bfl:
        cmds.append(f"  IMD > {bfl}")

    oal = _val(params, "oal_max")
    if oal:
        cmds.append(f"  OAL S1..I-1 < {oal}")

    dist = _val(params, "dist_max_pct")
    if dist:
        try:
            fraction = float(dist) / 100.0
            cmds.append(f"  DIY F{count} < {fraction:.8g}")
        except (TypeError, ValueError):
            pass

    return cmds


def _append_advanced(cmds, params):
    """高级选项：误差函数、光线网格、权重、步进、物理约束。"""
    err = _val(params, "err_type").lower()
    if "wfr" in err or "波前" in err:
        cmds.append("  WFR Yes")

    for key, cmd in (("del", "DEL"), ("wta", "WTA"),
                     ("wtf", "WTF"), ("wtw", "WTW"),
                     ("imp", "IMP")):
        value = _val(params, key)
        if value:
            cmds.append(f"  {cmd} {value}")

    if _truthy(params.get("stp", "")):
        cmds.append("  STP Yes")

    if _truthy(params.get("phys", "")):
        # 制造与装配约束：最小中心厚度、最小边缘厚度、
        # 最小轴向空气间隔、最小边缘空气间隔、最大入射角、最大中心厚度
        for key, cmd in (("mnt", "MNT"), ("mne", "MNE"),
                         ("mna", "MNA"), ("mae", "MAE"),
                         ("mxa", "MXA"), ("mxt", "MXT")):
            value = _val(params, key)
            if value:
                cmds.append(f"  {cmd} {value}")


def _append_extra(cmds, params):
    """用户手填的额外约束，每行一条，原样写进 AUT。"""
    extra = _val(params, "extra_constraints")
    if not extra:
        return
    cmds.append("  ! --- 额外约束 ---")
    for raw in extra.splitlines():
        line = raw.strip()
        if line and not line.startswith("!"):
            cmds.append(f"  {line}")


def build_aut_body(params, cycles=None, min_cycles=None):
    """返回从 AUT 到额外约束的完整内部命令（不含 RES/GO）。"""
    if cycles is None:
        cycles = _val(params, "mxc", "50") or "50"
    if min_cycles is None:
        min_cycles = _val(params, "mnc", "2") or "2"
    cmds = ["AUT"]
    cmds += build_imaging_cmds(params)
    cmds.append(f"  MXC {cycles}")
    cmds.append(f"  MNC {min_cycles}")
    _append_advanced(cmds, params)
    _append_extra(cmds, params)
    return cmds


def build_aut_cmds(params):
    """单段优化命令（组件接口路径 / 预览用）。"""
    cmds = [f"RES {params['lens']}"]
    cmds += build_lens_setup_cmds(params)
    cmds += [f"DEF VAR {params['var_range']}"]
    cmds += build_aut_body(params)
    return cmds


def build_chunk_lines(params, input_lens, out_lis, save_path,
                      cycles, min_cycles, include_fields=True):
    """一段后台计算用的完整 .seq 内容。

    input_lens  本段开始前载入的镜头（第一段是源镜头，之后是上一段结果）
    out_lis     本段输出文件
    save_path   本段保存的镜头名（CODE V 会自动补 .len）
    """
    count = _field_count(params)
    lines = [f"OUT {out_lis}", f"RES {input_lens}"]
    if include_fields:
        lines += build_lens_setup_cmds(params)
    lines += [f"DEF VAR {params['var_range']}"]
    lines += build_aut_body(params, cycles=cycles, min_cycles=min_cycles)
    lines += [
        "GO",
        "EVA (AUT.ERF)",
        "EVA (EFL)",
        "EVA (FNO)",
        f"EVA (YIM F{count})",
        f"EVA (Y R1 SI F{count})",
        f"EVA (AOI R1 SI F{count})",
        f"SAV {save_path}",
    ]
    if _truthy(params.get("ray_vig", "1")):
        # 优化后镜头已经变了，优化前算的渐晕对不上新镜头，评估/出图时
        # 光线会跑到镜片外面。这里对优化后的镜头再算一次渐晕并重存：
        # 第一次 SAV 保证结果绝不丢，第二次 SAV 用新渐晕覆盖。
        lines += [
            "SET VIG",
            f"SAV {save_path}",
        ]
    lines += ["LIS"]
    return lines


def build_post_cmds(params):
    """优化 GO 之后的后处理命令。"""
    return [
        "EVA (AUT.ERF)",
        f"SAV {params['save_name']}",
    ]


# ---------- 以下保留：预览 / 存档用（CODE V 不读宏文件） ----------

def build_aut_seq(params):
    """生成完整宏文本（界面预览 / run.seq 存档），带中文说明。"""
    count = _field_count(params)
    # 预览时把“全视场像高”也展开成真实像高视场，方便核对
    preview = dict(params)
    if (_val(preview, "img_height")
            and not _truthy(preview.get("field_enable"))):
        values = auto_image_height_values(
            _val(preview, "img_height"), count)
        if values:
            preview["field_enable"] = "1"
            preview["field_type"] = "真实像高"
            preview["field_values"] = " ".join(
                f"{v:.8g}" for v in values)
    lines = [
        "! ============================================================",
        "! CODE V 自动优化宏（由优化控制台生成，仅供预览与存档）",
        f"! 源镜头文件：{params.get('lens', '')}",
        f"! 目标有效焦距：{_val(params, 'efl_target') or '不约束'}",
        f"! 目标 F 数：{_val(params, 'fno') or '不约束'}"
        f"（通过设置镜头光阑实现）",
        f"! 全视场像高：{_val(params, 'img_height') or '不约束'}"
        f"（实际执行时按镜头视场数自动生成“真实像高”视场）",
        f"! 主光线角上限：{_val(params, 'cra_max') or '不约束'}"
        f"（适用范围：{_val(params, 'cra_scope', '最大视场')}）",
        f"! 后截距下限：{_val(params, 'bfl_min') or '不约束'}",
        f"! 系统总长上限：{_val(params, 'oal_max') or '不约束'}",
        f"! 全视场畸变上限：{_val(params, 'dist_max_pct') or '不约束'} 百分比",
        f"! 最大循环次数：{_val(params, 'mxc')} 次；"
        f"最小循环次数：{_val(params, 'mnc')} 次；"
        f"单段循环次数：{_val(params, 'chunk_cycles', '10')} 次",
        "! ============================================================",
        "OUT RUN.LIS",
    ]
    lines += build_aut_cmds(preview)
    lines += [
        "GO",
        "EVA (AUT.ERF)",
        "EVA (EFL)",
        "EVA (FNO)",
        "LIS",
    ]
    return "\n".join(lines) + "\n"


def write_seq(params, out_dir):
    """写 run.seq 存档副本（仅供人工留档，CODE V 不读它）。"""
    text = build_aut_seq(params)
    path = os.path.join(out_dir, "run.seq")
    with open(path, "w", encoding="utf-8", errors="replace") as f:
        f.write(text)
    return path
