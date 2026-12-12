"""I/O 设备子系统：DCB、请求队列、单缓冲、IO 完成中断。

【408考点】块设备/字符设备、设备控制块、I/O 请求队列、
单缓冲、设备完成后发中断唤醒阻塞进程。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class IORequest:
    rid: int
    pid: int
    data: str
    enqueued_at: int
    start_at: int
    finish_at: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "rid": self.rid,
            "pid": self.pid,
            "data": self.data,
            "enqueued_at": self.enqueued_at,
            "start_at": self.start_at,
            "finish_at": self.finish_at,
        }


@dataclass
class Device:
    """【408考点】DCB：设备标识、类型、状态、请求队列、缓冲区。"""

    did: int
    name: str
    kind: str  # block / char
    duration: int
    state: str = "idle"  # idle / busy
    queue: list[IORequest] = field(default_factory=list)
    current: IORequest | None = None
    buffer: str = ""
    buffer_state: str = "empty"  # empty / full
    completed: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "did": self.did,
            "name": self.name,
            "kind": self.kind,
            "state": self.state,
            "queue": [request.to_dict() for request in self.queue],
            "current": self.current.to_dict() if self.current else None,
            "buffer": self.buffer,
            "buffer_state": self.buffer_state,
            "completed": self.completed,
        }


class DeviceManager:
    def __init__(self) -> None:
        self.devices: dict[int, Device] = {
            1: Device(1, "disk0", "block", duration=3),
            2: Device(2, "tty0", "char", duration=2),
        }
        self.request_seq = 1
        self.io_count = 0

    def submit(self, pid: int, data: str, now: int, device_id: int = 2) -> dict[str, Any] | None:
        """提交 IO 请求；设备空闲则立即启动。"""
        device = self.devices.get(device_id)
        if device is None:
            return None
        request = IORequest(
            rid=self.request_seq,
            pid=pid,
            data=data,
            enqueued_at=now,
            start_at=now,
            finish_at=now + device.duration,
        )
        self.request_seq += 1
        self.io_count += 1
        if device.state == "idle" and device.current is None:
            device.current = request
            device.state = "busy"
            device.buffer_state = "full" if device.buffer else device.buffer_state
        else:
            device.queue.append(request)
        return request.to_dict()

    def tick(self, now: int) -> list[dict[str, Any]]:
        """推进设备；返回本拍完成的请求（内核据此产生 IO 中断）。"""
        completions: list[dict[str, Any]] = []
        for device in self.devices.values():
            current = device.current
            if current is not None and current.finish_at <= now:
                device.buffer = current.data
                device.buffer_state = "full"
                device.completed += 1
                completions.append(
                    {
                        "device_id": device.did,
                        "device": device.name,
                        "pid": current.pid,
                        "data": current.data,
                        "request": current.to_dict(),
                    }
                )
                device.current = None
                device.state = "idle"
                self._start_next(device, now)
        return completions

    def _start_next(self, device: Device, now: int) -> None:
        if not device.queue:
            return
        request = device.queue.pop(0)
        request.start_at = now
        request.finish_at = now + device.duration
        device.current = request
        device.state = "busy"

    def cancel_process(self, pid: int) -> list[dict[str, Any]]:
        """进程被撤销时清理其 IO 请求。"""
        cancelled: list[dict[str, Any]] = []
        for device in self.devices.values():
            kept = []
            for request in device.queue:
                if request.pid == pid:
                    cancelled.append(request.to_dict())
                else:
                    kept.append(request)
            device.queue = kept
            if device.current is not None and device.current.pid == pid:
                cancelled.append(device.current.to_dict())
                device.current = None
                device.state = "idle"
        return cancelled

    def to_state(self) -> dict[str, Any]:
        return {
            "io_count": self.io_count,
            "devices": [device.to_dict() for device in self.devices.values()],
            "queue_total": sum(len(device.queue) for device in self.devices.values())
            + sum(1 for device in self.devices.values() if device.current),
        }
