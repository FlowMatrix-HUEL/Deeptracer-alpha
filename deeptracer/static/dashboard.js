/* DeepTracer landing dashboard — renders local, real source metrics. */
(() => {
    "use strict";

    const state = {
        planet: null,
        lastCodeSignature: "",
        lastAnimation: new Map(),
        timers: [],
        mounted: false,
    };

    const CHIP_COLORS = ["yellow", "lilac", "mint", "coral", "purple"];
    const numberFormat = new Intl.NumberFormat("en-US");

    function $(id) {
        return document.getElementById(id);
    }

    function setText(id, value) {
        const element = $(id);
        if (element && element.textContent !== String(value)) {
            element.textContent = String(value);
        }
    }

    function escapeHtml(value) {
        return String(value)
            .replaceAll("&", "&amp;")
            .replaceAll("<", "&lt;")
            .replaceAll(">", "&gt;")
            .replaceAll('"', "&quot;")
            .replaceAll("'", "&#39;");
    }

    function formatNumber(value) {
        return numberFormat.format(Math.round(Number(value) || 0));
    }

    function formatCompact(value) {
        const number = Number(value) || 0;
        if (number >= 1_000_000) return `${(number / 1_000_000).toFixed(1)}M`;
        if (number >= 1_000) return `${(number / 1_000).toFixed(1)}K`;
        return String(Math.round(number));
    }

    function animateNumber(element, target) {
        if (!element) return;
        const numeric = Number(target) || 0;
        const previous = Number(element.dataset.value || 0);
        element.dataset.value = String(numeric);
        if (numeric === previous) return;
        const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
        if (reduced) {
            element.textContent = formatNumber(numeric);
            return;
        }
        const start = performance.now();
        const duration = 520;
        const from = previous;
        const delta = numeric - previous;
        const tick = (now) => {
            const progress = Math.min(1, (now - start) / duration);
            const eased = 1 - Math.pow(1 - progress, 3);
            element.textContent = formatNumber(from + delta * eased);
            if (progress < 1) {
                requestAnimationFrame(tick);
            } else {
                element.textContent = formatNumber(numeric);
            }
        };
        requestAnimationFrame(tick);
    }

    function stripComment(line) {
        let quote = null;
        for (let i = 0; i < line.length; i += 1) {
            const ch = line[i];
            if (quote) {
                if (ch === "\\") i += 1;
                else if (ch === quote) quote = null;
            } else if (ch === '"' || ch === "'") {
                quote = ch;
            } else if (ch === "#") {
                return line.slice(0, i);
            }
        }
        return line;
    }

    function parseSource(code, analysisMap, analyzed) {
        const source = String(code || "").replace(/\r\n/g, "\n");
        const lines = source.split("\n");
        const codeLines = lines.filter((line) => line.trim());
        const loc = source.trim() ? lines.length : 0;
        const cleanLines = lines.map(stripComment);

        const functionMatches = [];
        const classMatches = [];
        lines.forEach((line, index) => {
            const fn = line.match(/^(\s*)(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(/);
            if (fn) functionMatches.push({ name: fn[2], line: index, indent: fn[1].length });
            const cls = line.match(/^(\s*)class\s+([A-Za-z_]\w*)/);
            if (cls) classMatches.push({ name: cls[2], line: index, indent: cls[1].length });
        });

        function blockSize(match) {
            let end = lines.length;
            for (let i = match.line + 1; i < lines.length; i += 1) {
                const line = lines[i];
                if (!line.trim()) continue;
                const indent = line.match(/^\s*/)[0].length;
                if (indent <= match.indent && /^(?:async\s+)?def\s+|^class\s+/.test(line.trimStart())) {
                    end = i;
                    break;
                }
            }
            const block = lines.slice(match.line, end);
            return Math.max(1, block.filter((line, i) => i === 0 || line.trim()).length);
        }

        const functions = functionMatches.map((match) => {
            const size = blockSize(match);
            let complexity = 1;
            lines.slice(match.line, match.line + size).forEach((line) => {
                const clean = stripComment(line);
                const hits = clean.match(/\b(if|elif|for|while|except|with|case|and|or)\b/g);
                if (hits) complexity += hits.length;
            });
            return { name: match.name, size, complexity, line: match.line + 1 };
        });

        const sortedFunctions = [...functions].sort((a, b) => b.size - a.size);
        const branchCount = cleanLines.reduce((total, line) => {
            const hits = line.match(/\b(if|elif|for|while|except|with|case|match)\b/g);
            return total + (hits ? hits.length : 0);
        }, 0);
        const importCount = cleanLines.filter((line) =>
            /^\s*(?:from\s+\S+\s+import|import\s+)/.test(line),
        ).length;
        const callCount = cleanLines.reduce((total, line) => {
            const hits = line.match(/[A-Za-z_]\w*\s*\(/g);
            return total + (hits ? hits.length : 0);
        }, 0);
        const assignmentCount = cleanLines.reduce((total, line) => {
            return total + (/(^|[^=!<>])=(?!=)/.test(line) ? 1 : 0);
        }, 0);
        const returnCount = cleanLines.filter((line) => /^\s*return\b/.test(line)).length;
        const comparisonCount = cleanLines.reduce((total, line) => {
            const hits = line.match(/==|!=|<=|>=|<|>/g);
            return total + (hits ? hits.length : 0);
        }, 0);
        const commentCount = lines.filter((line) => {
            const clean = stripComment(line);
            return line.trim().startsWith("#") || clean !== line;
        }).length;
        const maxIndent = codeLines.reduce((max, line) => {
            const indent = line.match(/^\s*/)[0].replace(/\t/g, "    ").length;
            return Math.max(max, indent);
        }, 0);
        const astNodes =
            functions.length +
            classMatches.length +
            branchCount +
            callCount +
            assignmentCount +
            returnCount +
            importCount +
            comparisonCount;

        const distributions = [
            { name: "函数调用 Call", value: callCount },
            { name: "条件 If / Match", value: branchCount },
            { name: "赋值 Assign", value: assignmentCount },
            { name: "返回 Return", value: returnCount },
            { name: "导入 Import", value: importCount },
            { name: "比较 Compare", value: comparisonCount },
        ]
            .filter((item) => item.value > 0)
            .sort((a, b) => b.value - a.value);

        const astCards = analyzed ? analysisMap?.ast?.cards || [] : [];
        const perfCards = analyzed ? analysisMap?.performance?.cards || [] : [];
        const memoryCards = analyzed ? analysisMap?.memory?.cards || [] : [];
        const cardValue = (cards, label) =>
            cards.find((card) => String(card.label || "").includes(label))?.value || "";
        const hotspots = analyzed ? analysisMap?.performance?.hotspots || [] : [];
        const hotspot = hotspots[0] || null;
        const hotName =
            hotspot?.label ||
            sortedFunctions[0]?.name ||
            (analyzed ? cardValue(perfCards, "热点函数") : "") ||
            "—";
        const hotMeta = hotspot
            ? `${formatNumber(hotspot.calls)} calls · last analysis`
            : sortedFunctions[0]
              ? "按源代码规模排序 · 运行分析后切换为真实耗时"
              : analyzed
                ? "本次分析没有产生耗时样本"
                : "载入代码并运行分析后更新";
        const hotValue = hotspot
            ? (Math.round(Number(hotspot.totalMs) * 10) / 10).toString()
            : sortedFunctions[0]
              ? String(sortedFunctions[0].size)
              : "—";
        const hotUnit = hotspot ? "MS" : "LINES";

        const metrics = analyzed
            ? [
                  { label: "执行耗时", value: cardValue(perfCards, "执行耗时") || "—", color: "coral" },
                  { label: "峰值内存", value: cardValue(memoryCards, "峰值内存") || "—", color: "mint" },
                  { label: "函数数量", value: cardValue(astCards, "函数数量") || String(functions.length), color: "yellow" },
                  { label: "可见样本", value: cardValue(perfCards, "可见样本") || "—", color: "lilac" },
              ]
            : [
                  { label: "注释行", value: formatNumber(commentCount), color: "mint" },
                  { label: "最大缩进", value: String(Math.round(maxIndent / 4)), color: "lilac" },
                  { label: "调用点", value: formatNumber(callCount), color: "coral" },
                  { label: "语法节点", value: formatNumber(astNodes), color: "yellow" },
              ];

        return {
            loc,
            functions,
            sortedFunctions,
            classes: classMatches,
            imports: importCount,
            branches: branchCount,
            calls: callCount,
            comments: commentCount,
            astNodes,
            distributions,
            hotName,
            hotMeta,
            hotValue,
            hotUnit,
            hasHotspot: Boolean(hotspot),
            metrics,
            analyzed,
            clean: source.trim().length > 0,
        };
    }

    function renderBars(container, functions) {
        if (!container) return;
        const top = functions.slice(0, 8);
        const max = Math.max(1, ...top.map((item) => item.size));
        const placeholder = Array.from({ length: 8 }, (_, index) => ({
            name: top[index]?.name || "—",
            size: top[index]?.size || 0,
        }));
        container.innerHTML = placeholder
            .map((item, index) => {
                const value = top[index]?.size || 0;
                const ratio = max ? value / max : 0;
                const dots = Array.from({ length: 12 }, (_, dot) => {
                    const on = dot / 12 < ratio;
                    return `<i class="dt-bar__dot${on ? " is-on" : ""}" style="--i:${dot}"></i>`;
                }).join("");
                return `<div class="dt-bar" style="--ratio:${ratio.toFixed(3)}">
                    <div class="dt-bar__dots" aria-hidden="true">${dots}</div>
                    <span class="dt-bar__label">${escapeHtml(
                        (item.name || "—").slice(0, 12),
                    )}</span>
                </div>`;
            })
            .join("");
    }

    function rankMeter(ratio) {
        return Array.from({ length: 10 }, (_, index) => {
            const on = index / 10 < ratio;
            return `<i class="${on ? "is-on" : ""}"></i>`;
        }).join("");
    }

    function renderRanks(container, items, { colors = true, pills = false } = {}) {
        if (!container) return;
        const max = Math.max(1, ...items.map((item) => item.value));
        if (pills) {
            const pillColors = [
                ["#f55706", "#ffffff"],
                ["#003e2d", "#cae5d7"],
                ["#2b0037", "#dccbf5"],
                ["#4f6be0", "#ffffff"],
                ["#fb6b58", "#2b0037"],
            ];
            container.innerHTML = items
                .slice(0, 5)
                .map((item, index) => {
                    const ratio = Math.max(0.18, item.value / max);
                    const [bg, fg] = pillColors[index % pillColors.length];
                    return `<li class="dt-pill-row">
                        <span class="dt-pill-row__idx">${index + 1}</span>
                        <span class="dt-pill-row__bar" style="--w:${ratio.toFixed(3)};--c:${bg};--k:${fg}">
                            <span class="dt-pill-row__name">${escapeHtml(item.name)}</span>
                        </span>
                        <span class="dt-pill-row__val">${escapeHtml(item.label ?? formatNumber(item.value))}</span>
                    </li>`;
                })
                .join("");
            return;
        }
        container.innerHTML = items
            .slice(0, 5)
            .map((item, index) => {
                const ratio = item.value / max;
                const color = colors ? CHIP_COLORS[index % CHIP_COLORS.length] : "ink";
                return `<li class="dt-rank">
                    <span class="dt-rank__idx">${index + 1}</span>
                    <span class="dt-rank__name" title="${escapeHtml(item.name)}">${escapeHtml(
                        item.name,
                    )}</span>
                    <span class="dt-rank__meter dt-rank__meter--${color}" aria-hidden="true">${rankMeter(
                        ratio,
                    )}</span>
                    <span class="dt-rank__val">${escapeHtml(item.label ?? formatNumber(item.value))}</span>
                </li>`;
            })
            .join("");
    }

    function renderMilestones(flags) {
        const container = $("dashMilestones");
        if (!container) return;
        const items = [
            { label: "源码载入", detail: "SOURCE", done: flags.source },
            { label: "结构分析", detail: "AST", done: flags.analyzed },
            { label: "调用追踪", detail: "TRACER", done: flags.traced },
            { label: "执行可视化", detail: "TUTOR", done: flags.tutor },
        ];
        container.innerHTML = items
            .map(
                (item) => `<li class="dt-mile${item.done ? " is-done" : ""}">
                    <span class="dt-mile__dot" aria-hidden="true">${item.done ? "✓" : "·"}</span>
                    <span class="dt-mile__label">${item.label}</span>
                    <span class="dt-mile__detail">${item.detail}</span>
                </li>`,
            )
            .join("");
    }

    function renderMetrics(metrics) {
        const container = $("dashRuntime");
        if (!container) return;
        const waffleColors = ["coral", "lilac", "mint", "blue"];
        const waffle = Array.from({ length: 40 }, (_, index) => {
            const active = index < Math.min(40, 12 + metrics.length * 6);
            return `<i class="${active ? `is-on dt-waffle--${waffleColors[index % 4]}` : ""}"></i>`;
        }).join("");
        container.innerHTML = `<div class="dt-waffle" aria-hidden="true">${waffle}</div>
            <ul class="dt-key">
                ${metrics
                    .map(
                        (item) => `<li class="dt-metric dt-metric--${item.color}">
                            <span class="dt-metric__dot" aria-hidden="true"></span>
                            <span class="dt-metric__label">${escapeHtml(item.label)}</span>
                            <b>${escapeHtml(item.value)}</b>
                        </li>`,
                    )
                    .join("")}
            </ul>`;
    }

    function renderSpark(values) {
        const container = $("dashSpark");
        if (!container) return;
        const numbers = values.length ? values : [2, 5, 3, 7, 4, 8, 5, 9, 6, 8, 7, 10];
        const max = Math.max(1, ...numbers);
        const points = numbers
            .map((value, index) => {
                const x = (index / Math.max(1, numbers.length - 1)) * 100;
                const y = 30 - (value / max) * 26;
                return `${x.toFixed(1)},${y.toFixed(1)}`;
            })
            .join(" ");
        container.innerHTML = `<svg viewBox="0 0 100 32" preserveAspectRatio="none" aria-hidden="true">
            <polyline points="${points}" fill="none" stroke="currentColor" stroke-width="1.6" vector-effect="non-scaling-stroke"></polyline>
            <line x1="0" y1="30.5" x2="100" y2="30.5" stroke="currentColor" stroke-width="0.6" stroke-dasharray="2 3" opacity="0.45"></line>
        </svg>`;
    }

    function renderBottomStrip(stats, flags) {
        const container = $("dashBottomStrip");
        if (!container) return;
        const segments = [
            { cls: "coral", value: formatCompact(stats.loc), label: "LINES" },
            { cls: "yellow", value: formatNumber(stats.functions.length), label: "FUNCS" },
            { cls: "mint", value: flags.traced ? "ON" : "—", label: "TRACER" },
        ];
        container.innerHTML = `${segments
            .map(
                (item) => `<span class="dt-strip__cell dt-strip__cell--${item.cls}">
                    <b>${escapeHtml(item.value)}</b><span>${item.label}</span>
                </span>`,
            )
            .join("")}<a class="dt-strip__cell dt-strip__cell--link" href="/netbrick/">
                <b>C GRAPH</b><span>IN NETBRICK ↗</span>
            </a>`;
    }

    function render(data) {
        if (!state.mounted) initDashboard();
        if (!data) return;
        const stats = parseSource(data.code, data.analysisMap, data.analyzed);
        const flags = {
            source: stats.clean,
            analyzed: Boolean(data.analyzed),
            traced: Boolean(data.traceResult),
            tutor: Boolean(data.tutorReady),
        };

        animateNumber($("dashLoc"), stats.loc);
        setText("dashFile", data.fileName || "未命名");
        setText("dashFunctions", formatNumber(stats.functions.length));
        setText("dashClasses", formatNumber(stats.classes.length));
        setText("dashImports", formatNumber(stats.imports));
        setText("dashBranches", formatNumber(stats.branches));
        setText("dashTickerFile", data.fileName || "未载入源码");
        setText("dashTickerMode", data.isSample ? "内置示例 · 本地规则" : "当前文件 · 本地规则");
        setText(
            "dashTickerState",
            data.analyzed
                ? "AST 已解析"
                : stats.clean
                  ? "等待分析"
                  : "等待载入",
        );
        setText("dashHotValue", stats.hotValue);
        setText(
            "dashHotLabel",
            stats.hasHotspot ? "MS / 热点耗时" : "LINES / 函数规模",
        );
        setText("dashHotName", stats.hotName);
        setText("dashHotMeta", `${stats.hotUnit} · ${stats.hotMeta}`);

        renderBars($("dashFunctionBars"), stats.sortedFunctions);
        renderMilestones(flags);
        renderRanks(
            $("dashTopFunctions"),
            stats.sortedFunctions.slice(0, 5).map((item) => ({
                name: item.name,
                value: item.size,
                label: `${item.size} 行`,
            })),
            { pills: true },
        );
        renderRanks(
            $("dashTopNodes"),
            stats.distributions.map((item) => ({
                name: item.name,
                value: item.value,
                label: formatNumber(item.value),
            })),
            { colors: false },
        );
        setText("dashRuntimeLabel", data.analyzed ? "last analysis" : "source heuristics");
        renderMetrics(stats.metrics);
        renderSpark(
            stats.hasHotspot
                ? (data.analysisMap?.performance?.hotspots || [])
                      .slice(0, 12)
                      .map((item) => Number(item.totalMs) || 0)
                : stats.sortedFunctions.slice(0, 12).map((item) => item.size),
        );
        renderBottomStrip(stats, flags);

        setText("dashFootMeta", `${stats.astNodes} NODES · LOCAL · NO CLOUD`);

        if (state.planet) {
            state.planet.setActivity(
                Math.min(1, stats.functions.length / 14 + stats.astNodes / 160),
            );
            const signature = `${stats.loc}:${stats.functions.length}:${data.analyzed}`;
            if (state.lastCodeSignature && signature !== state.lastCodeSignature) {
                state.planet.pulse();
            }
            state.lastCodeSignature = signature;
        }
    }

    function initClock() {
        const update = () => {
            const element = $("dashClock");
            if (!element) return;
            const now = new Date();
            element.textContent = `${now.toLocaleTimeString("en-GB", {
                hour12: false,
            })} LOCAL`;
        };
        update();
        state.timers.push(window.setInterval(update, 1000));
    }

    function initTheme() {
        const root = $("dtDash");
        const toggle = $("dashThemeToggle");
        if (!root || !toggle) return;
        let theme = "light";
        try {
            theme = localStorage.getItem("dt-dashboard-theme") || "light";
        } catch (error) {
            /* ignore */
        }
        root.dataset.dashTheme = theme;
        toggle.setAttribute(
            "aria-label",
            theme === "dark" ? "切换浅色主题" : "切换深色主题",
        );
        toggle.addEventListener("click", () => {
            const next = root.dataset.dashTheme === "dark" ? "light" : "dark";
            root.dataset.dashTheme = next;
            toggle.setAttribute(
                "aria-label",
                next === "dark" ? "切换浅色主题" : "切换深色主题",
            );
            try {
                localStorage.setItem("dt-dashboard-theme", next);
            } catch (error) {
                /* ignore */
            }
        });
    }

    function initPlanet() {
        const canvas = $("planetCanvas");
        if (!canvas || !window.PlanetGlobe) return;
        state.planet = new window.PlanetGlobe(canvas);
        const stage = $("planetStage");
        stage?.addEventListener("click", (event) => {
            if (event.target.closest("a, button")) return;
            state.planet?.pulse();
        });
    }

    function initDashboard() {
        if (state.mounted) return;
        state.mounted = true;
        initTheme();
        initClock();
        initPlanet();
    }

    window.DeepTracerDashboard = { render, init: initDashboard };
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initDashboard);
    } else {
        initDashboard();
    }
})();
