# DeepTracer

[English](./README.md) · [完整文档](./docs/README_zh.md)

DeepTracer 是一个本地 Python 代码分析工作台，面向代码学习、教学演示和轻量级代码诊断。它把 AST、性能、执行流程、函数调用追踪、终端运行和可选 Agent 解释整合在一个界面中。

## 功能

- **AST 结构**：函数签名、参数类型、默认值、嵌套调用关系与语法节点图。
- **性能分析**：PyInstrument 火焰图、函数耗时和内存摘要。
- **Python Tutor**：逐行执行、调用栈和变量变化。
- **运行终端**：独立执行代码，查看 stdout、stderr、异常和耗时。
- **Tracer 调用追踪**：选择函数，查看调用树、参数、返回值、递归层级和耗时。
- **折叠工作台**：函数签名、分析详情、优化建议和调用树支持折叠。
- **可验证修改**：生成结构化 Patch、统一/并排 Diff、修改前后行为对比和一键回滚。
- **源码定位联动**：建议、AST、性能热点、Tracer 与 Python Tutor 可定位到同一源码行。
- **AI 答疑与 Agent**：支持 OpenAI 兼容接口；可以完全关闭，只使用本地分析。
- **Turtle**：方向键绘图、单步执行、变量监视、任务评测、双代码联动和本地作品导出。
- **NetBrick**：拖拽式深度学习模型结构学习、Shape 推演和 PyTorch/Paddle 代码生成。
- **OSLab**：408 操作系统调试模拟器——进程/中断、调度甘特图、连续分区/分页/分段、页面置换、文件系统、I/O 中断、死锁 RAG、银行家分步推导与调试 Shell。

## 快速开始

### 1. 创建环境

```bash
conda create -n deeptracer python=3.11 -y
conda activate deeptracer
python -m pip install --upgrade pip
pip install -e .
```

### 2. 启动

```bash
deeptracer
```

在 Rich 终端菜单中选择“启动 DeepTracer Web”，然后访问：

```text
http://127.0.0.1:8000
```

### 3. 基本使用

1. 首页点击 **Turtle**，用方向键绘图，或载入练习任务后单步观察代码、变量和海龟状态。
2. 首页点击 **NetBrick** 进入 NetBrick 工作台。
3. 首页点击 **OSLab** 进入 408 操作系统调试模拟器（调度 / 内存 / 文件 / I/O / 死锁 / Shell）。
4. 选择或拖入 `.py` 文件，也可以载入可编辑的内置示例；重载示例或刷新页面会恢复原始代码。
5. 点击“分析代码”查看 AST、性能、建议和执行流程。
6. 在“运行观察”中切换 Python Tutor、Tracer 和运行终端。
7. 需要查看原生接口和 Tracer 库接口时，打开顶部 `API 文档 ↗` 页面。

## 文档

- [功能说明](./docs/features.md)
- [终端菜单](./docs/tui.md)
- [配置指南](./docs/configuration.md)
- [API 文档](./docs/api.md)
- [系统设计](./docs/design.md)
- [OSLab 408 实验指导](./OSLab/README.md)
