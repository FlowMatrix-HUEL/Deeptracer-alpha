"""文件管理子系统。

【408考点】
- FCB（文件控制块）：文件名、大小、物理位置、权限、共享计数。
- 多级树形目录；硬链接 = 多个目录项指向同一 FCB，删除时引用计数递减。
- 磁盘块分配：连续分配、单级索引分配（索引块 + 数据块）。
- 系统打开文件表 + 每进程文件描述符表。
- 打开/读写时的权限校验。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

DISK_BLOCKS = 128
BLOCK_SIZE = 32  # 每个磁盘块 32 字节
MAX_FILE_BLOCKS = 8  # 单级索引最多 8 个数据块


class FsError(Exception):
    pass


@dataclass
class FCB:
    """【408考点】文件控制块。"""

    fid: int
    name: str
    size: int = 0
    alloc: str = "indexed"  # contiguous | indexed
    start: int | None = None
    index_block: int | None = None
    blocks: list[int] = field(default_factory=list)
    perm: str = "rw"
    links: int = 1
    open_count: int = 0
    content: str = ""

    def all_blocks(self) -> list[int]:
        blocks = list(self.blocks)
        if self.index_block is not None:
            blocks.append(self.index_block)
        return blocks

    def to_dict(self) -> dict[str, Any]:
        return {
            "fid": self.fid,
            "name": self.name,
            "size": self.size,
            "alloc": self.alloc,
            "start": self.start,
            "index_block": self.index_block,
            "blocks": list(self.blocks),
            "perm": self.perm,
            "links": self.links,
            "open_count": self.open_count,
        }


@dataclass
class OpenFile:
    oid: int
    fcb_id: int
    offset: int = 0
    mode: str = "r"
    refs: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "oid": self.oid,
            "fcb_id": self.fcb_id,
            "offset": self.offset,
            "mode": self.mode,
            "refs": self.refs,
        }


def normalize_path(path: str, cwd: str = "/") -> str:
    """把相对路径规范化为绝对路径，处理 . 与 ..。"""
    if not path:
        return cwd
    parts = [] if path.startswith("/") else [part for part in cwd.split("/") if part]
    for part in path.split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/" + "/".join(parts)


class FileSystem:
    def __init__(self) -> None:
        self.dirs: set[str] = {"/"}
        # 路径 -> FCB id（普通文件目录项）
        self.files: dict[str, int] = {}
        self.fcbs: dict[int, FCB] = {}
        self.fid_seq = 1
        self.disk_free = [True] * DISK_BLOCKS
        self.alloc_mode = "indexed"
        self.open_table: dict[int, OpenFile] = {}
        self.oid_seq = 1
        self._init_demo_tree()

    # ------------------------------------------------------------------
    # 初始化演示目录（不含用户进程；进程必须由源码创建）
    # ------------------------------------------------------------------
    def _init_demo_tree(self) -> None:
        for path in ("/home", "/tmp", "/etc"):
            self.dirs.add(path)
        self.create_file("/readme.txt", content="OSLab 408 操作系统实验台\n", perm="rw")
        self.create_file("/secret.txt", content="classified: 仅写不可读\n", perm="w")
        self.create_file("/home/demo.txt", content="hello 408\n", perm="rw")

    def reset(self) -> None:
        self.dirs = {"/"}
        self.files.clear()
        self.fcbs.clear()
        self.fid_seq = 1
        self.disk_free = [True] * DISK_BLOCKS
        self.alloc_mode = "indexed"
        self.open_table.clear()
        self.oid_seq = 1
        self._init_demo_tree()

    # ------------------------------------------------------------------
    # 路径与目录
    # ------------------------------------------------------------------
    def is_dir(self, path: str) -> bool:
        return path in self.dirs

    def is_file(self, path: str) -> bool:
        return path in self.files

    def exists(self, path: str) -> bool:
        return path in self.dirs or path in self.files

    def _parent(self, path: str) -> str:
        parent = path.rsplit("/", 1)[0] or "/"
        return parent

    def _basename(self, path: str) -> str:
        return path.rsplit("/", 1)[-1]

    def mkdir(self, path: str) -> None:
        if path == "/" or self.exists(path):
            raise FsError(f"目录已存在：{path}")
        parent = self._parent(path)
        if not self.is_dir(parent):
            raise FsError(f"父目录不存在：{parent}")
        self.dirs.add(path)

    def ls(self, path: str) -> list[dict[str, Any]]:
        if self.is_file(path):
            fcb = self.fcbs[self.files[path]]
            return [{"name": self._basename(path), "type": "file", "size": fcb.size, "perm": fcb.perm}]
        if not self.is_dir(path):
            raise FsError(f"路径不存在：{path}")
        prefix = path.rstrip("/") + "/"
        seen: set[str] = set()
        result: list[dict[str, Any]] = []
        for directory in sorted(self.dirs):
            if directory != path and directory.startswith(prefix) and "/" not in directory[len(prefix):]:
                name = directory[len(prefix):]
                if name not in seen:
                    seen.add(name)
                    result.append({"name": name, "type": "dir", "size": 0, "perm": "rwx"})
        for file_path, fid in sorted(self.files.items()):
            if file_path.startswith(prefix) and "/" not in file_path[len(prefix):]:
                name = file_path[len(prefix):]
                fcb = self.fcbs[fid]
                result.append({"name": name, "type": "file", "size": fcb.size, "perm": fcb.perm})
        return result

    def rmdir_if_empty(self, path: str) -> None:
        prefix = path.rstrip("/") + "/"
        for directory in self.dirs:
            if directory != path and directory.startswith(prefix):
                raise FsError(f"目录非空：{path}")
        for file_path in self.files:
            if file_path.startswith(prefix):
                raise FsError(f"目录非空：{path}")
        self.dirs.remove(path)

    # ------------------------------------------------------------------
    # 文件创建 / 删除 / 硬链接
    # ------------------------------------------------------------------
    def create_file(
        self,
        path: str,
        content: str = "",
        perm: str = "rw",
        alloc: str | None = None,
    ) -> int:
        if self.exists(path):
            raise FsError(f"路径已存在：{path}")
        parent = self._parent(path)
        if not self.is_dir(parent):
            raise FsError(f"父目录不存在：{parent}")
        if perm not in {"rw", "r", "w", "-"}:
            raise FsError(f"非法权限：{perm}")
        alloc = alloc or self.alloc_mode
        fid = self.fid_seq
        self.fid_seq += 1
        fcb = FCB(fid=fid, name=self._basename(path), alloc=alloc, perm=perm)
        self.fcbs[fid] = fcb
        try:
            self._set_content(fcb, content)
        except FsError:
            self.fcbs.pop(fid, None)
            raise
        self.files[path] = fid
        return fid

    def unlink(self, path: str) -> None:
        """【408考点】硬链接删除：只减引用计数，计数为 0 才真正释放磁盘块。"""
        if self.is_dir(path):
            self.rmdir_if_empty(path)
            return
        fid = self.files.pop(path, None)
        if fid is None:
            raise FsError(f"文件不存在：{path}")
        fcb = self.fcbs.get(fid)
        if fcb is None:
            return
        fcb.links -= 1
        if fcb.links <= 0:
            for block in fcb.all_blocks():
                if 0 <= block < DISK_BLOCKS:
                    self.disk_free[block] = True
            self.fcbs.pop(fid, None)

    def hardlink(self, path: str, new_path: str) -> int:
        """【408考点】硬链接：多个目录项指向同一 FCB。"""
        fid = self.files.get(path)
        if fid is None:
            raise FsError(f"硬链接目标必须是已存在的文件：{path}")
        if self.exists(new_path):
            raise FsError(f"新路径已存在：{new_path}")
        parent = self._parent(new_path)
        if not self.is_dir(parent):
            raise FsError(f"父目录不存在：{parent}")
        self.files[new_path] = fid
        self.fcbs[fid].links += 1
        return fid

    # ------------------------------------------------------------------
    # 磁盘块分配
    # ------------------------------------------------------------------
    def _alloc_blocks(self, count: int) -> list[int]:
        if count == 0:
            return []
        if count > MAX_FILE_BLOCKS:
            raise FsError(f"单级索引最多支持 {MAX_FILE_BLOCKS} 个数据块")
        if self.alloc_mode == "contiguous":
            for start in range(0, DISK_BLOCKS - count + 1):
                if all(self.disk_free[start + offset] for offset in range(count)):
                    for offset in range(count):
                        self.disk_free[start + offset] = False
                    return [start + offset for offset in range(count)]
            raise FsError(f"连续分配失败：找不到 {count} 个连续空闲块（外部碎片）")

        # 单级索引：一个索引块 + count 个数据块，块间可不连续
        free = [index for index, is_free in enumerate(self.disk_free) if is_free]
        if len(free) < count + 1:
            raise FsError(f"单级索引分配失败：需要 {count + 1} 个空闲块，当前 {len(free)} 个")
        index_block = free[0]
        data = free[1 : count + 1]
        for block in [index_block, *data]:
            self.disk_free[block] = False
        self._pending_index_block = index_block
        return data

    def _set_content(self, fcb: FCB, content: str) -> None:
        blocks_needed = math.ceil(len(content) / BLOCK_SIZE) if content else 0
        old_blocks = fcb.all_blocks()
        # 先按当前分配模式申请新块，失败则保持原状态
        self._pending_index_block = None
        new_blocks = self._alloc_blocks(blocks_needed)
        for block in old_blocks:
            if 0 <= block < DISK_BLOCKS:
                self.disk_free[block] = True
        fcb.content = content
        fcb.size = len(content.encode("utf-8"))
        fcb.alloc = self.alloc_mode
        fcb.blocks = new_blocks
        if fcb.alloc == "indexed":
            fcb.index_block = self._pending_index_block
            fcb.start = None
        else:
            fcb.index_block = None
            fcb.start = new_blocks[0] if new_blocks else None
        self._pending_index_block = None

    def write_file(self, path: str, content: str) -> None:
        fid = self.files.get(path)
        if fid is None:
            raise FsError(f"文件不存在：{path}")
        self._set_content(self.fcbs[fid], content)

    # ------------------------------------------------------------------
    # 权限与打开文件表
    # ------------------------------------------------------------------
    @staticmethod
    def check_perm(fcb: FCB, mode: str) -> tuple[bool, str]:
        if "r" in mode and "r" not in fcb.perm:
            return False, f"权限不足：{fcb.name} 不允许读（权限 {fcb.perm}）"
        if "w" in mode and "w" not in fcb.perm:
            return False, f"权限不足：{fcb.name} 不允许写（权限 {fcb.perm}）"
        return True, ""

    def open_file(self, path: str, mode: str, cwd: str) -> tuple[int, FCB]:
        full = normalize_path(path, cwd)
        mode = "".join(char for char in mode if char in "rw") or "r"
        if not self.is_file(full):
            if "w" in mode:
                self.create_file(full, content="", perm="rw")
            else:
                raise FsError(f"文件不存在：{full}")
        fid = self.files[full]
        fcb = self.fcbs[fid]
        ok, reason = self.check_perm(fcb, mode)
        if not ok:
            raise FsError(reason)
        oid = self.oid_seq
        self.oid_seq += 1
        self.open_table[oid] = OpenFile(oid=oid, fcb_id=fid, mode=mode)
        fcb.open_count += 1
        return oid, fcb

    def close_ofd(self, oid: int) -> None:
        ofd = self.open_table.get(oid)
        if ofd is None:
            raise FsError(f"打开文件表项不存在：{oid}")
        fcb = self.fcbs.get(ofd.fcb_id)
        if fcb is not None:
            fcb.open_count = max(0, fcb.open_count - 1)
        ofd.refs -= 1
        if ofd.refs <= 0:
            self.open_table.pop(oid, None)

    def read_ofd(self, oid: int, count: int = -1) -> str:
        ofd = self.open_table.get(oid)
        if ofd is None:
            raise FsError(f"无效的文件描述符表项：{oid}")
        if "r" not in ofd.mode:
            raise FsError("该文件以只写方式打开")
        fcb = self.fcbs.get(ofd.fcb_id)
        if fcb is None:
            raise FsError("FCB 已被释放")
        if count < 0:
            data = fcb.content[ofd.offset :]
            ofd.offset = len(fcb.content)
            return data
        data = fcb.content[ofd.offset : ofd.offset + count]
        ofd.offset += len(data)
        return data

    def write_ofd(self, oid: int, data: str) -> None:
        ofd = self.open_table.get(oid)
        if ofd is None:
            raise FsError(f"无效的文件描述符表项：{oid}")
        if "w" not in ofd.mode:
            raise FsError("该文件以只读方式打开")
        fcb = self.fcbs.get(ofd.fcb_id)
        if fcb is None:
            raise FsError("FCB 已被释放")
        content = fcb.content
        if ofd.offset > len(content):
            content += " " * (ofd.offset - len(content))
        content = content[: ofd.offset] + data + content[ofd.offset + len(data):]
        self._set_content(fcb, content)
        ofd.offset += len(data)

    def read_file(self, path: str, cwd: str) -> tuple[str, FCB]:
        full = normalize_path(path, cwd)
        fid = self.files.get(full)
        if fid is None:
            raise FsError(f"文件不存在：{full}")
        fcb = self.fcbs[fid]
        ok, reason = self.check_perm(fcb, "r")
        if not ok:
            raise FsError(reason)
        return fcb.content, fcb

    def find_fcb(self, path: str, cwd: str) -> FCB:
        full = normalize_path(path, cwd)
        fid = self.files.get(full)
        if fid is None:
            raise FsError(f"文件不存在：{full}")
        return self.fcbs[fid]

    # ------------------------------------------------------------------
    # 状态导出
    # ------------------------------------------------------------------
    def build_tree(self) -> dict[str, Any]:
        def node(path: str) -> dict[str, Any]:
            children: list[dict[str, Any]] = []
            prefix = path.rstrip("/") + "/"
            for directory in sorted(self.dirs):
                if directory != path and directory.startswith(prefix) and "/" not in directory[len(prefix):]:
                    children.append(node(directory))
            for file_path, fid in sorted(self.files.items()):
                if file_path.startswith(prefix) and "/" not in file_path[len(prefix):]:
                    fcb = self.fcbs[fid]
                    children.append(
                        {
                            "name": fcb.name if file_path == prefix + fcb.name else file_path[len(prefix):],
                            "path": file_path,
                            "type": "file",
                            "size": fcb.size,
                            "perm": fcb.perm,
                            "links": fcb.links,
                            "children": [],
                        }
                    )
            children.sort(key=lambda item: (item["type"] != "dir", item["name"]))
            return {"name": "/" if path == "/" else path.rsplit("/", 1)[-1], "path": path, "type": "dir", "children": children}

        return node("/")

    def to_state(self) -> dict[str, Any]:
        used = sum(1 for is_free in self.disk_free if not is_free)
        return {
            "alloc_mode": self.alloc_mode,
            "disk_blocks": DISK_BLOCKS,
            "block_size": BLOCK_SIZE,
            "max_file_blocks": MAX_FILE_BLOCKS,
            "disk_used": used,
            "disk_free": DISK_BLOCKS - used,
            "bitmap": [
                {"block": index, "free": is_free}
                for index, is_free in enumerate(self.disk_free)
            ],
            "tree": self.build_tree(),
            "fcbs": [fcb.to_dict() for fcb in sorted(self.fcbs.values(), key=lambda item: item.fid)],
            "open_table": [ofd.to_dict() for ofd in sorted(self.open_table.values(), key=lambda item: item.oid)],
            "paths": sorted(self.files),
        }
