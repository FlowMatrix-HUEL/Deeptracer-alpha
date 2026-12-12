"""Python-like 缩进源码 -> OSLab IR 翻译器。

【408考点】用户程序通过访管指令（SYSCALL）请求内核服务；
本翻译器只支持教学用极简语法，不是完整 Python 解释器：
- # 单行注释
- 赋值 r0 = 10 / r0 = r1 + 5
- 比较表达式
- if / while 缩进块
- 内置函数：sleep()、write()、getpid()、acquire()、release()
不支持类、导入、复杂数据结构、高阶函数。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .model import Instruction

REG_NAMES = {"r0": 0, "r1": 1, "r2": 2, "r3": 3}
BUILTINS = {"sleep", "write", "getpid", "acquire", "release"}
COMPARE_OPS = {"<", "<=", ">", ">=", "==", "!="}
ARITH_OPS = {"+", "-", "*", "/"}

_ASSIGN_RE = re.compile(r"^(r[0-3])\s*=\s*(.+)$")
_CALL_RE = re.compile(r"^([A-Za-z_]\w*)\s*\((.*)\)\s*$")
_NUMBER_RE = re.compile(r"\d+")
_IDENT_RE = re.compile(r"[A-Za-z_]\w*")


class TranslateError(Exception):
    """翻译错误：带源码行号，前端直接展示。"""

    def __init__(self, message: str, line: int = 0):
        self.message = message
        self.line = line
        super().__init__(f"第 {line} 行：{message}" if line else message)


# ---------------------------------------------------------------------------
# 表达式 AST
# ---------------------------------------------------------------------------

Expr = tuple[Any, ...]  # ("const", n) / ("reg", i) / ("bin", op, l, r) / ("neg", e)


@dataclass
class Condition:
    left: Expr
    op: str
    right: Expr
    line: int


@dataclass
class Assign:
    reg: int
    expr: Expr
    line: int


@dataclass
class Call:
    name: str
    args: list[Expr]
    line: int


@dataclass
class If:
    cond: Condition
    body: list[Any]
    orelse: list[Any]
    line: int


@dataclass
class While:
    cond: Condition
    body: list[Any]
    line: int


@dataclass
class Nop:
    line: int


@dataclass
class _Line:
    number: int
    indent: int
    code: str


# ---------------------------------------------------------------------------
# 词法 / 表达式解析
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"\s*(\d+|[A-Za-z_]\w*|==|!=|<=|>=|[<>+\-*/()])")


def _tokenize(text: str, line: int) -> list[str]:
    tokens: list[str] = []
    pos = 0
    while pos < len(text):
        match = _TOKEN_RE.match(text, pos)
        if not match:
            bad = text[pos:].strip()
            raise TranslateError(f"无法识别的符号：{bad[:12]}", line)
        tokens.append(match.group(1))
        pos = match.end()
    return tokens


class _ExprParser:
    def __init__(self, tokens: list[str], line: int):
        self.tokens = tokens
        self.pos = 0
        self.line = line

    def peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self) -> str:
        token = self.peek()
        if token is None:
            raise TranslateError("表达式不完整", self.line)
        self.pos += 1
        return token

    def parse(self) -> Expr:
        expr = self.comparison()
        if self.peek() is not None:
            raise TranslateError(f"表达式中存在多余内容：{self.peek()}", self.line)
        return expr

    def comparison(self) -> Expr:
        left = self.additive()
        token = self.peek()
        if token in COMPARE_OPS:
            self.take()
            right = self.additive()
            return ("bin", token, left, right)
        return left

    def additive(self) -> Expr:
        left = self.term()
        while self.peek() in {"+", "-"}:
            op = self.take()
            right = self.term()
            left = ("bin", op, left, right)
        return left

    def term(self) -> Expr:
        left = self.unary()
        while self.peek() in {"*", "/"}:
            op = self.take()
            right = self.unary()
            left = ("bin", op, left, right)
        return left

    def unary(self) -> Expr:
        if self.peek() == "-":
            self.take()
            return ("neg", self.unary())
        return self.primary()

    def primary(self) -> Expr:
        token = self.take()
        if token == "(":
            expr = self.comparison()
            if self.take() != ")":
                raise TranslateError("括号不匹配", self.line)
            return expr
        if _NUMBER_RE.fullmatch(token):
            return ("const", int(token))
        if token in REG_NAMES:
            return ("reg", REG_NAMES[token])
        if _IDENT_RE.fullmatch(token):
            raise TranslateError(
                f"未定义标识符 {token}（表达式中只允许 r0~r3 和常量）", self.line
            )
        raise TranslateError(f"非法表达式符号：{token}", self.line)


def _parse_expr(text: str, line: int) -> Expr:
    return _ExprParser(_tokenize(text, line), line).parse()


def _split_args(text: str, line: int) -> list[str]:
    """按逗号切分函数实参；本语法不支持嵌套函数，只做括号深度保护。"""
    text = text.strip()
    if not text:
        return []
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for char in text:
        if char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        current.append(char)
    parts.append("".join(current).strip())
    if any(not part for part in parts):
        raise TranslateError("函数实参不能为空", line)
    return parts


# ---------------------------------------------------------------------------
# 缩进块语法分析
# ---------------------------------------------------------------------------


def _strip_comment(raw: str) -> str:
    """去掉 # 注释；本语法没有字符串，直接按 # 截断。"""
    return raw.split("#", 1)[0].rstrip()


def _preprocess(source: str) -> list[_Line]:
    lines: list[_Line] = []
    for number, raw in enumerate(source.splitlines(), start=1):
        leading = raw[: len(raw) - len(raw.lstrip())]
        if "\t" in leading:
            raise TranslateError("缩进错误：请使用空格缩进，不要使用 Tab", number)
        code = _strip_comment(raw)
        if not code.strip():
            continue
        indent = len(code) - len(code.lstrip(" "))
        lines.append(_Line(number, indent, code.strip()))
    return lines


class _BlockParser:
    def __init__(self, lines: list[_Line]):
        self.lines = lines

    def parse(self) -> list[Any]:
        if not self.lines:
            raise TranslateError("源码为空：请先编写程序再翻译")
        if self.lines[0].indent != 0:
            raise TranslateError("缩进错误：顶层语句不能缩进", self.lines[0].number)
        nodes, index = self.block(0, 0)
        if index < len(self.lines):
            line = self.lines[index]
            raise TranslateError(f"缩进错误：无法对齐的缩进（{line.indent} 个空格）", line.number)
        return nodes

    def block(self, index: int, indent: int) -> tuple[list[Any], int]:
        nodes: list[Any] = []
        while index < len(self.lines):
            line = self.lines[index]
            if line.indent < indent:
                break
            if line.indent > indent:
                raise TranslateError(
                    f"缩进错误：意外的缩进（{line.indent} 个空格）", line.number
                )
            node, index = self.statement(index)
            nodes.append(node)
        return nodes, index

    def _require_block(self, index: int, parent_indent: int, keyword: str) -> tuple[list[Any], int]:
        if index >= len(self.lines) or self.lines[index].indent <= parent_indent:
            raise TranslateError(
                f"缩进错误：{keyword} 后必须跟一个缩进代码块",
                self.lines[index - 1].number if index else 0,
            )
        body_indent = self.lines[index].indent
        return self.block(index, body_indent)

    def statement(self, index: int) -> tuple[Any, int]:
        line = self.lines[index]
        code = line.code

        if code.startswith("if "):
            if not code.endswith(":"):
                raise TranslateError("if 语句缺少冒号", line.number)
            cond = self._parse_condition(code[3:-1].strip(), line.number)
            body, index = self._require_block(index + 1, line.indent, "if")
            orelse: list[Any] = []
            if index < len(self.lines):
                nxt = self.lines[index]
                if nxt.indent == line.indent and nxt.code == "else:":
                    orelse, index = self._require_block(index + 1, line.indent, "else")
            return If(cond, body, orelse, line.number), index

        if code.startswith("while "):
            if not code.endswith(":"):
                raise TranslateError("while 语句缺少冒号", line.number)
            cond = self._parse_condition(code[6:-1].strip(), line.number)
            body, index = self._require_block(index + 1, line.indent, "while")
            return While(cond, body, line.number), index

        if code.startswith("elif "):
            raise TranslateError("暂不支持 elif，请使用嵌套 if", line.number)
        if code == "else:":
            raise TranslateError("else 没有对应的 if", line.number)
        if code == "pass":
            return Nop(line.number), index + 1
        if re.match(r"^(def|class|import|from|for|with|try|lambda)\b", code):
            raise TranslateError("不支持该 Python 语法（仅支持赋值、if、while、函数调用）", line.number)

        match = _ASSIGN_RE.match(code)
        if match:
            expr_text = match.group(2).strip()
            if not expr_text:
                raise TranslateError("赋值语句缺少右值", line.number)
            if _CALL_RE.match(expr_text):
                raise TranslateError("函数调用不能出现在赋值表达式中", line.number)
            return (
                Assign(REG_NAMES[match.group(1)], _parse_expr(expr_text, line.number), line.number),
                index + 1,
            )

        if "=" in code:
            left = code.split("=", 1)[0].strip()
            if _IDENT_RE.fullmatch(left):
                raise TranslateError(
                    f"未定义标识符 {left}（赋值目标只能是 r0、r1、r2、r3）", line.number
                )
            raise TranslateError(f"语法错误：{code}", line.number)

        match = _CALL_RE.match(code)
        if match:
            name = match.group(1)
            if name not in BUILTINS:
                raise TranslateError(f"不支持函数 {name}，可用：{', '.join(sorted(BUILTINS))}", line.number)
            args = [_parse_expr(part, line.number) for part in _split_args(match.group(2), line.number)]
            self._validate_call(name, args, line.number)
            return Call(name, args, line.number), index + 1

        raise TranslateError(f"语法错误：无法识别的语句 “{code}”", line.number)

    @staticmethod
    def _parse_condition(text: str, line: int) -> Condition:
        if not text:
            raise TranslateError("if/while 缺少条件表达式", line)
        expr = _parse_expr(text, line)
        if not (isinstance(expr, tuple) and expr[0] == "bin" and expr[1] in COMPARE_OPS):
            raise TranslateError("if/while 需要比较表达式，例如 r0 < 5", line)
        _, op, left, right = expr
        return Condition(left, op, right, line)

    @staticmethod
    def _validate_call(name: str, args: list[Expr], line: int) -> None:
        expected = {"sleep": (0, 1), "write": (1, 1), "getpid": (0, 0), "acquire": (1, 1), "release": (1, 1)}
        low, high = expected[name]
        if not (low <= len(args) <= high):
            arity = "0 或 1" if (low, high) == (0, 1) else str(low)
            raise TranslateError(f"{name}() 需要 {arity} 个参数，当前 {len(args)} 个", line)


# ---------------------------------------------------------------------------
# 代码生成
# ---------------------------------------------------------------------------


class _Compiler:
    def __init__(self):
        self.instrs: list[Instruction] = []
        self.line = 0

    # ---- 工具 ----
    def emit(self, op: str, args: list[Any], line: int) -> int:
        self.instrs.append(Instruction(op, args, line))
        return len(self.instrs) - 1

    @staticmethod
    def _operand(expr: Expr) -> tuple[str, int] | None:
        """简单操作数：常量或寄存器；复杂表达式返回 None。"""
        if expr[0] == "const":
            return ("const", int(expr[1]))
        if expr[0] == "reg":
            return ("reg", int(expr[1]))
        return None

    @staticmethod
    def _fold(expr: Expr) -> int | None:
        if expr[0] == "const":
            return int(expr[1])
        if expr[0] == "neg":
            value = _Compiler._fold(expr[1])
            return -value if value is not None else None
        if expr[0] == "bin":
            _, op, left, right = expr
            lv, rv = _Compiler._fold(left), _Compiler._fold(right)
            if lv is None or rv is None:
                return None
            if op == "+":
                return lv + rv
            if op == "-":
                return lv - rv
            if op == "*":
                return lv * rv
            if op == "/":
                if rv == 0:
                    raise TranslateError("除数不能为 0", 0)
                return int(lv / rv)
        return None

    @staticmethod
    def _scratch(avoid: set[int]) -> int:
        for reg in range(4):
            if reg not in avoid:
                return reg
        raise TranslateError("寄存器不足：表达式过于复杂", 0)

    # ---- 表达式 -> 目标寄存器 ----
    def compile_expr(self, expr: Expr, dest: int, line: int) -> None:
        kind = expr[0]
        if kind == "const":
            self.emit("MOV", [dest, int(expr[1])], line)
            return
        if kind == "reg":
            src = int(expr[1])
            if src != dest:
                self.emit("MOV", [dest, ("reg", src)], line)
            return
        if kind == "neg":
            value = self._fold(expr)
            if value is not None:
                self.emit("MOV", [dest, value], line)
                return
            operand = self._operand(expr[1])
            if operand is None:
                raise TranslateError("表达式过于复杂（仅支持单层二元运算）", line)
            if operand[0] == "const":
                self.emit("MOV", [dest, -operand[1]], line)
                return
            if operand[1] == dest:
                scratch = self._scratch({dest})
                self.emit("MOV", [scratch, 0], line)
                self.emit("SUB", [scratch, ("reg", dest)], line)
                self.emit("MOV", [dest, ("reg", scratch)], line)
            else:
                self.emit("MOV", [dest, 0], line)
                self.emit("SUB", [dest, ("reg", operand[1])], line)
            return
        if kind != "bin":
            raise TranslateError("非法表达式", line)

        _, op, left, right = expr
        if op in COMPARE_OPS:
            raise TranslateError("比较表达式只能用在 if/while 条件中", line)
        folded = self._fold(expr)
        if folded is not None:
            self.emit("MOV", [dest, folded], line)
            return

        left_op = self._operand(left)
        right_op = self._operand(right)
        if left_op is None or right_op is None:
            raise TranslateError("表达式过于复杂（仅支持单层二元运算）", line)

        # 目标寄存器可能同时是右操作数：需要临时寄存器保护。
        need_scratch = (
            right_op[0] == "reg" and right_op[1] == dest and left_op[0] == "reg" and left_op[1] != dest
        )
        work = dest
        if need_scratch:
            avoid = {dest}
            if left_op[0] == "reg":
                avoid.add(left_op[1])
            if right_op[0] == "reg":
                avoid.add(right_op[1])
            work = self._scratch(avoid)

        # 左操作数装入 work
        if left_op[0] == "const":
            self.emit("MOV", [work, left_op[1]], line)
        elif left_op[1] != work:
            self.emit("MOV", [work, ("reg", left_op[1])], line)

        # 右操作数直接编码进指令
        right_arg: Any = right_op[1] if right_op[0] == "const" else ("reg", right_op[1])
        ir_op = {"+": "ADD", "-": "SUB", "*": "MUL", "/": "DIV"}[op]
        self.emit(ir_op, [work, right_arg], line)

        if work != dest:
            self.emit("MOV", [dest, ("reg", work)], line)

    # ---- 条件 -> 跳转 ----
    @staticmethod
    def _invert(op: str) -> str:
        return {
            "<": "JGE",
            "<=": "JG",
            ">": "JLE",
            ">=": "JL",
            "==": "JNE",
            "!=": "JE",
        }[op]

    def compile_cond_jump(self, cond: Condition, target_placeholder: int, jump_if_false: bool) -> int:
        """生成 CMP + 条件跳转；返回需要回填目标的分支指令下标。"""
        left = cond.left
        right = cond.right
        left_op = self._operand(left)
        right_op = self._operand(right)
        if left_op is None or right_op is None:
            folded_left = self._fold(left)
            folded_right = self._fold(right)
            left_op = ("const", folded_left) if folded_left is not None else None
            right_op = ("const", folded_right) if folded_right is not None else None
        if left_op is None or right_op is None:
            raise TranslateError("比较表达式过于复杂（仅支持寄存器或常量比较）", cond.line)

        self.emit(
            "CMP",
            [
                left_op[1] if left_op[0] == "const" else ("reg", left_op[1]),
                right_op[1] if right_op[0] == "const" else ("reg", right_op[1]),
            ],
            cond.line,
        )
        branch = {
            "<": "JL",
            "<=": "JLE",
            ">": "JG",
            ">=": "JGE",
            "==": "JE",
            "!=": "JNE",
        }[cond.op]
        if jump_if_false:
            branch = self._invert(cond.op)
        return self.emit(branch, [target_placeholder], cond.line)

    # ---- 语句 ----
    def compile_nodes(self, nodes: list[Any]) -> None:
        for node in nodes:
            if isinstance(node, Assign):
                self.compile_expr(node.expr, node.reg, node.line)
            elif isinstance(node, Call):
                self.compile_call(node)
            elif isinstance(node, If):
                self.compile_if(node)
            elif isinstance(node, While):
                self.compile_while(node)
            elif isinstance(node, Nop):
                self.emit("NOP", [], node.line)

    def compile_call(self, node: Call) -> None:
        name = node.name
        if name == "getpid":
            self.emit("SYSCALL", ["getpid"], node.line)
            return
        if name == "sleep" and not node.args:
            self.emit("MOV", [0, -1], node.line)
            self.emit("SYSCALL", ["sleep"], node.line)
            return
        # 其余调用的第一个实参放入 r0
        self.compile_expr(node.args[0], 0, node.line)
        if name == "write":
            self.emit("SYSCALL", ["write"], node.line)
        elif name == "sleep":
            self.emit("SYSCALL", ["sleep"], node.line)
        elif name == "acquire":
            self.emit("SYSCALL", ["acquire"], node.line)
        elif name == "release":
            self.emit("SYSCALL", ["release"], node.line)
        else:  # pragma: no cover - parser already validates
            raise TranslateError(f"不支持函数 {name}", node.line)

    def compile_if(self, node: If) -> None:
        jump_false = self.compile_cond_jump(node.cond, -1, jump_if_false=True)
        self.compile_nodes(node.body)
        if node.orelse:
            jump_end = self.emit("JMP", [-1], node.line)
            self.instrs[jump_false].args[0] = len(self.instrs)
            self.compile_nodes(node.orelse)
            self.instrs[jump_end].args[0] = len(self.instrs)
        else:
            self.instrs[jump_false].args[0] = len(self.instrs)

    def compile_while(self, node: While) -> None:
        start = len(self.instrs)
        jump_false = self.compile_cond_jump(node.cond, -1, jump_if_false=True)
        self.compile_nodes(node.body)
        self.emit("JMP", [start], node.line)
        self.instrs[jump_false].args[0] = len(self.instrs)


def translate(source: str) -> list[Instruction]:
    """把源码翻译为 IR；失败抛出 TranslateError（带行号）。"""
    lines = _preprocess(source)
    nodes = _BlockParser(lines).parse()
    compiler = _Compiler()
    compiler.compile_nodes(nodes)
    compiler.emit("HALT", [], lines[-1].number if lines else 0)
    return compiler.instrs
