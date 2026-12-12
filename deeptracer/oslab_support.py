"""定位 OSLab TypeScript 前端构建产物。

开发态使用项目根目录 OSLab/frontend/dist；
安装 wheel 后使用包内 deeptracer/oslab_assets（由 scripts/sync_oslab_assets.py 同步）。
"""

from __future__ import annotations

import os
from pathlib import Path


def get_oslab_dist(*, required: bool = False) -> Path | None:
    configured = os.getenv("DEEPTRACER_OSLAB_DIST")
    package_assets = Path(__file__).resolve().parent / "oslab_assets"
    project_dist = Path(__file__).resolve().parents[1] / "OSLab" / "frontend" / "dist"
    candidates = [
        Path(configured).expanduser() if configured else None,
        project_dist,
        package_assets,
    ]
    for candidate in candidates:
        if candidate is not None and (candidate / "main.js").exists():
            return candidate.resolve()
    if required:
        raise FileNotFoundError(
            "找不到 OSLab 前端构建产物。请先执行："
            "NetBrick/frontend/node_modules/.bin/tsc -p OSLab/frontend/tsconfig.json"
        )
    return None
