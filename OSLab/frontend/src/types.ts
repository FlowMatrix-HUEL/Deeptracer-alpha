// OSLab 前端状态类型：与后端 /api/oslab/state 的强结构化 JSON 对应。

export interface PSW {
  mode: string;
  zf: number;
  sf: number;
  of: number;
}

export interface CpuContext {
  pc: number;
  ir: string;
  psw: PSW;
  regs: number[];
}

export interface Instruction {
  pc: number;
  op: string;
  args: unknown[];
  line: number;
  text: string;
}

export interface Process {
  pid: number;
  ppid: number | null;
  name: string;
  state: string;
  priority: number;
  quantum: number;
  remaining_slice: number;
  context: CpuContext;
  instructions: Instruction[];
  source: string;
  arrival: number;
  finish: number | null;
  burst: number;
  remaining: number;
  cpu_time: number;
  wait_time: number;
  held: Record<string, number>;
  waiting: Record<string, number>;
  signal_mask: number[];
  signal_handlers: Record<string, number>;
  pending_signals: number[];
  fd_table: Record<string, number>;
  exit_code: number | null;
  blocked_reason: string;
  sleep_until: number | null;
}

export interface CpuState extends CpuContext {
  pid: number;
  name: string;
  instruction: string;
  remaining_slice: number;
}

export interface MemoryStats {
  accesses: number;
  faults: number;
  replacements: number;
  fault_rate: number;
}

export interface PageEntry {
  page: number;
  frame: number | null;
  valid: boolean;
  loaded_at: number;
  last_used: number;
}

export interface PageTable {
  faults: number;
  replacements: number;
  retired?: boolean;
  pages: PageEntry[];
}

export interface MemoryState {
  mode: string;
  total_units: number;
  page_size: number;
  frame_count: number;
  kernel_frames: number[];
  kernel_units: number;
  fit: string;
  replacer: string;
  stats: MemoryStats;
  process_stats: Record<string, { accesses: number; faults: number; replacements: number }>;
  frames?: { frame: number; owner: number | string | null }[];
  page_tables?: Record<string, PageTable>;
  free_list?: { start: number; size: number }[];
  units?: { unit: number; owner: number | string | null }[];
  processes?: Record<string, { base: number; size: number; retired?: boolean }>;
  segment_tables?: Record<
    string,
    { retired?: boolean; segments: { name: string; base: number; limit: number; size: number }[] }
  >;
}

export interface Fcb {
  fid: number;
  name: string;
  size: number;
  alloc: string;
  start: number | null;
  index_block: number | null;
  blocks: number[];
  perm: string;
  links: number;
  open_count: number;
}

export interface OpenFile {
  oid: number;
  fcb_id: number;
  offset: number;
  mode: string;
  refs: number;
}

export interface FsNode {
  name: string;
  path?: string;
  type: string;
  size?: number;
  perm?: string;
  links?: number;
  children: FsNode[];
}

export interface FilesystemState {
  alloc_mode: string;
  disk_blocks: number;
  block_size: number;
  max_file_blocks: number;
  disk_used: number;
  disk_free: number;
  bitmap: { block: number; free: boolean }[];
  tree: FsNode;
  fcbs: Fcb[];
  open_table: OpenFile[];
  paths: string[];
}

export interface IoRequest {
  rid: number;
  pid: number;
  data: string;
  enqueued_at: number;
  start_at: number;
  finish_at: number;
}

export interface Device {
  did: number;
  name: string;
  kind: string;
  state: string;
  queue: IoRequest[];
  current: IoRequest | null;
  buffer: string;
  buffer_state: string;
  completed: number;
}

export interface IoState {
  io_count: number;
  devices: Device[];
  queue_total: number;
}

export interface Resource {
  rid: number;
  name: string;
  total: number;
  available: number;
  allocated: number;
}

export interface RagNode {
  id: string;
  kind: string;
  label: string;
  pid?: number;
  rid?: number;
  available?: number;
  total?: number;
}

export interface RagEdge {
  source: string;
  target: string;
  kind: string;
  count: number;
}

export interface BankerStep {
  pid: number | null;
  work_before: Record<string, number>;
  need: Record<string, number>;
  work_after: Record<string, number>;
  finish: boolean;
  remaining?: number[];
}

export interface BankerCheck {
  safe: boolean;
  sequence: number[];
  steps: BankerStep[];
  allocation: Record<string, Record<string, number>>;
  need: Record<string, Record<string, number>>;
  max: Record<string, Record<string, number>>;
  finish?: Record<string, boolean>;
  request?: { pid: number; rid: number; count: number };
  available_before?: Record<string, number>;
  trial_available?: Record<string, number>;
  denied?: boolean;
  reason?: string;
}

export interface DeadlockMatrix {
  pids: number[];
  resources: { rid: number; name: string; total: number; available: number }[];
  allocation: Record<string, Record<string, number>>;
  need: Record<string, Record<string, number>>;
  max: Record<string, Record<string, number>>;
}

export interface DeadlockState {
  banker: boolean;
  resources: Resource[];
  nodes: RagNode[];
  edges: RagEdge[];
  deadlocked: number[];
  last_detection_time: number;
  last_check: BankerCheck | null;
  matrix: DeadlockMatrix;
}

export interface MetricProcess {
  pid: number;
  name: string;
  state: string;
  arrival: number;
  finish: number | null;
  burst: number;
  turnaround: number | null;
  weighted_turnaround: number | null;
  cpu_time: number;
  wait_time: number;
}

export interface Metrics {
  cpu_utilization: number;
  busy_ticks: number;
  idle_ticks: number;
  time: number;
  avg_turnaround: number;
  avg_weighted_turnaround: number;
  context_switches: number;
  interrupt_counts: Record<string, number>;
  page: { accesses: number; faults: number; replacements: number; fault_rate: number };
  io_count: number;
  processes: MetricProcess[];
}

export interface LogEntry {
  seq: number;
  time: number;
  type: string;
  message: string;
  pid: number | null;
}

export interface GanttSegment {
  start: number;
  end: number;
  state: string;
}

export interface GanttRow {
  pid: number;
  name: string;
  segments: GanttSegment[];
}

export interface State {
  time: number;
  halted: boolean;
  stalled: boolean;
  running_pid: number | null;
  selected_pid: number | null;
  config: {
    sched: string;
    quantum: number;
    mem_mode: string;
    replacer: string;
    fit: string;
    banker: boolean;
    fs_alloc: string;
  };
  cpu: CpuState | null;
  processes: Process[];
  ready_queue: number[];
  blocked_queue: number[];
  resource_wait: number[];
  gantt: GanttRow[];
  metrics: Metrics;
  memory: MemoryState;
  filesystem: FilesystemState;
  io: IoState;
  deadlock: DeadlockState;
  interrupts: {
    stack: Record<string, unknown>[];
    max_depth?: number;
    last?: { vector: number; kind: string; time: number; pid: number | null; depth: number; name: string } | null;
    counts: Record<string, number>;
  };
  breakpoints: Record<string, number[]>;
  logs: LogEntry[];
  log_seq: number;
  shell: { cwd: string; fds: Record<string, number> };
}

export interface CommandResult {
  ok: boolean;
  message: string;
  result?: {
    ticks?: number;
    breakpoint?: { pid: number; pc: number; name: string } | null;
    halted?: boolean;
    stalled?: boolean;
    time?: number;
  };
}

export interface Example {
  id: string;
  title: string;
  source: string;
  hint: string;
}

export interface CompareSchedResult {
  algo: string;
  error?: string;
  avg_turnaround?: number;
  avg_weighted_turnaround?: number;
  cpu_utilization?: number;
  time?: number;
  context_switches?: number;
  page_faults?: number;
  halted?: boolean;
}

export interface CompareReplacerResult {
  replacer: string;
  faults: number;
  accesses: number;
  fault_rate: number;
  replacements: number;
  time: number;
  halted: boolean;
}

export interface CompareResponse {
  kind: "sched" | "replacer";
  copies?: number;
  results: (CompareSchedResult | CompareReplacerResult)[];
}
