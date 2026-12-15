# ============================================================
# config.py - 全局配置（路径 / 接口参数 / 默认优化参数）
# 改配置只动这个文件
# ============================================================
import os

# --- 项目目录 ---
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))

# 文件输出根目录（运行日志、结果表、优化报告都在这里）
OUTPUT_DIR = r"C:\Users\wells\Desktop\zemax宏\codev"

# 优化结果镜头副本目录（和界面“输出目录”同一层，方便双击打开）
OUTPUT_LENS_DIR = os.path.join(OUTPUT_DIR, "lens")

# 镜头交换目录：必须纯英文路径且由 CODE V 进程写盘
# （python 写的文件被 DSE 加密，手动 CODE V 读不了；
#   中文路径会被 CODE V 截断成 "zemax  "。C:\CVUSER 双向可读）
LENS_DIR = r"C:\CVUSER"

# --- CODE V 接口 ---
PROGID = "CodeV.Application"          # 也可用 "CodeV.Application.114"
CODEV_EXE = r"C:\CODEV114\codev.exe"

# 本机 Sentinel 许可证把组件接口锁死（时钟检测），codev.exe -b
# 后台计算通道可用。True = 连接时直接走后台计算，不再去撞组件接口
# （每次撞组件接口都会让 codevm.exe 崩溃并写 ~180MB 转储）。
# 许可证修好后改成 False 即可优先使用组件接口。
PREFER_BATCH = True

# 工作目录必须是纯英文路径，运行时自动转 8.3 短路径
COMMAND_TIMEOUT_MS = 600000           # 单条命令超时 10 分钟
MAX_TEXT_BUFFER = 2000000             # 输出缓冲 2MB

# 单段最多循环次数。本机实测：分段执行并在每段后保存，
# 即使后续段被许可证/加密狗中断，前面已经保存的结果也不会丢。
MAX_CYCLES_PER_BLOCK = 10

# --- 日志 ---
LOG_FILE = os.path.join(OUTPUT_DIR, "运行日志.txt")

# --- 默认优化参数（界面初始值）---
DEFAULTS = {
    "lens": "20261208.len",            # 启动时载入的镜头
    "efl_target": "10",                # 目标有效焦距（毫米）
    "mxc": "50",                       # 最大优化循环次数
    "mnc": "2",                        # 最小优化循环次数
    "chunk_cycles": "10",              # 单段循环次数（每段后自动保存）
    "var_range": "S1..I",              # 优化变量范围
    "extra_constraints": "",           # 额外约束，每行一条
    "save_name": "20261208_opt",       # 优化后保存的镜头名

    # --- 成像指标 ---
    "fno": "",                        # 目标 F 数
    "img_height": "",                 # 全视场像高（毫米）
    "cra_max": "",                    # 主光线角上限（度）
    "cra_scope": "最大视场",           # 最大视场 | 全部视场
    "bfl_min": "",                    # 后截距下限（毫米）
    "oal_max": "",                    # 系统总长上限（毫米）
    "dist_max_pct": "",               # 全视场畸变上限（百分比）

    # --- 视场设置 ---
    "field_enable": "0",              # 1=优化前改写镜头视场
    "field_type": "像高（近轴像高）",   # 像高 / 视场角 / 物方高度 / 真实像高
    "field_values": "",               # 视场值列表，空格分隔
    "field_count": "3",               # 视场数量（逐视场约束用）

    # --- 光线控制 ---
    "ray_vig": "1",                   # 1=每段优化前执行 SET VIG 重置渐晕
    "ray_stop": "0",                  # 1=出现 RAY ERROR: MISS 时停止后续分段

    # --- 高级优化选项 ---
    "preset": "标准",                  # 标准 | 粗优化 | 精细
    "err_type": "默认(EFP)",           # 默认(EFP) | 波前方差(WFR)
    "del": "",                         # 光线网格密度；空=用默认值
    "wta": "",                         # 孔径权重
    "wtf": "",                         # 视场权重
    "wtw": "",                         # 波长权重
    "imp": "0.05",                     # 相邻循环改善阈值
    "stp": "0",                        # 1=步进优化
    "phys": "1",                       # 1=启用制造物理约束

    # --- 制造与装配约束 ---
    "mnt": "0.5",                      # 最小中心厚度
    "mne": "0.2",                      # 最小边缘厚度
    "mna": "0.05",                     # 最小轴向空气间隔
    "mae": "0.02",                     # 最小边缘空气间隔
    "mxa": "60",                       # 最大入射角（度）
    "mxt": "",                         # 最大中心厚度（空=用软件默认）

    # --- 公差分析 ---
    "tor_nrd": "16",                   # 公差分析光线数（16 粗算 / 32 准）
}
