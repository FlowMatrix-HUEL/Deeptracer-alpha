"""OSLab 服务层：单例内核、并发锁、源码提交、对比实验。"""

from __future__ import annotations

from threading import RLock
from typing import Any

from .examples import EXAMPLES
from .kernel import Kernel, KernelError
from .translator import TranslateError, translate

SCHED_ALGOS = ["fcfs", "sjf", "rr", "priority"]
REPLACERS = ["fifo", "lru", "opt"]


class OSLabService:
    def __init__(self) -> None:
        self._lock = RLock()
        self.kernel = Kernel()

    # ------------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        with self._lock:
            return self.kernel.state()

    def command(self, line: str) -> dict[str, Any]:
        with self._lock:
            self.kernel._log("shell", f"$ {line}")
            return self.kernel.execute_command(line)

    def submit_source(
        self,
        source: str,
        name: str | None = None,
        priority: int = 5,
        quantum: int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            pcb = self.kernel.create_process(
                source=source,
                name=name,
                priority=max(0, int(priority)),
                quantum=quantum,
            )
            self.kernel.selected_pid = pcb.pid
            return {
                "ok": True,
                "pid": pcb.pid,
                "name": pcb.name,
                "instructions": len(pcb.instructions),
                "message": f"翻译成功：{len(pcb.instructions)} 条 IR 指令，已创建 {pcb.name}（PID {pcb.pid}）",
            }

    def examples(self) -> list[dict[str, Any]]:
        return EXAMPLES

    def check_source(self, source: str) -> dict[str, Any]:
        if not source.strip():
            raise KernelError("源码为空")
        try:
            instructions = translate(source)
        except TranslateError as exc:
            raise KernelError(str(exc)) from exc
        return {
            "ok": True,
            "instructions": len(instructions),
            "message": f"翻译通过：{len(instructions)} 条 IR 指令",
        }

    # ------------------------------------------------------------------
    # 对比实验：每次使用全新的内核实例，避免污染当前调试现场
    # ------------------------------------------------------------------
    def compare(
        self, kind: str, source: str, copies: int = 2, ticks: int = 900
    ) -> dict[str, Any]:
        if not source.strip():
            raise KernelError("源码为空")
        # 先验证源码，避免每个算法重复报错
        probe = Kernel()
        probe.create_process(source, name="probe")
        copies = max(1, min(int(copies), 4))
        ticks = max(50, min(int(ticks), 3000))
        if kind == "sched":
            return self._compare_sched(source, copies, ticks)
        if kind == "replacer":
            return self._compare_replacer(source, ticks)
        raise KernelError("对比类型必须是 sched 或 replacer")

    def _compare_sched(self, source: str, copies: int, ticks: int) -> dict[str, Any]:
        results = []
        for index, algo in enumerate(SCHED_ALGOS):
            kernel = Kernel()
            kernel.set_sched(algo)
            try:
                for copy_index in range(copies):
                    kernel.create_process(
                        source,
                        name=f"{algo.upper()}{copy_index + 1}",
                        priority=1 + copy_index * 3,
                    )
                outcome = kernel.run_ticks(ticks)
                metrics = kernel.metrics()
                results.append(
                    {
                        "algo": algo,
                        "avg_turnaround": metrics["avg_turnaround"],
                        "avg_weighted_turnaround": metrics["avg_weighted_turnaround"],
                        "cpu_utilization": metrics["cpu_utilization"],
                        "time": metrics["time"],
                        "context_switches": metrics["context_switches"],
                        "page_faults": metrics["page"]["faults"],
                        "halted": outcome["halted"],
                        "processes": metrics["processes"],
                    }
                )
            except KernelError as exc:
                results.append({"algo": algo, "error": str(exc)})
        return {"kind": "sched", "copies": copies, "results": results}

    def _compare_replacer(self, source: str, ticks: int) -> dict[str, Any]:
        results = []
        for replacer in REPLACERS:
            kernel = Kernel()
            kernel.set_mem_mode("paging")
            kernel.set_replacer(replacer)
            kernel.create_process(source, name=replacer.upper())
            outcome = kernel.run_ticks(ticks)
            metrics = kernel.metrics()
            results.append(
                {
                    "replacer": replacer,
                    "faults": metrics["page"]["faults"],
                    "accesses": metrics["page"]["accesses"],
                    "fault_rate": metrics["page"]["fault_rate"],
                    "replacements": metrics["page"]["replacements"],
                    "time": metrics["time"],
                    "halted": outcome["halted"],
                }
            )
        return {"kind": "replacer", "results": results}


_SERVICE: OSLabService | None = None


def get_service() -> OSLabService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = OSLabService()
    return _SERVICE
