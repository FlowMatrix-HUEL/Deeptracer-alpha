# OSLab

OSLab 是集成在 DeepTracer 中的教学用操作系统模拟器，与 Turtle、NetBrick 同级。它把 408 操作系统考纲中的进程/中断、调度、内存、文件、I/O、死锁与银行家算法做成**可单步、可观测、可做对比实验**的调试台。

- 后端：Python 内核 + FastAPI（`deeptracer/oslab/`）
- 前端：原生 TypeScript + HTML + CSS（`OSLab/frontend/src/`，tsc 编译到 `OSLab/frontend/dist/`）
- Node.js 只负责 `tsc` 编译与静态资源，**不运行任何模拟器内核逻辑**
- 浏览器地址：`http://127.0.0.1:8000/oslab/`
- 首页入口：DeepTracer 仪表盘「工作入口」中的 **OSLab** 卡片

## 工作台布局（VS Code 式）

```text
┌ 顶部：t / 调度 / 内存 / 银行家 / 运行状态 · 文件 / 终端 / 控制 折叠开关 ┐
├──────────────┬──────────────────────────────────────────────┬──────────────────────┤
│ 左侧文件树    │ 中央：CPU 方块 + 连续寄存器阵列               │ 右侧：运行/配置/死锁   │
│ （可折叠）    │       概览 | 内存 | 死锁 三个主视图           │       检查器（按需）   │
│ 双击目录 cd   │ 概览：就绪/阻塞/资源等待队列 + 调度甘特图      │       指标汇总         │
│ 双击文件 cat  │ 内存：页框位图 + 选中进程页表/段表            │ （可折叠）             │
│              │ 死锁：RAG + 银行家分步（矩阵默认折叠）         │                      │
├──────────────┴──────────────────────────────────────────────┴──────────────────────┤
│ 底部：终端（Vim 编辑器） | I/O 调试（设备/队列/事件） | 日志（类型过滤）            │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

- **PCB 不常驻**：点击就绪/阻塞/资源等待队列中的进程，右侧才显示 PCB、上下文、fd、信号与 IR 指令；点击 CPU 方块才显示 PSW/中断详情。
- **一键多进程**：右侧“运行”区有“场景”文字入口（调度 / 资源阻塞 / 死锁 / 银行家 / IO），解决单个示例只有一段源码、无法观察调度与阻塞的问题。
- **寄存器**是连续的 R0~R3 阵列，不占用大量独立面板。
- **源码编辑在终端里**：输入 `vim [名字]` 打开 Vim 风格编辑器（`i` 插入、`Esc` 普通、`:w` 提交进程、`:wq` 提交并退出、`:q` 退出、`:e 1` 载入样例）。终端使用内联提示符输入（不是独立输入框），支持上下键翻命令历史。
- **思辨伙伴**：在终端输入 `deeptracer` 直接在底部终端中进入思辨伙伴会话；支持按源码行跳转 / 高亮、把最小示范代码插入 Vim 编辑器（`:q` 关闭编辑器后回到伙伴），以及用独立翻译校验变体源码（不创建进程）。
- **类 Claude Code 的终端交互**：`Shift+Tab` 循环切换 提问 / 共查 / 反驳 / 复述（输入框旁显示当前模式），`/mode [模式]` 或 `deeptracer [模式]` 可直接指定；`/exit`（或 `/quit`、`Esc`、`Ctrl+D`、空输入连按两次 `Ctrl+C`）退出并回到 Shell；`/help` 查看命令，`/clear` 清空对话。其他工作台（Python / Turtle / NetBrick）的思辨伙伴共用同一套快捷键与命令。
- **底部终端可调高**：拖动终端面板上边缘调整高度，高度会保存在 localStorage。
- 左/右/底部三个区域都可以用顶部按钮折叠；布局偏好保存在浏览器 localStorage。

## 目录结构

```text
deeptracer/oslab/           Python 内核（与 Web 服务同进程，便于打包与共享快照）
├── model.py                PCB、PSW、上下文、IR 指令
├── translator.py           Python-like 缩进源码 -> IR
├── scheduler / kernel.py   时钟、中断、调度、系统调用、指标
├── memory.py               连续分区 / 分页 / 分段、置换算法
├── filesystem.py           FCB、目录树、单级索引、硬链接、权限
├── devices.py              DCB、I/O 队列、单缓冲、IO 中断
├── deadlock.py             RAG、死锁检测、银行家分步推导、解除
├── shell.py                调试 Shell
├── examples.py             内置实验样例
├── service.py              单例内核 + 对比实验（独立内核）
└── api.py                  /api/oslab/*

OSLab/frontend/
├── src/                    TypeScript（types / api / render / main）
├── tsconfig.json
└── dist/                   tsc 输出

deeptracer/templates/oslab.html
deeptracer/static/oslab.css
deeptracer/oslab_assets/    wheel 使用的 dist 同步副本
scripts/sync_oslab_assets.py
```

> 集成说明：后端没有单独的 HTTP 进程，而是作为 `deeptracer.oslab` 包挂载到 DeepTracer 的 FastAPI 应用上；这样部署只有一个端口，且能直接复用 DeepTracer 的打包流程。

## 安装与启动

```bash
# 1) Python 环境（项目根目录）
conda create -n deeptracer python=3.11 -y
conda activate deeptracer
pip install -e .

# 2) 编译前端（Node 仅作为工具链）
cd OSLab/frontend
npm install          # 只安装 typescript
npm run build        # 输出到 dist/
cd ../..
# 也可以复用 NetBrick 的 tsc：
# NetBrick/frontend/node_modules/.bin/tsc -p OSLab/frontend/tsconfig.json

# 3) 启动
deeptracer
# 或
python -m deeptracer.server.app
```

访问 `http://127.0.0.1:8000/oslab/`。

打包 wheel 前需要把前端产物同步进 Python 包：

```bash
python scripts/sync_oslab_assets.py
python -m build   # 或 pip wheel .
```

## 支持的源码语法

在终端输入 `vim`（或 `vim 名字`）打开编辑器，或输入 `example 1` 直接载入样例。编辑器接受极简 Python 风格语法（不是完整 Python 解释器）：

```text
# 注释
r0 = 10
r1 = r0 + 5
if r1 < 20:
    write(r1)
else:
    write(0)
while r0 < 4:
    r0 = r0 + 1
```

- 寄存器：`r0`、`r1`、`r2`、`r3`
- 运算：`+ - * /`，比较：`< <= > >= == !=`
- 内置函数：`sleep([n])`、`write(x)`、`getpid()`、`acquire(id)`、`release(id)`
- 不支持：类、导入、字符串、列表/字典、高阶函数、`elif`
- 翻译失败会返回带行号的中文错误（缩进、未定义标识符、语法错误等），显示在 Vim 状态栏。

`write(x)` 会向 `tty0` 发起 I/O 请求并阻塞当前进程；`sleep()` 无参数时永久阻塞，可用 `wakeup <pid>` 唤醒；`sleep(n)` 在 n 拍后由时钟唤醒。

## Shell 命令

| 分类 | 命令 |
|---|---|
| 编辑器 | `vim [名字]`（终端内 Vim） `example 1`（1/2/2b/3/3b/4/5） `deeptracer [模式]`（终端内思辨伙伴） `clear` |
| 文件 | `ls [路径]` `cd 路径` `mkdir 路径` `rm 路径` `cat 文件` `open 文件 [r\|w\|rw]` `read fd [n]` `write fd 内容` `close fd` `ln 已有文件 新路径` `fcb 文件` `free` `fsalloc contiguous\|indexed` |
| 进程 | `ps` `pstree` `fork [pid]` `kill pid [信号]` `wait pid` `show pid` `spawn pid [n]` `scenario sched\|resource\|deadlock\|banker\|io` |
| 调试 | `step [n]` `run [n]` `pause` `bp pid pc` `clearbp [pid] [pc]` `sched fcfs\|sjf\|rr\|priority` `quantum n` |
| 内存 | `memmode cont\|paging\|segment` `replacer fifo\|lru\|opt` `fit first\|best\|worst` `mem` `vm pid` |
| 设备 | `dev` |
| 死锁 | `rag` `banker on\|off` `deadlock resolve [preempt\|abort]` |
| 信号 | `signal pid 信号号 pc`（注册处理入口） |
| 状态 | `stat` `snapshot save [名字]` `snapshot load [名字]` `clearlog` `reset` `help` |

文件命令以当前选中进程（`show <pid>`）的 fd 表为准；没有选中存活进程时使用 Shell 自己的 fd 表。权限校验始终生效：`/secret.txt` 的权限是 `w`，读取会记录 `permission` 日志。

## 为什么只有一个进程？如何构造多进程场景

`example 1` 只是把一段源码放进 Vim；执行一次 `:wq` 只会创建一个进程。调度、资源阻塞、死锁都需要多个进程，因此有三种方式：

1. **右侧“场景”文字链接**：调度 / 资源阻塞 / 死锁 / 银行家 / IO。点击后会重置内核并一次创建 2~3 个进程。
2. **终端场景命令**：
   - `scenario sched`：3 个不同长度的 CPU 密集进程（RR 时间片、甘特图）
   - `scenario resource`：3 个进程竞争只有 1 个实例的 R1（阻塞队列 + 资源等待）
   - `scenario deadlock`：A/B 逆序申请 R1/R2（死锁）
   - `scenario banker`：同上但开启银行家（不安全请求被拒绝）
   - `scenario io`：3 个进程连续 write（tty0 队列、IO 阻塞与中断）
   - `scenario` 不带参数时列出全部场景
3. **复制自己的程序**：先 `:wq` 创建一个进程，再执行 `spawn <pid> [n]`，从该进程源码复制 n 个独立进程（最多 8 个），然后运行。

场景创建完成后，点击右侧 **运行** 或输入 `run 40`；先观察就绪队列，再运行观察阻塞/等待队列。

## 分步实验指导

### 实验 1：调度算法对比（甘特图 + 周转时间）

1. 点击右侧 **场景 → 调度**（或终端 `scenario sched`）：一次创建 3 个不同长度的进程。
2. 点击右侧 **运行**，观察中央 **就绪/阻塞/资源等待队列** 和 **调度甘特图**（蓝=运行、灰=就绪、橙=阻塞）；右侧指标给出周转/带权周转/CPU 利用率。
3. 用右侧配置或 `quantum 1` 改时间片，重新载入场景后重跑，观察 RR 的抢占次数变化。
4. 点击右侧 **对比调度**：后端用 FCFS/SJF/RR/优先级分别创建 2 个进程、在独立内核中跑到结束，返回平均周转、带权周转、CPU 利用率、上下文切换和缺页次数。
5. 也可以手动 `sched fcfs|sjf|rr|priority`，每次重新载入场景后比较甘特图。

### 实验 2：缺页中断与置换算法对比

1. 终端输入 `example 2b` 载入置换压力样例，`:wq` 提交；确认内存模式为 `paging`。
2. 右侧配置切换到 `fifo`，`reset` 后重新提交并运行；在中央 **内存** 视图查看页框位图、选中进程页表、缺页率与置换次数。
3. 依次切换 `lru`、`opt` 重跑；OPT 使用前向模拟引用串，通常缺页最少。
4. 点击右侧 **对比置换** 直接得到 FIFO/LRU/OPT 的缺页次数、缺页率、置换次数表。
5. 进程结束后页表会以「已结束快照」保留，可在内存视图的进程选择器中回看。

### 实验 3：银行家算法手推

1. 右侧点击 **场景 → 银行家**（或 `scenario banker`）：创建 A/B 两个进程并自动开启银行家、quantum=2。
2. 点击运行。
3. 切到中央 **死锁** 视图：
   - RAG 与死锁标记；
   - 展开 **当前矩阵与试分配矩阵**，查看 Available / Max / Allocation / Need；
   - 展开 **银行家分步推导**，查看请求、试分配后的 Work、每一步 `Work + Need ≤ Work?` 与 `Work += Allocation`；
   - 安全序列，以及不安全时的拒绝原因。
4. 银行家开启后，A/B 的互相等待请求会被拒绝，不会进入死锁；再载入 `scenario deadlock` 对比关闭银行家的结果。

### 实验 4：死锁构造与解除

1. 右侧点击 **场景 → 死锁**（或 `scenario deadlock`）：创建 A/B 并设置 quantum=2、银行家关闭。
2. 点击运行：A 持有 R1 等 R2，B 持有 R2 等 R1，等待图出现环。
3. 切到 **死锁** 视图：红色圆圈为死锁进程，橙色虚线=请求边，绿色实线=分配边；顶部状态变为红色「死锁：P1, P2」。
4. 点击右侧 **剥夺解除**：从死锁进程剥夺一个资源实例，环解除；
   或点击 **撤销解除**：撤销一个死锁进程并释放其全部资源。
5. 用 `snapshot save before` / `snapshot load before` 对比解除前后的状态。

### 实验 5：I/O 中断时序观察

1. 右侧点击 **场景 → IO**（或 `scenario io`）：3 个进程连续 write；或 `example 4` 创建单个 IO 进程。
2. 点击运行，底部切到 **I/O 调试** 标签：
   - 设备卡片显示 disk0/tty0 状态、当前请求、队列与单缓冲；
   - I/O 事件列表按顺序显示 `write` 访管 → 请求入队 → 进程阻塞 → IO 完成中断（向量 5）→ 唤醒进程；
   - 多进程时能看到其他进程进入阻塞队列、tty0 队列排队。
3. 也可在底部 **日志** 标签按类型过滤只看 `IO`、`时钟`、`SYSCALL`。
4. 在终端执行 `wakeup <pid>` 唤醒 sleep 进程。

### 附加：资源阻塞（非死锁）

1. 点击 **场景 → 资源阻塞**（或 `scenario resource`）：3 个进程竞争只有 1 个实例的 R1。
2. 点击运行，观察：
   - 第一个进程持有 R1 后进入 sleep；
   - 另外两个进程进入 **阻塞队列**，并出现在 **资源等待**；
   - sleep 到期、R1 释放后，等待进程被唤醒。
3. 在右侧检查器点击进程，可看到 `持有 R1×1` / `等待 R1×1`。

### 附加：权限异常

1. 终端 `example 5` → `:wq` 提交权限样例，点击进程后执行 `show <pid>`。
2. 执行 `cat /secret.txt`：返回“权限不足”，日志出现 `permission` 类型条目。
3. 在左侧文件树双击 `/readme.txt` 可直接 `cat`；执行 `ln /readme.txt /home/link.txt` 创建硬链接，删除任一目录项后另一个仍可读（引用计数）。

## 简化假设（408 范围）

- 物理内存 32 个单位，页大小 4 条指令，共 8 个页框，其中 6/7 号页框保留给内核。
- 连续分区/分段共用 24 个用户单位，采用首次/最佳/最坏适应。
- 资源 R1/R2/R3 各 1 个实例；银行家 Max 默认取资源总量。
- 中断处理在一个节拍内完成；同一拍多个中断按顺序记录嵌套深度，属于简化模型。
- 不实现交换分区、多级 cache、真实指令集、网络协议栈、完整 Python 解释器。
- 所有用户进程必须通过终端里的 Vim 编辑器（`:w` / `:wq`）提交，内置样例只预置文件系统内容，不预置用户进程。

## 408 考点代码标注

所有关键算法均带 `【408考点】` 注释，例如：

- `model.py`：PCB、五态、PSW（管态/目态、ZF/SF/OF）、上下文。
- `kernel.py`：中断标准流程、时钟中断抢占、上下文切换、系统调用、信号。
- `memory.py`：空闲链表、页表/页框/位示图、缺页中断、FIFO/LRU/OPT、段表与越界保护。
- `filesystem.py`：FCB、多级目录、单级索引、硬链接、打开文件表、权限。
- `deadlock.py`：RAG、等待图环检测、银行家安全性检查、剥夺/撤销解除。
- `devices.py`：DCB、I/O 请求队列、单缓冲、IO 完成中断。

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/oslab/state` | 结构化状态（字段稳定，前端 `types.ts` 对应） |
| POST | `/api/oslab/cmd` | `{"line": "run 40"}` 执行 Shell 命令 |
| POST | `/api/oslab/src` | `{"source": "...", "name": "A", "priority": 5}` 翻译并创建进程 |
| GET | `/api/oslab/examples` | 内置实验样例 |
| POST | `/api/oslab/check` | `{"source": "..."}` 只翻译校验源码，不创建进程 |
| POST | `/api/oslab/compare` | `{"kind": "sched\|replacer", "source": "...", "copies": 2}` 独立内核对比 |
