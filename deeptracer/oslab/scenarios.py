"""OSLab 多进程教学场景。

场景会重置内核并一次创建多个进程，便于直接观察调度、资源阻塞、
IO 队列与死锁。用户自己的源码可以用 shell 的 spawn 命令复制进程。
"""

from __future__ import annotations

from dataclasses import dataclass

from .examples import EXAMPLES_BY_ID


@dataclass(frozen=True)
class ScenarioProcess:
    name: str
    source: str
    priority: int = 5


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    summary: str
    sched: str
    quantum: int
    banker: bool
    processes: tuple[ScenarioProcess, ...]


def _loop_source(count: int) -> str:
    return f"""# 调度场景：CPU 密集循环
r0 = 0
while r0 < {count}:
    r0 = r0 + 1
"""


_RESOURCE_SOURCE = """# 资源竞争：R1 只有 1 个实例，重复申请/占用/释放
r0 = 0
while r0 < 3:
    acquire(1)
    sleep(3)
    release(1)
    r0 = r0 + 1
"""

_IO_SOURCE = """# IO 队列：每次 write 都会阻塞等待 tty0
write(1)
write(2)
write(3)
"""

_DEADLOCK_A = EXAMPLES_BY_ID["deadlock-a"]["source"]
_DEADLOCK_B = EXAMPLES_BY_ID["deadlock-b"]["source"]


SCENARIOS: dict[str, Scenario] = {
    "sched": Scenario(
        id="sched",
        title="3 进程调度",
        summary="三个不同长度的 CPU 密集进程，观察就绪队列、RR 时间片和甘特图。",
        sched="rr",
        quantum=2,
        banker=False,
        processes=(
            ScenarioProcess("A-short", _loop_source(6), 2),
            ScenarioProcess("B-mid", _loop_source(12), 5),
            ScenarioProcess("C-long", _loop_source(18), 8),
        ),
    ),
    "resource": Scenario(
        id="resource",
        title="资源竞争（阻塞队列）",
        summary="三个进程竞争只有 1 个实例的 R1：一个持有并 sleep，另外两个进入阻塞/资源等待。",
        sched="rr",
        quantum=2,
        banker=False,
        processes=(
            ScenarioProcess("R-1", _RESOURCE_SOURCE, 5),
            ScenarioProcess("R-2", _RESOURCE_SOURCE, 5),
            ScenarioProcess("R-3", _RESOURCE_SOURCE, 5),
        ),
    ),
    "deadlock": Scenario(
        id="deadlock",
        title="死锁 A/B",
        summary="A 先申请 R1 再申请 R2，B 反序；quantum=2 交错持有后形成等待环。",
        sched="rr",
        quantum=2,
        banker=False,
        processes=(
            ScenarioProcess("A", _DEADLOCK_A, 5),
            ScenarioProcess("B", _DEADLOCK_B, 5),
        ),
    ),
    "banker": Scenario(
        id="banker",
        title="银行家避免死锁",
        summary="与死锁场景相同，但开启银行家算法；不安全请求会被拒绝。",
        sched="rr",
        quantum=2,
        banker=True,
        processes=(
            ScenarioProcess("A", _DEADLOCK_A, 5),
            ScenarioProcess("B", _DEADLOCK_B, 5),
        ),
    ),
    "io": Scenario(
        id="io",
        title="多进程 IO 队列",
        summary="三个进程连续 write，tty0 串行处理，观察 IO 阻塞、完成中断与唤醒。",
        sched="rr",
        quantum=2,
        banker=False,
        processes=(
            ScenarioProcess("IO-1", _IO_SOURCE, 5),
            ScenarioProcess("IO-2", _IO_SOURCE, 5),
            ScenarioProcess("IO-3", _IO_SOURCE, 5),
        ),
    ),
}


def get_scenario(name: str) -> Scenario | None:
    return SCENARIOS.get(name.lower())


def scenario_table() -> str:
    lines = ["可用场景："]
    for scenario in SCENARIOS.values():
        lines.append(f"  {scenario.id:<9} {scenario.title} —— {scenario.summary}")
    return "\n".join(lines)
