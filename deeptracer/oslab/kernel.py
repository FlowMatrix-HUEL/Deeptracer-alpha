"""OSLab 内核：时钟、中断、调度、系统调用、快照、指标。

【408考点】中断标准流程（请求→保存断点→关中断→内核态→处理→IRET）、
时钟中断驱动的 RR 抢占、上下文切换、系统调用、信号与五态转换。
"""

from __future__ import annotations

import copy
from typing import Any

from .deadlock import ResourceManager
from .devices import DeviceManager
from .filesystem import FileSystem, FsError
from .memory import MemoryManager
from .model import (
    VECTOR_ADDRESS,
    VECTOR_ILLEGAL,
    VECTOR_IO,
    VECTOR_NAMES,
    VECTOR_PAGE_FAULT,
    VECTOR_SYSCALL,
    VECTOR_TIMER,
    Context,
    PCB,
    ProcState,
    PSW,
)
from .scenarios import get_scenario, scenario_table
from .translator import TranslateError, translate

LOG_LIMIT = 800
STATE_LOG_LIMIT = 300
SCHED_ALGOS = {"fcfs", "sjf", "rr", "priority"}
MEM_MODES = {"contiguous", "paging", "segment"}
REPLACERS = {"fifo", "lru", "opt"}
FITS = {"first", "best", "worst"}

# 快照存储放在模块级，避免 deepcopy 自身时递归
SNAPSHOTS: dict[str, "Kernel"] = {}


class KernelError(Exception):
    pass


class Kernel:
    def __init__(self) -> None:
        self.time = 0
        self.pid_seq = 1
        self.processes: dict[int, PCB] = {}
        self.ready: list[int] = []
        self.running_pid: int | None = None
        self.sched = "rr"
        self.quantum = 4
        self.breakpoints: dict[int, set[int]] = {}
        self.selected_pid: int | None = None
        self.logs: list[dict[str, Any]] = []
        self.log_seq = 0
        self.interrupt_stack: list[dict[str, Any]] = []
        self.max_interrupt_depth = 0
        self.last_interrupt: dict[str, Any] | None = None
        self.counts = {
            "timer": 0,
            "io": 0,
            "page_fault": 0,
            "syscall": 0,
            "address": 0,
            "illegal": 0,
            "context_switches": 0,
        }
        self.busy_ticks = 0
        self.idle_ticks = 0
        self.shell_cwd = "/"
        self.shell_fds: dict[int, int] = {}
        self.fd_seq = 1
        self.last_bp: tuple[int, int] | None = None
        self.bp_hit: dict[str, Any] | None = None
        self.idle_logged = False
        # 指令执行在本拍结束时生效：状态迁移/完成时间按 now+1 记录，避免甘特图出现空拍
        self._event_time: int | None = None

        self.mem = MemoryManager()
        self.mem.pcb_lookup = self._find_pcb
        self.fs = FileSystem()
        self.devs = DeviceManager()
        self.res = ResourceManager()
        self.res.pcb_lookup = self._find_pcb
        self.res.process_lookup = self._find_pcb
        self._log("system", "OSLab 内核启动：Paging 模式 · RR 调度 · 银行家关闭")
        self._log("system", "文件系统已挂载：/home /tmp /etc，/secret.txt 仅写不可读")

    # ------------------------------------------------------------------
    # 基础工具
    # ------------------------------------------------------------------
    def _find_pcb(self, pid: int) -> PCB | None:
        return self.processes.get(pid)

    def _log(self, kind: str, message: str, pid: int | None = None) -> None:
        self.log_seq += 1
        self.logs.append(
            {
                "seq": self.log_seq,
                "time": self.time,
                "type": kind,
                "message": message,
                "pid": pid,
            }
        )
        if len(self.logs) > LOG_LIMIT:
            self.logs = self.logs[-LOG_LIMIT:]

    def clear_logs(self) -> None:
        self.logs.clear()
        self._log("system", "日志已清空")

    def _event_stamp(self) -> int:
        return self._event_time if self._event_time is not None else self.time

    def _set_state(self, pcb: PCB, state: ProcState) -> None:
        pcb.set_state(state, self._event_stamp())

    def _live(self) -> list[PCB]:
        return [
            pcb
            for pcb in self.processes.values()
            if pcb.state not in {ProcState.TERMINATED, ProcState.ZOMBIE}
        ]

    def _all_done(self) -> bool:
        return not self._live()

    def is_stalled(self) -> bool:
        """所有存活进程都无法推进：就绪为空、无运行进程、无设备/定时唤醒。"""
        live = self._live()
        if not live or self.running_pid is not None:
            return False
        if any(pcb.state == ProcState.READY for pcb in live):
            return False
        for device in self.devs.devices.values():
            if device.current is not None or device.queue:
                return False
        for pcb in live:
            if pcb.sleep_until is not None:
                return False
        return True

    def _check_code_bounds(self, pcb: PCB) -> tuple[bool, str]:
        if self.mem.mode == "paging":
            return True, ""
        return self.mem.check_code_bounds(pcb.pid, pcb.ctx.pc)

    # ------------------------------------------------------------------
    # 进程创建 / fork / 退出 / wait
    # ------------------------------------------------------------------
    def create_process(
        self,
        source: str,
        name: str | None = None,
        priority: int = 5,
        quantum: int | None = None,
        ppid: int | None = None,
        start_pc: int = 0,
        registers: list[int] | None = None,
    ) -> PCB:
        try:
            instructions = translate(source)
        except TranslateError as exc:
            raise KernelError(str(exc)) from exc
        if not instructions:
            raise KernelError("翻译结果为空")
        pid = self.pid_seq
        self.pid_seq += 1
        pcb = PCB(
            pid=pid,
            ppid=ppid,
            name=name or f"P{pid}",
            priority=priority,
            quantum=quantum or self.quantum,
            remaining_slice=quantum or self.quantum,
            ctx=Context(
                pc=max(0, min(start_pc, len(instructions) - 1)),
                psw=PSW(mode="user"),
                regs=list(registers or [0, 0, 0, 0]),
            ),
            instructions=instructions,
            source=source,
            arrival=self.time,
            burst=len(instructions),
        )
        ok, reason = self.mem.allocate_process(pid, len(instructions), self.time)
        if not ok:
            raise KernelError(f"内存分配失败：{reason}")
        self.res.register_process(pid)
        self.processes[pid] = pcb
        pcb.lifecycle.append((self.time, ProcState.READY.value))
        self.ready.append(pid)
        self._log(
            "system",
            f"创建进程 {pcb.name}（PID {pid}，{len(instructions)} 条指令，优先级 {priority}）",
            pid,
        )
        self._maybe_priority_preempt()
        return pcb

    def fork_process(self, pid: int, name: str | None = None) -> PCB:
        parent = self.processes.get(pid)
        if parent is None or parent.state in {ProcState.TERMINATED, ProcState.ZOMBIE}:
            raise KernelError(f"进程 {pid} 不存在或已结束")
        child = self.create_process(
            source=parent.source,
            name=name or f"{parent.name}_child",
            priority=parent.priority,
            quantum=parent.quantum,
            ppid=parent.pid,
            start_pc=parent.ctx.pc,
            registers=list(parent.ctx.regs),
        )
        # fork 后子进程从父进程当前 PC 继续执行
        child.ctx.psw = parent.ctx.psw.copy()
        self._log("fork", f"P{parent.pid} 调用 fork，子进程 P{child.pid} 从 PC={parent.ctx.pc} 继续", parent.pid)
        return child

    def spawn_copies(self, pid: int, count: int = 1) -> list[PCB]:
        """从已有源码复制多个独立进程（用于构造多进程竞争场景）。"""
        parent = self.processes.get(pid)
        if parent is None:
            raise KernelError(f"进程 {pid} 不存在")
        if not parent.source.strip():
            raise KernelError(f"P{pid} 没有可复制的源码")
        count = max(1, min(int(count), 8))
        created: list[PCB] = []
        for index in range(count):
            child = self.create_process(
                source=parent.source,
                name=f"{parent.name}#{index + 2}",
                priority=parent.priority,
                quantum=parent.quantum,
            )
            created.append(child)
        if created:
            self.selected_pid = created[0].pid
        self._log(
            "system",
            f"从 {parent.name}(P{pid}) 复制 {len(created)} 个进程："
            + "、".join(f"P{pcb.pid}" for pcb in created),
            pid,
        )
        return created

    def load_scenario(self, name: str) -> dict[str, Any]:
        """载入多进程教学场景：重置内核、应用配置并创建全部进程。"""
        scenario = get_scenario(name)
        if scenario is None:
            raise KernelError(f"未知场景：{name}\n{scenario_table()}")
        self.reset()
        self.set_sched(scenario.sched)
        self.set_quantum(scenario.quantum)
        self.set_mem_mode("paging")
        self.set_banker(scenario.banker)
        created: list[PCB] = []
        for spec in scenario.processes:
            created.append(self.create_process(spec.source, name=spec.name, priority=spec.priority))
        if created:
            self.selected_pid = created[0].pid
        names = " / ".join(f"{pcb.name}(P{pcb.pid})" for pcb in created)
        self._log(
            "system",
            f"场景「{scenario.title}」已载入：{names}。点击运行或输入 run 40。",
        )
        return {
            "title": scenario.title,
            "summary": scenario.summary,
            "pids": [pcb.pid for pcb in created],
            "message": f"场景「{scenario.title}」已载入：{names}。点击运行或输入 run 40。",
        }

    def terminate_process(self, pid: int, code: int = 0, reason: str = "exit") -> None:
        pcb = self.processes.get(pid)
        if pcb is None or pcb.state in {ProcState.TERMINATED, ProcState.ZOMBIE}:
            return
        # 关闭打开文件
        for oid in list(pcb.fd_table.values()):
            try:
                self.fs.close_ofd(oid)
            except FsError:
                pass
        pcb.fd_table.clear()
        self.devs.cancel_process(pid)
        woken = self.res.unregister_process(pcb)
        self._apply_wake(woken)
        self.mem.free_process(pid)
        pcb.finish = self._event_stamp()
        pcb.exit_code = code
        pcb.blocked_reason = ""
        pcb.sleep_until = None
        if self.running_pid == pid:
            self.running_pid = None
        if pid in self.ready:
            self.ready.remove(pid)
        # 有存活父进程 -> 僵尸态；否则直接终止
        parent_alive = (
            pcb.ppid is not None
            and pcb.ppid in self.processes
            and self.processes[pcb.ppid].state not in {ProcState.TERMINATED, ProcState.ZOMBIE}
        )
        self._set_state(pcb, ProcState.ZOMBIE if parent_alive else ProcState.TERMINATED)
        self._log(
            "exit",
            f"{pcb.name}（PID {pid}）结束，退出码 {code}，原因：{reason}"
            + ("，进入僵尸态等待父进程 wait" if parent_alive else ""),
            pid,
        )
        # 父进程退出时，孤儿进程交给系统；僵尸子进程直接回收
        for child in self.processes.values():
            if child.ppid == pid:
                child.ppid = None
                if child.state == ProcState.ZOMBIE:
                    self._set_state(child, ProcState.TERMINATED)
        self.res.detect(self.processes, self.time)

    def reap(self, pid: int) -> int | None:
        pcb = self.processes.get(pid)
        if pcb is None or pcb.state != ProcState.ZOMBIE:
            raise KernelError(f"P{pid} 不是僵尸进程，无法 wait")
        code = pcb.exit_code
        self._set_state(pcb, ProcState.TERMINATED)
        self._log("wait", f"父进程 wait 回收僵尸进程 P{pid}，退出码 {code}", pid)
        return code

    # ------------------------------------------------------------------
    # 调度
    # ------------------------------------------------------------------
    def set_sched(self, algo: str) -> None:
        if algo not in SCHED_ALGOS:
            raise KernelError(f"未知调度算法：{algo}")
        old = self.sched
        self.sched = algo
        self._log("sched", f"调度算法切换：{old} → {algo}")
        if algo == "rr" and self.running_pid is not None:
            pcb = self.processes[self.running_pid]
            pcb.remaining_slice = pcb.quantum
        self._maybe_priority_preempt()

    def set_quantum(self, quantum: int) -> None:
        if quantum <= 0:
            raise KernelError("时间片必须为正整数")
        self.quantum = quantum
        self._log("sched", f"时间片设置为 {quantum}")

    def _maybe_priority_preempt(self) -> None:
        """【408考点】抢占式优先级：更高优先级进程进入就绪队列即抢占。"""
        if self.sched != "priority" or self.running_pid is None:
            return
        running = self.processes.get(self.running_pid)
        if running is None or running.state != ProcState.RUNNING:
            return
        ready = [self.processes[pid] for pid in self.ready if pid in self.processes]
        if not ready:
            return
        best = min(ready, key=lambda pcb: (pcb.priority, pcb.arrival, pcb.pid))
        if best.priority < running.priority:
            self._set_state(running, ProcState.READY)
            self.ready.append(running.pid)
            self._log(
                "sched",
                f"抢占：P{best.pid}（优先级 {best.priority}）抢占 P{running.pid}（优先级 {running.priority}）",
                best.pid,
            )
            self.running_pid = None

    def _select_next(self) -> int | None:
        if not self.ready:
            return None
        candidates = [pid for pid in self.ready if pid in self.processes]
        if not candidates:
            return None
        if self.sched == "rr":
            pid = candidates[0]
        elif self.sched == "sjf":
            pid = min(candidates, key=lambda p: (self.processes[p].remaining(), self.processes[p].arrival, p))
        elif self.sched == "priority":
            pid = min(candidates, key=lambda p: (self.processes[p].priority, self.processes[p].arrival, p))
        else:  # fcfs
            pid = min(candidates, key=lambda p: (self.processes[p].arrival, p))
        self.ready.remove(pid)
        return pid

    def _dispatch(self) -> bool:
        if self.running_pid is not None:
            current = self.processes.get(self.running_pid)
            if current is not None and current.state == ProcState.RUNNING:
                return True
            self.running_pid = None
        pid = self._select_next()
        if pid is None:
            return False
        pcb = self.processes[pid]
        self.running_pid = pid
        self.idle_logged = False
        self._set_state(pcb, ProcState.RUNNING)
        pcb.remaining_slice = pcb.quantum
        self.counts["context_switches"] += 1
        self._log(
            "context",
            f"上下文切换：保存原运行进程的 PC/PSW/R0~R3 到 PCB，"
            f"恢复 P{pid} 的上下文（PC={pcb.ctx.pc}，PSW={pcb.ctx.psw.mode}）",
            pid,
        )
        return True

    # ------------------------------------------------------------------
    # 时钟推进
    # ------------------------------------------------------------------
    def tick(self) -> dict[str, Any]:
        now = self.time
        if self._all_done():
            self.idle_ticks += 1
            self.time += 1
            return {"done": True}

        self._deliver_io(now)
        self._wake_sleepers(now)
        self._dispatch()

        ready_during_tick: list[int] = []
        if self.running_pid is None:
            self.idle_ticks += 1
            if not self.idle_logged:
                self._log("kernel", "CPU 空闲：就绪队列为空，等待中断")
                self.idle_logged = True
        else:
            self.idle_logged = False
            ready_during_tick = [
                pid
                for pid in self.ready
                if pid in self.processes and self.processes[pid].state == ProcState.READY
            ]
            self._event_time = now + 1
            try:
                self._execute(self.running_pid)
            finally:
                self._event_time = None

        self.time += 1
        for pid in ready_during_tick:
            pcb = self.processes.get(pid)
            if pcb is not None and pcb.state == ProcState.READY:
                pcb.wait_time += 1
        # 时间片用完/阻塞/退出都发生在拍边界：立刻调度下一个就绪进程，
        # 不把 CPU 空置一拍（否则 RR 轮换时甘特图会出现 1 拍空洞）。
        if self.running_pid is None:
            self._dispatch()
        return {"done": self._all_done()}

    def _deliver_io(self, now: int) -> None:
        completions = self.devs.tick(now)
        if len(completions) > 1:
            # 【408考点】简化中断嵌套：同一拍多个 IO 完成中断依次嵌套处理
            self.interrupt_stack.append(
                {"vector": -1, "kind": "io-batch", "time": now, "pid": None}
            )
            self._log("io", f"{len(completions)} 个 IO 完成中断同时到达，进入简化中断嵌套")
        for completion in completions:
            self._complete_io(completion)
        if len(completions) > 1:
            self.interrupt_stack.pop()
            self._log("io", "嵌套 IO 中断处理完毕，恢复外层上下文")

    def _complete_io(self, completion: dict[str, Any]) -> None:
        self.counts["io"] += 1
        self._interrupt(
            "io",
            VECTOR_IO,
            f"{completion['device']} 完成请求 #{completion['request']['rid']}（数据 {completion['data']}）",
            pid=completion["pid"],
        )
        pcb = self.processes.get(completion["pid"])
        if pcb is not None and pcb.state == ProcState.BLOCKED:
            pcb.blocked_reason = ""
            pcb.sleep_until = None
            self._set_state(pcb, ProcState.READY)
            if pcb.pid not in self.ready:
                self.ready.append(pcb.pid)
            self._log("io", f"IO 中断唤醒 P{pcb.pid}，进入就绪队列", pcb.pid)
            self._maybe_priority_preempt()

    def _wake_sleepers(self, now: int) -> None:
        for pcb in self._live():
            if pcb.state != ProcState.BLOCKED:
                continue
            if pcb.sleep_until is not None and pcb.sleep_until <= now:
                pcb.sleep_until = None
                pcb.blocked_reason = ""
                self._set_state(pcb, ProcState.READY)
                if pcb.pid not in self.ready:
                    self.ready.append(pcb.pid)
                self._log("timer", f"睡眠到期，唤醒 P{pcb.pid}", pcb.pid)
                self._maybe_priority_preempt()

    def _interrupt(self, kind: str, vector: int, handler: str, pid: int | None = None) -> None:
        """记录标准中断流程；嵌套深度通过 interrupt_stack 观察。"""
        depth = len(self.interrupt_stack)
        self._log(
            kind,
            f"中断请求：{VECTOR_NAMES.get(vector, '中断')}（向量 {vector}，嵌套深度 {depth + 1}）",
            pid,
        )
        self.interrupt_stack.append({"vector": vector, "kind": kind, "time": self.time, "pid": pid})
        self.max_interrupt_depth = max(self.max_interrupt_depth, len(self.interrupt_stack))
        self.last_interrupt = {
            "vector": vector,
            "kind": kind,
            "time": self._event_stamp(),
            "pid": pid,
            "depth": len(self.interrupt_stack),
            "name": VECTOR_NAMES.get(vector, "中断"),
        }
        self._log(kind, "保存断点：PC/PSW 压入内核栈", pid)
        self._log(kind, "关中断 → 进入内核态（管态）", pid)
        self._log(kind, f"中断处理程序：{handler}", pid)
        self._log(kind, "IRET：恢复断点 PC/PSW，切回用户态，开中断", pid)
        self.interrupt_stack.pop()

    def _timer_interrupt(self, pcb: PCB) -> None:
        """【408考点】时钟中断是 RR 调度的抢占触发源。"""
        self.counts["timer"] += 1
        self._interrupt(
            "timer",
            VECTOR_TIMER,
            f"时间片用完，P{pcb.pid} 让出 CPU，重新排队",
            pid=pcb.pid,
        )
        self._set_state(pcb, ProcState.READY)
        pcb.remaining_slice = pcb.quantum
        if pcb.pid not in self.ready:
            self.ready.append(pcb.pid)
        self.running_pid = None

    # ------------------------------------------------------------------
    # 指令执行
    # ------------------------------------------------------------------
    def _execute(self, pid: int) -> None:
        pcb = self.processes.get(pid)
        if pcb is None or pcb.state != ProcState.RUNNING:
            return
        if pcb.ctx.pc < 0 or pcb.ctx.pc >= len(pcb.instructions):
            self.terminate_process(pid, 0, "PC 越过程序出口")
            return

        # 内存取指：分页模式下检查缺页
        access = self.mem.access_fetch(pid, pcb.ctx.pc, self.time)
        if access.get("no_memory"):
            self._exception(pcb, VECTOR_ADDRESS, "进程没有内存映像")
            return
        if access.get("fault"):
            self._page_fault(pcb, int(access["page"]))
            return
        if not access.get("ok", False):
            self._exception(pcb, VECTOR_ADDRESS, f"取指地址 {pcb.ctx.pc} 越界")
            return

        instr = pcb.instructions[pcb.ctx.pc]
        pcb.ctx.ir = instr.display()
        pcb.ctx.psw.mode = "user"
        pcb.ctx.pc += 1  # PC 指向下一条；跳转指令会覆盖

        op = instr.op
        args = instr.args
        try:
            if op == "MOV":
                pcb.ctx.regs[args[0]] = self._value(pcb, args[1])
            elif op in {"ADD", "SUB", "MUL", "DIV"}:
                left = pcb.ctx.regs[args[0]]
                right = self._value(pcb, args[1])
                if op == "ADD":
                    result = left + right
                elif op == "SUB":
                    result = left - right
                elif op == "MUL":
                    result = left * right
                else:
                    if right == 0:
                        raise ZeroDivisionError
                    result = int(left / right)
                pcb.ctx.regs[args[0]] = result
                self._set_arith_flags(pcb, result)
            elif op == "CMP":
                left = self._value(pcb, args[0])
                right = self._value(pcb, args[1])
                self._set_cmp_flags(pcb, left - right)
            elif op == "JMP":
                pcb.ctx.pc = int(args[0])
            elif op in {"JE", "JNE", "JL", "JLE", "JG", "JGE"}:
                if self._branch_taken(pcb, op):
                    pcb.ctx.pc = int(args[0])
            elif op == "SYSCALL":
                self._syscall(pcb, str(args[0]))
            elif op == "HALT":
                self.terminate_process(pid, 0, "HALT")
                return
            elif op == "IRET":
                if pcb.ctx.psw.mode == "user":
                    self._exception(pcb, VECTOR_ILLEGAL, "用户态执行特权指令 IRET")
                    return
                pcb.ctx.psw.mode = "user"
            elif op == "NOP":
                pass
            else:
                self._exception(pcb, VECTOR_ILLEGAL, f"非法指令 {op}")
                return
        except ZeroDivisionError:
            self._exception(pcb, VECTOR_ILLEGAL, "除零异常")
            return

        self.busy_ticks += 1
        pcb.cpu_time += 1
        if pcb.state == ProcState.RUNNING and self.sched == "rr":
            pcb.remaining_slice -= 1
            if pcb.remaining_slice <= 0:
                self._timer_interrupt(pcb)

    @staticmethod
    def _value(pcb: PCB, operand: Any) -> int:
        if isinstance(operand, tuple) and operand and operand[0] == "reg":
            return pcb.ctx.regs[int(operand[1])]
        return int(operand)

    @staticmethod
    def _set_arith_flags(pcb: PCB, result: int) -> None:
        pcb.ctx.psw.zf = 1 if result == 0 else 0
        pcb.ctx.psw.sf = 1 if result < 0 else 0
        pcb.ctx.psw.of = 0

    @staticmethod
    def _set_cmp_flags(pcb: PCB, result: int) -> None:
        pcb.ctx.psw.zf = 1 if result == 0 else 0
        pcb.ctx.psw.sf = 1 if result < 0 else 0
        pcb.ctx.psw.of = 0

    @staticmethod
    def _branch_taken(pcb: PCB, op: str) -> bool:
        psw = pcb.ctx.psw
        less = psw.sf != psw.of
        if op == "JE":
            return psw.zf == 1
        if op == "JNE":
            return psw.zf == 0
        if op == "JL":
            return less
        if op == "JLE":
            return psw.zf == 1 or less
        if op == "JG":
            return psw.zf == 0 and not less
        if op == "JGE":
            return not less
        return False

    # ------------------------------------------------------------------
    # 缺页 / 异常
    # ------------------------------------------------------------------
    def _page_fault(self, pcb: PCB, page: int) -> None:
        self.counts["page_fault"] += 1
        self._log(
            "page_fault",
            f"缺页异常（向量 {VECTOR_PAGE_FAULT}）：P{pcb.pid} 访问第 {page} 页（PC={pcb.ctx.pc}）",
            pcb.pid,
        )
        self._log("page_fault", "保存断点 → 关中断 → 进入内核态", pcb.pid)
        result = self.mem.handle_fault(pcb.pid, page, self.time)
        if not result.get("ok"):
            self._log("page_fault", f"缺页处理失败：{result.get('reason', '无可用页框')}", pcb.pid)
            self.terminate_process(pcb.pid, -11, "缺页且无页框可分配")
            return
        replaced = result.get("replaced")
        if replaced:
            self._log(
                "page_fault",
                f"页面置换（{self.mem.replacer.upper()}）：淘汰 P{replaced['pid']} 第 {replaced['page']} 页，"
                f"占用页框 {replaced['frame']}",
                pcb.pid,
            )
        self._log("page_fault", f"装入第 {page} 页 → 页框 {result['frame']}，更新页表有效位", pcb.pid)
        self._log("page_fault", "IRET：重试被中断的取指", pcb.pid)
        self.busy_ticks += 1

    def _exception(self, pcb: PCB, vector: int, reason: str) -> None:
        kind = "address" if vector == VECTOR_ADDRESS else "illegal"
        self.counts[kind] += 1
        self._log(kind, f"{VECTOR_NAMES.get(vector, '异常')}（向量 {vector}）：{reason}", pcb.pid)
        self._log(kind, "保存断点 → 关中断 → 进入内核态，异常处理程序终止进程", pcb.pid)
        self.terminate_process(pcb.pid, -11 if kind == "address" else -4, reason)
        self._log(kind, "调度器选择下一个进程", pcb.pid)

    # ------------------------------------------------------------------
    # 系统调用
    # ------------------------------------------------------------------
    def _syscall(self, pcb: PCB, name: str) -> None:
        self.counts["syscall"] += 1
        self._log("syscall", f"访管中断（向量 {VECTOR_SYSCALL}）：SYSCALL {name}，陷入内核", pcb.pid)
        pcb.ctx.psw.mode = "kernel"

        if name == "getpid":
            pcb.ctx.regs[0] = pcb.pid
            self._syscall_return(pcb, f"getpid() = {pcb.pid}")
        elif name == "write":
            value = pcb.ctx.regs[0]
            request = self.devs.submit(pcb.pid, str(value), self.time)
            if request is None:
                pcb.ctx.regs[0] = -1
                self._syscall_return(pcb, "write() 失败：设备不存在")
                return
            self._log(
                "syscall",
                f"write({value}) → tty0 请求 #{request['rid']} 入队，进程阻塞等待 IO 完成中断",
                pcb.pid,
            )
            pcb.blocked_reason = "io:tty0"
            self._set_state(pcb, ProcState.BLOCKED)
            pcb.ctx.psw.mode = "user"
            self.running_pid = None
        elif name == "sleep":
            count = pcb.ctx.regs[0]
            if count < 0:
                pcb.blocked_reason = "sleep"
                pcb.sleep_until = None
                self._log("syscall", "sleep() 无参数：进程永久阻塞，等待 wakeup 命令", pcb.pid)
            else:
                pcb.sleep_until = self.time + count
                pcb.blocked_reason = f"sleep:{count}"
                self._log("syscall", f"sleep({count})：进程阻塞到 t={pcb.sleep_until}", pcb.pid)
            self._set_state(pcb, ProcState.BLOCKED)
            pcb.ctx.psw.mode = "user"
            self.running_pid = None
        elif name == "acquire":
            rid = pcb.ctx.regs[0]
            self._log("syscall", f"acquire({rid}) 申请资源", pcb.pid)
            result = self.res.acquire(pcb, rid)
            self._handle_resource_result(pcb, "acquire", rid, result)
        elif name == "release":
            rid = pcb.ctx.regs[0]
            self._log("syscall", f"release({rid}) 释放资源", pcb.pid)
            result = self.res.release(pcb, rid)
            self._handle_resource_result(pcb, "release", rid, result)
        else:
            self._exception(pcb, VECTOR_ILLEGAL, f"未知系统调用 {name}")
            return

        self._detect_deadlock()

    def _syscall_return(self, pcb: PCB, message: str) -> None:
        pcb.ctx.psw.mode = "user"
        self._log("syscall", message + "；IRET 返回用户态", pcb.pid)

    def _handle_resource_result(self, pcb: PCB, op: str, rid: int, result: dict[str, Any]) -> None:
        status = result.get("status")
        message = result.get("message", "")
        if status == "granted":
            pcb.ctx.regs[0] = 1
            self._syscall_return(pcb, f"{op}({rid}) 成功" + (f"；{message}" if message else ""))
        elif status == "released":
            pcb.ctx.regs[0] = 1
            self._syscall_return(pcb, f"{op}({rid}) 成功")
        elif status == "blocked":
            pcb.blocked_reason = f"resource:R{rid}"
            self._set_state(pcb, ProcState.BLOCKED)
            pcb.ctx.psw.mode = "user"
            self.running_pid = None
            self._log("deadlock", f"{message}", pcb.pid)
        elif status == "denied":
            pcb.ctx.regs[0] = 0
            self._log("banker", message, pcb.pid)
            self._syscall_return(pcb, f"{op}({rid}) 被银行家算法拒绝")
        else:
            pcb.ctx.regs[0] = -1
            self._syscall_return(pcb, f"{op}({rid}) 失败：{message}")

        for wake in result.get("woken", []) or []:
            self._wake_pid(int(wake["pid"]), f"资源 R{wake['rid']} 已满足")
        self._maybe_priority_preempt()

    def _wake_pid(self, pid: int, reason: str) -> None:
        pcb = self.processes.get(pid)
        if pcb is None or pcb.state != ProcState.BLOCKED:
            return
        if pcb.waiting:
            return
        if pcb.blocked_reason.startswith("resource") or pcb.blocked_reason == "":
            pcb.blocked_reason = ""
            pcb.sleep_until = None
            self._set_state(pcb, ProcState.READY)
            if pid not in self.ready:
                self.ready.append(pid)
            self._log("deadlock", f"唤醒 P{pid}：{reason}，进入就绪队列", pid)

    def _apply_wake(self, woken: list[dict[str, Any]]) -> None:
        for item in woken:
            self._wake_pid(int(item["pid"]), f"资源 R{item['rid']} 已满足")

    def _detect_deadlock(self) -> None:
        before = set(self.res.deadlocked)
        deadlocked = self.res.detect(self.processes, self.time)
        after = set(deadlocked)
        if after and after != before:
            names = "、".join(f"P{pid}" for pid in sorted(after))
            self._log("deadlock", f"死锁检测：等待图中发现环，死锁进程 {names}")
        elif before and not after:
            self._log("deadlock", "死锁检测：等待环已解除")

    # ------------------------------------------------------------------
    # 信号
    # ------------------------------------------------------------------
    def send_signal(self, pid: int, sig: int = 9) -> None:
        pcb = self.processes.get(pid)
        if pcb is None or pcb.state in {ProcState.TERMINATED, ProcState.ZOMBIE}:
            raise KernelError(f"进程 {pid} 不存在或已结束")
        if sig in pcb.signal_mask:
            pcb.pending_signals.append(sig)
            self._log("signal", f"信号 {sig} 被 P{pid} 的信号掩码屏蔽，挂起", pid)
            return
        if sig == 9:
            self._log("signal", f"P{pid} 收到 SIGKILL(9)，立即终止", pid)
            self.terminate_process(pid, -9, "SIGKILL")
            return
        handler = pcb.signal_handlers.get(sig)
        if handler is not None:
            self._log("signal", f"P{pid} 收到信号 {sig}：进入内核态处理，跳转用户处理入口 PC={handler}", pid)
            pcb.ctx.pc = handler
            if pcb.state == ProcState.BLOCKED:
                pcb.blocked_reason = ""
                pcb.sleep_until = None
                self._set_state(pcb, ProcState.READY)
                if pid not in self.ready:
                    self.ready.append(pid)
            self._log("signal", f"IRET 返回用户态，从信号处理入口继续执行", pid)
            return
        if sig == 15:
            self._log("signal", f"P{pid} 收到 SIGTERM(15)，默认动作终止", pid)
            self.terminate_process(pid, -15, "SIGTERM")
        else:
            self._log("signal", f"P{pid} 收到信号 {sig}，无处理入口，忽略", pid)

    def install_signal_handler(self, pid: int, sig: int, pc: int) -> None:
        pcb = self.processes.get(pid)
        if pcb is None:
            raise KernelError(f"进程 {pid} 不存在")
        if pc < 0 or pc >= len(pcb.instructions):
            raise KernelError(f"信号处理入口 PC={pc} 超出程序范围 0~{len(pcb.instructions)-1}")
        pcb.signal_handlers[sig] = pc
        self._log("signal", f"P{pid} 注册信号 {sig} 处理入口 PC={pc}", pid)

    # ------------------------------------------------------------------
    # 配置切换
    # ------------------------------------------------------------------
    def set_mem_mode(self, mode: str) -> None:
        if mode not in MEM_MODES:
            raise KernelError(f"未知内存模式：{mode}")
        live = self._live()
        self.mem.clear()
        self.mem.set_mode(mode)
        failed: list[int] = []
        for pcb in live:
            ok, reason = self.mem.allocate_process(pcb.pid, len(pcb.instructions), self.time)
            if not ok:
                failed.append(pcb.pid)
                self._log("memory", f"切换到 {mode} 后 P{pcb.pid} 内存分配失败：{reason}", pcb.pid)
        self._log("memory", f"内存管理模式切换为 {mode}，已重新建立内存映像")
        for pid in failed:
            self.terminate_process(pid, -11, "内存模式切换后分配失败")

    def set_replacer(self, replacer: str) -> None:
        if replacer not in REPLACERS:
            raise KernelError(f"未知置换算法：{replacer}")
        self.mem.replacer = replacer
        self._log("memory", f"页面置换算法切换为 {replacer.upper()}")

    def set_fit(self, fit: str) -> None:
        if fit not in FITS:
            raise KernelError(f"未知分配算法：{fit}")
        self.mem.fit = fit
        self._log("memory", f"连续分区分配算法切换为 {fit}")

    def set_banker(self, enabled: bool) -> None:
        self.res.banker = enabled
        self._log("banker", f"银行家算法已{'开启' if enabled else '关闭'}")

    # ------------------------------------------------------------------
    # 资源 / 死锁解除
    # ------------------------------------------------------------------
    def resolve_deadlock(self, strategy: str = "preempt") -> str:
        if strategy == "abort":
            if not self.res.deadlocked:
                self.res.detect(self.processes, self.time)
            victims = list(self.res.deadlocked)
            if not victims:
                raise KernelError("当前没有检测到死锁进程")
            victim = max(victims)
            self._log("deadlock", f"死锁解除：撤销进程 P{victim}", victim)
            self.terminate_process(victim, -6, "死锁解除（撤销进程）")
            self._detect_deadlock()
            return f"已撤销进程 P{victim}，释放其全部资源"
        result = self.res.preempt(self.processes)
        if not result.get("ok"):
            raise KernelError(result.get("message", "无法剥夺资源"))
        self._log("deadlock", f"死锁解除：{result['message']}", result.get("victim"))
        self._apply_wake(result.get("woken", []))
        self._detect_deadlock()
        return result["message"]

    # ------------------------------------------------------------------
    # 快照
    # ------------------------------------------------------------------
    def save_snapshot(self, name: str) -> None:
        clone = copy.deepcopy(self)
        SNAPSHOTS[name] = clone
        self._log("snapshot", f"快照已保存：{name}（t={self.time}）")

    def load_snapshot(self, name: str) -> None:
        if name not in SNAPSHOTS:
            raise KernelError(f"快照不存在：{name}")
        clone = copy.deepcopy(SNAPSHOTS[name])
        self.__dict__.update(clone.__dict__)
        self.mem.pcb_lookup = self._find_pcb
        self.res.pcb_lookup = self._find_pcb
        self.res.process_lookup = self._find_pcb
        self._log("snapshot", f"快照已加载：{name}（t={self.time}）")

    def reset(self) -> None:
        """保留调度/内存/文件配置，重置全部动态状态。"""
        config = {
            "sched": self.sched,
            "quantum": self.quantum,
            "mem_mode": self.mem.mode,
            "replacer": self.mem.replacer,
            "fit": self.mem.fit,
            "banker": self.res.banker,
            "alloc_mode": self.fs.alloc_mode,
        }
        self.__init__()
        self.sched = config["sched"]
        self.quantum = config["quantum"]
        self.mem.set_mode(config["mem_mode"])
        self.mem.replacer = config["replacer"]
        self.mem.fit = config["fit"]
        self.res.banker = config["banker"]
        self.fs.alloc_mode = config["alloc_mode"]
        self._log(
            "system",
            f"系统已重置（调度 {self.sched} · 内存 {self.mem.mode} · 置换 {self.mem.replacer.upper()}）",
        )

    # ------------------------------------------------------------------
    # 命令 / 运行
    # ------------------------------------------------------------------
    def execute_command(self, line: str) -> dict[str, Any]:
        from .shell import Shell

        return Shell(self).execute(line)

    def step(self, ticks: int = 1, honor_breakpoints: bool = False) -> dict[str, Any]:
        executed = 0
        hit = None
        for _ in range(max(1, ticks)):
            if honor_breakpoints:
                hit = self._check_breakpoint()
                if hit:
                    break
            if self._all_done() or self.is_stalled():
                break
            self.tick()
            executed += 1
        return {
            "ticks": executed,
            "breakpoint": hit,
            "halted": self._all_done(),
            "stalled": self.is_stalled(),
            "time": self.time,
        }

    def _check_breakpoint(self) -> dict[str, Any] | None:
        if self.running_pid is None:
            return None
        pcb = self.processes.get(self.running_pid)
        if pcb is None:
            return None
        points = self.breakpoints.get(pcb.pid)
        if not points or pcb.ctx.pc not in points:
            self.last_bp = None
            return None
        key = (pcb.pid, pcb.ctx.pc)
        if self.last_bp == key:
            self.last_bp = None
            return None
        self.last_bp = key
        hit = {"pid": pcb.pid, "pc": pcb.ctx.pc, "name": pcb.name}
        self._log("breakpoint", f"断点命中：P{pcb.pid} PC={pcb.ctx.pc}，自动暂停", pcb.pid)
        return hit

    def run_ticks(self, ticks: int = 40) -> dict[str, Any]:
        return self.step(ticks, honor_breakpoints=True)

    # ------------------------------------------------------------------
    # 状态导出
    # ------------------------------------------------------------------
    def gantt(self) -> list[dict[str, Any]]:
        result = []
        for pcb in sorted(self.processes.values(), key=lambda item: item.pid):
            events = list(pcb.lifecycle)
            if not events:
                continue
            end_time = pcb.finish if pcb.finish is not None else self.time
            if end_time <= events[-1][0]:
                end_time = events[-1][0] + 1
            segments: list[dict[str, Any]] = []
            for index, (start, state) in enumerate(events):
                end = events[index + 1][0] if index + 1 < len(events) else end_time
                end = max(end, start)
                if end <= start:
                    continue
                if segments and segments[-1]["state"] == state and segments[-1]["end"] == start:
                    segments[-1]["end"] = end
                else:
                    segments.append({"start": start, "end": end, "state": state})
            result.append({"pid": pcb.pid, "name": pcb.name, "segments": segments})
        return result

    def metrics(self) -> dict[str, Any]:
        process_rows = []
        finished = []
        for pcb in sorted(self.processes.values(), key=lambda item: item.pid):
            turnaround = None
            weighted = None
            if pcb.finish is not None:
                turnaround = pcb.finish - pcb.arrival
                weighted = turnaround / pcb.burst if pcb.burst else 0.0
                finished.append((turnaround, weighted))
            process_rows.append(
                {
                    "pid": pcb.pid,
                    "name": pcb.name,
                    "state": pcb.state.value,
                    "arrival": pcb.arrival,
                    "finish": pcb.finish,
                    "burst": pcb.burst,
                    "turnaround": turnaround,
                    "weighted_turnaround": round(weighted, 3) if weighted is not None else None,
                    "cpu_time": pcb.cpu_time,
                    "wait_time": pcb.wait_time,
                }
            )
        avg_turnaround = sum(item[0] for item in finished) / len(finished) if finished else 0.0
        avg_weighted = sum(item[1] for item in finished) / len(finished) if finished else 0.0
        mem_stats = self.mem.stats
        return {
            "cpu_utilization": round(
                self.busy_ticks / self.time * 100, 2
            ) if self.time else 0.0,
            "busy_ticks": self.busy_ticks,
            "idle_ticks": self.idle_ticks,
            "time": self.time,
            "avg_turnaround": round(avg_turnaround, 3),
            "avg_weighted_turnaround": round(avg_weighted, 3),
            "context_switches": self.counts["context_switches"],
            "interrupt_counts": {
                "timer": self.counts["timer"],
                "io": self.counts["io"],
                "page_fault": self.counts["page_fault"],
                "syscall": self.counts["syscall"],
                "address": self.counts["address"],
                "illegal": self.counts["illegal"],
            },
            "page": {
                "accesses": mem_stats["accesses"],
                "faults": mem_stats["faults"],
                "replacements": mem_stats["replacements"],
                "fault_rate": round(
                    mem_stats["faults"] / mem_stats["accesses"] * 100, 2
                ) if mem_stats["accesses"] else 0.0,
            },
            "io_count": self.devs.io_count,
            "processes": process_rows,
        }

    def state(self) -> dict[str, Any]:
        running = self.processes.get(self.running_pid) if self.running_pid is not None else None
        cpu = None
        if running is not None and running.state == ProcState.RUNNING:
            cpu = {
                "pid": running.pid,
                "name": running.name,
                **running.ctx.to_dict(),
                "instruction": running.instructions[running.ctx.pc].display()
                if 0 <= running.ctx.pc < len(running.instructions)
                else "",
                "remaining_slice": running.remaining_slice,
            }
        return {
            "time": self.time,
            "halted": self._all_done(),
            "stalled": self.is_stalled(),
            "running_pid": self.running_pid,
            "selected_pid": self.selected_pid,
            "config": {
                "sched": self.sched,
                "quantum": self.quantum,
                "mem_mode": self.mem.mode,
                "replacer": self.mem.replacer,
                "fit": self.mem.fit,
                "banker": self.res.banker,
                "fs_alloc": self.fs.alloc_mode,
            },
            "cpu": cpu,
            "processes": [pcb.to_dict() for pcb in sorted(self.processes.values(), key=lambda item: item.pid)],
            "ready_queue": [pid for pid in self.ready if pid in self.processes],
            "blocked_queue": [
                pcb.pid for pcb in sorted(self.processes.values(), key=lambda item: item.pid)
                if pcb.state == ProcState.BLOCKED
            ],
            "resource_wait": [
                pcb.pid for pcb in sorted(self.processes.values(), key=lambda item: item.pid)
                if pcb.waiting
            ],
            "gantt": self.gantt(),
            "metrics": self.metrics(),
            "memory": self.mem.to_state(),
            "filesystem": self.fs.to_state(),
            "io": self.devs.to_state(),
            "deadlock": self.res.to_state(self.processes, self.time),
            "interrupts": {
                "stack": list(self.interrupt_stack),
                "max_depth": self.max_interrupt_depth,
                "last": self.last_interrupt,
                "counts": dict(self.counts),
            },
            "breakpoints": {str(pid): sorted(points) for pid, points in self.breakpoints.items()},
            "logs": self.logs[-STATE_LOG_LIMIT:],
            "log_seq": self.log_seq,
            "shell": {
                "cwd": self.shell_cwd,
                "fds": {str(fd): oid for fd, oid in self.shell_fds.items()},
            },
        }
