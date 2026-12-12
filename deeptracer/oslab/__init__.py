"""OSLab：面向 408 操作系统考纲的教学调试模拟器内核。

分层：
- model.py       内核核心模型（PCB / PSW / 上下文 / 指令）
- translator.py  Python-like 源码 -> IR 翻译器
- memory.py      连续分区 / 分页 / 分段内存管理
- filesystem.py  FCB / 目录树 / 单级索引 / 硬链接 / 权限
- devices.py     块设备 / 字符设备 / 单缓冲 / IO 中断
- deadlock.py    资源分配图 / 死锁检测 / 银行家算法
- kernel.py      时钟、中断、调度、系统调用、快照、指标
- shell.py       调试 Shell
- api.py         FastAPI 接口
"""

from .kernel import Kernel
from .translator import TranslateError, translate

__all__ = ["Kernel", "TranslateError", "translate"]
