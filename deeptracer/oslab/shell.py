"""OSLab 调试 Shell：Linux 基础命令 + 操作系统调试命令。"""

from __future__ import annotations

import shlex
from typing import Any

from .filesystem import FsError, normalize_path
from .kernel import Kernel, KernelError
from .model import ProcState
from .scenarios import scenario_table

HELP_TEXT = """Shell —— 操作系统调试命令

文件系统：ls [路径]  cd 路径  mkdir 路径  rm 路径  cat 文件
          open 文件 [r|w|rw]  read fd [n]  write fd 内容  close fd
          ln 已有文件 新路径  fcb 文件  free  fsalloc contiguous|indexed
进程：    ps  pstree  fork [pid]  kill pid [信号]  wait pid
          show pid（选中进程，文件命令使用它的 fd 表）
          spawn pid [n]（从该进程源码复制 n 个进程，最多 8 个）
          scenario [sched|resource|deadlock|banker|io]（一键多进程场景）
调试：    step [n]  run [n]  pause  bp pid pc  clearbp [pid]
          sched fcfs|sjf|rr|priority  quantum n
内存：    memmode cont|paging|segment  replacer fifo|lru|opt
          fit first|best|worst  mem  vm pid
设备：    dev
死锁：    rag  banker on|off  deadlock resolve [preempt|abort]
信号：    signal pid 信号号 pc   （注册处理入口，演示信号抢占）
状态：    stat  snapshot save [名字]  snapshot load 名字  clearlog  reset
其他：    help  quit

编辑器（终端内，前端提供）：vim [名字]  example 1  clear  deeptracer [模式]（终端内思辨伙伴）
  Vim：i 插入 / Esc 普通 / :w 提交为新进程 / :wq 提交并退出 / :q 退出 / :e 1 载入样例
  普通模式：h j k l 移动，dd 删除行，u 撤销，gg/G 首尾行
  思辨伙伴：Shift+Tab 循环模式（提问/共查/反驳/复述）；/mode [模式] 切换；/help 查看命令
            退出：/exit、/quit、Esc、Ctrl+D、空输入连按两次 Ctrl+C

内置实验样例（example 1 等载入）：
  1 调度实验  2 缺页中断  2b 页面置换压力  3 死锁场景 A  3b 死锁场景 B
  4 IO 中断实验  5 权限异常演示

示例流程：
1) 终端输入 scenario sched，一键创建 3 个进程，点击运行观察队列与甘特图；
2) scenario resource 观察 R1 竞争导致的阻塞队列与资源等待；
3) scenario deadlock / scenario banker 对照死锁与银行家；
4) 自己 vim 写源码后，用 spawn <pid> 2 复制成多个进程再运行。
"""


class Shell:
    def __init__(self, kernel: Kernel):
        self.k = kernel

    # ------------------------------------------------------------------
    def execute(self, line: str) -> dict[str, Any]:
        line = line.strip()
        if not line:
            return self._err("命令为空")
        try:
            parts = shlex.split(line)
        except ValueError as exc:
            return self._err(f"命令解析失败：{exc}")
        if not parts:
            return self._err("命令为空")
        command = parts[0].lower()
        handler = getattr(self, f"cmd_{command}", None)
        if handler is None:
            return self._err(f"未知命令：{command}，输入 help 查看帮助")
        try:
            return handler(parts[1:])
        except (KernelError, FsError) as exc:
            return self._err(str(exc))
        except ValueError as exc:
            return self._err(f"参数错误：{exc}")

    @staticmethod
    def _ok(message: str, **extra: Any) -> dict[str, Any]:
        return {"ok": True, "message": message, **extra}

    @staticmethod
    def _err(message: str) -> dict[str, Any]:
        return {"ok": False, "message": message}

    # ------------------------------------------------------------------
    # 基础
    # ------------------------------------------------------------------
    def cmd_help(self, args: list[str]) -> dict[str, Any]:
        return self._ok(HELP_TEXT)

    def cmd_quit(self, args: list[str]) -> dict[str, Any]:
        return self._ok("关闭浏览器页面即可退出；后端模拟器状态保留。")

    def cmd_clearlog(self, args: list[str]) -> dict[str, Any]:
        self.k.clear_logs()
        return self._ok("日志已清空")

    def cmd_reset(self, args: list[str]) -> dict[str, Any]:
        self.k.reset()
        return self._ok("系统已重置（配置保留，进程/内存/文件状态恢复初始）")

    # ------------------------------------------------------------------
    # 进程
    # ------------------------------------------------------------------
    def cmd_ps(self, args: list[str]) -> dict[str, Any]:
        rows = ["PID  PPID  STATE      PRI  PC   REMAIN  NAME"]
        for pcb in sorted(self.k.processes.values(), key=lambda item: item.pid):
            rows.append(
                f"{pcb.pid:<4} {str(pcb.ppid or '-'):<5} {pcb.state.value:<10} "
                f"{pcb.priority:<4} {pcb.ctx.pc:<4} {pcb.remaining():<7} {pcb.name}"
            )
        if len(rows) == 1:
            rows.append("（没有进程，提交源码创建一个）")
        return self._ok("\n".join(rows))

    def cmd_pstree(self, args: list[str]) -> dict[str, Any]:
        children: dict[int | None, list[Any]] = {}
        for pcb in self.k.processes.values():
            parent = pcb.ppid if pcb.ppid in self.k.processes else None
            children.setdefault(parent, []).append(pcb)
        lines: list[str] = []

        def walk(parent: int | None, depth: int) -> None:
            for pcb in sorted(children.get(parent, []), key=lambda item: item.pid):
                lines.append("  " * depth + f"P{pcb.pid} {pcb.name} [{pcb.state.value}]")
                walk(pcb.pid, depth + 1)

        walk(None, 0)
        if not lines:
            lines.append("（没有进程）")
        return self._ok("\n".join(lines))

    def cmd_fork(self, args: list[str]) -> dict[str, Any]:
        pid = int(args[0]) if args else self._focus_pid()
        if pid is None:
            return self._err("用法：fork [pid]（未指定时选中进程）")
        child = self.k.fork_process(pid)
        return self._ok(f"fork 成功：P{child.pid}（父进程 P{pid}）")

    def cmd_spawn(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：spawn pid [n]（从该进程源码复制 n 个进程）")
        pid = int(args[0])
        count = int(args[1]) if len(args) > 1 else 1
        created = self.k.spawn_copies(pid, count)
        return self._ok(
            f"已从 P{pid} 复制 {len(created)} 个进程："
            + "、".join(f"P{pcb.pid} {pcb.name}" for pcb in created)
        )

    def cmd_scenario(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._ok(scenario_table())
        result = self.k.load_scenario(args[0])
        return self._ok(result["message"], scenario=result)

    def cmd_kill(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：kill pid [信号号]")
        pid = int(args[0])
        sig = int(args[1]) if len(args) > 1 else 9
        self.k.send_signal(pid, sig)
        return self._ok(f"已向 P{pid} 发送信号 {sig}")

    def cmd_wait(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：wait pid")
        pid = int(args[0])
        code = self.k.reap(pid)
        return self._ok(f"wait 回收 P{pid}，退出码 {code}")

    def cmd_show(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：show pid")
        pid = int(args[0])
        pcb = self.k.processes.get(pid)
        if pcb is None:
            return self._err(f"进程 {pid} 不存在")
        self.k.selected_pid = pid
        self.k._log("shell", f"选中进程 P{pid}，文件命令将使用它的 fd 表", pid)
        ctx = pcb.ctx
        lines = [
            f"P{pcb.pid} {pcb.name}  state={pcb.state.value}  ppid={pcb.ppid}  priority={pcb.priority}",
            f"PC={ctx.pc}  IR={ctx.ir or '-'}  PSW mode={ctx.psw.mode} ZF={ctx.psw.zf} SF={ctx.psw.sf} OF={ctx.psw.of}",
            f"R0={ctx.regs[0]} R1={ctx.regs[1]} R2={ctx.regs[2]} R3={ctx.regs[3]}",
            f"held={pcb.held or {}}  waiting={pcb.waiting or {}}  fds={pcb.fd_table or {}}",
            f"breakpoints={sorted(self.k.breakpoints.get(pid, set()))}",
            "IR：",
        ]
        for index, instr in enumerate(pcb.instructions):
            marker = " *" if index in self.k.breakpoints.get(pid, set()) else ""
            current = "→" if index == ctx.pc else " "
            lines.append(f"{current}{index:>3}  {instr.display():<24} ; L{instr.line}{marker}")
        return self._ok("\n".join(lines))

    def cmd_signal(self, args: list[str]) -> dict[str, Any]:
        if len(args) < 3:
            return self._err("用法：signal pid 信号号 pc（注册信号处理入口）")
        pid, sig, pc = int(args[0]), int(args[1]), int(args[2])
        self.k.install_signal_handler(pid, sig, pc)
        return self._ok(f"P{pid} 已注册信号 {sig} 处理入口 PC={pc}")

    # ------------------------------------------------------------------
    # 运行 / 断点
    # ------------------------------------------------------------------
    def cmd_step(self, args: list[str]) -> dict[str, Any]:
        count = int(args[0]) if args else 1
        result = self.k.step(count)
        return self._ok(
            f"单步执行 {result['ticks']} 拍，t={result['time']}",
            result=result,
        )

    def cmd_run(self, args: list[str]) -> dict[str, Any]:
        count = int(args[0]) if args else 40
        count = max(1, min(count, 2000))
        result = self.k.run_ticks(count)
        if result.get("breakpoint"):
            hit = result["breakpoint"]
            return self._ok(
                f"断点命中：P{hit['pid']} PC={hit['pc']}，已自动暂停（t={result['time']}）",
                result=result,
            )
        if result.get("halted"):
            return self._ok(f"全部进程结束，t={result['time']}", result=result)
        if result.get("stalled"):
            return self._ok(
                f"系统停滞：全部存活进程阻塞，t={result['time']}（可能是死锁；可用 rag / deadlock resolve / wakeup）",
                result=result,
            )
        return self._ok(f"运行 {result['ticks']} 拍，t={result['time']}", result=result)

    def cmd_pause(self, args: list[str]) -> dict[str, Any]:
        return self._ok("已暂停：前端停止继续发送 run；step 可继续单步。")

    def cmd_bp(self, args: list[str]) -> dict[str, Any]:
        if len(args) < 2:
            return self._err("用法：bp pid pc")
        pid, pc = int(args[0]), int(args[1])
        pcb = self.k.processes.get(pid)
        if pcb is None:
            return self._err(f"进程 {pid} 不存在")
        if pc < 0 or pc >= len(pcb.instructions):
            return self._err(f"PC 超出范围 0~{len(pcb.instructions)-1}")
        self.k.breakpoints.setdefault(pid, set()).add(pc)
        self.k._log("breakpoint", f"设置断点：P{pid} PC={pc}", pid)
        return self._ok(f"断点已设置：P{pid} PC={pc}")

    def cmd_clearbp(self, args: list[str]) -> dict[str, Any]:
        if len(args) >= 2:
            pid, pc = int(args[0]), int(args[1])
            points = self.k.breakpoints.get(pid)
            if points:
                points.discard(pc)
                if not points:
                    self.k.breakpoints.pop(pid, None)
            self.k._log("breakpoint", f"清除断点：P{pid} PC={pc}", pid)
            return self._ok(f"已清除断点 P{pid} PC={pc}")
        if args:
            pid = int(args[0])
            self.k.breakpoints.pop(pid, None)
            return self._ok(f"已清除 P{pid} 的断点")
        self.k.breakpoints.clear()
        return self._ok("已清除全部断点")

    def cmd_sched(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：sched fcfs|sjf|rr|priority")
        alias = {"prio": "priority", "priority": "priority", "fcfs": "fcfs", "sjf": "sjf", "rr": "rr"}
        algo = alias.get(args[0].lower())
        if algo is None:
            return self._err("调度算法可选：fcfs、sjf、rr、priority")
        self.k.set_sched(algo)
        return self._ok(f"调度算法已切换为 {algo.upper()}")

    def cmd_quantum(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：quantum n")
        self.k.set_quantum(int(args[0]))
        return self._ok(f"时间片已设置为 {self.k.quantum}")

    # ------------------------------------------------------------------
    # 内存
    # ------------------------------------------------------------------
    def cmd_memmode(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：memmode cont|paging|segment")
        alias = {"cont": "contiguous", "contiguous": "contiguous", "paging": "paging", "page": "paging", "segment": "segment", "seg": "segment"}
        mode = alias.get(args[0].lower())
        if mode is None:
            return self._err("内存模式可选：cont、paging、segment")
        self.k.set_mem_mode(mode)
        return self._ok(f"内存模式已切换为 {mode}")

    def cmd_replacer(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：replacer fifo|lru|opt")
        self.k.set_replacer(args[0].lower())
        return self._ok(f"页面置换算法已切换为 {self.k.mem.replacer.upper()}")

    def cmd_fit(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：fit first|best|worst")
        self.k.set_fit(args[0].lower())
        return self._ok(f"连续分区分配算法已切换为 {self.k.mem.fit}")

    def cmd_mem(self, args: list[str]) -> dict[str, Any]:
        mem = self.k.mem
        if mem.mode == "paging":
            free_frames = [index for index, owner in enumerate(mem.frames) if owner is None]
            lines = [
                f"分页模式：{len(free_frames)}/{len(mem.frames)} 个用户页框空闲",
                f"访问 {mem.stats['accesses']}，缺页 {mem.stats['faults']}，置换 {mem.stats['replacements']}，置换算法 {mem.replacer.upper()}",
            ]
            for pid, pm in sorted(mem.processes.items()):
                resident = [entry.page for entry in pm.pages.values() if entry.valid]
                lines.append(f"P{pid} 驻留页 {resident}，缺页 {pm.faults}，置换 {pm.replacements}")
            return self._ok("\n".join(lines))
        lines = [f"{'连续分区' if mem.mode == 'contiguous' else '分段'}模式，空闲链表："]
        lines.append("、".join(f"[{start}+{size}]" for start, size in mem.contig) or "（无空闲区）")
        for pid, pm in sorted(mem.processes.items()):
            if mem.mode == "contiguous":
                lines.append(f"P{pid}: base={pm.base} size={pm.units}")
            else:
                segs = "；".join(
                    f"{name} base={seg['base']} limit={seg['limit']} size={seg['size']}"
                    for name, seg in pm.segments.items()
                )
                lines.append(f"P{pid}: {segs}")
        return self._ok("\n".join(lines))

    def cmd_vm(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：vm pid")
        pid = int(args[0])
        pm = self.k.mem.processes.get(pid)
        record = self.k.mem.history.get(pid)
        if pm is None and record is None:
            return self._err(f"P{pid} 没有内存映像")
        retired = pm is None
        mode = record.get("mode") if retired else self.k.mem.mode
        if mode == "paging":
            pages = record.get("pages", []) if retired else [
                {
                    "page": entry.page,
                    "frame": entry.frame if entry.valid else None,
                    "valid": entry.valid,
                    "loaded_at": entry.loaded_at,
                    "last_used": entry.last_used,
                }
                for entry in sorted(pm.pages.values(), key=lambda item: item.page)
            ]
            lines = [
                f"P{pid} 页表（页大小 {self.k.mem.page_size}）"
                + (" · 已结束快照" if retired else "")
                + "：页号  页框  有效  装入时间  最近访问"
            ]
            for entry in pages:
                lines.append(
                    f"  {entry['page']:<6} {str(entry['frame'] if entry['valid'] else '-'):<5} "
                    f"{'1' if entry['valid'] else '0':<5} {entry['loaded_at']:<8} {entry['last_used']}"
                )
            faults = record.get("faults", 0) if retired else pm.faults
            replacements = record.get("replacements", 0) if retired else pm.replacements
            lines.append(f"缺页次数 {faults}，置换次数 {replacements}")
            return self._ok("\n".join(lines))
        if mode == "contiguous":
            base = record.get("base", 0) if retired else pm.base
            units = record.get("units", 0) if retired else pm.units
            return self._ok(
                f"P{pid} 连续分区{'（已结束快照）' if retired else ''}：base={base}，大小={units} 个单位"
            )
        segments = record.get("segments", {}) if retired else pm.segments
        lines = [f"P{pid} 段表{'（已结束快照）' if retired else ''}：段  基址  限长  大小"]
        for name, segment in segments.items():
            lines.append(f"  {name:<5} {segment['base']:<5} {segment['limit']:<5} {segment['size']}")
        return self._ok("\n".join(lines))

    def cmd_free(self, args: list[str]) -> dict[str, Any]:
        mem = self.k.mem
        fs = self.k.fs
        lines = []
        if mem.mode == "paging":
            free_frames = [index for index, owner in enumerate(mem.frames) if owner is None]
            lines.append(f"空闲页框：{free_frames}（共 {len(mem.frames)} 个）")
        else:
            lines.append("空闲内存区：" + ("、".join(f"[{start}+{size}]" for start, size in mem.contig) or "无"))
        used = sum(1 for is_free in fs.disk_free if not is_free)
        lines.append(f"空闲磁盘块：{len(fs.disk_free) - used}/{len(fs.disk_free)}")
        return self._ok("\n".join(lines))

    # ------------------------------------------------------------------
    # 设备 / 死锁
    # ------------------------------------------------------------------
    def cmd_dev(self, args: list[str]) -> dict[str, Any]:
        lines = []
        for device in self.k.devs.devices.values():
            current = device.current
            current_text = (
                f"P{current.pid} 数据={current.data} 完成于 t={current.finish_at}" if current else "无"
            )
            queue = "、".join(f"P{item.pid}:{item.data}" for item in device.queue) or "空"
            lines.append(
                f"{device.name} [{device.kind}] 状态={device.state} 当前={current_text} "
                f"队列={queue} 缓冲={device.buffer or '-'}"
            )
        return self._ok("\n".join(lines) or "没有设备")

    def cmd_rag(self, args: list[str]) -> dict[str, Any]:
        deadlocked = self.k.res.detect(self.k.processes, self.k.time)
        lines = ["资源分配图："]
        for resource in self.k.res.resources.values():
            lines.append(f"  {resource.name}: 总量 {resource.total}，可用 {resource.available}")
        holders = []
        waiters = []
        for pcb in sorted(self.k.processes.values(), key=lambda item: item.pid):
            if pcb.state in {ProcState.TERMINATED, ProcState.ZOMBIE}:
                continue
            if pcb.held:
                holders.append(f"P{pcb.pid} 持有 " + "、".join(f"R{rid}×{count}" for rid, count in pcb.held.items()))
            if pcb.waiting:
                waiters.append(f"P{pcb.pid} 等待 " + "、".join(f"R{rid}×{count}" for rid, count in pcb.waiting.items()))
        lines.extend("  " + line for line in holders or ["（无资源持有）"])
        lines.extend("  " + line for line in waiters or ["（无资源等待）"])
        lines.append("死锁进程：" + ("、".join(f"P{pid}" for pid in deadlocked) if deadlocked else "无"))
        return self._ok("\n".join(lines))

    def cmd_banker(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：banker on|off")
        value = args[0].lower()
        if value not in {"on", "off"}:
            return self._err("用法：banker on|off")
        self.k.set_banker(value == "on")
        return self._ok(f"银行家算法已{'开启' if value == 'on' else '关闭'}")

    def cmd_deadlock(self, args: list[str]) -> dict[str, Any]:
        if not args or args[0].lower() != "resolve":
            return self._err("用法：deadlock resolve [preempt|abort]")
        strategy = args[1].lower() if len(args) > 1 else "preempt"
        if strategy not in {"preempt", "abort"}:
            return self._err("解除策略：preempt（剥夺）或 abort（撤销）")
        message = self.k.resolve_deadlock(strategy)
        return self._ok(message)

    def cmd_wakeup(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：wakeup pid")
        pid = int(args[0])
        pcb = self.k.processes.get(pid)
        if pcb is None:
            return self._err(f"进程 {pid} 不存在")
        if pcb.state != ProcState.BLOCKED:
            return self._err(f"P{pid} 当前不是阻塞态（{pcb.state.value}）")
        pcb.waiting.clear()
        pcb.sleep_until = None
        pcb.blocked_reason = ""
        pcb.set_state(ProcState.READY, self.k.time)
        if pid not in self.k.ready:
            self.k.ready.append(pid)
        self.k._log("system", f"wakeup：P{pid} 被手动唤醒，进入就绪队列", pid)
        return self._ok(f"P{pid} 已唤醒")

    # ------------------------------------------------------------------
    # 文件系统
    # ------------------------------------------------------------------
    def cmd_ls(self, args: list[str]) -> dict[str, Any]:
        path = normalize_path(args[0] if args else self.k.shell_cwd, self.k.shell_cwd)
        entries = self.k.fs.ls(path)
        lines = [f"{path}:"]
        for entry in entries:
            if entry["type"] == "dir":
                lines.append(f"  d  {entry['perm']:<3} {'-':>5}  {entry['name']}/")
            else:
                lines.append(f"  -  {entry['perm']:<3} {entry['size']:>5}  {entry['name']}")
        if not entries:
            lines.append("  （空目录）")
        return self._ok("\n".join(lines))

    def cmd_cd(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：cd 路径")
        path = normalize_path(args[0], self.k.shell_cwd)
        if not self.k.fs.is_dir(path):
            return self._err(f"不是目录：{path}")
        self.k.shell_cwd = path
        return self._ok(f"当前目录：{path}")

    def cmd_mkdir(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：mkdir 路径")
        path = normalize_path(args[0], self.k.shell_cwd)
        self.k.fs.mkdir(path)
        self.k._log("fs", f"mkdir {path}")
        return self._ok(f"已创建目录 {path}")

    def cmd_rm(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：rm 路径")
        path = normalize_path(args[0], self.k.shell_cwd)
        self.k.fs.unlink(path)
        self.k._log("fs", f"rm {path}")
        return self._ok(f"已删除 {path}")

    def cmd_cat(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：cat 文件")
        path = normalize_path(args[0], self.k.shell_cwd)
        try:
            content, fcb = self.k.fs.read_file(path, self.k.shell_cwd)
        except FsError as exc:
            self.k._log("permission" if "权限" in str(exc) else "fs", f"cat {path} 失败：{exc}")
            raise
        self.k._log("fs", f"cat {path}（{fcb.size} 字节）")
        return self._ok(content if content else "（空文件）")

    def cmd_ln(self, args: list[str]) -> dict[str, Any]:
        if len(args) < 2:
            return self._err("用法：ln 已有文件 新路径")
        old = normalize_path(args[0], self.k.shell_cwd)
        new = normalize_path(args[1], self.k.shell_cwd)
        fid = self.k.fs.hardlink(old, new)
        fcb = self.k.fs.fcbs[fid]
        self.k._log("fs", f"ln {old} {new}：目录项共享 FCB#{fid}，links={fcb.links}")
        return self._ok(f"硬链接已创建：{new} -> {old}（FCB#{fid}，引用计数 {fcb.links}）")

    def cmd_open(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：open 文件 [r|w|rw]")
        path = normalize_path(args[0], self.k.shell_cwd)
        mode = args[1] if len(args) > 1 else "r"
        table, owner = self._fd_table()
        try:
            oid, fcb = self.k.fs.open_file(path, mode, self.k.shell_cwd)
        except FsError as exc:
            self.k._log("permission" if "权限" in str(exc) else "fs", f"open {path} 失败：{exc}")
            raise
        fd = 1
        while fd in table:
            fd += 1
        table[fd] = oid
        self.k._log("fs", f"open {path} mode={mode} → fd {fd}（OFD#{oid}）")
        return self._ok(f"已打开 {path}，fd={fd}（{owner}，OFD#{oid}，模式 {mode}）")

    def cmd_read(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：read fd [n]")
        fd = int(args[0])
        count = int(args[1]) if len(args) > 1 else -1
        oid = self._lookup_fd(fd)
        if oid is None:
            return self._err(f"fd {fd} 不存在")
        data = self.k.fs.read_ofd(oid, count)
        self.k._log("fs", f"read fd={fd} 读取 {len(data)} 字节")
        return self._ok(data if data else "（读到文件末尾）")

    def cmd_write(self, args: list[str]) -> dict[str, Any]:
        if len(args) < 2:
            return self._err("用法：write fd 内容")
        fd = int(args[0])
        data = " ".join(args[1:])
        oid = self._lookup_fd(fd)
        if oid is None:
            return self._err(f"fd {fd} 不存在")
        self.k.fs.write_ofd(oid, data)
        self.k._log("fs", f"write fd={fd} 写入 {len(data)} 字节")
        return self._ok(f"已写入 {len(data)} 字节到 fd {fd}")

    def cmd_close(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：close fd")
        fd = int(args[0])
        table, _ = self._fd_table()
        oid = table.pop(fd, None)
        if oid is None:
            return self._err(f"fd {fd} 不存在")
        self.k.fs.close_ofd(oid)
        self.k._log("fs", f"close fd={fd}")
        return self._ok(f"已关闭 fd {fd}")

    def cmd_fcb(self, args: list[str]) -> dict[str, Any]:
        if not args:
            return self._err("用法：fcb 文件名/路径")
        path = normalize_path(args[0], self.k.shell_cwd)
        fcb = self.k.fs.find_fcb(path, self.k.shell_cwd)
        blocks = fcb.blocks
        index_text = f"索引块 {fcb.index_block}" if fcb.index_block is not None else f"起始块 {fcb.start}"
        lines = [
            f"FCB#{fcb.fid} {fcb.name}  size={fcb.size}  perm={fcb.perm}  links={fcb.links}  open_count={fcb.open_count}",
            f"分配方式={fcb.alloc}  {index_text}  数据块={blocks}",
            f"打开项={[ofd.oid for ofd in self.k.fs.open_table.values() if ofd.fcb_id == fcb.fid]}",
        ]
        return self._ok("\n".join(lines))

    def cmd_fsalloc(self, args: list[str]) -> dict[str, Any]:
        if not args or args[0].lower() not in {"contiguous", "indexed"}:
            return self._err("用法：fsalloc contiguous|indexed")
        mode = args[0].lower()
        self.k.fs.alloc_mode = mode
        self.k._log("fs", f"磁盘块分配策略切换为 {mode}")
        return self._ok(f"磁盘块分配策略已切换为 {mode}")

    def _focus_pid(self) -> int | None:
        """文件命令的当前身份：优先选中进程，其次运行进程；已结束进程不参与。"""
        for pid in (self.k.selected_pid, self.k.running_pid):
            if pid is None:
                continue
            pcb = self.k.processes.get(pid)
            if pcb is not None and pcb.state not in {ProcState.TERMINATED, ProcState.ZOMBIE}:
                return pid
        return None

    def _fd_table(self) -> tuple[dict[int, int], str]:
        pid = self._focus_pid()
        if pid is not None:
            return self.k.processes[pid].fd_table, f"P{pid} 的 fd 表"
        return self.k.shell_fds, "Shell fd 表"

    def _lookup_fd(self, fd: int) -> int | None:
        pid = self._focus_pid()
        if pid is not None and fd in self.k.processes[pid].fd_table:
            return self.k.processes[pid].fd_table[fd]
        return self.k.shell_fds.get(fd)

    # ------------------------------------------------------------------
    # 指标 / 快照
    # ------------------------------------------------------------------
    def cmd_stat(self, args: list[str]) -> dict[str, Any]:
        metrics = self.k.metrics()
        lines = [
            f"t={metrics['time']}  CPU利用率={metrics['cpu_utilization']}%  "
            f"上下文切换={metrics['context_switches']}",
            f"平均周转时间={metrics['avg_turnaround']}  平均带权周转时间={metrics['avg_weighted_turnaround']}",
            f"缺页={metrics['page']['faults']}/{metrics['page']['accesses']} "
            f"({metrics['page']['fault_rate']}%)  置换={metrics['page']['replacements']}  "
            f"IO={metrics['io_count']}",
            "中断： " + "  ".join(f"{key}={value}" for key, value in metrics["interrupt_counts"].items()),
            "PID  NAME        STATE      TURNAROUND  WEIGHTED  CPU  WAIT",
        ]
        for row in metrics["processes"]:
            lines.append(
                f"{row['pid']:<4} {row['name']:<11} {row['state']:<10} "
                f"{str(row['turnaround'] if row['turnaround'] is not None else '-'):<11} "
                f"{str(row['weighted_turnaround'] if row['weighted_turnaround'] is not None else '-'):<9} "
                f"{row['cpu_time']:<4} {row['wait_time']}"
            )
        return self._ok("\n".join(lines))

    def cmd_snapshot(self, args: list[str]) -> dict[str, Any]:
        if not args or args[0].lower() not in {"save", "load"}:
            return self._err("用法：snapshot save [名字] / snapshot load [名字]")
        action = args[0].lower()
        name = args[1] if len(args) > 1 else "default"
        if action == "save":
            self.k.save_snapshot(name)
            return self._ok(f"快照已保存：{name}")
        self.k.load_snapshot(name)
        return self._ok(f"快照已加载：{name}（t={self.k.time}）")
