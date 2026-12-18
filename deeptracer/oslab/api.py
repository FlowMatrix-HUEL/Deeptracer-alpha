"""OSLab FastAPI 接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .kernel import KernelError
from .service import get_service

router = APIRouter(prefix="/api/oslab", tags=["oslab"])


class CommandPayload(BaseModel):
    line: str = Field(min_length=1, max_length=4000)


class SourcePayload(BaseModel):
    source: str = Field(min_length=1, max_length=20000)
    name: str | None = Field(default=None, max_length=40)
    priority: int = Field(default=5, ge=0, le=99)
    quantum: int | None = Field(default=None, ge=1, le=1000)


class CheckPayload(BaseModel):
    source: str = Field(min_length=1, max_length=20000)


class ComparePayload(BaseModel):
    kind: str = Field(pattern="^(sched|replacer)$")
    source: str = Field(min_length=1, max_length=20000)
    copies: int = Field(default=2, ge=1, le=4)
    ticks: int = Field(default=900, ge=50, le=3000)


@router.get("/state", summary="OSLab 结构化状态")
def oslab_state() -> dict[str, Any]:
    return get_service().state()


@router.get("/examples", summary="内置实验样例")
def oslab_examples() -> dict[str, Any]:
    return {"examples": get_service().examples()}


@router.post("/cmd", summary="执行调试 Shell 命令")
def oslab_command(payload: CommandPayload) -> dict[str, Any]:
    try:
        return get_service().command(payload.line.strip())
    except KernelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/src", summary="翻译并创建进程")
def oslab_source(payload: SourcePayload) -> dict[str, Any]:
    try:
        return get_service().submit_source(
            payload.source,
            name=payload.name,
            priority=payload.priority,
            quantum=payload.quantum,
        )
    except KernelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/check", summary="验证源码能否翻译为 IR（不创建进程）")
def oslab_check(payload: CheckPayload) -> dict[str, Any]:
    try:
        return get_service().check_source(payload.source)
    except KernelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/compare", summary="同一源码的调度/置换算法对比")
def oslab_compare(payload: ComparePayload) -> dict[str, Any]:
    try:
        return get_service().compare(
            payload.kind, payload.source, payload.copies, payload.ticks
        )
    except KernelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
