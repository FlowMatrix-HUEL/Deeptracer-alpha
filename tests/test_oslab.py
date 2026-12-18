"""OSLab 内核、子系统与 408 考点的回归测试。"""

from __future__ import annotations

import asyncio

import httpx

from deeptracer.oslab.examples import EXAMPLES_BY_ID
from deeptracer.oslab.filesystem import FsError
from deeptracer.oslab.kernel import Kernel
from deeptracer.oslab.service import OSLabService
from deeptracer.oslab.translator import TranslateError, translate
from deeptracer.server.app import create_app


def test_translator_emits_ir_with_source_lines():
    instructions = translate(
        "# comment\nr0 = 0\nwhile r0 < 4:\n    write(r0)\n    r0 = r0 + 1\n"
    )
    ops = [instr.op for instr in instructions]
    assert "SYSCALL" in ops
    assert "ADD" in ops
    assert ops[-1] == "HALT"
    write = next(instr for instr in instructions if instr.op == "SYSCALL")
    assert write.args == ["write"]
    assert write.line == 4


def test_translator_supports_if_else_and_rejects_bad_sources():
    instructions = translate(
        "r0 = 10\nif r0 < 20:\n    r1 = 1\nelse:\n    r1 = 2\n"
    )
    branch_targets = [
        instr.args[0]
        for instr in instructions
        if instr.op in {"JGE", "JMP"}
    ]
    assert branch_targets
    assert all(0 <= target <= len(instructions) for target in branch_targets)

    for source in ("r0 = missing + 1", "  r0 = 1", "if r0:\n    r0 = 1", "foo(1)"):
        try:
            translate(source)
        except TranslateError as exc:
            assert exc.line >= 1
        else:  # pragma: no cover
            raise AssertionError(f"应当翻译失败：{source}")


def test_rr_timer_preempts_and_processes_finish():
    kernel = Kernel()
    kernel.set_quantum(2)
    source = "r0 = 0\nwhile r0 < 6:\n    r0 = r0 + 1\n"
    kernel.create_process(source, name="A")
    kernel.create_process(source, name="B")
    result = kernel.run_ticks(400)
    assert result["halted"] is True
    assert kernel.counts["timer"] > 0
    assert all(pcb.finish is not None for pcb in kernel.processes.values())
    assert kernel.metrics()["context_switches"] > 0


def test_rr_time_slice_rotation_has_no_idle_gap():
    kernel = Kernel()
    kernel.set_quantum(2)
    source = "r0 = 0\nwhile r0 < 6:\n    r0 = r0 + 1\n"
    kernel.create_process(source, name="A")
    kernel.create_process(source, name="B")

    # 时间片在第 2 拍结束时到期，第 3 拍应立刻由 B 接替，而不是空出一拍
    kernel.step(2)
    state = kernel.state()
    assert state["running_pid"] == 2
    assert state["ready_queue"] == [1]
    assert kernel.counts["timer"] == 1

    kernel.step(10)
    gantt = kernel.gantt()
    for tick in range(kernel.time):
        running = [
            row["pid"]
            for row in gantt
            if any(
                segment["state"] == "running"
                and segment["start"] <= tick < segment["end"]
                for segment in row["segments"]
            )
        ]
        assert len(running) == 1, (tick, running)


def test_priority_preemption_and_scheduler_switch():
    kernel = Kernel()
    kernel.set_sched("priority")
    low = kernel.create_process("r0 = 0\nwhile r0 < 10:\n    r0 = r0 + 1\n", priority=9)
    kernel.run_ticks(1)
    high = kernel.create_process("r0 = 0\nr0 = r0 + 1\n", priority=1)
    kernel.run_ticks(400)
    assert any("抢占" in entry["message"] for entry in kernel.logs)
    assert kernel.processes[high.pid].finish is not None
    assert kernel.processes[low.pid].finish is not None


def test_page_faults_and_replacer_comparison():
    source = EXAMPLES_BY_ID["pressure"]["source"]
    faults = {}
    for replacer in ("fifo", "lru", "opt"):
        kernel = Kernel()
        kernel.set_replacer(replacer)
        kernel.create_process(source, name=replacer)
        kernel.run_ticks(1600)
        metrics = kernel.metrics()
        faults[replacer] = metrics["page"]["faults"]
        assert metrics["page"]["replacements"] > 0
    assert faults["opt"] <= faults["fifo"]

    # 进程结束后页表以只读快照保留，供实验复盘
    kernel = Kernel()
    kernel.create_process("r0 = 0\nwhile r0 < 6:\n    write(r0)\n    r0 = r0 + 1\n", name="P")
    kernel.run_ticks(300)
    page_tables = kernel.state()["memory"]["page_tables"]
    assert page_tables["1"]["retired"] is True
    assert page_tables["1"]["pages"]


def test_memory_modes_contiguous_and_segment():
    kernel = Kernel()
    kernel.set_mem_mode("contiguous")
    kernel.create_process("r0 = 1\nr0 = r0 + 1\n", name="C")
    state = kernel.state()["memory"]
    assert state["mode"] == "contiguous"
    assert state["free_list"]
    assert kernel.mem.processes[1].base >= 0

    kernel.set_mem_mode("segment")
    state = kernel.state()["memory"]
    assert state["mode"] == "segment"
    segments = kernel.mem.processes[1].segments
    assert set(segments) == {"code", "data", "stack"}
    assert segments["code"]["limit"] == len(kernel.processes[1].instructions)
    ok, reason = kernel.mem.check_code_bounds(1, len(kernel.processes[1].instructions) + 5)
    assert ok is False and "越界" in reason


def test_filesystem_hardlink_permissions_and_index_limit():
    kernel = Kernel()
    fs = kernel.fs
    with_perm_error = False
    try:
        fs.read_file("/secret.txt", "/")
    except FsError as exc:
        with_perm_error = "权限" in str(exc)
    assert with_perm_error

    fs.hardlink("/readme.txt", "/home/rl.txt")
    fcb = fs.fcbs[fs.files["/readme.txt"]]
    assert fcb.links == 2
    fs.unlink("/readme.txt")
    assert fs.read_file("/home/rl.txt", "/")[0].startswith("操作系统")
    fs.unlink("/home/rl.txt")
    assert fcb.fid not in fs.fcbs

    try:
        fs.create_file("/tmp/big.txt", content="x" * 400)
    except FsError as exc:
        assert "单级索引" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("超过单级索引上限应当失败")

    oid, fcb = fs.open_file("/home/demo.txt", "r", "/")
    assert fcb.open_count == 1
    fs.close_ofd(oid)
    assert fcb.open_count == 0


def test_shell_debugging_breakpoint_and_snapshot():
    kernel = Kernel()
    kernel.create_process("r0 = 0\nr0 = r0 + 1\nr0 = r0 + 1\n", name="B")
    assert kernel.execute_command("bp 1 1")["ok"] is True
    result = kernel.run_ticks(5)
    assert result["breakpoint"] == {"pid": 1, "pc": 1, "name": "B"}
    assert kernel.processes[1].ctx.pc == 1

    kernel.execute_command("snapshot save unit")
    saved_time = kernel.time
    kernel.run_ticks(2)
    kernel.execute_command("snapshot load unit")
    assert kernel.time == saved_time
    assert kernel.execute_command("clearbp 1 1")["ok"] is True
    assert 1 not in kernel.breakpoints


def test_deadlock_detection_banker_and_resolution():
    source_a = EXAMPLES_BY_ID["deadlock-a"]["source"]
    source_b = EXAMPLES_BY_ID["deadlock-b"]["source"]
    kernel = Kernel()
    kernel.set_quantum(2)
    kernel.create_process(source_a, name="A")
    kernel.create_process(source_b, name="B")
    kernel.run_ticks(120)
    assert set(kernel.res.deadlocked) == {1, 2}
    assert kernel.state()["stalled"] is True
    frozen = kernel.time
    again = kernel.run_ticks(50)
    assert again["stalled"] is True and again["ticks"] == 0
    assert kernel.time == frozen
    message = kernel.execute_command("deadlock resolve preempt")["message"]
    assert "剥夺" in message
    assert kernel.res.deadlocked == []

    banker = Kernel()
    banker.set_banker(True)
    banker.set_quantum(2)
    banker.create_process(source_a, name="A")
    banker.create_process(source_b, name="B")
    banker.run_ticks(120)
    assert banker.res.deadlocked == []
    assert banker.res.last_check is not None
    assert banker.res.last_check["steps"] is not None


def test_zombie_wait_and_signal_handler():
    kernel = Kernel()
    parent = kernel.create_process("r0 = 0\nr0 = r0 + 1\n", name="parent")
    child = kernel.fork_process(parent.pid)
    kernel.terminate_process(child.pid, 3, "test")
    assert kernel.processes[child.pid].state.value == "zombie"
    assert kernel.reap(child.pid) == 3
    assert kernel.processes[child.pid].state.value == "terminated"

    kernel.install_signal_handler(parent.pid, 10, 0)
    kernel.send_signal(parent.pid, 10)
    assert kernel.processes[parent.pid].ctx.pc == 0


def test_service_compare_uses_isolated_kernels():
    service = OSLabService()
    source = EXAMPLES_BY_ID["sched"]["source"]
    before = service.state()["time"]
    result = service.compare("sched", source, copies=2, ticks=900)
    assert len(result["results"]) == 4
    assert all(item.get("halted") for item in result["results"])
    assert service.state()["time"] == before

    replacer = service.compare("replacer", EXAMPLES_BY_ID["pressure"]["source"], ticks=1600)
    assert len(replacer["results"]) == 3
    assert all("faults" in item for item in replacer["results"])


def test_scenarios_create_multiple_processes_and_resource_blocking():
    kernel = Kernel()
    result = kernel.load_scenario("sched")
    assert len(result["pids"]) == 3
    assert len(kernel.ready) == 3
    assert kernel.quantum == 2

    resource = Kernel()
    resource.load_scenario("resource")
    resource.run_ticks(20)
    state = resource.state()
    assert state["blocked_queue"]
    assert state["resource_wait"]

    deadlock = Kernel()
    deadlock.load_scenario("deadlock")
    deadlock.run_ticks(100)
    assert set(deadlock.res.deadlocked) == {1, 2}

    banker = Kernel()
    banker.load_scenario("banker")
    banker.run_ticks(100)
    assert banker.res.deadlocked == []

    shell = Kernel()
    listed = shell.execute_command("scenario")
    assert listed["ok"] is True and "sched" in listed["message"]
    loaded = shell.execute_command("scenario io")
    assert loaded["ok"] is True
    assert len(shell.processes) == 3


def test_spawn_copies_reuses_source_for_multiple_processes():
    kernel = Kernel()
    parent = kernel.create_process("r0 = 0\nr0 = r0 + 1\n", name="X")
    copies = kernel.spawn_copies(parent.pid, 2)
    assert len(copies) == 2
    assert len(kernel.processes) == 3
    assert all(pcb.source == parent.source for pcb in kernel.processes.values())
    assert kernel.execute_command(f"spawn {parent.pid} 1")["ok"] is True
    assert len(kernel.processes) == 4


def test_oslab_http_api():
    async def request(method: str, path: str, **kwargs):
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, **kwargs)

    state = asyncio.run(request("GET", "/api/oslab/state"))
    assert state.status_code == 200
    payload = state.json()
    assert {"time", "processes", "memory", "filesystem", "deadlock", "logs"} <= set(payload)

    examples = asyncio.run(request("GET", "/api/oslab/examples"))
    assert examples.status_code == 200
    assert len(examples.json()["examples"]) >= 5

    compiled = asyncio.run(
        request(
            "POST",
            "/api/oslab/src",
            json={"source": EXAMPLES_BY_ID["sched"]["source"], "name": "API"},
        )
    )
    assert compiled.status_code == 200
    assert compiled.json()["pid"] >= 1

    command = asyncio.run(
        request("POST", "/api/oslab/cmd", json={"line": "stat"})
    )
    assert command.status_code == 200
    assert command.json()["ok"] is True

    checked = asyncio.run(
        request(
            "POST",
            "/api/oslab/check",
            json={"source": EXAMPLES_BY_ID["sched"]["source"]},
        )
    )
    assert checked.status_code == 200
    assert checked.json()["ok"] is True
    assert checked.json()["instructions"] > 0

    bad = asyncio.run(
        request("POST", "/api/oslab/check", json={"source": "print(1)"})
    )
    assert bad.status_code == 400

    page = asyncio.run(request("GET", "/oslab/"))
    assert page.status_code == 200
    assert "os-app" in page.text
    assert "partnerConsoleMount" in page.text
    assert "partnerInline" in page.text
    assert "partner.js" in page.text
    assert "partnerDrawer" not in page.text
    assert "408 操作系统调试模拟器" not in page.text
