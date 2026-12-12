"""内存管理子系统。

【408考点】
- 连续动态分区：空闲链表 + 首次/最佳/最坏适应，外部碎片。
- 分页存储：逻辑地址 = 页号 + 页内偏移；页表、页框、位示图、缺页中断。
- 页面置换：FIFO / LRU / OPT，缺页率与置换次数对比。
- 分段存储：段表、段基址、段限长、越界保护。
- 内存保护：内核区保留，用户进程不可分配/访问。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

TOTAL_UNITS = 32
PAGE_SIZE = 4  # 每页 4 条指令
FRAME_COUNT = TOTAL_UNITS // PAGE_SIZE  # 8 个页框
KERNEL_FRAMES = {FRAME_COUNT - 2, FRAME_COUNT - 1}  # 6、7 号页框保留给内核
KERNEL_UNITS = len(KERNEL_FRAMES) * PAGE_SIZE  # 连续/分段模式内核保留 8 个单位

Mode = str  # contiguous | paging | segment


@dataclass
class PageEntry:
    page: int
    frame: int | None = None
    valid: bool = False
    loaded_at: int = 0
    last_used: int = 0


@dataclass
class ProcessMemory:
    pid: int
    code_instrs: int
    # 分页
    pages: dict[int, PageEntry] = field(default_factory=dict)
    faults: int = 0
    replacements: int = 0
    accesses: int = 0
    # 连续
    base: int = 0
    units: int = 0
    # 分段：name -> {base, limit, size}
    segments: dict[str, dict[str, int]] = field(default_factory=dict)


class MemoryManager:
    def __init__(self) -> None:
        self.mode: Mode = "paging"
        self.replacer = "lru"  # fifo | lru | opt
        self.fit = "first"  # first | best | worst（连续分区）
        self.processes: dict[int, ProcessMemory] = {}
        # 已结束进程的缺页统计（页表释放后仍保留累计指标）
        self.history: dict[int, dict[str, int]] = {}
        self.frames: list[int | None] = [None] * FRAME_COUNT
        for frame in KERNEL_FRAMES:
            self.frames[frame] = -1  # -1 表示内核占用
        self.contig: list[tuple[int, int]] = [(0, TOTAL_UNITS - KERNEL_UNITS)]
        self.contig_owner: list[int | None] = [None] * (TOTAL_UNITS - KERNEL_UNITS)
        self.stats = {"accesses": 0, "faults": 0, "replacements": 0}
        # 由 Kernel 注入：OPT 需要向前看各进程剩余指令的页访问串
        self.pcb_lookup: Callable[[int], Any] | None = None

    # ------------------------------------------------------------------
    # 进程生命周期
    # ------------------------------------------------------------------
    def allocate_process(self, pid: int, instr_count: int, now: int) -> tuple[bool, str]:
        """按当前模式为新进程分配内存；失败返回原因。"""
        if pid in self.processes:
            return False, "该进程已分配内存"
        pm = ProcessMemory(pid=pid, code_instrs=instr_count)
        if self.mode == "paging":
            code_pages = max(1, math.ceil(instr_count / PAGE_SIZE))
            for page in range(code_pages + 1):  # 最后一页模拟数据/栈页
                pm.pages[page] = PageEntry(page=page)
            # 首条指令所在页在装入时载入，其余按需缺页
            self._load_page(pm, 0, now)
            self.processes[pid] = pm
            self._refresh_stats()
            return True, ""

        if self.mode == "contiguous":
            units = max(6, instr_count + 2)
            start = self._alloc_contiguous(units)
            if start is None:
                return False, f"连续分区不足：需要 {units} 个单位，当前空闲 {self._free_units()}"
            pm.base = start
            pm.units = units
            for offset in range(units):
                self.contig_owner[start + offset] = pid
            self.processes[pid] = pm
            return True, ""

        if self.mode == "segment":
            # 【408考点】代码段、数据段、栈段各自独立分配，段间可不连续
            plan = {
                "code": (max(4, instr_count), instr_count),
                "data": (4, 4),
                "stack": (4, 4),
            }
            allocated: list[tuple[int, int]] = []
            for name, (size, limit) in plan.items():
                base = self._alloc_contiguous(size)
                if base is None:
                    for start, length in allocated:
                        self._free_contiguous(start, length)
                    return False, f"分段内存不足：段 {name} 需要 {size} 个单位"
                allocated.append((base, size))
                for offset in range(size):
                    self.contig_owner[base + offset] = pid
                pm.segments[name] = {"base": base, "limit": limit, "size": size}
            self.processes[pid] = pm
            return True, ""

        return False, f"未知内存模式 {self.mode}"

    def free_process(self, pid: int) -> None:
        pm = self.processes.pop(pid, None)
        if pm is None:
            return
        record: dict[str, Any] = {
            "accesses": pm.accesses,
            "faults": pm.faults,
            "replacements": pm.replacements,
            "mode": self.mode,
        }
        if self.mode == "paging":
            record["pages"] = [
                {
                    "page": entry.page,
                    "frame": entry.frame,
                    "valid": entry.valid,
                    "loaded_at": entry.loaded_at,
                    "last_used": entry.last_used,
                }
                for entry in sorted(pm.pages.values(), key=lambda item: item.page)
            ]
        elif self.mode == "contiguous":
            record["base"] = pm.base
            record["units"] = pm.units
        else:
            record["segments"] = {
                name: dict(segment) for name, segment in pm.segments.items()
            }
        self.history[pid] = record
        if self.mode == "paging":
            for entry in pm.pages.values():
                if entry.valid and entry.frame is not None and 0 <= entry.frame < FRAME_COUNT:
                    if self.frames[entry.frame] == pid:
                        self.frames[entry.frame] = None
        elif self.mode == "contiguous":
            for offset in range(pm.units):
                index = pm.base + offset
                if 0 <= index < len(self.contig_owner) and self.contig_owner[index] == pid:
                    self.contig_owner[index] = None
            self._free_contiguous(pm.base, pm.units)
        elif self.mode == "segment":
            for segment in pm.segments.values():
                self._free_contiguous(segment["base"], segment["size"])
                for offset in range(segment["size"]):
                    index = segment["base"] + offset
                    if 0 <= index < len(self.contig_owner) and self.contig_owner[index] == pid:
                        self.contig_owner[index] = None
        self._refresh_stats()

    def clear(self) -> None:
        self.processes.clear()
        self.history.clear()
        self.frames = [None] * FRAME_COUNT
        for frame in KERNEL_FRAMES:
            self.frames[frame] = -1
        self.contig = [(0, TOTAL_UNITS - KERNEL_UNITS)]
        self.contig_owner = [None] * (TOTAL_UNITS - KERNEL_UNITS)
        self.stats = {"accesses": 0, "faults": 0, "replacements": 0}

    def set_mode(self, mode: Mode) -> None:
        if mode not in {"contiguous", "paging", "segment"}:
            raise ValueError(f"未知内存模式：{mode}")
        self.mode = mode

    # ------------------------------------------------------------------
    # 取指访问 / 缺页
    # ------------------------------------------------------------------
    def access_fetch(self, pid: int, pc: int, now: int) -> dict[str, Any]:
        """返回 {ok, page, fault}，由内核决定是否触发缺页中断。"""
        pm = self.processes.get(pid)
        if pm is None:
            return {"ok": False, "page": 0, "no_memory": True}
        if self.mode == "paging":
            page = pc // PAGE_SIZE
            self.stats["accesses"] += 1
            pm.accesses += 1
            entry = pm.pages.get(page)
            if entry is None:
                entry = PageEntry(page=page)
                pm.pages[page] = entry
            if entry.valid:
                entry.last_used = now
                return {"ok": True, "page": page, "fault": False}
            return {"ok": False, "page": page, "fault": True}

        if self.mode == "contiguous":
            ok = pc < pm.units
            return {"ok": ok, "page": pc // PAGE_SIZE, "fault": False}

        # segment：取指越过代码段限长 -> 地址越界异常
        code = pm.segments.get("code")
        ok = code is not None and pc < code["limit"]
        return {"ok": ok, "page": pc // PAGE_SIZE, "fault": False}

    def handle_fault(self, pid: int, page: int, now: int) -> dict[str, Any]:
        """【408考点】缺页中断处理：有空闲页框则装入，否则按算法置换。"""
        pm = self.processes.get(pid)
        if pm is None:
            return {"ok": False}
        self.stats["faults"] += 1
        pm.faults += 1
        entry = pm.pages.get(page) or PageEntry(page=page)
        pm.pages[page] = entry

        free_frame = self._find_free_frame()
        replaced: dict[str, Any] | None = None
        if free_frame is None:
            replaced = self._evict(pid, page, now)
            if replaced is None:
                return {"ok": False, "reason": "无可用页框可置换"}
            free_frame = replaced["frame"]
            self.stats["replacements"] += 1
            pm.replacements += 1

        self.frames[free_frame] = pid
        entry.frame = free_frame
        entry.valid = True
        entry.loaded_at = now
        entry.last_used = now
        return {"ok": True, "frame": free_frame, "replaced": replaced}

    def _find_free_frame(self) -> int | None:
        for frame, owner in enumerate(self.frames):
            if owner is None and frame not in KERNEL_FRAMES:
                return frame
        return None

    def _load_page(self, pm: ProcessMemory, page: int, now: int) -> bool:
        """装入一页；没有空闲页框时保持无效，等待缺页处理。"""
        frame = self._find_free_frame()
        if frame is None:
            return False
        self.frames[frame] = pm.pid
        entry = pm.pages.setdefault(page, PageEntry(page=page))
        entry.frame = frame
        entry.valid = True
        entry.loaded_at = now
        entry.last_used = now
        return True

    def _evict(self, fault_pid: int, fault_page: int, now: int) -> dict[str, Any] | None:
        """在全部进程的驻留页中选择牺牲页（FIFO/LRU/OPT）。"""
        candidates: list[tuple[int, int, PageEntry]] = []
        for pid, pm in self.processes.items():
            for page, entry in pm.pages.items():
                if entry.valid and entry.frame is not None:
                    if pid == fault_pid and page == fault_page:
                        continue
                    candidates.append((pid, page, entry))
        if not candidates:
            return None

        if self.replacer == "fifo":
            victim = min(candidates, key=lambda item: item[2].loaded_at)
        elif self.replacer == "lru":
            victim = min(candidates, key=lambda item: item[2].last_used)
        else:  # opt：按模拟执行的前向引用串，淘汰未来最久才访问的页
            futures: dict[int, list[int]] = {}

            def next_use(pid: int, page: int) -> float:
                if pid not in futures:
                    futures[pid] = self._future_pages(pid)
                for index, future_page in enumerate(futures[pid]):
                    if future_page == page:
                        return float(index)
                return float("inf")

            victim = max(candidates, key=lambda item: next_use(item[0], item[1]))
        vpid, vpage, ventry = victim
        frame = ventry.frame
        ventry.valid = False
        ventry.frame = None
        if frame is not None and 0 <= frame < FRAME_COUNT and self.frames[frame] == vpid:
            self.frames[frame] = None
        return {
            "pid": vpid,
            "page": vpage,
            "frame": frame,
            "strategy": self.replacer,
        }

    def _future_pages(self, pid: int, limit: int = 2000) -> list[int]:
        """模拟进程未来的取指页序列（OPT 的近似“上帝视角”）。

        不执行系统调用副作用，只解释算术/比较/跳转，足以还原循环体的页访问串。
        """
        pcb = self.pcb_lookup(pid) if self.pcb_lookup else None
        if pcb is None or not pcb.instructions:
            return []
        instructions = pcb.instructions
        regs = list(pcb.ctx.regs)
        pc = pcb.ctx.pc
        zf = pcb.ctx.psw.zf
        sf = pcb.ctx.psw.sf
        pages: list[int] = []

        def value(operand: Any) -> int:
            if isinstance(operand, tuple) and operand and operand[0] == "reg":
                return regs[int(operand[1])]
            return int(operand)

        for _ in range(limit):
            if pc < 0 or pc >= len(instructions):
                break
            pages.append(pc // PAGE_SIZE)
            instr = instructions[pc]
            op, args = instr.op, instr.args
            pc += 1
            if op == "MOV":
                regs[args[0]] = value(args[1])
            elif op in {"ADD", "SUB", "MUL", "DIV"}:
                left, right = regs[args[0]], value(args[1])
                if op == "ADD":
                    result = left + right
                elif op == "SUB":
                    result = left - right
                elif op == "MUL":
                    result = left * right
                else:
                    result = int(left / right) if right else left
                regs[args[0]] = result
                zf, sf = (1 if result == 0 else 0), (1 if result < 0 else 0)
            elif op == "CMP":
                result = value(args[0]) - value(args[1])
                zf, sf = (1 if result == 0 else 0), (1 if result < 0 else 0)
            elif op == "JMP":
                pc = int(args[0])
            elif op in {"JE", "JNE", "JL", "JLE", "JG", "JGE"}:
                less = sf != 0
                taken = {
                    "JE": zf == 1,
                    "JNE": zf == 0,
                    "JL": less,
                    "JLE": zf == 1 or less,
                    "JG": zf == 0 and not less,
                    "JGE": not less,
                }[op]
                if taken:
                    pc = int(args[0])
            elif op == "HALT":
                break
        return pages

    # ------------------------------------------------------------------
    # 连续分区空闲链表
    # ------------------------------------------------------------------
    def _alloc_contiguous(self, units: int) -> int | None:
        candidates: list[tuple[int, int, int]] = []  # (leftover, start, size)
        for start, size in self.contig:
            if size >= units:
                candidates.append((size - units, start, size))
        if not candidates:
            return None
        if self.fit == "best":
            _, start, size = min(candidates, key=lambda item: (item[0], item[1]))
        elif self.fit == "worst":
            _, start, size = max(candidates, key=lambda item: (item[0], -item[1]))
        else:
            _, start, size = min(candidates, key=lambda item: item[1])
        self._remove_free(start, size)
        if size > units:
            self.contig.append((start + units, size - units))
        self._sort_free()
        return start

    def _free_contiguous(self, start: int, size: int) -> None:
        self.contig.append((start, size))
        self.contig = self._merge_free(self.contig)

    def _remove_free(self, start: int, size: int) -> None:
        self.contig = [(s, n) for (s, n) in self.contig if not (s == start and n == size)]
        self._sort_free()

    def _sort_free(self) -> None:
        self.contig.sort()

    @staticmethod
    def _merge_free(free: list[tuple[int, int]]) -> list[tuple[int, int]]:
        merged: list[tuple[int, int]] = []
        for start, size in sorted(free):
            if merged and merged[-1][0] + merged[-1][1] == start:
                prev_start, prev_size = merged[-1]
                merged[-1] = (prev_start, prev_size + size)
            else:
                merged.append((start, size))
        return merged

    def _free_units(self) -> int:
        return sum(size for _, size in self.contig)

    def _refresh_stats(self) -> None:
        total_accesses = sum(pm.accesses for pm in self.processes.values()) + sum(
            item["accesses"] for item in self.history.values()
        )
        total_faults = sum(pm.faults for pm in self.processes.values()) + sum(
            item["faults"] for item in self.history.values()
        )
        total_replacements = sum(pm.replacements for pm in self.processes.values()) + sum(
            item["replacements"] for item in self.history.values()
        )
        self.stats = {
            "accesses": total_accesses,
            "faults": total_faults,
            "replacements": total_replacements,
        }

    # ------------------------------------------------------------------
    # 导出状态
    # ------------------------------------------------------------------
    def check_code_bounds(self, pid: int, pc: int) -> tuple[bool, str]:
        pm = self.processes.get(pid)
        if pm is None:
            return False, "进程没有内存映像"
        if self.mode == "contiguous":
            if pc >= pm.units:
                return False, f"PC={pc} 超出分区边界（大小 {pm.units}）"
            return True, ""
        if self.mode == "segment":
            code = pm.segments.get("code")
            if code is None or pc >= code["limit"]:
                limit = code["limit"] if code else 0
                return False, f"PC={pc} 越过代码段限长 {limit}（段越界保护）"
            return True, ""
        return True, ""

    def to_state(self) -> dict[str, Any]:
        self._refresh_stats()
        base: dict[str, Any] = {
            "mode": self.mode,
            "total_units": TOTAL_UNITS,
            "page_size": PAGE_SIZE,
            "frame_count": FRAME_COUNT,
            "kernel_frames": sorted(KERNEL_FRAMES),
            "kernel_units": KERNEL_UNITS,
            "fit": self.fit,
            "replacer": self.replacer,
            "stats": {
                **self.stats,
                "fault_rate": (
                    self.stats["faults"] / self.stats["accesses"] * 100
                    if self.stats["accesses"]
                    else 0.0
                ),
            },
        }
        process_stats: dict[str, dict[str, int]] = {
            str(pid): {
                "accesses": pm.accesses,
                "faults": pm.faults,
                "replacements": pm.replacements,
            }
            for pid, pm in self.processes.items()
        }
        process_stats.update(
            {str(pid): dict(item) for pid, item in self.history.items() if str(pid) not in process_stats}
        )
        base["process_stats"] = process_stats
        if self.mode == "paging":
            base["frames"] = [
                {
                    "frame": index,
                    "owner": "kernel" if index in KERNEL_FRAMES else owner,
                }
                for index, owner in enumerate(self.frames)
            ]
            tables: dict[str, dict[str, Any]] = {}
            for pid, pm in sorted(self.processes.items()):
                tables[str(pid)] = {
                    "faults": pm.faults,
                    "replacements": pm.replacements,
                    "retired": False,
                    "pages": [
                        {
                            "page": entry.page,
                            "frame": entry.frame,
                            "valid": entry.valid,
                            "loaded_at": entry.loaded_at,
                            "last_used": entry.last_used,
                        }
                        for entry in sorted(pm.pages.values(), key=lambda item: item.page)
                    ],
                }
            for pid, record in sorted(self.history.items()):
                if record.get("mode") != "paging":
                    continue
                tables[str(pid)] = {
                    "faults": record.get("faults", 0),
                    "replacements": record.get("replacements", 0),
                    "retired": True,
                    "pages": record.get("pages", []),
                }
            base["page_tables"] = tables
        elif self.mode == "contiguous":
            base["free_list"] = [{"start": start, "size": size} for start, size in self.contig]
            base["units"] = [
                {
                    "unit": index,
                    "owner": "kernel" if index >= len(self.contig_owner) else self.contig_owner[index],
                }
                for index in range(TOTAL_UNITS)
            ]
            base["processes"] = {
                str(pid): {"base": pm.base, "size": pm.units, "retired": False}
                for pid, pm in sorted(self.processes.items())
            }
            for pid, record in sorted(self.history.items()):
                if record.get("mode") == "contiguous":
                    base["processes"][str(pid)] = {
                        "base": record.get("base", 0),
                        "size": record.get("units", 0),
                        "retired": True,
                    }
        elif self.mode == "segment":
            base["free_list"] = [{"start": start, "size": size} for start, size in self.contig]
            base["units"] = [
                {
                    "unit": index,
                    "owner": "kernel" if index >= len(self.contig_owner) else self.contig_owner[index],
                }
                for index in range(TOTAL_UNITS)
            ]
            base["segment_tables"] = {
                str(pid): {
                    "retired": False,
                    "segments": [
                        {
                            "name": name,
                            "base": segment["base"],
                            "limit": segment["limit"],
                            "size": segment["size"],
                        }
                        for name, segment in pm.segments.items()
                    ],
                }
                for pid, pm in sorted(self.processes.items())
            }
            for pid, record in sorted(self.history.items()):
                if record.get("mode") != "segment":
                    continue
                segments = record.get("segments", {})
                base["segment_tables"][str(pid)] = {
                    "retired": True,
                    "segments": [
                        {
                            "name": name,
                            "base": segment["base"],
                            "limit": segment["limit"],
                            "size": segment["size"],
                        }
                        for name, segment in segments.items()
                    ],
                }
        return base
