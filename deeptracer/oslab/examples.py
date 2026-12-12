"""内置实验样例（源码编辑器下拉 + help 指引）。"""

from __future__ import annotations

_PRESSURE_BODY = "\n".join(f"    write({index})" for index in range(1, 22))

EXAMPLES = [
    {
        "id": "sched",
        "title": "1 · 调度实验（甘特图 / 周转时间）",
        "source": """# 调度测试：观察甘特图与周转时间
r0 = 0
while r0 < 4:
    write(r0)
    r0 = r0 + 1
""",
        "hint": "提交后运行 run 120；切换 sched fcfs/sjf/rr/priority 并重置后对比指标。",
    },
    {
        "id": "paging",
        "title": "2 · 缺页中断实验（FIFO/LRU/OPT）",
        "source": """# 分页缺页测试：反复跨页访问
r0 = 0
while r0 < 6:
    write(r0)
    r0 = r0 + 1
""",
        "hint": "memmode paging 后用 replacer fifo/lru/opt 分别重置运行，对比缺页率与置换次数。",
    },
    {
        "id": "pressure",
        "title": "2b · 页面置换压力（循环体跨 6 页）",
        "source": f"""# 置换压力：循环体跨越多个页，热页被反复访问
r0 = 0
while r0 < 6:
{_PRESSURE_BODY}
    r0 = r0 + 1
""",
        "hint": "页框只有 6 个，循环体会产生置换；切换 replacer 对比 FIFO/LRU/OPT。",
    },
    {
        "id": "deadlock-a",
        "title": "3 · 死锁场景 A（1 → 2）",
        "source": """# 死锁场景进程 A
acquire(1)
acquire(2)
release(2)
release(1)
""",
        "hint": "先执行 quantum 2（或 1），再提交 A 和 B 两个进程，观察 RAG 环与死锁标记。",
    },
    {
        "id": "deadlock-b",
        "title": "3b · 死锁场景 B（2 → 1）",
        "source": """# 死锁场景进程 B（与 A 相反的申请顺序）
acquire(2)
acquire(1)
release(1)
release(2)
""",
        "hint": "与死锁场景 A 同时提交；quantum 2 使两个进程交错持有 R1/R2。",
    },
    {
        "id": "io",
        "title": "4 · IO 中断实验",
        "source": """# IO 中断实验：write 触发终端 IO，sleep 永久阻塞
write(10)
sleep()
""",
        "hint": "运行后观察 tty0 队列、IO 完成中断和进程唤醒；sleep() 需 wakeup 命令唤醒。",
    },
    {
        "id": "permission",
        "title": "5 · 权限异常演示",
        "source": """# 权限异常演示：提交后用 Shell 执行 cat /secret.txt
getpid()
""",
        "hint": "编译后执行 show <pid>，再执行 cat /secret.txt：该文件权限为 w（只写），会记录 permission 日志。",
    },
]


EXAMPLES_BY_ID = {item["id"]: item for item in EXAMPLES}
