"""OSLab 内核核心模型。

【408考点】PCB、进程上下文（PC/IR/PSW/R0~R3）、五态转换、
PSW 中的管态/目态与 ZF/OF 标志，都是操作系统大题的原始模型。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ProcState(str, Enum):
    """【408考点】进程五态：就绪、运行、阻塞、终止、僵尸。"""

    READY = "ready"
    RUNNING = "running"
    BLOCKED = "blocked"
    TERMINATED = "terminated"
    ZOMBIE = "zombie"


# 中断向量号：内中断（异常）在前，外中断在后。
VECTOR_SYSCALL = 0
VECTOR_PAGE_FAULT = 1
VECTOR_ADDRESS = 2
VECTOR_ILLEGAL = 3
VECTOR_TIMER = 4
VECTOR_IO = 5

VECTOR_NAMES = {
    VECTOR_SYSCALL: "访管中断",
    VECTOR_PAGE_FAULT: "缺页异常",
    VECTOR_ADDRESS: "地址越界异常",
    VECTOR_ILLEGAL: "非法指令异常",
    VECTOR_TIMER: "时钟中断",
    VECTOR_IO: "IO 完成中断",
}


@dataclass
class PSW:
    """【408考点】程序状态字：管态/目态 + 条件标志。

    mode: kernel=管态（内核态），user=目态（用户态）。
    zf: 零标志；sf: 符号标志；of: 溢出标志。
    408 常考 ZF/OF；SF 用于有符号比较的完整判断。
    """

    mode: str = "user"
    zf: int = 0
    sf: int = 0
    of: int = 0

    def copy(self) -> "PSW":
        return PSW(mode=self.mode, zf=self.zf, sf=self.sf, of=self.of)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "zf": self.zf,
            "sf": self.sf,
            "of": self.of,
        }


@dataclass
class Context:
    """【408考点】进程上下文 = PC + IR + PSW + 通用寄存器。"""

    pc: int = 0
    ir: str = ""
    psw: PSW = field(default_factory=PSW)
    regs: list[int] = field(default_factory=lambda: [0, 0, 0, 0])

    def copy(self) -> "Context":
        return Context(
            pc=self.pc,
            ir=self.ir,
            psw=self.psw.copy(),
            regs=list(self.regs),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "pc": self.pc,
            "ir": self.ir,
            "psw": self.psw.to_dict(),
            "regs": list(self.regs),
        }


@dataclass
class Instruction:
    """IR 指令：op + args，line 记录源码行号，便于前端联动。"""

    op: str
    args: list[Any]
    line: int = 0
    text: str = ""

    def display(self) -> str:
        if self.text:
            return self.text
        return format_instruction(self.op, self.args)

    def to_dict(self, pc: int) -> dict[str, Any]:
        return {
            "pc": pc,
            "op": self.op,
            "args": self.args,
            "line": self.line,
            "text": self.display(),
        }


def format_instruction(op: str, args: list[Any]) -> str:
    """把指令格式化成汇编风格文本，供调试面板展示。"""
    if op == "SYSCALL":
        return f"SYSCALL {args[0]}"
    if op in {"JMP", "JE", "JNE", "JL", "JLE", "JG", "JGE"}:
        return f"{op} L{args[0]}"
    if op in {"MOV"}:
        return f"MOV {_reg_name(args[0])}, {_operand(args[1])}"
    if op in {"ADD", "SUB", "MUL", "DIV", "CMP"}:
        return f"{op} {_operand(args[0])}, {_operand(args[1])}"
    if op == "HALT":
        return "HALT"
    if op == "IRET":
        return "IRET"
    if op == "NOP":
        return "NOP"
    return " ".join([op, *[str(a) for a in args]])


def _reg_name(value: Any) -> str:
    if isinstance(value, int) and 0 <= value <= 3:
        return f"R{value}"
    return str(value)


def _operand(value: Any) -> str:
    if isinstance(value, tuple) and value and value[0] == "reg":
        return f"R{value[1]}"
    if isinstance(value, int) and value >= 0:
        return str(value)
    return str(value)


@dataclass
class PCB:
    """【408考点】进程控制块：标识、状态、上下文、资源、文件、信号。"""

    pid: int
    ppid: int | None
    name: str
    state: ProcState = ProcState.READY
    priority: int = 5
    quantum: int = 4
    remaining_slice: int = 4
    ctx: Context = field(default_factory=Context)
    instructions: list[Instruction] = field(default_factory=list)
    source: str = ""
    arrival: int = 0
    finish: int | None = None
    burst: int = 0
    cpu_time: int = 0
    wait_time: int = 0
    held: dict[int, int] = field(default_factory=dict)
    waiting: dict[int, int] = field(default_factory=dict)
    signal_mask: set[int] = field(default_factory=set)
    signal_handlers: dict[int, int] = field(default_factory=dict)
    pending_signals: list[int] = field(default_factory=list)
    fd_table: dict[int, int] = field(default_factory=dict)
    exit_code: int | None = None
    blocked_reason: str = ""
    sleep_until: int | None = None
    lifecycle: list[tuple[int, str]] = field(default_factory=list)

    # ---- 状态迁移：记录甘特图时间线 ----
    def set_state(self, state: ProcState, now: int) -> None:
        if self.state == state:
            return
        self.state = state
        self.lifecycle.append((now, state.value))

    def remaining(self) -> int:
        return max(0, len(self.instructions) - self.ctx.pc)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "ppid": self.ppid,
            "name": self.name,
            "state": self.state.value,
            "priority": self.priority,
            "quantum": self.quantum,
            "remaining_slice": self.remaining_slice,
            "context": self.ctx.to_dict(),
            "instructions": [
                instr.to_dict(pc) for pc, instr in enumerate(self.instructions)
            ],
            "source": self.source,
            "arrival": self.arrival,
            "finish": self.finish,
            "burst": self.burst,
            "remaining": self.remaining(),
            "cpu_time": self.cpu_time,
            "wait_time": self.wait_time,
            "held": {str(k): v for k, v in self.held.items()},
            "waiting": {str(k): v for k, v in self.waiting.items()},
            "signal_mask": sorted(self.signal_mask),
            "signal_handlers": {str(k): v for k, v in self.signal_handlers.items()},
            "pending_signals": list(self.pending_signals),
            "fd_table": {str(k): v for k, v in self.fd_table.items()},
            "exit_code": self.exit_code,
            "blocked_reason": self.blocked_reason,
            "sleep_until": self.sleep_until,
        }
