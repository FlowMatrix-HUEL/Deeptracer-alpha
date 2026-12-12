"""死锁子系统：资源分配图、死锁检测、银行家算法、死锁解除。

【408考点】
- 资源分配图 RAG：圆圈=进程，方块=资源，请求边/分配边。
- 死锁检测：每次申请/释放后检查等待环。
- 银行家算法：Available / Max / Allocation / Need 矩阵，
  安全性检查的每一步 Work + Need 比较都要能展开。
- 死锁解除：剥夺资源（preempt）或撤销进程（abort）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Resource:
    rid: int
    name: str
    total: int
    available: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "rid": self.rid,
            "name": self.name,
            "total": self.total,
            "available": self.available,
            "allocated": self.total - self.available,
        }


class ResourceManager:
    def __init__(self) -> None:
        self.resources: dict[int, Resource] = {
            1: Resource(1, "R1", 1, 1),
            2: Resource(2, "R2", 1, 1),
            3: Resource(3, "R3", 1, 1),
        }
        self.banker = False
        self.max_claims: dict[int, dict[int, int]] = {}
        self.deadlocked: list[int] = []
        self.last_check: dict[str, Any] | None = None
        self.last_detect_time = 0
        self.pcb_lookup = None
        self.process_lookup = None

    # ------------------------------------------------------------------
    # 进程注册
    # ------------------------------------------------------------------
    def register_process(self, pid: int) -> None:
        """默认最大需求 = 资源总量（经典银行家矩阵的常见简化假设）。"""
        self.max_claims[pid] = {
            rid: resource.total for rid, resource in self.resources.items()
        }

    def unregister_process(self, pcb: Any) -> list[dict[str, Any]]:
        for rid, count in list(pcb.held.items()):
            if rid in self.resources:
                self.resources[rid].available = min(
                    self.resources[rid].total,
                    self.resources[rid].available + count,
                )
        pcb.held.clear()
        pcb.waiting.clear()
        self.max_claims.pop(pcb.pid, None)
        return self._wake_waiters(None)

    # ------------------------------------------------------------------
    # 申请 / 释放
    # ------------------------------------------------------------------
    def acquire(self, pcb: Any, rid: int, count: int = 1) -> dict[str, Any]:
        if rid not in self.resources:
            return {"status": "error", "message": f"资源 {rid} 不存在"}
        if count <= 0:
            return {"status": "error", "message": "申请数量必须为正"}
        resource = self.resources[rid]

        if self.banker:
            return self._banker_acquire(pcb, rid, count, resource)

        if resource.available >= count:
            resource.available -= count
            pcb.held[rid] = pcb.held.get(rid, 0) + count
            return {"status": "granted", "woken": self._wake_waiters(pcb.pid)}
        pcb.waiting[rid] = pcb.waiting.get(rid, 0) + count
        return {
            "status": "blocked",
            "message": f"资源 {resource.name} 不足（需要 {count}，可用 {resource.available}），进程阻塞",
        }

    def release(self, pcb: Any, rid: int, count: int = 1) -> dict[str, Any]:
        if rid not in self.resources:
            return {"status": "error", "message": f"资源 {rid} 不存在"}
        held = pcb.held.get(rid, 0)
        if held <= 0:
            return {"status": "error", "message": f"进程 P{pcb.pid} 未持有资源 R{rid}"}
        count = min(count, held)
        pcb.held[rid] = held - count
        if pcb.held[rid] == 0:
            pcb.held.pop(rid, None)
        self.resources[rid].available = min(
            self.resources[rid].total, self.resources[rid].available + count
        )
        return {"status": "released", "woken": self._wake_waiters(pcb.pid)}

    def _wake_waiters(self, released_by: int | None) -> list[dict[str, Any]]:
        """按 pid 顺序尝试满足等待队列；返回被唤醒的进程及资源。"""
        woken: list[dict[str, Any]] = []
        for pid in sorted(self.max_claims):
            pcb = self._pcb_lookup(pid)
            if pcb is None:
                continue
            for rid in sorted(list(pcb.waiting)):
                need = pcb.waiting[rid]
                resource = self.resources.get(rid)
                if resource and resource.available >= need:
                    resource.available -= need
                    pcb.held[rid] = pcb.held.get(rid, 0) + need
                    pcb.waiting.pop(rid, None)
                    woken.append({"pid": pid, "rid": rid, "count": need})
            if not pcb.waiting:
                pass
        return woken

    def _pcb_lookup(self, pid: int) -> Any:
        lookup = getattr(self, "pcb_lookup", None)
        return lookup(pid) if lookup else None

    # ------------------------------------------------------------------
    # 银行家算法
    # ------------------------------------------------------------------
    def _banker_acquire(self, pcb: Any, rid: int, count: int, resource: Resource) -> dict[str, Any]:
        """【408考点】银行家算法：试分配 -> 安全性检查 -> 提交或拒绝。"""
        processes = self._live_processes()
        max_claims = self.max_claims.get(pcb.pid, {})
        need_now = max(0, max_claims.get(rid, 0) - pcb.held.get(rid, 0))
        if count > need_now:
            check = {
                "safe": False,
                "denied": True,
                "reason": f"请求量 {count} 超过进程最大需求（还可申请 {need_now}）",
                "request": {"pid": pcb.pid, "rid": rid, "count": count},
                "steps": [],
                "sequence": [],
            }
            self.last_check = check
            return {"status": "denied", "message": check["reason"], "banker": check}

        if resource.available < count:
            pcb.waiting[rid] = pcb.waiting.get(rid, 0) + count
            return {
                "status": "blocked",
                "message": f"银行家：资源 {resource.name} 暂时不足，进程阻塞",
            }

        # 试分配
        trial_available = {
            res_rid: (res.available - count if res_rid == rid else res.available)
            for res_rid, res in self.resources.items()
        }
        allocation = {
            pid: dict(self._pcb_lookup(pid).held) if self._pcb_lookup(pid) else {}
            for pid in processes
        }
        allocation[pcb.pid] = dict(allocation.get(pcb.pid, {}))
        allocation[pcb.pid][rid] = allocation[pcb.pid].get(rid, 0) + count
        check = self._safety(processes, trial_available, allocation)
        check["request"] = {"pid": pcb.pid, "rid": rid, "count": count}
        check["available_before"] = {str(r): res.available for r, res in self.resources.items()}
        check["trial_available"] = {str(r): v for r, v in trial_available.items()}
        self.last_check = check

        if not check["safe"]:
            return {
                "status": "denied",
                "message": "银行家：试分配后系统进入不安全状态，请求被拒绝",
                "banker": check,
            }

        resource.available -= count
        pcb.held[rid] = pcb.held.get(rid, 0) + count
        return {
            "status": "granted",
            "message": f"银行家：试分配安全，安全序列 {' → '.join('P'+str(p) for p in check['sequence'])}",
            "banker": check,
            "woken": self._wake_waiters(pcb.pid),
        }

    def _live_processes(self) -> list[int]:
        lookup = getattr(self, "process_lookup", None)
        if lookup is None:
            return sorted(self.max_claims)
        result = []
        for pid in sorted(self.max_claims):
            pcb = lookup(pid)
            if pcb is not None and pcb.state.value not in {"terminated", "zombie"}:
                result.append(pid)
        return result

    def _safety(
        self,
        processes: list[int],
        work: dict[int, int],
        allocation: dict[int, dict[int, int]],
    ) -> dict[str, Any]:
        """安全性算法：记录每个 Work/Need 比较步骤，供前端还原手推过程。"""
        need: dict[int, dict[int, int]] = {}
        for pid in processes:
            claims = self.max_claims.get(pid, {})
            alloc = allocation.get(pid, {})
            need[pid] = {
                rid: max(0, claims.get(rid, 0) - alloc.get(rid, 0))
                for rid in self.resources
            }
        finish = {pid: False for pid in processes}
        work_now = dict(work)
        sequence: list[int] = []
        steps: list[dict[str, Any]] = []

        while True:
            progressed = False
            for pid in processes:
                if finish[pid]:
                    continue
                need_row = need[pid]
                if all(need_row[rid] <= work_now.get(rid, 0) for rid in self.resources):
                    work_before = dict(work_now)
                    for rid in self.resources:
                        work_now[rid] = work_now.get(rid, 0) + allocation.get(pid, {}).get(rid, 0)
                    finish[pid] = True
                    sequence.append(pid)
                    progressed = True
                    steps.append(
                        {
                            "pid": pid,
                            "work_before": {str(r): v for r, v in work_before.items()},
                            "need": {str(r): v for r, v in need_row.items()},
                            "work_after": {str(r): v for r, v in work_now.items()},
                            "finish": True,
                        }
                    )
            if not progressed:
                break

        safe = all(finish.values())
        if not safe:
            steps.append(
                {
                    "pid": None,
                    "work_before": {str(r): v for r, v in work_now.items()},
                    "need": {},
                    "work_after": {str(r): v for r, v in work_now.items()},
                    "finish": False,
                    "remaining": [pid for pid in processes if not finish[pid]],
                }
            )
        return {
            "safe": safe,
            "sequence": sequence,
            "steps": steps,
            "allocation": {
                str(pid): {str(r): allocation.get(pid, {}).get(r, 0) for r in self.resources}
                for pid in processes
            },
            "need": {
                str(pid): {str(r): need[pid][r] for r in self.resources}
                for pid in processes
            },
            "max": {
                str(pid): {str(r): self.max_claims.get(pid, {}).get(r, 0) for r in self.resources}
                for pid in processes
            },
            "finish": {str(pid): finish[pid] for pid in processes},
        }

    # ------------------------------------------------------------------
    # 死锁检测
    # ------------------------------------------------------------------
    def detect(self, processes: dict[int, Any], now: int) -> list[int]:
        """【408考点】等待图环检测；返回处于死锁环中的进程。"""
        live = [pid for pid, pcb in processes.items() if pcb.state.value not in {"terminated", "zombie"}]
        graph: dict[int, set[int]] = {pid: set() for pid in live}
        for pid in live:
            pcb = processes[pid]
            for rid, count in pcb.waiting.items():
                if count <= 0:
                    continue
                for holder_pid in live:
                    holder = processes[holder_pid]
                    if holder.held.get(rid, 0) > 0 and holder_pid != pid:
                        graph[pid].add(holder_pid)
        deadlocked = _find_cycle_nodes(graph)
        self.deadlocked = sorted(deadlocked)
        self.last_detect_time = now
        return self.deadlocked

    def to_state(self, processes: dict[int, Any], now: int) -> dict[str, Any]:
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        for pid, pcb in sorted(processes.items()):
            if pcb.state.value in {"terminated", "zombie"}:
                continue
            nodes.append({"id": f"p{pid}", "kind": "process", "label": f"P{pid}", "pid": pid})
            for rid, count in pcb.waiting.items():
                if count > 0:
                    edges.append(
                        {"source": f"p{pid}", "target": f"r{rid}", "kind": "request", "count": count}
                    )
        for rid, resource in sorted(self.resources.items()):
            nodes.append(
                {
                    "id": f"r{rid}",
                    "kind": "resource",
                    "label": resource.name,
                    "rid": rid,
                    "available": resource.available,
                    "total": resource.total,
                }
            )
            for pid, pcb in sorted(processes.items()):
                if pcb.state.value in {"terminated", "zombie"}:
                    continue
                count = pcb.held.get(rid, 0)
                if count > 0:
                    edges.append(
                        {"source": f"r{rid}", "target": f"p{pid}", "kind": "assignment", "count": count}
                    )
        return {
            "banker": self.banker,
            "resources": [resource.to_dict() for resource in self.resources.values()],
            "nodes": nodes,
            "edges": edges,
            "deadlocked": list(self.deadlocked),
            "last_detection_time": self.last_detect_time,
            "last_check": self.last_check,
            "matrix": {
                "pids": sorted(
                    pid for pid, pcb in processes.items() if pcb.state.value not in {"terminated", "zombie"}
                ),
                "resources": [
                    {"rid": rid, "name": res.name, "total": res.total, "available": res.available}
                    for rid, res in sorted(self.resources.items())
                ],
                "allocation": {
                    str(pid): {str(rid): pcb.held.get(rid, 0) for rid in self.resources}
                    for pid, pcb in sorted(processes.items())
                    if pcb.state.value not in {"terminated", "zombie"}
                },
                "need": {
                    str(pid): {
                        str(rid): max(0, self.max_claims.get(pid, {}).get(rid, 0) - pcb.held.get(rid, 0))
                        for rid in self.resources
                    }
                    for pid, pcb in sorted(processes.items())
                    if pcb.state.value not in {"terminated", "zombie"}
                },
                "max": {
                    str(pid): {str(rid): self.max_claims.get(pid, {}).get(rid, 0) for rid in self.resources}
                    for pid in sorted(self.max_claims)
                },
            },
        }

    # ------------------------------------------------------------------
    # 解除
    # ------------------------------------------------------------------
    def preempt(self, processes: dict[int, Any], victim: int | None = None) -> dict[str, Any]:
        """【408考点】剥夺资源：从死锁进程中收回一个资源实例。"""
        candidates = self.deadlocked or [
            pid for pid, pcb in processes.items() if pcb.state.value == "blocked" and pcb.waiting
        ]
        candidates = [pid for pid in candidates if processes.get(pid) and processes[pid].held]
        if not candidates:
            return {"ok": False, "message": "没有可剥夺资源的死锁进程"}
        pid = victim if victim in candidates else max(candidates)
        pcb = processes[pid]
        rid = max(pcb.held, key=lambda key: pcb.held[key])
        pcb.held[rid] -= 1
        if pcb.held[rid] <= 0:
            pcb.held.pop(rid, None)
        self.resources[rid].available = min(
            self.resources[rid].total, self.resources[rid].available + 1
        )
        woken = self._wake_waiters(pid)
        self.detect(processes, self.last_detect_time)
        return {
            "ok": True,
            "victim": pid,
            "rid": rid,
            "message": f"已从 P{pid} 剥夺 1 个 R{rid} 实例",
            "woken": woken,
        }


def _find_cycle_nodes(graph: dict[int, set[int]]) -> set[int]:
    """Tarjan 强连通分量：大小 > 1 或自环的节点构成死锁环。"""
    index = 0
    stack: list[int] = []
    on_stack: set[int] = set()
    indices: dict[int, int] = {}
    low: dict[int, int] = {}
    result: set[int] = set()

    def strongconnect(node: int) -> None:
        nonlocal index
        indices[node] = index
        low[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for neighbour in graph.get(node, ()):
            if neighbour not in indices:
                strongconnect(neighbour)
                low[node] = min(low[node], low[neighbour])
            elif neighbour in on_stack:
                low[node] = min(low[node], indices[neighbour])
        if low[node] == indices[node]:
            component: list[int] = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                component.append(member)
                if member == node:
                    break
            if len(component) > 1:
                result.update(component)
            elif component and component[0] in graph.get(component[0], set()):
                result.add(component[0])

    for node in graph:
        if node not in indices:
            strongconnect(node)
    return result
