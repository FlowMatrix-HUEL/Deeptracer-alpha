"""把 OSLab 的 tsc 构建产物同步到 Python 包内，供 wheel 使用。

用法：
    python scripts/sync_oslab_assets.py
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "OSLab" / "frontend" / "dist"
TARGET = ROOT / "deeptracer" / "oslab_assets"


def main() -> None:
    if not (SOURCE / "main.js").exists():
        raise SystemExit(
            f"找不到 {SOURCE}/main.js，请先编译：\n"
            "  NetBrick/frontend/node_modules/.bin/tsc -p OSLab/frontend/tsconfig.json"
        )
    if TARGET.exists():
        shutil.rmtree(TARGET)
    shutil.copytree(SOURCE, TARGET, ignore=shutil.ignore_patterns("__pycache__", "*.map"))
    files = sorted(path.name for path in TARGET.glob("*.js"))
    print(f"已同步 {len(files)} 个文件到 {TARGET.relative_to(ROOT)}: {', '.join(files)}")


if __name__ == "__main__":
    main()
