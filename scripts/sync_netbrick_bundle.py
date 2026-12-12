#!/usr/bin/env python3
"""Copy NetBrick runtime files into the Deeptracer package for wheel builds.

Run this after rebuilding NetBrick's frontend:

    python scripts/sync_netbrick_bundle.py

The bundled copy is only a runtime snapshot. It does not modify NetBrick.
"""

from __future__ import annotations

import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "NetBrick"
TARGET = REPO / "deeptracer" / "netbrick_bundle"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")


def copy_tree(source: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target, ignore=IGNORE)
    print(f"synced {source.relative_to(REPO)} -> {target.relative_to(REPO)}")


def main() -> None:
    if not (SOURCE / "backend" / "app.py").exists():
        raise SystemExit(f"NetBrick source not found: {SOURCE}")
    copy_tree(SOURCE / "backend", TARGET / "backend")
    copy_tree(SOURCE / "frontend" / "dist", TARGET / "frontend" / "dist")
    print("done")


if __name__ == "__main__":
    main()
