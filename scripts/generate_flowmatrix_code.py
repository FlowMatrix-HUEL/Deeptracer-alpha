#!/usr/bin/env python3
"""Generate the read-only FlowMatrix C source snapshot used by the graph page.

FlowMatrix itself is never modified.  The script only reads its sources and
writes ``deeptracer/static/flowmatrix_code.js``.  Re-run it whenever the
FlowMatrix working copy changes:

    python scripts/generate_flowmatrix_code.py --root ~/FlowMatrix
"""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
OUTPUT = REPO_ROOT / "deeptracer" / "static" / "flowmatrix_code.js"

LICENSE_MARKERS = (
    "Copyright [2026]",
    "Licensed under the Apache License",
)


# ---------------------------------------------------------------------------
# C source helpers
# ---------------------------------------------------------------------------


def strip_license(text: str) -> str:
    """Drop the leading Apache header so snippets start at useful code."""

    stripped = text.lstrip()
    if not stripped.startswith("/*"):
        return text
    end = stripped.find("*/")
    if end < 0:
        return text
    header = stripped[: end + 2]
    if not any(marker in header for marker in LICENSE_MARKERS):
        return text
    return stripped[end + 2 :].lstrip("\n")


def line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _match_brace(text: str, open_index: int) -> int:
    """Return the index just after the matching closing brace."""

    depth = 0
    i = open_index
    state = "code"
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if state == "code":
            if ch == "/" and nxt == "*":
                state = "block-comment"
                i += 2
                continue
            if ch == "/" and nxt == "/":
                state = "line-comment"
                i += 2
                continue
            if ch == '"':
                state = "string"
            elif ch == "'":
                state = "char"
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i + 1
        elif state == "block-comment":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 2
                continue
        elif state == "line-comment":
            if ch == "\n":
                state = "code"
        elif state in ("string", "char"):
            if ch == "\\":
                i += 2
                continue
            if (state == "string" and ch == '"') or (
                state == "char" and ch == "'"
            ):
                state = "code"
        i += 1
    raise ValueError("unbalanced braces")


def _start_of_line(text: str, offset: int) -> int:
    return text.rfind("\n", 0, offset) + 1


def extract_function(text: str, name: str) -> str | None:
    """Extract a top-level C function, including its return type line."""

    pattern = re.compile(r"(?m)^[^\n]*\b" + re.escape(name) + r"\s*\(")
    match = pattern.search(text)
    if not match:
        return None
    start = match.start()
    # Include a preceding return type that wrapped onto its own line.
    previous = text.rfind("\n", 0, start)
    if previous >= 0:
        prev_line = text[previous + 1 : start]
        if prev_line.strip().endswith("*") or re.fullmatch(
            r"\s*(static\s+)?[A-Za-z_][\w\s*]*", prev_line
        ):
            start = previous + 1
    brace = text.find("{", match.end())
    if brace < 0:
        return None
    end = _match_brace(text, brace)
    return text[start:end].rstrip()


def extract_struct(text: str, name: str) -> str | None:
    """Extract ``struct Name { ... };`` and any immediately preceding typedef."""

    pattern = re.compile(r"\bstruct\s+" + re.escape(name) + r"\s*\{")
    match = pattern.search(text)
    if not match:
        return None
    start = _start_of_line(text, match.start())
    # Keep a directly preceding ``typedef struct Name Name;`` line.
    previous_line_start = text.rfind("\n", 0, max(0, start - 1))
    previous_line = text[previous_line_start + 1 : start].strip()
    if re.fullmatch(
        r"typedef\s+struct\s+" + re.escape(name) + r"\s+" + re.escape(name) + r"\s*;",
        previous_line,
    ):
        start = previous_line_start + 1
    brace = text.find("{", match.start())
    end = _match_brace(text, brace)
    semicolon = text.find(";", end)
    if semicolon >= 0 and text[end:semicolon].strip() == "":
        end = semicolon + 1
    return text[start:end].rstrip()


def extract_typedef_struct(text: str, name: str) -> str | None:
    """Extract ``typedef struct { ... } Name;`` (anonymous structs)."""

    for match in re.finditer(r"\btypedef\s+struct\b[^;{]*\{", text):
        brace = text.find("{", match.start())
        end = _match_brace(text, brace)
        tail = re.match(r"\s*([A-Za-z_]\w*)\s*;", text[end:])
        if tail and tail.group(1) == name:
            semi = end + tail.end()
            return text[_start_of_line(text, match.start()) : semi].rstrip()
    return None


def extract_class(text: str, name: str) -> str | None:
    pattern = re.compile(r"(?m)^class\s+" + re.escape(name) + r"\b")
    match = pattern.search(text)
    if not match:
        return None
    return text[match.start() :].rstrip()


def extract_until(text: str, needle: str, *, include_previous_line: bool = False) -> str | None:
    index = text.find(needle)
    if index < 0:
        return None
    start = _start_of_line(text, index)
    if include_previous_line:
        previous = text.rfind("\n", 0, max(0, start - 1))
        if previous >= 0:
            start = previous + 1
    return text[start:].rstrip()


# ---------------------------------------------------------------------------
# Snapshot building
# ---------------------------------------------------------------------------


class Source:
    def __init__(self, root: Path, relative: str) -> None:
        self.relative = relative
        self.path = root / relative
        self.raw = self.path.read_text(encoding="utf-8")
        self.code = strip_license(self.raw)
        self.line_offset = self.raw.count("\n") - self.code.count("\n")

    def function(self, name: str) -> tuple[str, int, int] | None:
        snippet = extract_function(self.code, name)
        if snippet is None:
            return None
        index = self.code.find(snippet)
        start = line_number(self.code, index) + self.line_offset
        return snippet, start, start + snippet.count("\n")

    def struct(self, name: str) -> tuple[str, int, int] | None:
        snippet = extract_struct(self.code, name) or extract_typedef_struct(
            self.code, name
        )
        if snippet is None:
            return None
        index = self.code.find(snippet)
        start = line_number(self.code, index) + self.line_offset
        return snippet, start, start + snippet.count("\n")

    def enum(self, name: str) -> tuple[str, int, int] | None:
        for match in re.finditer(r"\btypedef\s+enum\s*\{", self.code):
            brace = self.code.find("{", match.start())
            end = _match_brace(self.code, brace)
            tail = re.match(r"\s*([A-Za-z_]\w*)\s*;", self.code[end:])
            if tail and tail.group(1) == name:
                semi = end + tail.end()
                snippet = self.code[_start_of_line(self.code, match.start()) : semi].rstrip()
                start = line_number(self.code, self.code.find(snippet)) + self.line_offset
                return snippet, start, start + snippet.count("\n")
        return None

    def region(self, needle: str, *, from_previous_line: bool = False) -> tuple[str, int, int] | None:
        snippet = extract_until(
            self.code, needle, include_previous_line=from_previous_line
        )
        if snippet is None:
            return None
        index = self.code.find(snippet)
        start = line_number(self.code, index) + self.line_offset
        return snippet, start, start + snippet.count("\n")


def build_snippets(root: Path) -> dict[str, dict]:
    tensor_h = Source(root, "Include/flowmatrix/core/tensor.h")
    tensor_c = Source(root, "src/core/tensor.c")
    dtype_h = Source(root, "Include/flowmatrix/core/dtype.h")
    dtype_c = Source(root, "src/core/dtype.c")
    dtype_ops_h = Source(root, "Include/flowmatrix/core/dtype_ops.h")
    dtype_ops_c = Source(root, "src/core/dtype_ops.c")
    meta_h = Source(root, "Include/flowmatrix/autograd/autograd_meta.h")
    meta_c = Source(root, "src/autograd/autograd_meta.c")
    function_h = Source(root, "Include/flowmatrix/autograd/function.h")
    function_c = Source(root, "src/autograd/function.c")
    apply_h = Source(root, "Include/flowmatrix/autograd/_apply.h")
    apply_c = Source(root, "src/autograd/_apply.c")
    ops_h = Source(root, "Include/flowmatrix/autograd/_ops.h")
    ops_c = Source(root, "src/autograd/_ops.c")
    binding_c = Source(root, "python/binding/_cTensor.c")
    tensor_py = Source(root, "python/flowmatrix/core/Tensor.py")

    snippets: dict[str, dict] = {}

    def add(
        key: str,
        title: str,
        subtitle: str,
        source: Source | None,
        region: tuple[str, int, int] | None,
        *,
        status: str = "implemented",
        note: str = "",
        extra: dict | None = None,
    ) -> None:
        payload = {
            "id": key,
            "title": title,
            "subtitle": subtitle,
            "status": status,
            "note": note,
            "language": "python" if source and source.relative.endswith(".py") else "c",
        }
        if source is not None and region is not None:
            code, start, end = region
            payload.update(
                {
                    "file": source.relative,
                    "startLine": start,
                    "endLine": end,
                    "code": code,
                }
            )
        else:
            payload.update({"file": "", "startLine": 0, "endLine": 0, "code": ""})
        if extra:
            payload.update(extra)
        snippets[key] = payload

    add(
        "tensor_struct",
        "Tensor 结构体",
        "张量本体：数据、形状、步长、视图引用计数与 autograd_meta 指针",
        tensor_h,
        tensor_h.struct("Tensor"),
        note="autograd 元数据通过 void *autograd_meta 挂在 Tensor 上，本体不直接依赖 autograd。",
    )
    add(
        "tensor_new",
        "_new_tensor",
        "分配 Tensor、shape、strides、refcount 与 data 缓冲区",
        tensor_c,
        tensor_c.function("_new_tensor"),
        note="is_view=0 时拥有 data；视图只借用 refcount 与 data 指针。",
    )
    add(
        "tensor_getset",
        "_getitem / _setitem",
        "按多维坐标折算 offset + strides 后通过 dtype_ops 读写",
        tensor_c,
        tensor_c.function("_getitem"),
        note="同文件中的 _setitem 使用同一套坐标折算逻辑。",
    )
    add(
        "tensor_setitem",
        "_setitem",
        "多维坐标写入，最终落到 dtype_ops[t->dtype].set",
        tensor_c,
        tensor_c.function("_setitem"),
    )
    add(
        "tensor_view",
        "_getView",
        "整数索引与切片生成共享 data 的视图，并维护 refcount",
        tensor_c,
        tensor_c.function("_getView"),
        note="视图的 is_view=1，data 指针来自源张量，refcount 由两者共享。",
    )
    add(
        "tensor_destroy",
        "_destory_tensor",
        "引用计数归零时释放 data，再释放 shape/strides",
        tensor_c,
        tensor_c.function("_destory_tensor"),
    )
    add(
        "promote_dtype",
        "_promote_dtype",
        "双输入算子先按 FLOAT64 > FLOAT32 > INT64 > INT32 提升 dtype",
        tensor_c,
        tensor_c.function("_promote_dtype"),
    )
    add(
        "dtype_enum",
        "Dtype 枚举",
        "FLOAT32 / FLOAT64 / INT32 / INT64 四种元素类型",
        dtype_h,
        dtype_h.enum("Dtype"),
        note="头文件中使用匿名 enum + typedef Dtype；此片段展示枚举定义。",
    )
    add(
        "dtype_ops",
        "dtype_ops 分发表",
        "每个 dtype 对应一组 get/set 函数指针与字节宽度",
        dtype_ops_c,
        dtype_ops_c.region("const DtypeOps dtype_ops[]"),
        note="这是当前项目中唯一的 dtype 分派点，算子通过它读写任意 dtype。",
    )
    add(
        "dtype_convert",
        "_dtype_size / _format_Dtype",
        "dtype 字节宽度与字符串解析",
        dtype_c,
        dtype_c.region("size_t _dtype_size"),
        note="同文件下半部分是 _format_Dtype。",
    )
    add(
        "autograd_meta_struct",
        "AutogradMeta 结构体",
        "梯度、creator 节点、输出序号与 requires_grad",
        meta_h,
        meta_h.struct("AutogradMeta"),
    )
    add(
        "autograd_meta_new",
        "_new_AutogradMeta",
        "把 grad_node 挂到 Tensor 的 autograd_meta，并按需分配梯度缓冲",
        meta_c,
        meta_c.function("_new_AutogradMeta"),
    )
    add(
        "any_requires_grad",
        "_any_requires_grad",
        "扫描输入张量，决定输出是否需要创建 GradNode",
        meta_c,
        meta_c.function("_any_requires_grad"),
    )
    add(
        "base_node_struct",
        "BaseNode 结构体",
        "所有 autograd 节点的通用接口：_apply 与 _destroy 函数指针",
        function_h,
        function_h.struct("BaseNode"),
        note="反向引擎只需要通过 BaseNode 调用 _apply，不关心具体节点类型。",
    )
    add(
        "edge_struct",
        "Edge 结构体",
        "指向输入梯度节点的指针 + 输出序号",
        function_h,
        function_h.struct("Edge"),
    )
    add(
        "grad_node_struct",
        "GradNode 结构体",
        "保存 _edge 数组与 saved 张量数组，负责某个算子的反向计算",
        function_h,
        function_h.struct("GradNode"),
    )
    add(
        "accumulate_struct",
        "AccumulateGrad 结构体",
        "叶子张量的梯度累加节点，target 指回 Tensor",
        function_h,
        function_h.struct("AccumulateGrad"),
    )
    add(
        "grad_node_create",
        "_create_gradnode",
        "分配 GradNode，绑定 _apply / _destroy，并接管 edges 与 saved",
        function_c,
        function_c.function("_create_gradnode"),
        note="n_edge < 1 时直接返回 NULL；当前设计不允许零输入反向节点。",
    )
    add(
        "accumulate_create",
        "_create_accumulate",
        "为 requires_grad 的叶子张量创建累加节点",
        function_c,
        function_c.function("_create_accumulate"),
    )
    add(
        "edge_create",
        "_create_edge",
        "分配 Edge，保存目标 grad_node 与 output_nr",
        function_c,
        function_c.function("_create_edge"),
    )
    add(
        "node_destroy",
        "_destory_node / _destory_edge",
        "通过 BaseNode 虚表销毁节点，并释放 Edge",
        function_c,
        function_c.region("void _destory_node"),
    )
    add(
        "meta_destroy",
        "_destroy_AutogradMeta",
        "销毁挂载的 grad_node、梯度缓冲与元数据本体",
        function_c,
        function_c.function("_destroy_AutogradMeta"),
        note="注意：函数定义在 function.c，而不是 autograd_meta.c。",
    )
    add(
        "add_forward",
        "_add",
        "逐元素加法：检查形状、提升 dtype、建立 GradNode、写入结果",
        ops_c,
        ops_c.function("_add"),
        note="当前 Python 绑定尚未导出 _add；该内核只在 C API 层可用。",
    )
    add(
        "mul_forward",
        "_mul",
        "逐元素乘法：保存另一个操作数供反向使用",
        ops_c,
        ops_c.function("_mul"),
        note="当前 Python 绑定尚未导出 _mul；该内核只在 C API 层可用。",
    )
    add(
        "manual_forward",
        "_manual",
        "预留的手写反向入口，函数体尚未完成",
        ops_c,
        ops_c.function("_manual"),
        status="incomplete",
        note="函数已经定义，但没有 return 任何张量，当前不可用。",
    )
    add(
        "add_apply",
        "_add_apply",
        "加法反向：把 grad_output 原样写给每条输入边",
        apply_c,
        apply_c.function("_add_apply"),
    )
    add(
        "mul_apply",
        "_mul_apply",
        "乘法反向：grad_output 乘以 saved 的另一个操作数",
        apply_c,
        apply_c.function("_mul_apply"),
    )
    add(
        "accum_apply",
        "_accum_apply",
        "叶子梯度累加：把 grad_output 加到 target 的 grad 缓冲",
        apply_c,
        apply_c.function("_accum_apply"),
    )
    add(
        "apply_header",
        "反向接口声明",
        "_accum_apply / _add_apply / _mul_apply 的统一签名",
        apply_h,
        apply_h.region("void _accum_apply"),
        note="反向节点只接收 grad_outputs、元素数量与 grad_inputs 指针数组。",
    )
    add(
        "ops_header",
        "算子声明",
        "当前公开的三个 C 算子：_add、_mul、_manual",
        ops_h,
        ops_h.region("Tensor *_add"),
    )
    add(
        "py_ctensor_struct",
        "_cTensor Python 包装",
        "PyObject 头 + Tensor *t，Python 对象与 C 张量的桥",
        binding_c,
        binding_c.struct("_cTensor"),
        note="Python 层拿到的 Tensor 是 _cTensor 子类；真正的 C 对象在 self->t。",
    )
    add(
        "py_ctensor_new",
        "_new_cTensor",
        "解析嵌套列表、推导 shape、分配 C Tensor，并按需创建 AccumulateGrad",
        binding_c,
        binding_c.function("_new_cTensor"),
        note="requires_grad=True 时，叶子的 autograd_meta.grad_node 是 AccumulateGrad。",
    )
    add(
        "py_ctensor_dealloc",
        "_dealloc_cTensor",
        "先销毁 autograd_meta，再释放 C Tensor",
        binding_c,
        binding_c.function("_dealloc_cTensor"),
    )
    add(
        "py_ctensor_type",
        "_cTensorType / PyInit__cBasic",
        "注册 _cTensor 类型，只导出构造、索引与析构",
        binding_c,
        binding_c.region("static PyTypeObject _cTensorType"),
        status="partial",
        note="模块初始化只挂载 _cTensor；_add/_mul 等内核尚未注册成 Python 函数。",
    )
    add(
        "py_tensor_wrapper",
        "Python Tensor 子类",
        "校验 dtype 后调用 _cTensor 构造器",
        tensor_py,
        tensor_py.region("class Tensor"),
        status="implemented",
        note="该层目前没有 add/mul 等运算方法，只包装构造与索引。",
    )

    planned = [
        (
            "matmul_forward",
            "MatMul 前向",
            "内置 FlowMatrix 快照没有 matmul 的 C 定义。",
        ),
        (
            "matmul_apply",
            "MatMul 反向",
            "内置 FlowMatrix 快照没有 matmul 的反向实现。",
        ),
        (
            "relu_forward",
            "ReLU 前向",
            "内置 FlowMatrix 快照没有 ReLU 的 C 定义。",
        ),
        (
            "relu_apply",
            "ReLU 反向",
            "内置 FlowMatrix 快照没有 ReLU 的反向实现。",
        ),
        (
            "mse_forward",
            "MSE Loss 前向",
            "内置 FlowMatrix 快照没有损失函数的 C 定义。",
        ),
        (
            "mse_apply",
            "MSE Loss 反向",
            "内置 FlowMatrix 快照没有损失函数的反向实现。",
        ),
        (
            "backward_engine",
            "反向引擎",
            "struct.md 中规划了 backward_engine.h，但内置 FlowMatrix 快照没有对应源文件。",
        ),
        (
            "linear_layer",
            "nn.Linear",
            "nn/module.h、nn/linear.h 目前只存在于设计文档，没有实现。",
        ),
        (
            "sgd_step",
            "SGD 优化器",
            "optim/sgd.h 目前只存在于设计文档，没有实现。",
        ),
        (
            "python_ops_binding",
            "Python 算子绑定",
            "Python 绑定尚未导出 _add/_mul；目标图里的算子还不能从 Python 直接调用。",
        ),
    ]
    for key, title, note in planned:
        add(key, title, note, None, None, status="planned", note=note)

    return snippets


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--root",
        default=os.environ.get("FLOWMATRIX_ROOT", str(Path.home() / "FlowMatrix")),
        help="FlowMatrix working copy (read-only)",
    )
    parser.add_argument("--output", default=str(OUTPUT))
    args = parser.parse_args()

    root = Path(args.root).expanduser().resolve()
    if not (root / "Include" / "flowmatrix" / "core" / "tensor.h").exists():
        raise SystemExit(f"Not a FlowMatrix checkout: {root}")

    snippets = build_snippets(root)
    payload = {
        "generatedAt": date.today().isoformat(),
        "sourceRoot": "FlowMatrix",
        "license": "Apache-2.0",
        "snippets": snippets,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    output.write_text(
        "/* Generated by scripts/generate_flowmatrix_code.py. Do not edit. */\n"
        f"window.FLOWMATRIX_CODE = {body};\n",
        encoding="utf-8",
    )
    implemented = sum(1 for item in snippets.values() if item["code"])
    print(
        f"wrote {output} · {len(snippets)} snippets · {implemented} with source"
    )


if __name__ == "__main__":
    main()
