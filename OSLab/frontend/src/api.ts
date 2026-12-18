// OSLab 后端接口封装。

import type {
  CommandResult,
  CompareResponse,
  Example,
  State,
} from "./types.js";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  const text = await response.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!response.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? String((data as { detail: unknown }).detail)
        : response.statusText;
    throw new Error(detail || `HTTP ${response.status}`);
  }
  return data as T;
}

export function fetchState(): Promise<State> {
  return request<State>("/api/oslab/state");
}

export function sendCommand(line: string): Promise<CommandResult> {
  return request<CommandResult>("/api/oslab/cmd", {
    method: "POST",
    body: JSON.stringify({ line }),
  });
}

export function submitSource(payload: {
  source: string;
  name?: string;
  priority?: number;
}): Promise<{ ok: boolean; pid: number; name: string; instructions: number; message: string }> {
  return request("/api/oslab/src", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function checkSource(
  source: string,
): Promise<{ ok: boolean; instructions: number; message: string }> {
  return request("/api/oslab/check", {
    method: "POST",
    body: JSON.stringify({ source }),
  });
}

export function fetchExamples(): Promise<{ examples: Example[] }> {
  return request<{ examples: Example[] }>("/api/oslab/examples");
}

export function compareExperiments(payload: {
  kind: "sched" | "replacer";
  source: string;
  copies?: number;
  ticks?: number;
}): Promise<CompareResponse> {
  return request<CompareResponse>("/api/oslab/compare", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
