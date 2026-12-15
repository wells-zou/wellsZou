# CODE V 自动化优化工具 (codev_macros)

CODE V 镜头自动化优化与光线追迹检查工具 — 通过 DDE/CODE V 会话控制,实现批量优化、误差函数管理、Raycheck 报告生成。

![Python](https://img.shields.io/badge/Python-3.8+-blue?style=flat-square)

## 功能

- **CODE V 会话控制** — 启动/连接 CODE V,自动执行 SEQ 命令序列
- **批量优化引擎** — 多轮自动优化,误差函数构建与评估
- **光线追迹检查 (Raycheck)** — 丢失光线检测、优化可行性报告(HTML 输出)
- **序列文件构建** — `seq_builder.py` 程序化生成 `.seq` 命令脚本
- **GUI 控制台** — Tkinter 界面(Win11 风格主题),实时运行日志

## 文件说明

| 文件 | 说明 |
|------|------|
| `main.py` | 入口:后台启动 CODE V 会话 + shell |
| `gui.py` | 主 GUI 控制台 |
| `optimizer.py` | 自动优化引擎 |
| `batch_engine.py` | 批量任务引擎 |
| `cv_session.py` | CODE V DDE 会话管理 |
| `seq_builder.py` | `.seq` 序列文件生成器 |
| `config.py` | 路径与默认参数配置 |
| `logger.py` | 日志模块 |
| `themes.py` | 界面主题配色 |
| `启动CODEV控制台.bat` | 一键启动 |

## 运行

```bash
python gui.py        # 启动 GUI 控制台
python main.py       # 后台模式
```

需要本机安装 CODE V( Synopsys),并在 `config.py` 中配置 `LENS_DIR` 等路径。

---
开发者:wells-zou
