// OSLab 工作台渲染：VS Code 式布局，按需渲染活动视图。

import type {
  BankerCheck,
  CompareResponse,
  DeadlockState,
  FsNode,
  LogEntry,
  MemoryState,
  Process,
  State,
} from "./types.js";

export interface UiState {
  centerTab: "overview" | "memory" | "deadlock";
  bottomTab: "terminal" | "io" | "log";
  inspectorMode: "none" | "cpu" | "process";
  inspectorPid: number | null;
  memPid: number | null;
  logFilter: string;
  expanded: Set<string>;
  selectedPath: string | null;
}

const STATE_LABEL: Record<string, string> = {
  running: "运行",
  ready: "就绪",
  blocked: "阻塞",
  terminated: "终止",
  zombie: "僵尸",
};

const LOG_LABEL: Record<string, string> = {
  syscall: "SYSCALL",
  timer: "时钟",
  io: "IO",
  page_fault: "缺页",
  deadlock: "死锁",
  permission: "权限",
  banker: "银行家",
  breakpoint: "断点",
  signal: "信号",
  fs: "文件",
  sched: "调度",
  memory: "内存",
  snapshot: "快照",
  exit: "退出",
  context: "切换",
  shell: "SHELL",
  system: "系统",
  kernel: "内核",
  fork: "FORK",
  wait: "WAIT",
  exec: "执行",
};

function byId<T extends Element>(id: string): T | null {
  return document.getElementById(id) as T | null;
}

export function esc(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function setHtml(id: string, html: string): void {
  const el = byId<HTMLElement>(id);
  if (el) el.innerHTML = html;
}

function setText(id: string, text: string): void {
  const el = byId<HTMLElement>(id);
  if (!el) return;
  const previous = el.textContent ?? "";
  if (previous !== text) {
    el.textContent = text;
    if (previous && previous !== "-" && previous !== "0") {
      el.classList.remove("is-changed");
      void el.offsetWidth;
      el.classList.add("is-changed");
    }
  }
}

function syncSelect(id: string, value: string): void {
  const el = byId<HTMLSelectElement>(id);
  if (el && document.activeElement !== el && el.value !== value) {
    el.value = value;
  }
}

function empty(text: string): string {
  return `<span class="os-empty">${esc(text)}</span>`;
}

function processStateClass(state: string): string {
  return `os-proc--${state}`;
}

// ---------------------------------------------------------------------------
export function renderState(state: State, ui: UiState): void {
  renderHeader(state);
  renderCpuBar(state);
  renderConfig(state);
  renderTabs(state, ui);
  renderFileTree(state, ui);
  if (ui.centerTab === "overview") renderOverview(state, ui);
  if (ui.centerTab === "memory") renderMemoryView(state, ui);
  if (ui.centerTab === "deadlock") renderDeadlockView(state);
  renderInspector(state, ui);
  renderMetrics(state);
  renderBottom(state, ui);
}

function renderConfig(state: State): void {
  syncSelect("schedSelect", state.config.sched);
  syncSelect("memModeSelect", state.config.mem_mode);
  syncSelect("replacerSelect", state.config.replacer);
  syncSelect("fitSelect", state.config.fit);
  syncSelect("fsAllocSelect", state.config.fs_alloc);
  const quantum = byId<HTMLInputElement>("quantumInput");
  if (quantum && document.activeElement !== quantum) {
    quantum.value = String(state.config.quantum);
  }
}

// ---------------------------------------------------------------------------
function renderHeader(state: State): void {
  setText("hdrTime", String(state.time));
  setText("hdrSched", state.config.sched.toUpperCase());
  setText("hdrMem", state.config.mem_mode);
  setText("hdrBanker", state.config.banker ? "on" : "off");
  const running = state.processes.find((proc) => proc.pid === state.running_pid);
  const liveCount = state.processes.filter(
    (proc) => proc.state !== "terminated" && proc.state !== "zombie",
  ).length;
  const statusText =
    state.processes.length === 0
      ? "内核就绪"
      : state.deadlock.deadlocked.length
        ? `死锁：${state.deadlock.deadlocked.map((pid) => `P${pid}`).join(", ")}`
        : state.halted
          ? "全部进程结束"
          : state.stalled
            ? "系统停滞：全部阻塞"
            : running
              ? `P${running.pid} ${running.name} 运行中`
              : liveCount
                ? "等待调度"
                : "全部进程结束";
  setText("hdrStatus", statusText);
  const statusChip = byId<HTMLElement>("hdrStatus");
  if (statusChip) {
    statusChip.classList.toggle("os-chip--danger", state.deadlock.deadlocked.length > 0);
    statusChip.classList.toggle(
      "os-chip--warn",
      state.deadlock.deadlocked.length === 0 && state.stalled,
    );
  }
}

function renderCpuBar(state: State): void {
  const cpu = state.cpu;
  setText("cpuPid", cpu ? `P${cpu.pid} ${cpu.name}` : "idle");
  setText("cpuPc", cpu ? String(cpu.pc) : "-");
  setText("cpuIr", cpu ? cpu.ir || "-" : "—");
  setText("cpuMode", cpu ? (cpu.psw.mode === "kernel" ? "管态" : "目态") : "目态");
  setText("cpuSlice", cpu ? `片 ${cpu.remaining_slice}/${state.processes.find((p) => p.pid === cpu.pid)?.quantum ?? "?"}` : "片 -");

  const regs = byId<HTMLElement>("cpuRegs");
  if (regs) {
    const values = cpu?.regs ?? [0, 0, 0, 0];
    regs.innerHTML = values
      .map(
        (value, index) =>
          `<div class="os-reg"><span>R${index}</span><b>${esc(value)}</b></div>`,
      )
      .join("");
  }
  setHtml(
    "cpuFlags",
    cpu
      ? [
          `<span class="${cpu.psw.mode === "kernel" ? "is-on" : ""}">${cpu.psw.mode === "kernel" ? "管态" : "目态"}</span>`,
          `<span class="${cpu.psw.zf ? "is-on" : ""}">ZF=${cpu.psw.zf}</span>`,
          `<span class="${cpu.psw.sf ? "is-on" : ""}">SF=${cpu.psw.sf}</span>`,
          `<span class="${cpu.psw.of ? "is-on" : ""}">OF=${cpu.psw.of}</span>`,
        ].join("")
      : "<span>无运行进程</span>",
  );
  const last = state.interrupts.last;
  setText(
    "cpuInt",
    last
      ? `最近中断：${last.name}（向量 ${last.vector}，t=${last.time}）· 最大嵌套 ${state.interrupts.max_depth ?? 0}`
      : `最近中断：无 · 最大嵌套 ${state.interrupts.max_depth ?? 0}`,
  );
}

function renderTabs(state: State, ui: UiState): void {
  for (const button of Array.from(document.querySelectorAll<HTMLButtonElement>("[data-center-tab]"))) {
    button.classList.toggle("is-active", button.dataset.centerTab === ui.centerTab);
  }
  const views: Record<string, string> = {
    overview: "viewOverview",
    memory: "viewMemory",
    deadlock: "viewDeadlock",
  };
  for (const [tab, id] of Object.entries(views)) {
    const el = byId<HTMLElement>(id);
    if (el) el.hidden = tab !== ui.centerTab;
  }
  setText(
    "centerMeta",
    `t=${state.time} · ${state.config.sched.toUpperCase()} · q=${state.config.quantum} · ${state.config.mem_mode}`,
  );

  for (const button of Array.from(document.querySelectorAll<HTMLButtonElement>("[data-bottom-tab]"))) {
    button.classList.toggle("is-active", button.dataset.bottomTab === ui.bottomTab);
  }
  const term = byId<HTMLElement>("termView");
  const io = byId<HTMLElement>("ioView");
  const log = byId<HTMLElement>("logView");
  if (term) term.hidden = ui.bottomTab !== "terminal";
  if (io) io.hidden = ui.bottomTab !== "io";
  if (log) log.hidden = ui.bottomTab !== "log";
  const partnerPanel = document.getElementById("partnerInline");
  const editorPanel = document.getElementById("editor");
  const partnerOpen = Boolean(partnerPanel && !partnerPanel.hidden);
  const editorOpen = Boolean(editorPanel && !editorPanel.hidden);
  let bottomMeta = `t=${state.time} · ${state.logs.length} 条事件 · vim 内 :w 提交`;
  if (partnerOpen) {
    bottomMeta = editorOpen
      ? `t=${state.time} · 思辨伙伴已挂起 · :q 返回伙伴`
      : "思辨伙伴 · Shift+Tab 切换模式 · /exit 退出";
  }
  setText("bottomMeta", bottomMeta);
}

// ---------------------------------------------------------------------------
function renderFileTree(state: State, ui: UiState): void {
  const fs = state.filesystem;
  setText("fsMeta", `${fs.disk_used}/${fs.disk_blocks} blocks`);
  setText("diskUsage", `${fs.alloc_mode} · 空闲 ${fs.disk_free}/${fs.disk_blocks} 块`);

  const container = byId<HTMLElement>("fsTree");
  if (!container) return;
  const scrollTop = container.scrollTop;

  const rows: string[] = [];
  const walk = (node: FsNode, depth: number): void => {
    for (const child of node.children) {
      const path = child.path ?? "";
      const isDir = child.type === "dir";
      const expanded = ui.expanded.has(path);
      const pad = 8 + depth * 12;
      const selected = ui.selectedPath === path;
      const chevron = isDir ? (expanded ? "▾" : "▸") : "";
      const icon = isDir ? "▤" : "·";
      const size = isDir ? "" : `${child.size ?? 0}B`;
      rows.push(
        `<div class="fs-row ${selected ? "is-selected" : ""}" role="treeitem" style="padding-left:${pad}px" data-path="${esc(
          path,
        )}" data-type="${isDir ? "dir" : "file"}" data-name="${esc(child.name)}" title="${esc(
          path,
        )}">
          <span class="fs-chevron">${chevron}</span>
          <span class="fs-icon ${isDir ? "fs-icon--dir" : "fs-icon--file"}">${icon}</span>
          <span class="fs-name">${esc(child.name)}${isDir ? "/" : ""}</span>
          <span class="fs-size">${esc(size)}</span>
        </div>`,
      );
      if (isDir && expanded) walk(child, depth + 1);
    }
  };
  walk(fs.tree, 0);
  container.innerHTML =
    rows.join("") || empty("文件系统为空（在终端里 mkdir / write 创建）");
  container.scrollTop = scrollTop;
}

// ---------------------------------------------------------------------------
function procChip(proc: Process, ui: UiState, extraClass = "", title = ""): string {
  const selected = (ui.inspectorPid ?? proc.pid) === proc.pid && ui.inspectorMode === "process";
  return `<button type="button" class="proc-chip ${extraClass} ${
    selected ? "is-selected" : ""
  }" data-pid="${proc.pid}" title="${esc(title || `P${proc.pid} ${proc.name}`)}">
    <i></i><span>P${proc.pid} ${esc(proc.name)}</span>
  </button>`;
}

function renderOverview(state: State, ui: UiState): void {
  const byPid = new Map(state.processes.map((proc) => [proc.pid, proc]));
  const chips = (pids: number[], kind: "ready" | "blocked" | "waiting"): string => {
    const items = pids
      .map((pid) => byPid.get(pid))
      .filter((proc): proc is Process => Boolean(proc))
      .map((proc) => {
        const dead = state.deadlock.deadlocked.includes(proc.pid) ? "proc-chip--dead" : "";
        let cls = `proc-chip--${kind}`;
        if (proc.state === "running") cls = "proc-chip--running";
        const detail =
          kind === "waiting"
            ? `等待 ${Object.entries(proc.waiting).map(([rid, count]) => `R${rid}×${count}`).join(" ")}`
            : proc.blocked_reason || `P${proc.pid} ${proc.name}`;
        return procChip(proc, ui, `${cls} ${dead}`, detail);
      })
      .join("");
    return items || empty("空");
  };

  const overviewMeta = byId<HTMLElement>("overviewHint");
  if (overviewMeta) {
    overviewMeta.textContent =
      state.processes.length === 0
        ? "终端输入 vim 编写源码；或点击右侧「场景」一键创建多进程（调度 / 资源阻塞 / 死锁 / IO）。"
        : "点击队列中的进程查看 PCB / 指令；点击上方 CPU 查看 PSW 与中断。";
  }
  setText("readyCount", String(state.ready_queue.length));
  setText("blockedCount", String(state.blocked_queue.length));
  setText("waitCount", String(state.resource_wait.length));
  setHtml("readyQueue", chips(state.ready_queue, "ready"));
  setHtml("blockedQueue", chips(state.blocked_queue, "blocked"));
  setHtml("waitQueue", chips(state.resource_wait, "waiting"));

  const gantt = byId<HTMLElement>("gantt");
  setText("ganttMeta", `t=${state.time}`);
  if (!gantt) return;
  if (!state.gantt.length) {
    gantt.innerHTML = empty("运行后显示甘特图");
    return;
  }
  const maxTime = Math.max(
    1,
    state.time,
    ...state.gantt.flatMap((row) => row.segments.map((segment) => segment.end)),
  );
  gantt.innerHTML =
    state.gantt
      .map((row) => {
        const bars = row.segments
          .filter((segment) => segment.end > segment.start)
          .map((segment) => {
            const left = (segment.start / maxTime) * 100;
            const width = ((segment.end - segment.start) / maxTime) * 100;
            const title = `P${row.pid} ${segment.state} [${segment.start}, ${segment.end})`;
            return `<div class="os-gantt-bar os-gantt-bar--${esc(segment.state)}" style="left:${left}%;width:${Math.max(
              width,
              0.25,
            )}%" title="${esc(title)}"></div>`;
          })
          .join("");
        return `<div class="os-gantt-row"><span title="P${row.pid}">P${row.pid}</span><div class="os-gantt-track">${bars}</div></div>`;
      })
      .join("") + `<div class="os-gantt-axis"><span>0</span><span>${maxTime}</span></div>`;
}

// ---------------------------------------------------------------------------
function ownerClass(owner: number | string | null): string {
  if (owner === null || owner === undefined) return "";
  if (owner === "kernel" || owner === -1) return "os-cell--kernel";
  return `os-cell--owner-${(Number(owner) % 5) + 1}`;
}

function renderMemoryView(state: State, ui: UiState): void {
  const memory = state.memory;
  const stats = memory.stats;
  const freePart =
    memory.mode === "paging"
      ? `${memory.frames?.filter((frame) => frame.owner === null).length ?? 0}/${memory.frame_count} 页框空闲`
      : `${memory.free_list?.length ?? 0} 个空闲区`;

  let addressText = "";
  if (memory.mode === "paging" && state.cpu) {
    const cpu = state.cpu;
    const page = Math.floor(cpu.pc / memory.page_size);
    const offset = cpu.pc % memory.page_size;
    const table = memory.page_tables?.[String(cpu.pid)];
    const entry = table?.pages.find((item) => item.page === page && item.valid);
    const physical =
      entry && entry.frame !== null && entry.frame !== undefined
        ? entry.frame * memory.page_size + offset
        : null;
    addressText =
      physical !== null
        ? `当前 PC ${cpu.pc} → 页 ${page} + 偏移 ${offset} → 物理 ${physical}`
        : `当前 PC ${cpu.pc} → 页 ${page} + 偏移 ${offset}（未驻留）`;
  }

  setHtml(
    "memStats",
    `<span>模式 <b>${esc(memory.mode)}</b></span><span>访问 ${stats.accesses}</span><span>缺页 <b>${stats.faults}</b> (${stats.fault_rate.toFixed(1)}%)</span><span>置换 ${stats.replacements}</span><span>${esc(
      freePart,
    )}</span>${addressText ? `<span>${esc(addressText)}</span>` : ""}`,
  );

  const bitmap = byId<HTMLElement>("memBitmap");
  if (bitmap) {
    if (memory.mode === "paging") {
      bitmap.style.gridTemplateColumns = "repeat(8, minmax(0, 1fr))";
      bitmap.innerHTML = (memory.frames ?? [])
        .map((frame) => {
          const owner = frame.owner === null ? "空闲" : frame.owner === "kernel" ? "内核" : `P${frame.owner}`;
          return `<div class="os-cell ${ownerClass(frame.owner)}" title="页框 ${frame.frame} · ${esc(
            owner,
          )}"><span>F${frame.frame}</span><small>${esc(owner)}</small></div>`;
        })
        .join("");
    } else {
      bitmap.style.gridTemplateColumns = "repeat(16, minmax(0, 1fr))";
      bitmap.innerHTML = (memory.units ?? [])
        .map((unit) => {
          const owner = unit.owner === null ? "空闲" : unit.owner === "kernel" ? "内核" : `P${unit.owner}`;
          return `<div class="os-cell ${ownerClass(unit.owner)}" title="单位 ${unit.unit} · ${esc(
            owner,
          )}"></div>`;
        })
        .join("");
    }
  }

  const pids = new Set<number>();
  for (const key of Object.keys(memory.page_tables ?? {})) pids.add(Number(key));
  for (const key of Object.keys(memory.segment_tables ?? {})) pids.add(Number(key));
  for (const key of Object.keys(memory.processes ?? {})) pids.add(Number(key));
  for (const proc of state.processes) {
    if (proc.state !== "terminated" && proc.state !== "zombie") pids.add(proc.pid);
  }
  const sortedPids = Array.from(pids).sort((a, b) => a - b);
  let effectivePid = ui.memPid;
  if (effectivePid === null || !sortedPids.includes(effectivePid)) {
    effectivePid = state.selected_pid ?? state.running_pid ?? sortedPids[0] ?? null;
  }
  setHtml(
    "memPicker",
    sortedPids.length
      ? sortedPids
          .map((pid) => {
            const retired = state.processes.find((proc) => proc.pid === pid)?.state === "terminated";
            return `<button type="button" data-mem-pid="${pid}" class="${
              pid === effectivePid ? "is-active" : ""
            }">P${pid}${retired ? " · 快照" : ""}</button>`;
          })
          .join("")
      : empty("没有进程内存映像"),
  );

  const detail = byId<HTMLElement>("memDetail");
  if (!detail) return;
  if (effectivePid === null) {
    detail.innerHTML = empty("提交进程后显示页表 / 段表 / 分区");
    return;
  }
  if (memory.mode === "paging") {
    const table = memory.page_tables?.[String(effectivePid)];
    if (!table) {
      detail.innerHTML = empty(`P${effectivePid} 没有分页页表`);
      return;
    }
    const rows = table.pages
      .map(
        (page) =>
          `<tr><td>${page.page}</td><td>${page.frame ?? "-"}</td><td>${page.valid ? "1" : "0"}</td><td>${page.loaded_at}</td><td>${page.last_used}</td></tr>`,
      )
      .join("");
    detail.innerHTML = `<h3>P${effectivePid} 页表${table.retired ? " · 已结束快照" : ""}</h3>
      <div class="os-formula">缺页 ${table.faults} · 置换 ${table.replacements}</div>
      <div class="os-table-scroll"><table class="os-table"><thead><tr><th>页</th><th>框</th><th>有效</th><th>装入</th><th>最近访问</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  } else if (memory.mode === "contiguous") {
    const info = memory.processes?.[String(effectivePid)];
    detail.innerHTML = info
      ? `<h3>P${effectivePid} 连续分区${info.retired ? " · 已结束快照" : ""}</h3><div class="os-formula">base=${info.base} · size=${info.size} units</div>`
      : empty(`P${effectivePid} 没有连续分区映像`);
  } else {
    const table = memory.segment_tables?.[String(effectivePid)];
    if (!table) {
      detail.innerHTML = empty(`P${effectivePid} 没有段表`);
      return;
    }
    const rows = table.segments
      .map(
        (segment) =>
          `<tr><td>${esc(segment.name)}</td><td>${segment.base}</td><td>${segment.limit}</td><td>${segment.size}</td></tr>`,
      )
      .join("");
    detail.innerHTML = `<h3>P${effectivePid} 段表${table.retired ? " · 已结束快照" : ""}</h3>
      <table class="os-table"><thead><tr><th>段</th><th>基址</th><th>限长</th><th>大小</th></tr></thead><tbody>${rows}</tbody></table>`;
  }
}

// ---------------------------------------------------------------------------
function renderDeadlockView(state: State): void {
  const deadlock = state.deadlock;
  const svg = byId<SVGSVGElement>("ragSvg");
  if (svg) svg.innerHTML = buildRagSvg(deadlock);

  const flags: string[] = [];
  if (deadlock.deadlocked.length) {
    flags.push(
      ...deadlock.deadlocked.map((pid) => `<span class="is-dead">P${pid} 死锁</span>`),
    );
  } else {
    flags.push(`<span>等待图无环</span>`);
  }
  flags.push(
    ...deadlock.resources.map(
      (resource) =>
        `<span>${esc(resource.name)} 可用 ${resource.available}/${resource.total}</span>`,
    ),
  );
  setHtml("deadlockFlags", flags.join(""));

  const panel = byId<HTMLElement>("bankerPanel");
  if (!panel) return;
  const matrixOpen = byId<HTMLDetailsElement>("bankerMatrixDetails")?.open ?? false;
  const stepsOpen = byId<HTMLDetailsElement>("bankerStepsDetails")?.open ?? true;
  const check = deadlock.last_check;
  const resources = deadlock.matrix.resources;
  const available = vectorText(
    Object.fromEntries(resources.map((resource) => [String(resource.rid), resource.available])),
  );
  const summary = check
    ? `<div class="os-formula">最近检查：${check.safe ? "安全" : "不安全"} · 安全序列 ${
        check.sequence.length ? check.sequence.map((pid) => `P${pid}`).join(" → ") : "无"
      }</div>`
    : `<div class="os-formula">银行家 ${deadlock.banker ? "已开启" : "关闭"} · 尚无银行家检查</div>`;
  const matrices = check ? renderCheckMatrices(check, matrixOpen, stepsOpen) : "";
  const current = renderCurrentMatrix(deadlock);
  panel.innerHTML = `<div class="os-formula">Available = ${esc(available)} · ${deadlock.banker ? "银行家 on" : "银行家 off"} · 死锁 ${deadlock.deadlocked.length ? "有" : "无"}</div>${summary}<details id="bankerMatrixDetails" ${
    matrixOpen ? "open" : ""
  }><summary>当前矩阵（Max / Allocation / Need）与试分配矩阵</summary><div>${current}${matrices}</div></details>`;
}

function vectorText(vector: Record<string, number> | undefined): string {
  if (!vector) return "-";
  return (
    "(" +
    Object.entries(vector)
      .sort(([a], [b]) => Number(a) - Number(b))
      .map(([rid, value]) => `R${rid}=${value}`)
      .join(", ") +
    ")"
  );
}

function matrixTable(
  title: string,
  rows: Record<string, Record<string, number>>,
  pids: string[],
  rids: string[],
): string {
  if (!pids.length || !rids.length) return "";
  const body = pids
    .map(
      (pid) =>
        `<tr><td>P${esc(pid)}</td>${rids.map((rid) => `<td>${rows[pid]?.[rid] ?? 0}</td>`).join("")}</tr>`,
    )
    .join("");
  return `<div><h4 class="os-minihead">${esc(title)}</h4><table class="os-table"><thead><tr><th>PID</th>${rids
    .map((rid) => `<th>R${esc(rid)}</th>`)
    .join("")}</tr></thead><tbody>${body}</tbody></table></div>`;
}

function renderCurrentMatrix(deadlock: DeadlockState): string {
  const { pids, resources, allocation, need, max } = deadlock.matrix;
  const pidKeys = pids.map(String);
  const rids = resources.map((resource) => String(resource.rid));
  if (!pidKeys.length) return `<div class="os-formula">当前没有存活进程</div>`;
  return `<div class="os-tables">${matrixTable("Max", max, pidKeys, rids)}${matrixTable(
    "Allocation",
    allocation,
    pidKeys,
    rids,
  )}${matrixTable("Need", need, pidKeys, rids)}</div>`;
}

function renderCheckMatrices(check: BankerCheck, matrixOpen: boolean, stepsOpen: boolean): string {
  const pids = Object.keys(check.allocation ?? {});
  const rids = Array.from(
    new Set(Object.values(check.allocation ?? {}).flatMap((row) => Object.keys(row))),
  ).sort((a, b) => Number(a) - Number(b));
  const lines: string[] = [];
  if (check.request) {
    lines.push(
      `<div class="os-formula">请求：P${check.request.pid} 申请 R${check.request.rid} × ${check.request.count}</div>`,
    );
  }
  if (check.available_before) lines.push(`<div class="os-formula">Available（前）= ${esc(vectorText(check.available_before))}</div>`);
  if (check.trial_available) lines.push(`<div class="os-formula">试分配后 Work = ${esc(vectorText(check.trial_available))}</div>`);
  if (check.reason) lines.push(`<div class="os-formula">拒绝原因：${esc(check.reason)}</div>`);
  const matrices = pids.length
    ? `<div class="os-tables">${matrixTable("Max", check.max, pids, rids)}${matrixTable(
        "Allocation",
        check.allocation,
        pids,
        rids,
      )}${matrixTable("Need", check.need, pids, rids)}</div>`
    : "";
  const steps = check.steps
    .map((step) => {
      if (step.pid === null) {
        return `<tr><td>-</td><td>${esc(vectorText(step.work_before))}</td><td>-</td><td>-</td><td>不安全：P${esc(
          (step.remaining ?? []).join(",P"),
        )} 无法完成</td></tr>`;
      }
      return `<tr><td>P${step.pid}</td><td>${esc(vectorText(step.work_before))}</td><td>${esc(
        vectorText(step.need),
      )}</td><td>${esc(vectorText(step.work_after))}</td><td>${step.finish ? "Finish" : "等待"}</td></tr>`;
    })
    .join("");
  return `<details id="bankerStepsDetails" ${stepsOpen ? "open" : ""}><summary>银行家分步推导（${check.safe ? "安全" : "不安全"}）</summary><div>${lines.join(
    "",
  )}${matrices}<div class="os-table-scroll"><table class="os-table"><thead><tr><th>进程</th><th>Work（前）</th><th>Need</th><th>Work + Allocation</th><th>结果</th></tr></thead><tbody>${
    steps || `<tr><td colspan="5">没有可执行步骤</td></tr>`
  }</tbody></table></div></div></details>`;
}

function buildRagSvg(deadlock: DeadlockState): string {
  const processes = deadlock.nodes.filter((node) => node.kind === "process");
  const resources = deadlock.nodes.filter((node) => node.kind === "resource");
  if (!processes.length && !resources.length) {
    return `<text x="20" y="40" fill="#6b7785">暂无资源分配图（创建进程并申请资源后显示）</text>`;
  }
  const positions = new Map<string, { x: number; y: number }>();
  const place = (items: typeof processes, x: number): void => {
    const gap = 280 / (items.length + 1);
    items.forEach((node, index) => positions.set(node.id, { x, y: gap * (index + 1) }));
  };
  place(processes, 90);
  place(resources, 370);

  const edges = deadlock.edges
    .map((edge) => {
      const from = positions.get(edge.source);
      const to = positions.get(edge.target);
      if (!from || !to) return "";
      const kindClass = edge.kind === "request" ? "rag-edge--request" : "rag-edge--assignment";
      const marker = edge.kind === "request" ? "url(#arrow-request)" : "url(#arrow-assignment)";
      return `<line class="rag-edge ${kindClass}" x1="${from.x}" y1="${from.y}" x2="${to.x}" y2="${to.y}" marker-end="${marker}"><title>${esc(edge.kind)} ×${edge.count}</title></line>`;
    })
    .join("");

  const processNodes = processes
    .map((node) => {
      const pos = positions.get(node.id)!;
      const isDead = deadlock.deadlocked.includes(node.pid ?? -1);
      return `<g class="rag-node ${isDead ? "rag-node--dead" : "rag-node--process"}" data-pid="${
        node.pid ?? ""
      }" style="cursor:pointer"><circle cx="${pos.x}" cy="${pos.y}" r="17"></circle><text x="${pos.x}" y="${
        pos.y + 3
      }" text-anchor="middle">${esc(node.label)}</text></g>`;
    })
    .join("");
  const resourceNodes = resources
    .map((node) => {
      const pos = positions.get(node.id)!;
      return `<g class="rag-node rag-node--resource" data-rid="${
        node.rid ?? ""
      }" style="cursor:pointer"><rect x="${pos.x - 20}" y="${pos.y - 15}" width="40" height="30" rx="4"></rect><text x="${pos.x}" y="${
        pos.y + 3
      }" text-anchor="middle">${esc(node.label)}</text><text x="${pos.x}" y="${
        pos.y + 27
      }" text-anchor="middle" style="font-size:9px;fill:#6b7785">${esc(node.available ?? "")}/${esc(
        node.total ?? "",
      )}</text></g>`;
    })
    .join("");

  return `<defs><marker id="arrow-request" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6 Z" fill="#e08a00"></path></marker><marker id="arrow-assignment" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6 Z" fill="#2e9e6b"></path></marker></defs>${edges}${processNodes}${resourceNodes}`;
}

// ---------------------------------------------------------------------------
function renderInspector(state: State, ui: UiState): void {
  const inspector = byId<HTMLElement>("inspector");
  if (!inspector) return;
  if (ui.inspectorMode === "none") {
    inspector.hidden = true;
    return;
  }
  inspector.hidden = false;
  const title = byId<HTMLElement>("inspectorTitle");
  const body = byId<HTMLElement>("inspectorBody");
  if (!title || !body) return;

  if (ui.inspectorMode === "cpu") {
    title.textContent = "CPU / 中断";
    const cpu = state.cpu;
    const last = state.interrupts.last;
    body.innerHTML = cpu
      ? `<div class="insp-title"><b>P${cpu.pid} ${esc(cpu.name)}</b><span class="insp-badge insp-badge--running">${
          cpu.psw.mode === "kernel" ? "管态" : "目态"
        }</span></div>
        <div class="insp-kv">
          <span>PC</span><span>${cpu.pc}</span>
          <span>IR</span><span>${esc(cpu.ir || "—")}</span>
          <span>PSW</span><span>ZF=${cpu.psw.zf} SF=${cpu.psw.sf} OF=${cpu.psw.of}</span>
          <span>时间片</span><span>${cpu.remaining_slice}</span>
        </div>
        <div class="insp-sub">通用寄存器</div>
        <div class="insp-regs">${(cpu.regs ?? [0, 0, 0, 0])
          .map((value, index) => `<span>R${index} <b>${esc(value)}</b></span>`)
          .join("")}</div>
        <div class="insp-sub">中断</div>
        <div class="insp-kv">
          <span>最大嵌套</span><span>${state.interrupts.max_depth ?? 0}</span>
          <span>最近</span><span>${last ? `${esc(last.name)} · 向量 ${last.vector} · t=${last.time}` : "无"}</span>
        </div>
        <div class="insp-hint">中断流程：请求 → 保存断点 → 关中断 → 内核态 → 处理 → IRET。日志面板可看完整序列。</div>`
      : `<div class="insp-hint">CPU 空闲，没有运行中的进程。点击队列中的进程查看 PCB。</div>`;
    return;
  }

  const pid = ui.inspectorPid ?? state.selected_pid;
  const proc = state.processes.find((item) => item.pid === pid);
  if (!proc) {
    title.textContent = "进程检查器";
    body.innerHTML = `<div class="insp-hint">点击就绪/阻塞/资源等待队列中的进程查看 PCB。</div>`;
    return;
  }
  title.textContent = `P${proc.pid} ${proc.name}`;
  const scrollTop = body.scrollTop;
  const held = Object.entries(proc.held)
    .map(([rid, count]) => `R${rid}×${count}`)
    .join(" ");
  const waiting = Object.entries(proc.waiting)
    .map(([rid, count]) => `R${rid}×${count}`)
    .join(" ");
  const fds = Object.entries(proc.fd_table)
    .map(([fd, oid]) => `${fd}→OFD${oid}`)
    .join(" ");
  const points = new Set(state.breakpoints[String(proc.pid)] ?? []);
  const instructionRows = proc.instructions
    .map((instr) => {
      const current = instr.pc === proc.context.pc;
      const bp = points.has(instr.pc);
      return `<div class="instr-row ${current ? "is-current" : ""} ${bp ? "is-bp" : ""}" data-pid="${
        proc.pid
      }" data-pc="${instr.pc}" title="点击切换断点">
        <span class="instr-row__pc">${instr.pc}</span>
        <span class="instr-row__line">L${instr.line}</span>
        <span>${esc(instr.text)}</span>
        <span class="instr-row__pc">${bp ? "●" : ""}</span>
      </div>`;
    })
    .join("");
  const badgeClass =
    proc.state === "running"
      ? "insp-badge--running"
      : proc.state === "blocked"
        ? "insp-badge--blocked"
        : proc.state === "zombie"
          ? "insp-badge--zombie"
          : "";
  body.innerHTML = `<div class="insp-title"><b>P${proc.pid} ${esc(proc.name)}</b><span class="insp-badge ${badgeClass}">${
    STATE_LABEL[proc.state] ?? proc.state
  }</span></div>
    <div class="insp-kv">
      <span>父进程</span><span>${proc.ppid ?? "-"}</span>
      <span>优先级</span><span>${proc.priority}（越小越高）</span>
      <span>PC / 指令</span><span>${proc.context.pc} / ${proc.burst}（剩 ${proc.remaining}）</span>
      <span>时间片</span><span>${proc.remaining_slice} / ${proc.quantum}</span>
      <span>到达 / 完成</span><span>${proc.arrival} / ${proc.finish ?? "-"}</span>
      <span>CPU / 等待</span><span>${proc.cpu_time} / ${proc.wait_time}</span>
      <span>持有资源</span><span>${esc(held || "-")}</span>
      <span>等待资源</span><span>${esc(waiting || "-")}</span>
      <span>打开文件</span><span>${esc(fds || "-")}</span>
      <span>信号掩码</span><span>${proc.signal_mask.length ? proc.signal_mask.join(",") : "-"}</span>
      <span>阻塞原因</span><span>${esc(proc.blocked_reason || "-")}</span>
    </div>
    <div class="insp-sub">CPU 上下文</div>
    <div class="insp-regs">${proc.context.regs
      .map((value, index) => `<span>R${index} <b>${esc(value)}</b></span>`)
      .join("")}</div>
    <div class="insp-kv"><span>PSW</span><span>${proc.context.psw.mode === "kernel" ? "管态" : "目态"} · IR ${esc(
      proc.context.ir || "-",
    )}</span></div>
    <div class="insp-sub">IR 指令（点击断点）</div>
    <div class="insp-instr">${instructionRows || empty("没有指令")}</div>`;
  body.scrollTop = scrollTop;
}

// ---------------------------------------------------------------------------
function renderMetrics(state: State): void {
  const metrics = state.metrics;
  setText("metricMeta", `t=${metrics.time}`);
  setHtml(
    "metricCards",
    [
      ["CPU", `${metrics.cpu_utilization}%`],
      ["平均周转", metrics.avg_turnaround.toFixed(2)],
      ["平均带权", metrics.avg_weighted_turnaround.toFixed(2)],
      ["缺页率", `${metrics.page.fault_rate}%`],
      ["置换", String(metrics.page.replacements)],
      ["IO", String(metrics.io_count)],
      ["切换", String(metrics.context_switches)],
      ["时钟", String(metrics.interrupt_counts.timer ?? 0)],
    ]
      .map(
        ([label, value]) =>
          `<div class="os-metric"><span>${esc(label)}</span><b>${esc(value)}</b></div>`,
      )
      .join(""),
  );
  setHtml(
    "metricTable",
    `<table class="os-table"><thead><tr><th>PID</th><th>名称</th><th>状态</th><th>到达</th><th>完成</th><th>周转</th><th>带权</th><th>CPU</th><th>等待</th></tr></thead><tbody>${
      metrics.processes
        .map(
          (row) =>
            `<tr><td>${row.pid}</td><td>${esc(row.name)}</td><td>${esc(
              STATE_LABEL[row.state] ?? row.state,
            )}</td><td>${row.arrival}</td><td>${row.finish ?? "-"}</td><td>${
              row.turnaround ?? "-"
            }</td><td>${row.weighted_turnaround ?? "-"}</td><td>${row.cpu_time}</td><td>${row.wait_time}</td></tr>`,
        )
        .join("") || `<tr><td colspan="9">暂无进程</td></tr>`
    }</tbody></table>`,
  );
}

// ---------------------------------------------------------------------------
function renderBottom(state: State, ui: UiState): void {
  if (ui.bottomTab === "io") {
    renderIoView(state);
  } else if (ui.bottomTab === "log") {
    renderLogs(state.logs, ui.logFilter, "logFilter", "logList");
  }
}

function renderIoView(state: State): void {
  const io = state.io;
  const devices = byId<HTMLElement>("deviceList");
  if (devices) {
    devices.innerHTML = io.devices
      .map((device) => {
        const current = device.current
          ? `#${device.current.rid} P${device.current.pid} ${device.current.data} @t${device.current.finish_at}`
          : "空闲";
        const queue = device.queue
          .map((request) => `<span>P${request.pid}:${esc(request.data)}</span>`)
          .join("");
        return `<div class="os-device">
          <div class="os-device__top"><span class="os-device__name">${esc(device.name)}</span><span class="os-device__kind">${
            device.kind === "block" ? "块设备" : "字符设备"
          }</span><span class="os-device__state ${device.state === "busy" ? "is-busy" : ""}">${
            device.state === "busy" ? "忙" : "空闲"
          }</span></div>
          <div class="os-device__meta">当前 ${esc(current)} · 缓冲 ${esc(device.buffer || "-")}</div>
          <div class="os-device__q">${queue || "<span>队列空</span>"}</div>
        </div>`;
      })
      .join("");
  }
  const rows = io.devices.flatMap((device) => {
    const items: string[] = [];
    if (device.current) {
      items.push(
        `<tr><td>${esc(device.name)}</td><td>#${device.current.rid}</td><td>P${device.current.pid}</td><td>${esc(
          device.current.data,
        )}</td><td>执行中</td><td>${device.current.finish_at}</td></tr>`,
      );
    }
    for (const request of device.queue) {
      items.push(
        `<tr><td>${esc(device.name)}</td><td>#${request.rid}</td><td>P${request.pid}</td><td>${esc(
          request.data,
        )}</td><td>排队</td><td>-</td></tr>`,
      );
    }
    return items;
  });
  setHtml(
    "ioQueue",
    `<table class="os-table"><thead><tr><th>设备</th><th>请求</th><th>进程</th><th>数据</th><th>状态</th><th>完成</th></tr></thead><tbody>${
      rows.join("") || `<tr><td colspan="6">队列为空</td></tr>`
    }</tbody></table>`,
  );
  const ioLog = state.logs.filter((entry) => ["io", "timer", "syscall"].includes(entry.type)).slice(-80);
  setHtml("ioLog", logEntriesHtml(ioLog));
}

function logEntriesHtml(logs: LogEntry[]): string {
  return (
    logs
      .map(
        (entry) =>
          `<div class="os-log os-log--${esc(entry.type)}"><span class="os-log__t">${entry.time}</span><span class="os-log__type">${esc(
            LOG_LABEL[entry.type] ?? entry.type,
          )}</span><span class="os-log__msg">${esc(entry.message)}</span></div>`,
      )
      .join("") || `<div class="os-empty">暂无事件</div>`
  );
}

function renderLogs(logs: LogEntry[], filter: string, filterId: string, listId: string): void {
  const types = Array.from(new Set(logs.map((entry) => entry.type))).sort();
  const filterEl = byId<HTMLElement>(filterId);
  if (filterEl) {
    filterEl.innerHTML = [`<button data-log-filter="all" class="${filter === "all" ? "is-active" : ""}">全部</button>`]
      .concat(
        types.map(
          (type) =>
            `<button data-log-filter="${esc(type)}" class="${
              filter === type ? "is-active" : ""
            }">${esc(LOG_LABEL[type] ?? type)}</button>`,
        ),
      )
      .join("");
  }
  const list = byId<HTMLElement>(listId);
  if (!list) return;
  const atBottom = list.scrollTop + list.clientHeight >= list.scrollHeight - 36;
  const visible = logs.filter((entry) => filter === "all" || entry.type === filter).slice(-220);
  list.innerHTML = logEntriesHtml(visible);
  if (atBottom) list.scrollTop = list.scrollHeight;
}

// ---------------------------------------------------------------------------
export function renderCompare(data: CompareResponse): string {
  if (data.kind === "sched") {
    const rows = data.results
      .map((item) => {
        if ("error" in item && item.error) {
          return `<tr><td>${esc(item.algo)}</td><td colspan="6">${esc(item.error)}</td></tr>`;
        }
        const sched = item as unknown as {
          algo: string;
          avg_turnaround: number;
          avg_weighted_turnaround: number;
          cpu_utilization: number;
          time: number;
          context_switches: number;
          page_faults: number;
        };
        return `<tr><td><b>${esc(sched.algo.toUpperCase())}</b></td><td>${sched.avg_turnaround}</td><td>${sched.avg_weighted_turnaround}</td><td>${sched.cpu_utilization}%</td><td>${sched.time}</td><td>${sched.context_switches}</td><td>${sched.page_faults}</td></tr>`;
      })
      .join("");
    return `<p class="os-hint">同一源码创建 ${data.copies ?? 2} 个进程，分别用四种调度算法运行到结束（全新内核，避免污染现场）。</p>
      <table class="os-table"><thead><tr><th>算法</th><th>平均周转</th><th>平均带权周转</th><th>CPU 利用率</th><th>结束时刻</th><th>上下文切换</th><th>缺页</th></tr></thead><tbody>${rows}</tbody></table>`;
  }
  const rows = (data.results as unknown as {
    replacer: string;
    faults: number;
    accesses: number;
    fault_rate: number;
    replacements: number;
    time: number;
  }[])
    .map(
      (item) =>
        `<tr><td><b>${esc(item.replacer.toUpperCase())}</b></td><td>${item.faults}</td><td>${item.accesses}</td><td>${item.fault_rate}%</td><td>${item.replacements}</td><td>${item.time}</td></tr>`,
    )
    .join("");
  return `<p class="os-hint">同一源码分别在 FIFO / LRU / OPT 下运行到结束；页框不足时才会发生置换。</p>
    <table class="os-table"><thead><tr><th>算法</th><th>缺页次数</th><th>访问次数</th><th>缺页率</th><th>置换次数</th><th>结束时刻</th></tr></thead><tbody>${rows}</tbody></table>`;
}

export { LOG_LABEL, STATE_LABEL };
