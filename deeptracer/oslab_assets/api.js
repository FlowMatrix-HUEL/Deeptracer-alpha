// OSLab 后端接口封装。
async function request(url, init) {
    const response = await fetch(url, {
        headers: { "Content-Type": "application/json" },
        ...init,
    });
    const text = await response.text();
    let data = null;
    try {
        data = text ? JSON.parse(text) : null;
    }
    catch {
        data = null;
    }
    if (!response.ok) {
        const detail = data && typeof data === "object" && "detail" in data
            ? String(data.detail)
            : response.statusText;
        throw new Error(detail || `HTTP ${response.status}`);
    }
    return data;
}
export function fetchState() {
    return request("/api/oslab/state");
}
export function sendCommand(line) {
    return request("/api/oslab/cmd", {
        method: "POST",
        body: JSON.stringify({ line }),
    });
}
export function submitSource(payload) {
    return request("/api/oslab/src", {
        method: "POST",
        body: JSON.stringify(payload),
    });
}
export function checkSource(source) {
    return request("/api/oslab/check", {
        method: "POST",
        body: JSON.stringify({ source }),
    });
}
export function fetchExamples() {
    return request("/api/oslab/examples");
}
export function compareExperiments(payload) {
    return request("/api/oslab/compare", {
        method: "POST",
        body: JSON.stringify(payload),
    });
}
