// OSLab 工作台交互：VS Code 式布局、终端内 Vim 编辑器、按需检查器。

import {
  checkSource,
  compareExperiments,
  fetchExamples,
  fetchState,
  sendCommand,
  submitSource,
} from "./api.js";
import { renderCompare, renderState, esc } from "./render.js";
import type { UiState } from "./render.js";
import type { CommandResult, Example, Process, State } from "./types.js";

function $<T extends HTMLElement>(id: string): T {
  const el = document.getElementById(id);
  if (!el) throw new Error(`missing element #${id}`);
  return el as T;
}

const TEMPLATE = `# 在这里编写 Python-like 源码
# :w 提交为新进程，:wq 提交并退出，:q 退出
r0 = 0
while r0 < 4:
    write(r0)
    r0 = r0 + 1
`;

interface PartnerTarget {
  line?: number | null;
  stepIndex?: number | null;
  code?: string;
  [key: string]: unknown;
}

interface PartnerAction {
  kind?: string;
  target?: PartnerTarget;
  code?: string;
  label?: string;
  [key: string]: unknown;
}

interface PartnerConsoleOptions {
  workbench: string;
  getContext: () => Record<string, unknown>;
  onHighlight?: (target: PartnerTarget | undefined) => void;
  onJump?: (target: PartnerTarget | undefined) => void;
  onInsert?: (proposal: PartnerAction) => boolean | void | Promise<boolean | void>;
  onRun?: (action: PartnerAction) => unknown;
  onClose?: () => void;
}

interface PartnerConsoleHandle {
  element: HTMLElement;
  focus: () => void;
  setMode?: (mode: string) => void;
  getMode?: () => string;
}

declare global {
  interface Window {
    createPartnerConsole?: (
      mount: HTMLElement,
      options: PartnerConsoleOptions,
    ) => PartnerConsoleHandle;
  }
}

type EditorMode = "normal" | "insert" | "command";

interface EditorState {
  name: string;
  lines: string[];
  row: number;
  col: number;
  mode: EditorMode;
  command: string;
  pending: string;
  dirty: boolean;
  status: string;
  statusKind: "info" | "ok" | "error";
  undo: { lines: string[]; row: number; col: number }[];
  saving: boolean;
  submittedSource: string | null;
}

let current: State | null = null;
let examples: Example[] = [];
let editor: EditorState | null = null;
let partnerConsole: PartnerConsoleHandle | null = null;
let pumpRunning = false;
let pumpToken = 0;
let refreshing = false;
let shellStarted = false;
let toastTimer: number | undefined;
const commandHistory: string[] = [];
let historyIndex = -1;

function loadBottomHeight(): number {
  const fallback = window.matchMedia("(max-width: 1000px)").matches
    ? Math.round(window.innerHeight * 0.42)
    : 280;
  try {
    const raw = Number(window.localStorage.getItem("oslab.bottomHeight"));
    if (Number.isFinite(raw) && raw >= 140) return raw;
  } catch {
    /* ignore */
  }
  return fallback;
}

let bottomHeight = loadBottomHeight();

function applyBottomHeight(height: number, save = true): void {
  const max = Math.max(240, Math.round(window.innerHeight * 0.78));
  bottomHeight = Math.max(140, Math.min(max, Math.round(height)));
  $("app").style.setProperty("--os-bottom-h", `${bottomHeight}px`);
  if (save) {
    try {
      window.localStorage.setItem("oslab.bottomHeight", String(bottomHeight));
    } catch {
      /* ignore */
    }
  }
}

const ui: UiState = {
  centerTab: "overview",
  bottomTab: "terminal",
  inspectorMode: "none",
  inspectorPid: null,
  memPid: null,
  logFilter: "all",
  expanded: new Set<string>(["/home"]),
  selectedPath: null,
};

// ---------------------------------------------------------------------------
// 布局折叠
interface LayoutPrefs {
  leftHidden: boolean;
  rightHidden: boolean;
  bottomHidden: boolean;
}

function loadLayout(): LayoutPrefs {
  const small = window.matchMedia("(max-width: 1000px)").matches;
  const fallback: LayoutPrefs = {
    leftHidden: small,
    rightHidden: small,
    bottomHidden: false,
  };
  try {
    const raw = window.localStorage.getItem("oslab.layout");
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<LayoutPrefs>;
    return {
      leftHidden: typeof parsed.leftHidden === "boolean" ? parsed.leftHidden : fallback.leftHidden,
      rightHidden: typeof parsed.rightHidden === "boolean" ? parsed.rightHidden : fallback.rightHidden,
      bottomHidden:
        typeof parsed.bottomHidden === "boolean" ? parsed.bottomHidden : fallback.bottomHidden,
    };
  } catch {
    return fallback;
  }
}

let layout = loadLayout();

function applyLayout(save = true): void {
  const app = $("app");
  app.classList.toggle("is-left-hidden", layout.leftHidden);
  app.classList.toggle("is-right-hidden", layout.rightHidden);
  app.classList.toggle("is-bottom-hidden", layout.bottomHidden);
  const left = $<HTMLButtonElement>("leftToggle");
  const right = $<HTMLButtonElement>("rightToggle");
  const bottom = $<HTMLButtonElement>("bottomToggle");
  left.classList.toggle("is-active", !layout.leftHidden);
  right.classList.toggle("is-active", !layout.rightHidden);
  bottom.classList.toggle("is-active", !layout.bottomHidden);
  left.setAttribute("aria-pressed", String(!layout.leftHidden));
  right.setAttribute("aria-pressed", String(!layout.rightHidden));
  bottom.setAttribute("aria-pressed", String(!layout.bottomHidden));
  if (save) {
    try {
      window.localStorage.setItem("oslab.layout", JSON.stringify(layout));
    } catch {
      /* localStorage 可能不可用 */
    }
  }
}

function revealRight(): void {
  if (layout.rightHidden) {
    layout.rightHidden = false;
    applyLayout();
  }
}

function revealBottom(): void {
  if (layout.bottomHidden) {
    layout.bottomHidden = false;
    applyLayout();
  }
}

// ---------------------------------------------------------------------------
function toast(message: string, kind: "info" | "error" = "info"): void {
  let el = document.getElementById("osToast");
  if (!el) {
    el = document.createElement("div");
    el.id = "osToast";
    el.className = "os-toast";
    document.body.appendChild(el);
  }
  el.textContent = message;
  el.className = `os-toast os-toast--${kind} is-visible`;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => el?.classList.remove("is-visible"), 2800);
}

function appendShell(text: string, cls = ""): void {
  const out = $("shellOutput");
  if (!shellStarted) {
    out.textContent = "";
    shellStarted = true;
  }
  const span = document.createElement("span");
  if (cls) span.className = cls;
  span.textContent = text;
  out.appendChild(span);
  const scroll = $("termScroll");
  scroll.scrollTop = scroll.scrollHeight;
}

function welcome(): void {
  appendShell(
    "终端 · 输入 help 查看命令\n" +
      "deeptracer       在终端中打开思辨伙伴（Shift+Tab 切换模式 · /exit 退出）\n" +
      "vim [名字]      在终端内编辑源码（普通/插入/命令模式）\n" +
      "example 1       载入单进程样例（1 调度 / 2 缺页 / 2b 置换 / 3 死锁 A / 3b 死锁 B / 4 IO / 5 权限）\n" +
      "scenario sched  一键创建 3 个进程的调度场景；resource 资源阻塞；deadlock/banker/io\n" +
      "spawn 1 2       把你写的 P1 再复制 2 份，构造多进程竞争\n",
    "is-cmd",
  );
}

// ---------------------------------------------------------------------------
async function refresh(): Promise<void> {
  if (refreshing) return;
  refreshing = true;
  try {
    current = await fetchState();
    renderState(current, ui);
  } catch (error) {
    toast(`状态拉取失败：${(error as Error).message}`, "error");
  } finally {
    refreshing = false;
  }
}

function renderEditor(): void {
  const container = $("editor");
  const term = $("termView");
  if (!editor) {
    container.hidden = true;
    term.classList.remove("is-editing");
    syncBottomMeta();
    return;
  }
  container.hidden = false;
  term.classList.add("is-editing");
  syncBottomMeta();
  const ed = editor;
  $("editorName").textContent = ed.name || "untitled";
  const modeLabel = ed.mode === "insert" ? "插入" : ed.mode === "command" ? "命令" : "普通";
  const modeEl = $("editorMode");
  modeEl.textContent = modeLabel;
  modeEl.className =
    "os-editor__mode" +
    (ed.mode === "insert" ? " is-insert" : ed.mode === "command" ? " is-command" : "");
  $("editorPos").textContent = `${ed.row + 1},${ed.col + 1}`;

  const lines = ed.lines.map((line, index) => {
    const isCurrent = index === ed.row;
    let text: string;
    if (isCurrent) {
      const col = Math.min(ed.col, line.length);
      const before = esc(line.slice(0, col));
      const at = line.slice(col, col + 1);
      const after = esc(line.slice(col + 1));
      const cursor = `<span class="vim-cursor">${at ? esc(at) : " "}</span>`;
      text = before + cursor + after;
    } else {
      text = esc(line) || " ";
    }
    return `<div class="vim-line ${isCurrent ? "is-current" : ""}"><span class="vim-gutter">${
      index + 1
    }</span><span class="vim-text">${text}</span></div>`;
  });
  const linesEl = $("editorLines");
  linesEl.innerHTML = lines.join("") || `<div class="vim-line is-current"><span class="vim-gutter">1</span><span class="vim-text"><span class="vim-cursor"> </span></span></div>`;

  const statusEl = $("editorStatus");
  if (ed.mode === "command") {
    statusEl.textContent = `:${ed.command}`;
    statusEl.className = "os-editor__status is-command";
  } else {
    statusEl.textContent =
      ed.status ||
      "i 插入 · Esc 普通 · :w 提交进程 · :wq 提交并退出 · :q 退出 · :e 1 载入样例";
    statusEl.className = `os-editor__status${
      ed.statusKind === "error" ? " is-error" : ed.statusKind === "ok" ? " is-ok" : ""
    }`;
  }
  const cursor = linesEl.querySelector<HTMLElement>(".vim-cursor");
  cursor?.scrollIntoView({ block: "nearest" });
}

function setEditorStatus(text: string, kind: EditorState["statusKind"] = "info"): void {
  if (!editor) return;
  editor.status = text;
  editor.statusKind = kind;
  renderEditor();
}

function openEditor(name: string, source = TEMPLATE): void {
  if (editor && editor.dirty) {
    if (!window.confirm("当前编辑器有未提交的修改，确定关闭并打开新的缓冲区？")) return;
  }
  editor = {
    name,
    lines: source.replace(/\n$/, "").split("\n"),
    row: 0,
    col: 0,
    mode: "normal",
    command: "",
    pending: "",
    dirty: false,
    status: "",
    statusKind: "info",
    undo: [],
    saving: false,
    submittedSource: null,
  };
  ui.bottomTab = "terminal";
  layout.bottomHidden = false;
  applyLayout();
  applyBottomHeight(Math.max(bottomHeight, 350));
  renderEditor();
  const container = $("editor");
  container.focus();
  const first = container.querySelector<HTMLElement>(".vim-line.is-current");
  first?.scrollIntoView({ block: "nearest" });
}

function closeEditor(): void {
  editor = null;
  renderEditor();
  if (ui.bottomTab === "terminal") {
    if (partnerIsOpen()) {
      partnerConsole?.focus();
    } else {
      const scroll = $("termScroll");
      scroll.scrollTop = scroll.scrollHeight;
      $<HTMLInputElement>("shellInput").focus();
    }
  }
  renderCurrent();
}

function renderCurrent(): void {
  if (current) renderState(current, ui);
}

// ---------------------------------------------------------------------------
// 思辨伙伴（终端 deeptracer 命令）
function activeProcess(): Process | null {
  if (!current) return null;
  const preferred = [ui.inspectorPid, current.selected_pid, current.running_pid].filter(
    (pid): pid is number => typeof pid === "number",
  );
  for (const pid of preferred) {
    const proc = current.processes.find((item) => item.pid === pid);
    if (proc) return proc;
  }
  const live = current.processes.find(
    (proc) => proc.state !== "terminated" && proc.state !== "zombie",
  );
  return live ?? current.processes[current.processes.length - 1] ?? null;
}

function processPcLine(proc: Process | null): number | null {
  if (!proc) return null;
  const instr = proc.instructions.find((item) => item.pc === proc.context.pc);
  return instr && instr.line > 0 ? instr.line : null;
}

function partnerSourceInfo(): { source: string; name: string; proc: Process | null } {
  const proc = activeProcess();
  if (editor) {
    return { source: editor.lines.join("\n"), name: editor.name || "untitled", proc };
  }
  if (proc?.source) {
    return { source: proc.source, name: proc.name, proc };
  }
  const last = current?.processes[current.processes.length - 1];
  if (last?.source) return { source: last.source, name: last.name, proc: last };
  const sample = examples[0];
  return { source: sample?.source ?? TEMPLATE, name: sample?.id ?? "untitled", proc };
}

function buildPartnerContext(): Record<string, unknown> {
  const { source, name, proc } = partnerSourceInfo();
  const state = current;
  const pcLine = processPcLine(proc);
  const cursor = editor
    ? { line: editor.row + 1, col: editor.col + 1, mode: editor.mode }
    : null;
  return {
    source,
    name,
    editorOpen: Boolean(editor),
    cursor,
    line: cursor?.line ?? pcLine ?? null,
    time: state?.time ?? 0,
    running_pid: state?.running_pid ?? null,
    selected_pid: state?.selected_pid ?? null,
    process: proc
      ? {
          pid: proc.pid,
          name: proc.name,
          state: proc.state,
          priority: proc.priority,
          quantum: proc.quantum,
          remaining_slice: proc.remaining_slice,
          pc: proc.context.pc,
          pc_line: pcLine,
          ir: proc.context.ir,
          regs: proc.context.regs,
          psw: proc.context.psw,
          blocked_reason: proc.blocked_reason,
          held: proc.held,
          waiting: proc.waiting,
          exit_code: proc.exit_code,
        }
      : null,
    processes: (state?.processes ?? []).slice(0, 12).map((item) => ({
      pid: item.pid,
      name: item.name,
      state: item.state,
      priority: item.priority,
      pc: item.context.pc,
      remaining_slice: item.remaining_slice,
      remaining: item.remaining,
    })),
    ready_queue: state?.ready_queue ?? [],
    blocked_queue: state?.blocked_queue ?? [],
    resource_wait: state?.resource_wait ?? [],
    config: state?.config ?? {},
    metrics: state
      ? {
          cpu_utilization: state.metrics.cpu_utilization,
          avg_turnaround: state.metrics.avg_turnaround,
          avg_weighted_turnaround: state.metrics.avg_weighted_turnaround,
          context_switches: state.metrics.context_switches,
          page_faults: state.metrics.page.faults,
        }
      : {},
    logs: (state?.logs ?? []).slice(-15).map((log) => ({
      time: log.time,
      type: log.type,
      message: log.message,
      pid: log.pid,
    })),
  };
}

function partnerTargetLine(target: PartnerTarget | undefined): number | null {
  if (!target || typeof target !== "object") return null;
  const line = Number(target.line);
  if (Number.isFinite(line) && line > 0) return Math.round(line);
  if (target.stepIndex !== null && target.stepIndex !== undefined) {
    const index = Number(target.stepIndex);
    if (Number.isFinite(index)) {
      const proc = activeProcess();
      const instr =
        proc?.instructions.find((item) => item.pc === index) ?? proc?.instructions[index];
      if (instr && instr.line > 0) return instr.line;
    }
  }
  return null;
}

function ensurePartnerEditor(): EditorState | null {
  if (editor) return editor;
  const info = partnerSourceInfo();
  openEditor(info.name || "untitled", info.source);
  return editor;
}

function revealPartnerTarget(target: PartnerTarget | undefined): void {
  const line = partnerTargetLine(target);
  if (line === null) {
    toast("思辨伙伴没有给出可跳转的行号", "info");
    return;
  }
  const ed = ensurePartnerEditor();
  if (!ed) return;
  ed.mode = "normal";
  ed.command = "";
  ed.pending = "";
  ed.row = Math.max(0, Math.min(ed.lines.length - 1, line - 1));
  ed.col = 0;
  revealBottom();
  setEditorStatus(`思辨伙伴：跳转到第 ${ed.row + 1} 行 · :q 返回思辨伙伴`, "ok");
  $("editorLines")
    .querySelector<HTMLElement>(".vim-line.is-current")
    ?.scrollIntoView({ block: "center" });
}

function insertPartnerCode(proposal: PartnerAction): boolean {
  const code = String(proposal?.code || "").replace(/\n$/, "");
  if (!code.trim()) return false;
  const ed = ensurePartnerEditor();
  if (!ed) return false;
  pushUndo();
  const incoming = code.split("\n");
  const requested = Number(proposal?.target?.line);
  const insertAt =
    Number.isFinite(requested) && requested > 0
      ? Math.min(ed.lines.length, Math.max(0, Math.round(requested) - 1))
      : ed.lines.length;
  ed.lines.splice(insertAt, 0, ...incoming);
  ed.dirty = true;
  ed.mode = "normal";
  ed.command = "";
  ed.pending = "";
  ed.row = Math.min(ed.lines.length - 1, insertAt);
  ed.col = 0;
  revealBottom();
  setEditorStatus(`已插入示范代码（第 ${insertAt + 1} 行）· :w 提交 · :q 返回思辨伙伴`, "ok");
  return true;
}

async function runPartnerVariant(action: PartnerAction): Promise<string> {
  const code = String(action?.target?.code || action?.code || "");
  if (!code.trim()) return "没有可验证的代码。";
  try {
    const result = await checkSource(code);
    return result.message || `翻译通过：${result.instructions} 条 IR 指令`;
  } catch (error) {
    return `翻译失败：${(error as Error).message}`;
  }
}

function partnerIsOpen(): boolean {
  const panel = document.getElementById("partnerInline");
  return Boolean(panel && !panel.hidden);
}

function syncBottomMeta(): void {
  const meta = document.getElementById("bottomMeta");
  if (!meta) return;
  if (partnerIsOpen()) {
    meta.textContent = editor
      ? "vim 编辑 · :w 提交 · :q 返回思辨伙伴"
      : "思辨伙伴 · Shift+Tab 切换模式 · /exit 退出";
    return;
  }
  if (current) {
    meta.textContent = `t=${current.time} · ${current.logs.length} 条事件 · vim 内 :w 提交`;
  } else {
    meta.textContent = "vim 内 :w 提交";
  }
}

function openPartner(): void {
  const panel = document.getElementById("partnerInline");
  const mount = document.getElementById("partnerConsoleMount");
  const term = document.getElementById("termView");
  if (!panel || !mount || !term) {
    appendShell("思辨伙伴组件未加载（缺少终端挂载点）\n", "is-err");
    return;
  }
  if (!partnerConsole) {
    if (typeof window.createPartnerConsole !== "function") {
      appendShell("思辨伙伴组件未加载（缺少 partner.js）\n", "is-err");
      return;
    }
    partnerConsole = window.createPartnerConsole(mount, {
      workbench: "oslab",
      getContext: buildPartnerContext,
      onHighlight: revealPartnerTarget,
      onJump: revealPartnerTarget,
      onInsert: insertPartnerCode,
      onRun: runPartnerVariant,
      onClose: () => closePartner(),
    });
  }
  if (editor) closeEditor();
  panel.hidden = false;
  term.classList.add("is-partner");
  ui.bottomTab = "terminal";
  layout.bottomHidden = false;
  applyLayout();
  applyBottomHeight(Math.max(bottomHeight, 340));
  renderCurrent();
  syncBottomMeta();
  partnerConsole.focus();
}

function closePartner(announce = true): void {
  const panel = document.getElementById("partnerInline");
  const term = document.getElementById("termView");
  if (!panel || panel.hidden) return;
  panel.hidden = true;
  term?.classList.remove("is-partner");
  syncBottomMeta();
  if (announce) {
    appendShell("已退出思辨伙伴，回到终端。\n", "is-ok");
  }
  if (announce && ui.bottomTab === "terminal") {
    if (editor) {
      $("editor").focus();
    } else {
      $<HTMLInputElement>("shellInput").focus();
      const scroll = $("termScroll");
      scroll.scrollTop = scroll.scrollHeight;
    }
  }
}

// ---------------------------------------------------------------------------
// Vim 操作
function pushUndo(): void {
  if (!editor) return;
  editor.undo.push({
    lines: [...editor.lines],
    row: editor.row,
    col: editor.col,
  });
  if (editor.undo.length > 80) editor.undo.shift();
}

function markDirty(): void {
  if (editor) editor.dirty = true;
}

function clampCursor(): void {
  if (!editor) return;
  editor.row = Math.max(0, Math.min(editor.row, editor.lines.length - 1));
  const line = editor.lines[editor.row] ?? "";
  if (editor.mode === "insert") {
    editor.col = Math.max(0, Math.min(editor.col, line.length));
  } else {
    editor.col = Math.max(0, Math.min(editor.col, Math.max(0, line.length - 1)));
  }
}

function insertText(text: string): void {
  if (!editor) return;
  pushUndo();
  const line = editor.lines[editor.row] ?? "";
  const col = Math.min(editor.col, line.length);
  editor.lines[editor.row] = line.slice(0, col) + text + line.slice(col);
  editor.col = col + text.length;
  markDirty();
}

function insertNewline(): void {
  if (!editor) return;
  pushUndo();
  const line = editor.lines[editor.row] ?? "";
  const col = Math.min(editor.col, line.length);
  editor.lines.splice(editor.row, 1, line.slice(0, col), line.slice(col));
  editor.row += 1;
  editor.col = 0;
  markDirty();
}

function backspace(): void {
  if (!editor) return;
  pushUndo();
  if (editor.col > 0) {
    const line = editor.lines[editor.row] ?? "";
    editor.lines[editor.row] = line.slice(0, editor.col - 1) + line.slice(editor.col);
    editor.col -= 1;
  } else if (editor.row > 0) {
    const prev = editor.lines[editor.row - 1] ?? "";
    const line = editor.lines[editor.row] ?? "";
    editor.lines.splice(editor.row - 1, 2, prev + line);
    editor.row -= 1;
    editor.col = prev.length;
  } else {
    editor.undo.pop();
    return;
  }
  markDirty();
}

function deleteAtCursor(): void {
  if (!editor) return;
  pushUndo();
  const line = editor.lines[editor.row] ?? "";
  if (editor.col < line.length) {
    editor.lines[editor.row] = line.slice(0, editor.col) + line.slice(editor.col + 1);
  } else if (editor.row < editor.lines.length - 1) {
    editor.lines.splice(editor.row, 2, line + (editor.lines[editor.row + 1] ?? ""));
  } else {
    editor.undo.pop();
    return;
  }
  markDirty();
}

function deleteLine(): void {
  if (!editor) return;
  pushUndo();
  if (editor.lines.length === 1) {
    editor.lines[0] = "";
    editor.col = 0;
  } else {
    editor.lines.splice(editor.row, 1);
    editor.row = Math.min(editor.row, editor.lines.length - 1);
    clampCursor();
  }
  markDirty();
}

function undo(): void {
  if (!editor) return;
  const last = editor.undo.pop();
  if (!last) {
    setEditorStatus("没有可撤销的操作");
    return;
  }
  editor.lines = last.lines;
  editor.row = last.row;
  editor.col = last.col;
  clampCursor();
  markDirty();
}

async function saveEditor(closeAfter: boolean): Promise<void> {
  if (!editor || editor.saving) return;
  const source = editor.lines.join("\n");
  if (!source.trim()) {
    setEditorStatus("源码为空，无法提交", "error");
    return;
  }
  if (!editor.dirty && editor.submittedSource === source) {
    if (closeAfter) {
      closeEditor();
    } else {
      setEditorStatus("内容未变化：上次提交已创建进程，修改后再 :w 可再建一份", "ok");
    }
    return;
  }
  editor.saving = true;
  const active = editor;
  setEditorStatus("提交中…");
  try {
    const result = await submitSource({ source, name: editor.name || undefined });
    if (editor !== active) return;
    editor.dirty = false;
    editor.submittedSource = source;
    setEditorStatus(result.message, "ok");
    toast(result.message, "info");
    ui.inspectorMode = "process";
    ui.inspectorPid = result.pid;
    revealRight();
    await refresh();
    if (closeAfter && editor === active) {
      const name = editor.name;
      window.setTimeout(() => {
        if (editor !== active) return;
        closeEditor();
        appendShell(`已提交 ${name || "源码"}，进程 P${result.pid}\n`, "is-ok");
      }, 250);
    }
  } catch (error) {
    if (editor === active) setEditorStatus((error as Error).message, "error");
  } finally {
    if (editor === active) {
      editor.saving = false;
      if (!closeAfter) renderEditor();
    }
  }
}

function executeEditorCommand(command: string): void {
  if (!editor) return;
  const trimmed = command.trim();
  if (!trimmed) {
    editor.mode = "normal";
    editor.command = "";
    renderEditor();
    return;
  }
  if (trimmed === "w") {
    editor.mode = "normal";
    void saveEditor(false);
    return;
  }
  if (trimmed === "wq" || trimmed === "x") {
    editor.mode = "normal";
    void saveEditor(true);
    return;
  }
  if (trimmed === "q") {
    if (editor.dirty) {
      editor.mode = "normal";
      setEditorStatus("有未提交修改：:q! 强制退出，或 :wq 提交并退出", "error");
      return;
    }
    closeEditor();
    return;
  }
  if (trimmed === "q!") {
    editor.dirty = false;
    closeEditor();
    return;
  }
  if (trimmed === "help") {
    editor.mode = "normal";
    setEditorStatus(
      "i 插入 · Esc 普通 · h/j/k/l 移动 · dd 删除行 · u 撤销 · :w 提交 · :wq 提交退出 · :e 编号 载入样例",
    );
    return;
  }
  const exampleMatch = /^e(?:dit)?\s+(\S+)$/.exec(trimmed);
  if (exampleMatch) {
    const example = resolveExample(exampleMatch[1]);
    if (!example) {
      editor.mode = "normal";
      setEditorStatus(`未找到样例 ${exampleMatch[1]}`, "error");
      return;
    }
    editor.name = example.id;
    editor.lines = example.source.replace(/\n$/, "").split("\n");
    editor.row = 0;
    editor.col = 0;
    editor.mode = "normal";
    editor.command = "";
    editor.dirty = false;
    editor.undo = [];
    editor.submittedSource = null;
    setEditorStatus(`已载入样例：${example.title}`, "ok");
    return;
  }
  editor.mode = "normal";
  setEditorStatus(`未知命令：:${trimmed}（可用 :w :wq :q :q! :e 1 :help）`, "error");
}

function handleEditorKey(event: KeyboardEvent): void {
  if (!editor) return;
  if (ui.bottomTab !== "terminal") return;
  const key = event.key;
  if (event.ctrlKey || event.metaKey) {
    if (key.toLowerCase() === "s") {
      event.preventDefault();
      void saveEditor(false);
    }
    return;
  }
  if (event.altKey) return;

  if (editor.mode === "insert") {
    if (key === "Escape") {
      event.preventDefault();
      editor.mode = "normal";
      clampCursor();
    } else if (key === "Enter") {
      event.preventDefault();
      insertNewline();
    } else if (key === "Backspace") {
      event.preventDefault();
      backspace();
    } else if (key === "Delete") {
      event.preventDefault();
      deleteAtCursor();
    } else if (key === "Tab") {
      event.preventDefault();
      insertText("    ");
    } else if (key === "ArrowLeft" || key === "ArrowRight") {
      event.preventDefault();
      editor.col = Math.max(0, Math.min(editor.col + (key === "ArrowLeft" ? -1 : 1), editor.lines[editor.row]?.length ?? 0));
    } else if (key === "ArrowUp" || key === "ArrowDown") {
      event.preventDefault();
      editor.row += key === "ArrowUp" ? -1 : 1;
      clampCursor();
    } else if (key === "Home") {
      event.preventDefault();
      editor.col = 0;
    } else if (key === "End") {
      event.preventDefault();
      editor.col = editor.lines[editor.row]?.length ?? 0;
    } else if (key.length === 1) {
      event.preventDefault();
      insertText(key);
    } else {
      return;
    }
    renderEditor();
    return;
  }

  if (editor.mode === "command") {
    if (key === "Escape") {
      event.preventDefault();
      editor.mode = "normal";
      editor.command = "";
    } else if (key === "Enter") {
      event.preventDefault();
      const command = editor.command;
      editor.command = "";
      executeEditorCommand(command);
      renderEditor();
      return;
    } else if (key === "Backspace") {
      event.preventDefault();
      editor.command = editor.command.slice(0, -1);
    } else if (key.length === 1) {
      event.preventDefault();
      editor.command += key;
    } else {
      return;
    }
    renderEditor();
    return;
  }

  // 普通模式
  if (key === ":") {
    event.preventDefault();
    editor.mode = "command";
    editor.command = "";
    editor.pending = "";
    renderEditor();
    return;
  }
  if (key === "Escape") {
    event.preventDefault();
    editor.pending = "";
    editor.status = "";
    renderEditor();
    return;
  }
  if (key === "i") {
    event.preventDefault();
    editor.mode = "insert";
    editor.pending = "";
    editor.status = "";
    renderEditor();
    return;
  }
  if (key === "I") {
    event.preventDefault();
    editor.col = 0;
    editor.mode = "insert";
    editor.status = "";
    renderEditor();
    return;
  }
  if (key === "a") {
    event.preventDefault();
    editor.col = Math.min((editor.lines[editor.row]?.length ?? 0), editor.col + 1);
    editor.mode = "insert";
    editor.status = "";
    renderEditor();
    return;
  }
  if (key === "A") {
    event.preventDefault();
    editor.col = editor.lines[editor.row]?.length ?? 0;
    editor.mode = "insert";
    editor.status = "";
    renderEditor();
    return;
  }
  if (key === "o") {
    event.preventDefault();
    pushUndo();
    editor.lines.splice(editor.row + 1, 0, "");
    editor.row += 1;
    editor.col = 0;
    editor.mode = "insert";
    markDirty();
    renderEditor();
    return;
  }
  if (key === "O") {
    event.preventDefault();
    pushUndo();
    editor.lines.splice(editor.row, 0, "");
    editor.col = 0;
    editor.mode = "insert";
    markDirty();
    renderEditor();
    return;
  }
  if (key === "h" || key === "ArrowLeft") {
    event.preventDefault();
    editor.col = Math.max(0, editor.col - 1);
    renderEditor();
    return;
  }
  if (key === "l" || key === "ArrowRight") {
    event.preventDefault();
    const max = Math.max(0, (editor.lines[editor.row]?.length ?? 0) - 1);
    editor.col = Math.min(max, editor.col + 1);
    renderEditor();
    return;
  }
  if (key === "j" || key === "ArrowDown") {
    event.preventDefault();
    editor.row = Math.min(editor.lines.length - 1, editor.row + 1);
    clampCursor();
    renderEditor();
    return;
  }
  if (key === "k" || key === "ArrowUp") {
    event.preventDefault();
    editor.row = Math.max(0, editor.row - 1);
    clampCursor();
    renderEditor();
    return;
  }
  if (key === "0" || key === "Home") {
    event.preventDefault();
    editor.col = 0;
    renderEditor();
    return;
  }
  if (key === "$" || key === "End") {
    event.preventDefault();
    editor.col = Math.max(0, (editor.lines[editor.row]?.length ?? 0) - 1);
    renderEditor();
    return;
  }
  if (key === "x") {
    event.preventDefault();
    deleteAtCursor();
    renderEditor();
    return;
  }
  if (key === "u") {
    event.preventDefault();
    undo();
    renderEditor();
    return;
  }
  if (key === "d") {
    event.preventDefault();
    if (editor.pending === "d") {
      editor.pending = "";
      deleteLine();
      renderEditor();
    } else {
      editor.pending = "d";
    }
    return;
  }
  if (key === "g") {
    event.preventDefault();
    if (editor.pending === "g") {
      editor.pending = "";
      editor.row = 0;
      editor.col = 0;
      renderEditor();
    } else {
      editor.pending = "g";
    }
    return;
  }
  if (key === "G") {
    event.preventDefault();
    editor.row = editor.lines.length - 1;
    clampCursor();
    renderEditor();
    return;
  }
  if (/^[1-9]$/.test(key)) {
    editor.pending = key;
    return;
  }
}

// ---------------------------------------------------------------------------
// Shell
async function runLine(line: string, echo = true): Promise<CommandResult | null> {
  if (!line.trim()) return null;
  if (echo) closePartner(false);
  if (echo) appendShell(`$ ${line}\n`, "is-cmd");
  try {
    const result = await sendCommand(line);
    if (echo) appendShell(`${result.message}\n`, result.ok ? "is-ok" : "is-err");
    await refresh();
    return result;
  } catch (error) {
    const message = (error as Error).message;
    if (echo) appendShell(`${message}\n`, "is-err");
    toast(message, "error");
    return null;
  }
}

function resolveExample(spec: string): Example | null {
  const aliases: Record<string, string> = {
    "1": "sched",
    "2": "paging",
    "2b": "pressure",
    "3": "deadlock-a",
    "3b": "deadlock-b",
    "4": "io",
    "5": "permission",
  };
  const normalized = spec.toLowerCase();
  if (aliases[normalized]) {
    const match = examples.find((item) => item.id === aliases[normalized]);
    if (match) return match;
  }
  const numeric = Number(spec);
  if (Number.isInteger(numeric) && numeric >= 1 && numeric <= examples.length) {
    return examples[numeric - 1] ?? null;
  }
  return examples.find((item) => item.id === spec) ?? null;
}

const PARTNER_MODE_ALIASES: Record<string, string> = {
  ask: "ask",
  "提问": "ask",
  "co-investigate": "co-investigate",
  co: "co-investigate",
  "共查": "co-investigate",
  challenge: "challenge",
  "反驳": "challenge",
  reflect: "reflect",
  "复述": "reflect",
};

function handleShellCommand(line: string): void {
  const trimmed = line.trim();
  if (!trimmed) return;
  const partnerMatch = /^deeptracer(?:\s+(.+))?$/i.exec(trimmed);
  if (partnerMatch) {
    appendShell(`$ ${trimmed}\n`, "is-cmd");
    openPartner();
    const modeArg = partnerMatch[1]?.trim();
    if (modeArg) {
      const mode = PARTNER_MODE_ALIASES[modeArg.toLowerCase()];
      if (mode) {
        partnerConsole?.setMode?.(mode);
      } else {
        toast(`未知模式：${modeArg}（提问 / 共查 / 反驳 / 复述）`, "error");
      }
    }
    return;
  }
  const vimMatch = /^(?:vim|edit)(?:\s+(\S+))?$/.exec(trimmed);
  if (vimMatch) {
    openEditor(vimMatch[1] ?? "");
    appendShell(`$ ${trimmed}\n打开 Vim 编辑器：普通模式按 i 插入，:w 提交进程，:q 退出\n`, "is-cmd");
    return;
  }
  const exampleMatch = /^(?:example|lab)\s+(\S+)$/.exec(trimmed);
  if (exampleMatch) {
    const example = resolveExample(exampleMatch[1]);
    if (!example) {
      appendShell(`未找到样例 ${exampleMatch[1]}\n`, "is-err");
      toast(`未找到样例 ${exampleMatch[1]}`, "error");
      return;
    }
    openEditor(example.id, example.source);
    setEditorStatus(`已载入样例：${example.title}`, "ok");
    appendShell(`$ ${trimmed}\n载入样例：${example.title}\n`, "is-cmd");
    return;
  }
  if (trimmed === "clear") {
    $("shellOutput").textContent = "";
    shellStarted = true;
    appendShell("终端已清空\n", "is-ok");
    return;
  }
  if (trimmed === "scenario" || trimmed.startsWith("scenario ")) {
    ui.centerTab = "overview";
    ui.inspectorMode = "none";
    ui.inspectorPid = null;
    ui.memPid = null;
  }
  void runLine(trimmed);
}

// ---------------------------------------------------------------------------
// 运行泵
function setPumpUi(running: boolean): void {
  const runBtn = $<HTMLButtonElement>("runBtn");
  runBtn.textContent = running ? "▶ 运行中…" : "▶ 运行";
  runBtn.classList.toggle("is-running", running);
}

async function pump(): Promise<void> {
  if (!pumpRunning) return;
  const token = pumpToken;
  try {
    const result = await sendCommand("run 4");
    if (token !== pumpToken) return;
    const info = result.result;
    if (info?.breakpoint) {
      stopPump();
      toast(`断点命中：P${info.breakpoint.pid} PC=${info.breakpoint.pc}，已暂停`, "info");
      await refresh();
      return;
    }
    if (info?.halted) {
      stopPump();
      toast("全部进程结束", "info");
      await refresh();
      return;
    }
    if (info?.stalled) {
      stopPump();
      toast("系统停滞：全部进程阻塞，可能是死锁；查看 RAG 或执行 deadlock resolve", "error");
      await refresh();
      return;
    }
    await refresh();
    if (pumpRunning) window.setTimeout(() => void pump(), 180);
  } catch (error) {
    stopPump();
    toast(`运行失败：${(error as Error).message}`, "error");
  }
}

function startPump(): void {
  if (pumpRunning) return;
  pumpRunning = true;
  pumpToken += 1;
  setPumpUi(true);
  void pump();
}

function stopPump(): void {
  pumpRunning = false;
  pumpToken += 1;
  setPumpUi(false);
}

// ---------------------------------------------------------------------------
function inspectProcess(pid: number): void {
  ui.inspectorMode = "process";
  ui.inspectorPid = pid;
  revealRight();
  void runLine(`show ${pid}`, false);
  renderCurrent();
}

function inspectCpu(): void {
  ui.inspectorMode = "cpu";
  ui.inspectorPid = null;
  revealRight();
  renderCurrent();
}

function comparableSource(): string {
  if (editor) return editor.lines.join("\n");
  const last = current?.processes[current.processes.length - 1];
  if (last?.source) return last.source;
  return examples[0]?.source ?? "";
}

async function showCompare(kind: "sched" | "replacer"): Promise<void> {
  const source = comparableSource();
  if (!source.trim()) {
    toast("先在终端输入 vim 编辑源码，或 example 1 载入样例", "error");
    return;
  }
  const modal = $("compareModal");
  const body = $("compareBody");
  $("compareTitle").textContent = kind === "sched" ? "调度算法对比" : "页面置换算法对比";
  modal.hidden = false;
  body.textContent = "运行中…（使用独立内核，不影响当前现场）";
  try {
    const data = await compareExperiments({
      kind,
      source,
      copies: kind === "sched" ? 2 : 1,
      ticks: 1400,
    });
    body.innerHTML = renderCompare(data);
  } catch (error) {
    body.textContent = `对比失败：${(error as Error).message}`;
  }
}

// ---------------------------------------------------------------------------
function bindEvents(): void {
  $("leftToggle").addEventListener("click", () => {
    layout.leftHidden = !layout.leftHidden;
    applyLayout();
  });
  $("rightToggle").addEventListener("click", () => {
    layout.rightHidden = !layout.rightHidden;
    applyLayout();
  });
  $("bottomToggle").addEventListener("click", () => {
    layout.bottomHidden = !layout.bottomHidden;
    applyLayout();
  });

  for (const button of Array.from(document.querySelectorAll<HTMLButtonElement>("[data-center-tab]"))) {
    button.addEventListener("click", () => {
      const tab = button.dataset.centerTab as UiState["centerTab"] | undefined;
      if (!tab) return;
      ui.centerTab = tab;
      renderCurrent();
    });
  }
  for (const button of Array.from(document.querySelectorAll<HTMLButtonElement>("[data-bottom-tab]"))) {
    button.addEventListener("click", () => {
      const tab = button.dataset.bottomTab as UiState["bottomTab"] | undefined;
      if (!tab) return;
      if (tab !== "terminal" && document.activeElement instanceof HTMLElement) {
        document.activeElement.blur();
      }
      ui.bottomTab = tab;
      renderCurrent();
      if (tab === "terminal" && editor) $("editor").focus();
      else if (tab === "terminal" && partnerIsOpen()) partnerConsole?.focus();
      else if (tab === "terminal") $<HTMLInputElement>("shellInput").focus();
    });
  }

  $("runBtn").addEventListener("click", () => startPump());
  $("pauseBtn").addEventListener("click", () => {
    stopPump();
    toast("已暂停；单步可继续", "info");
  });
  $("stepBtn").addEventListener("click", () => {
    stopPump();
    void runLine("step 1", false);
    toast("单步执行一条指令", "info");
  });
  $("resetBtn").addEventListener("click", () => {
    if (!window.confirm("重置会清空进程、内存与文件操作（配置保留），继续？")) return;
    stopPump();
    void runLine("reset");
  });
  $("snapSaveBtn").addEventListener("click", () => {
    const name = window.prompt("快照名称", "default")?.trim();
    if (name) void runLine(`snapshot save ${name}`);
  });
  $("snapLoadBtn").addEventListener("click", () => {
    const name = window.prompt("要加载的快照名称", "default")?.trim();
    if (name) {
      stopPump();
      void runLine(`snapshot load ${name}`);
    }
  });
  $("compareSchedBtn").addEventListener("click", () => void showCompare("sched"));
  $("compareReplacerBtn").addEventListener("click", () => void showCompare("replacer"));
  $("compareCloseBtn").addEventListener("click", () => {
    $("compareModal").hidden = true;
  });
  $("compareModal").addEventListener("click", (event) => {
    if (event.target === $("compareModal")) $("compareModal").hidden = true;
  });

  $("schedSelect").addEventListener("change", (event) =>
    void runLine(`sched ${(event.target as HTMLSelectElement).value}`, false),
  );
  $("quantumInput").addEventListener("change", (event) =>
    void runLine(`quantum ${(event.target as HTMLInputElement).value}`, false),
  );
  $("memModeSelect").addEventListener("change", (event) =>
    void runLine(`memmode ${(event.target as HTMLSelectElement).value}`, false),
  );
  $("replacerSelect").addEventListener("change", (event) =>
    void runLine(`replacer ${(event.target as HTMLSelectElement).value}`, false),
  );
  $("fitSelect").addEventListener("change", (event) =>
    void runLine(`fit ${(event.target as HTMLSelectElement).value}`, false),
  );
  $("fsAllocSelect").addEventListener("change", (event) =>
    void runLine(`fsalloc ${(event.target as HTMLSelectElement).value}`, false),
  );
  $("bankerOnBtn").addEventListener("click", () => void runLine("banker on"));
  $("bankerOffBtn").addEventListener("click", () => void runLine("banker off"));
  $("resolvePreemptBtn").addEventListener("click", () => void runLine("deadlock resolve preempt"));
  $("resolveAbortBtn").addEventListener("click", () => {
    if (!window.confirm("撤销进程释放全部资源，继续？")) return;
    void runLine("deadlock resolve abort");
  });

  $("scenarioRow").addEventListener("click", (event) => {
    const button = (event.target as Element).closest<HTMLButtonElement>("button[data-scenario]");
    if (!button?.dataset.scenario) return;
    stopPump();
    ui.centerTab = "overview";
    ui.inspectorMode = "none";
    ui.inspectorPid = null;
    ui.memPid = null;
    void runLine(`scenario ${button.dataset.scenario}`).then(() => renderCurrent());
  });

  $("inspectorClose").addEventListener("click", () => {
    ui.inspectorMode = "none";
    ui.inspectorPid = null;
    renderCurrent();
  });

  $("cpuBar").addEventListener("click", () => inspectCpu());

  const queueClick = (event: Event): void => {
    const chip = (event.target as Element).closest<HTMLElement>(".proc-chip");
    if (!chip?.dataset.pid) return;
    inspectProcess(Number(chip.dataset.pid));
  };
  $("readyQueue").addEventListener("click", queueClick);
  $("blockedQueue").addEventListener("click", queueClick);
  $("waitQueue").addEventListener("click", queueClick);

  $("inspectorBody").addEventListener("click", (event) => {
    const row = (event.target as Element).closest<HTMLElement>(".instr-row");
    if (!row?.dataset.pid || row.dataset.pc === undefined) return;
    const pid = row.dataset.pid;
    const pc = Number(row.dataset.pc);
    const points = current?.breakpoints[pid] ?? [];
    ui.inspectorMode = "process";
    ui.inspectorPid = Number(pid);
    void runLine(points.includes(pc) ? `clearbp ${pid} ${pc}` : `bp ${pid} ${pc}`, false);
  });

  $("ragSvg").addEventListener("click", (event) => {
    const processNode = (event.target as Element).closest<Element>("[data-pid]");
    if (processNode) {
      const pid = Number(processNode.getAttribute("data-pid"));
      if (Number.isFinite(pid)) inspectProcess(pid);
      return;
    }
    const resourceNode = (event.target as Element).closest<Element>("[data-rid]");
    if (resourceNode) {
      const rid = resourceNode.getAttribute("data-rid");
      const resource = current?.deadlock.resources.find((item) => String(item.rid) === rid);
      if (resource) toast(`${resource.name}：可用 ${resource.available} / 总量 ${resource.total}`);
    }
  });

  $("memPicker").addEventListener("click", (event) => {
    const button = (event.target as Element).closest<HTMLButtonElement>("button[data-mem-pid]");
    if (!button) return;
    ui.memPid = Number(button.dataset.memPid);
    renderCurrent();
  });

  // 文件树：单击选中/展开，双击打开（目录 cd，文件 cat）
  const tree = $("fsTree");
  tree.addEventListener("click", (event) => {
    const row = (event.target as Element).closest<HTMLElement>(".fs-row");
    if (!row?.dataset.path) return;
    const path = row.dataset.path;
    ui.selectedPath = path;
    if (row.dataset.type === "dir") {
      if (ui.expanded.has(path)) ui.expanded.delete(path);
      else ui.expanded.add(path);
    }
    renderCurrent();
  });
  tree.addEventListener("dblclick", (event) => {
    const row = (event.target as Element).closest<HTMLElement>(".fs-row");
    if (!row?.dataset.path) return;
    const path = row.dataset.path;
    closePartner(false);
    revealBottom();
    ui.bottomTab = "terminal";
    if (row.dataset.type === "dir") {
      void runLine(`cd ${path}`);
    } else {
      void runLine(`cat ${path}`);
    }
  });

  $("logFilter").addEventListener("click", (event) => {
    const button = (event.target as Element).closest<HTMLButtonElement>("button[data-log-filter]");
    if (!button) return;
    ui.logFilter = button.dataset.logFilter ?? "all";
    renderCurrent();
  });

  // Shell：终端内联输入 + 历史命令
  const shellInput = $<HTMLInputElement>("shellInput");
  shellInput.addEventListener("keydown", (event) => {
    if (event.key === "ArrowUp") {
      event.preventDefault();
      if (!commandHistory.length) return;
      historyIndex = Math.min(historyIndex + 1, commandHistory.length - 1);
      shellInput.value = commandHistory[commandHistory.length - 1 - historyIndex] ?? "";
      window.setTimeout(() => shellInput.setSelectionRange(shellInput.value.length, shellInput.value.length), 0);
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!commandHistory.length) return;
      historyIndex = Math.max(historyIndex - 1, -1);
      shellInput.value =
        historyIndex < 0 ? "" : commandHistory[commandHistory.length - 1 - historyIndex] ?? "";
      return;
    }
    if (event.key !== "Enter") {
      historyIndex = -1;
      return;
    }
    const line = shellInput.value;
    shellInput.value = "";
    historyIndex = -1;
    if (line.trim()) {
      commandHistory.push(line.trim());
      if (commandHistory.length > 200) commandHistory.shift();
    }
    handleShellCommand(line);
  });
  $("termScroll").addEventListener("click", () => {
    if (!editor) {
      shellInput.focus();
      const scroll = $("termScroll");
      scroll.scrollTop = scroll.scrollHeight;
    }
  });

  // 底部面板拖拽调整高度
  const resize = $("bottomResize");
  let dragging = false;
  let startY = 0;
  let startHeight = 0;
  const endDrag = (): void => {
    dragging = false;
    resize.classList.remove("is-dragging");
    applyBottomHeight(bottomHeight);
  };
  resize.addEventListener("pointerdown", (event) => {
    if (layout.bottomHidden) return;
    dragging = true;
    startY = event.clientY;
    startHeight = bottomHeight;
    resize.classList.add("is-dragging");
    resize.setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  resize.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    applyBottomHeight(startHeight + (startY - event.clientY), false);
  });
  resize.addEventListener("pointerup", endDrag);
  resize.addEventListener("pointercancel", endDrag);
  window.addEventListener("resize", () => applyBottomHeight(bottomHeight, false));

  // Vim 编辑器
  const editorEl = $("editor");
  editorEl.addEventListener("keydown", handleEditorKey);
  editorEl.addEventListener("click", () => editorEl.focus());

  window.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    if (!partnerIsOpen() || editor) return;
    const panel = document.getElementById("partnerInline");
    if (panel && !panel.contains(document.activeElement)) {
      closePartner();
    }
  });

  window.addEventListener("beforeunload", () => stopPump());
}

// ---------------------------------------------------------------------------
async function loadExamples(): Promise<void> {
  try {
    const data = await fetchExamples();
    examples = data.examples;
  } catch (error) {
    toast(`样例加载失败：${(error as Error).message}`, "error");
  }
}

async function init(): Promise<void> {
  applyLayout(false);
  applyBottomHeight(bottomHeight, false);
  bindEvents();
  welcome();
  await loadExamples();
  await refresh();
  window.setInterval(() => void refresh(), 1000);
  $<HTMLInputElement>("shellInput").focus();

  const smallQuery = window.matchMedia("(max-width: 1000px)");
  let wasSmall = smallQuery.matches;
  const onBreakpoint = (event: MediaQueryListEvent): void => {
    if (event.matches === wasSmall) return;
    wasSmall = event.matches;
    if (event.matches) {
      layout.leftHidden = true;
      layout.rightHidden = true;
    } else {
      layout.leftHidden = false;
      layout.rightHidden = false;
    }
    applyLayout();
  };
  if (typeof smallQuery.addEventListener === "function") {
    smallQuery.addEventListener("change", onBreakpoint);
  }
}

void init();
