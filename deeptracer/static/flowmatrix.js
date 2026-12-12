(() => {
    "use strict";

    const SNAPSHOT = window.FLOWMATRIX_CODE || { snippets: {} };
    const SNIPPETS = SNAPSHOT.snippets || {};
    const STORAGE_KEY = "dt-flowmatrix-theme";

    const STATUS_TEXT = {
        implemented: "已实现",
        planned: "尚未实现",
        partial: "部分实现",
        incomplete: "未完成",
    };
    const STATUS_CHIP = {
        implemented: "C",
        planned: "TODO",
        partial: "PART",
        incomplete: "WIP",
    };
    const KIND_LABEL = {
        tensor: "TENSOR",
        meta: "AUTOGRADMETA",
        grad: "GRADNODE",
        accum: "ACCUMULATE",
        engine: "ENGINE",
        leaf: "TENSOR",
        op: "FORWARD OP",
    };

    const OP_H = 154;
    const LEAF_H = 104;
    const GRAD_H = 140;
    const ACC_H = 120;
    const ENGINE_H = 102;

    function node(kind, id, x, y, config) {
        const baseH =
            kind === "op"
                ? OP_H
                : kind === "grad"
                  ? GRAD_H
                  : kind === "accum"
                    ? ACC_H
                    : kind === "engine"
                      ? ENGINE_H
                      : LEAF_H;
        return {
            kind,
            id,
            x,
            y,
            w: config.w || 170,
            h: config.h || baseH,
            title: config.title,
            ptr: config.ptr,
            sub: config.sub || "",
            status: config.status || "implemented",
            code: config.code || "",
            rows: config.rows || [],
            kindLabel: config.kindLabel || KIND_LABEL[kind],
            note: config.note || "",
            primaryLabel: config.primaryLabel || "",
        };
    }

    function row(k, v, code, status) {
        return { k, v, code: code || "", status: status || "implemented" };
    }

    function leaf(id, x, y, config) {
        return node("leaf", id, x, y, {
            title: config.title || id,
            ptr: config.ptr || `Tensor* ${id}`,
            sub: config.sub || "float32 · requires_grad=1",
            status: "implemented",
            code: config.code || "tensor_struct",
            rows: [
                row(
                    "meta",
                    config.meta || "→ AccumulateGrad",
                    config.metaCode || "accumulate_struct",
                    "implemented",
                ),
            ],
            ...config,
        });
    }

    function op(id, x, y, config) {
        return node("op", id, x, y, {
            title: config.title,
            ptr: config.ptr,
            sub: config.sub || "Tensor → AutogradMeta → GradNode",
            status: config.status,
            code: config.code,
            w: config.w,
            h: config.h,
            rows: [
                row("result", config.result, "tensor_struct", "implemented"),
                row("meta", config.meta, "autograd_meta_struct", "implemented"),
                row(
                    "forward",
                    config.forward,
                    config.code,
                    config.status,
                ),
            ],
            ...config,
        });
    }

    function grad(id, x, y, config) {
        return node("grad", id, x, y, {
            title: config.title || "GradNode",
            ptr: config.ptr,
            sub: config.sub || "_apply + _edge[] + saved[]",
            status: config.status,
            code: config.code || "grad_node_struct",
            w: config.w,
            h: config.h,
            rows: [
                row(
                    "apply",
                    config.apply,
                    config.applyCode,
                    config.status,
                ),
                row("edges", config.edges || "Edge*[]", "edge_struct", "implemented"),
                row(
                    "saved",
                    config.saved || "NULL",
                    "grad_node_struct",
                    config.status === "planned" ? "planned" : "implemented",
                ),
            ],
            ...config,
        });
    }

    function accum(id, x, y, config) {
        return node("accum", id, x, y, {
            title: "AccumulateGrad",
            ptr: `AccumulateGrad* ${id}`,
            sub: `target = Tensor* ${config.target}`,
            status: "implemented",
            code: "accumulate_struct",
            w: config.w,
            h: config.h,
            rows: [
                row("target", `Tensor* ${config.target}`, "tensor_struct", "implemented"),
                row("apply", "_accum_apply", "accum_apply", "implemented"),
            ],
            ...config,
        });
    }

    function engine(x, y) {
        return node("engine", "engine", x, y, {
            title: "BackwardEngine",
            ptr: "loss.backward()",
            sub: "拓扑排序 + 链式求导执行",
            status: "planned",
            code: "backward_engine",
            rows: [
                row("entry", "loss.backward()", "backward_engine", "planned"),
                row("topo", "_apply(...) 调用", "base_node_struct", "implemented"),
            ],
        });
    }

    // ------------------------------------------------------------------
    // NetBrick IR -> FlowMatrix pointer model
    // ------------------------------------------------------------------

    function ensurePlannedSnippet(id, title, note) {
        if (!id) return "";
        if (!SNIPPETS[id]) {
            SNIPPETS[id] = {
                id,
                title,
                subtitle: note,
                status: "planned",
                note,
                language: "c",
                file: "",
                startLine: 0,
                endLine: 0,
                code: "",
            };
        }
        return id;
    }

    const BASE_SPECS = {
        Input: {
            label: "Input",
            status: "implemented",
            code: "tensor_struct",
            grad: false,
            note: "NetBrick 图输入，对应一个 Tensor 叶子；默认不累积梯度。",
        },
        Output: {
            label: "Output",
            status: "partial",
            code: "tensor_struct",
            grad: false,
            note: "NetBrick 结构出口；FlowMatrix 当前没有独立的 Output 内核。",
        },
        Linear: {
            label: "Linear",
            grad: true,
            saved: true,
            status: "planned",
            code: "linear_layer",
            gradCode: "matmul_apply",
            gradStatus: "planned",
            gradApply: "_matmul_apply",
            note: "内置 FlowMatrix 快照没有 nn.Linear；前向可拆成 MatMul + Add。",
        },
        ReLU: {
            label: "ReLU",
            grad: true,
            saved: true,
            status: "planned",
            code: "relu_forward",
            gradCode: "relu_apply",
            gradStatus: "planned",
            gradApply: "_relu_apply",
            note: "内置 FlowMatrix 快照没有 ReLU 的 C 实现。",
        },
        Add: {
            label: "Add",
            grad: true,
            saved: false,
            status: "implemented",
            code: "add_forward",
            gradCode: "add_apply",
            gradStatus: "implemented",
            gradApply: "_add_apply",
        },
        Multiply: {
            label: "Multiply",
            grad: true,
            saved: true,
            status: "implemented",
            code: "mul_forward",
            gradCode: "mul_apply",
            gradStatus: "implemented",
            gradApply: "_mul_apply",
        },
        Concat: {
            label: "Concat",
            grad: true,
            saved: true,
            status: "planned",
            code: "concat_forward",
            gradCode: "concat_apply",
            gradStatus: "planned",
            gradApply: "_concat_apply",
            note: "内置 FlowMatrix 快照没有 Concat 的 C 实现。",
        },
    };

    function canonicalOp(op) {
        const text = String(op || "");
        const tail = text.split(".").filter(Boolean).pop();
        return tail || text;
    }

    function specForOp(op, block) {
        const label = block?.label || op || "Op";
        const spec = BASE_SPECS[op];
        if (spec) {
            if (spec.code && spec.code.endsWith("_forward") && !SNIPPETS[spec.code]) {
                ensurePlannedSnippet(
                    spec.code,
                    `${label} 前向`,
                    spec.note || `内置 FlowMatrix 快照没有 ${label} 的 C 实现。`,
                );
            }
            if (spec.gradCode && !SNIPPETS[spec.gradCode]) {
                ensurePlannedSnippet(
                    spec.gradCode,
                    `${label} 反向`,
                    spec.note || `内置 FlowMatrix 快照没有 ${label} 的反向实现。`,
                );
            }
            return { ...spec, label };
        }
        const slug =
            String(op || "op")
                .toLowerCase()
                .replace(/[^a-z0-9]+/g, "_")
                .replace(/^_+|_+$/g, "") || "op";
        const code = ensurePlannedSnippet(
            `${slug}_forward`,
            `${label} 前向`,
            `内置 FlowMatrix 快照没有 ${label} 的 C 定义。`,
        );
        const gradCode = ensurePlannedSnippet(
            `${slug}_apply`,
            `${label} 反向`,
            `内置 FlowMatrix 快照没有 ${label} 的反向实现。`,
        );
        return {
            label,
            grad: true,
            saved: true,
            status: "planned",
            code,
            gradCode,
            gradStatus: "planned",
            gradApply: `_${slug}_apply`,
            note: `内置 FlowMatrix 快照没有 ${label} 的 C 实现。`,
        };
    }

    function shortId(id) {
        return String(id || "t")
            .replace(/[^A-Za-z0-9_]/g, "_")
            .slice(0, 14);
    }

    function shapeFor(analysisById, nodeId) {
        const info = analysisById.get(nodeId);
        const out = (info?.ports || []).find((port) => port.io === "out");
        if (!out?.shape) return "";
        const values = out.shape.map((value) => (value == null ? "?" : value));
        return `[${values.join(", ")}]`;
    }

    function buildNetbrickModel(payload) {
        const ir = payload?.ir;
        const rawNodes = Array.isArray(ir?.graph?.nodes) ? ir.graph.nodes : [];
        const rawEdges = Array.isArray(ir?.graph?.edges) ? ir.graph.edges : [];
        if (!ir || rawNodes.length === 0) return null;

        const catalog = Array.isArray(payload?.catalog) ? payload.catalog : [];
        const blockByOp = new Map(catalog.map((block) => [block.op, block]));
        const analysisById = new Map(
            (payload?.analysis?.nodes || []).map((item) => [item.node_id, item]),
        );
        const byId = new Map(rawNodes.map((item) => [item.id, item]));
        const preds = new Map(rawNodes.map((item) => [item.id, []]));
        const succs = new Map(rawNodes.map((item) => [item.id, []]));
        rawEdges.forEach((edge) => {
            const sourceId = edge?.source?.node_id;
            const targetId = edge?.target?.node_id;
            if (!byId.has(sourceId) || !byId.has(targetId)) return;
            preds.get(targetId).push(sourceId);
            succs.get(sourceId).push(targetId);
        });

        // Longest-path layering; falls back to source order if the IR is cyclic.
        const indeg = new Map(rawNodes.map((item) => [item.id, preds.get(item.id).length]));
        const layer = new Map(rawNodes.map((item) => [item.id, 0]));
        const visited = new Set();
        const queue = rawNodes
            .filter((item) => indeg.get(item.id) === 0)
            .map((item) => item.id);
        while (queue.length) {
            const id = queue.shift();
            if (visited.has(id)) continue;
            visited.add(id);
            for (const child of succs.get(id) || []) {
                layer.set(child, Math.max(layer.get(child) || 0, (layer.get(id) || 0) + 1));
                indeg.set(child, (indeg.get(child) || 0) - 1);
                if (indeg.get(child) === 0) queue.push(child);
            }
        }
        rawNodes.forEach((item, index) => {
            if (!visited.has(item.id)) layer.set(item.id, index);
        });

        const byLayer = new Map();
        rawNodes.forEach((item) => {
            const level = layer.get(item.id) || 0;
            if (!byLayer.has(level)) byLayer.set(level, []);
            byLayer.get(level).push(item);
        });
        byLayer.forEach((list) => list.sort((a, b) => String(a.id).localeCompare(String(b.id))));
        const rowIndex = new Map();
        byLayer.forEach((list) =>
            list.forEach((item, index) => rowIndex.set(item.id, index)),
        );

        const framework =
            ir.target_framework === "paddle" ? "PaddlePaddle" : "PyTorch";
        const modelNodes = [];
        const modelEdges = [];
        const tensorByNode = new Map();
        const metaByNode = new Map();
        const gradByNode = new Map();
        const specByNode = new Map();
        const opKeyByNode = new Map();
        const DATA_X = 370;
        const STAGE_GAP = 220;
        const TENSOR_W = 190;
        const TENSOR_H = 164;
        let maxLevel = 0;
        let maxTensorBottom = 0;

        function shapeForNode(item) {
            const shape = shapeFor(analysisById, item.id);
            if (shape) return shape;
            const sample = item.params?.sample_shape;
            if (Array.isArray(sample)) {
                return `[${sample.map((value) => (value == null ? "?" : value)).join(", ")}]`;
            }
            return "";
        }

        // 1. Explicit Tensor nodes: every NetBrick node produces one tensor.
        rawNodes.forEach((item) => {
            const opKey = canonicalOp(item.op);
            const block = blockByOp.get(item.op);
            const spec = specForOp(opKey, block);
            const level = layer.get(item.id) || 0;
            maxLevel = Math.max(maxLevel, level);
            const rowPos = rowIndex.get(item.id) || 0;
            const x = DATA_X + level * STAGE_GAP;
            const y = 40 + rowPos * 230;
            const short = shortId(item.id);
            const predNames =
                (preds.get(item.id) || []).map((id) => shortId(id)).join(", ") || "—";
            const shape = shapeForNode(item);
            const hasGrad = opKey !== "Input" && opKey !== "Output";
            const isInput = opKey === "Input";
            const rows = [
                row("data", "void* data", "tensor_struct"),
                row("shape", shape || "—", "tensor_struct"),
                row(
                    "meta",
                    hasGrad ? `AutogradMeta* m_${short}` : "NULL",
                    hasGrad ? "autograd_meta_struct" : "tensor_struct",
                ),
                row(
                    "created_by",
                    isInput ? "_new_tensor(...)" : `${spec.label}(${predNames})`,
                    isInput ? "tensor_new" : spec.code,
                    isInput ? "implemented" : spec.status,
                ),
            ];
            if (opKey === "Linear") {
                rows.push(
                    row("params", "W, b · requires_grad", "tensor_struct", "implemented"),
                    row("calc", "MatMul(x, W)", "matmul_forward", "planned"),
                    row("calc", "Add(·, b)", "add_forward", "implemented"),
                );
            }
            if (item.region_refs && Object.keys(item.region_refs).length) {
                rows.push(
                    row(
                        "regions",
                        Object.keys(item.region_refs).join(" / "),
                        "",
                        "planned",
                    ),
                );
            }
            const tensorNode = node("tensor", `t:${item.id}`, x, y, {
                title: "Tensor",
                ptr: `Tensor* t_${short}`,
                sub: `${spec.label} · ${shape || "shape unknown"}`,
                status: isInput ? "implemented" : spec.status,
                code: "tensor_struct",
                rows,
                h: 90 + rows.length * 18,
                w: TENSOR_W,
                kindLabel: "TENSOR",
            });
            tensorByNode.set(item.id, tensorNode);
            specByNode.set(item.id, spec);
            opKeyByNode.set(item.id, opKey);
            modelNodes.push(tensorNode);
            maxTensorBottom = Math.max(maxTensorBottom, tensorNode.y + tensorNode.h);
        });

        const metaY = maxTensorBottom + 80;
        const gradY = metaY + 180;

        // 2. AutogradMeta and GradNode nodes for every differentiable tensor.
        rawNodes.forEach((item) => {
            const opKey = opKeyByNode.get(item.id);
            const spec = specByNode.get(item.id);
            const tensorNode = tensorByNode.get(item.id);
            if (!tensorNode || opKey === "Input" || opKey === "Output" || !spec.grad) {
                return;
            }
            const short = shortId(item.id);
            const predIds = preds.get(item.id) || [];
            const predNames = predIds.map((id) => shortId(id)).join(", ") || "—";
            const gradPredIds = predIds.filter((id) => {
                const key = canonicalOp(byId.get(id)?.op);
                return key !== "Input" && key !== "Output";
            });
            const gradPredNames =
                gradPredIds.map((id) => shortId(id)).join(", ") || "—";

            const metaNode = node("meta", `m:${item.id}`, tensorNode.x + 5, metaY, {
                title: "AutogradMeta",
                ptr: `AutogradMeta* m_${short}`,
                sub: "requires_grad=1 · output_nr=0",
                status: "implemented",
                code: "autograd_meta_struct",
                rows: [
                    row("grad", "float* grad", "autograd_meta_struct"),
                    row("grad_node", `→ GradNode* g_${short}`, "autograd_meta_struct"),
                    row("requires_grad", "1", "autograd_meta_struct"),
                ],
                h: 144,
                w: 185,
                kindLabel: "AUTOGRADMETA",
            });

            const gradNode = grad(`g:${item.id}`, tensorNode.x, gradY, {
                title: `${spec.label}Backward`,
                ptr: `GradNode* g_${short}`,
                sub: `BaseNode + _edge[${gradPredIds.length}] + saved[]`,
                status: spec.gradStatus || spec.status,
                apply: spec.gradApply || `_${String(opKey).toLowerCase()}_apply`,
                applyCode: spec.gradCode,
                edges: `Edge*[${gradPredIds.length}] → ${gradPredNames}`,
                saved:
                    opKey === "Linear"
                        ? "x, W"
                        : opKey === "Multiply"
                          ? "other operand"
                          : opKey === "ReLU"
                            ? "input mask"
                            : "NULL",
                code: "grad_node_struct",
                w: 190,
                h: 146,
            });

            metaNode.ownerId = tensorNode.id;
            gradNode.ownerId = tensorNode.id;
            metaByNode.set(item.id, metaNode);
            gradByNode.set(item.id, gradNode);
            modelNodes.push(metaNode, gradNode);
        });

        const paramDefs = [];
        rawNodes
            .filter((item) => opKeyByNode.get(item.id) === "Linear")
            .forEach((item) => {
                const params = item.params || {};
                const inF = params.in_features;
                const outF = params.out_features;
                paramDefs.push({
                    item,
                    key: "W",
                    shape: inF != null && outF != null ? `[${inF}, ${outF}]` : "—",
                });
                if (params.bias !== false) {
                    paramDefs.push({
                        item,
                        key: "b",
                        shape: outF != null ? `[${outF}]` : "—",
                    });
                }
            });

        // 3. Leaf parameter tensors point directly at AccumulateGrad.
        paramDefs.forEach((param, slot) => {
            const linearTensor = tensorByNode.get(param.item.id);
            if (!linearTensor) return;
            const short = shortId(param.item.id);
            const px = 30;
            const py = 40 + slot * 190;
            const paramId = `p:${param.item.id}:${param.key}`;
            const accId = `a:${param.item.id}:${param.key}`;
            const paramTensor = node("tensor", paramId, px, py, {
                title: "Tensor",
                ptr: `Tensor* ${param.key}_${short}`,
                sub: `parameter · ${param.shape} · requires_grad=1`,
                status: "implemented",
                code: "tensor_struct",
                rows: [
                    row("data", "void* data", "tensor_struct"),
                    row("shape", param.shape, "tensor_struct"),
                    row("meta", `→ AccumulateGrad* ${accId}`, "accumulate_struct"),
                    row("created_by", "_new_tensor(...)", "tensor_new"),
                ],
                h: 164,
                w: 155,
                kindLabel: "TENSOR",
            });
            const accumNode = accum(accId, px + 175, py + 20, {
                target: `${param.key}_${short}`,
                w: 150,
                h: 120,
            });
            accumNode.ownerId = paramTensor.id;
            modelNodes.push(paramTensor, accumNode);
            modelEdges.push(
                { from: paramTensor.id, to: linearTensor.id, kind: "data", label: param.key },
                { from: paramTensor.id, to: accumNode.id, kind: "meta", label: "autograd_meta" },
            );
            if (gradByNode.has(param.item.id)) {
                modelEdges.push({
                    from: gradByNode.get(param.item.id).id,
                    to: accumNode.id,
                    kind: "grad",
                    label: `${param.key}.grad`,
                });
            }
        });

        // 4. Data edges between tensors, followed by explicit pointer edges.
        rawEdges.forEach((edge) => {
            const sourceId = edge?.source?.node_id;
            const targetId = edge?.target?.node_id;
            if (!byId.has(sourceId) || !byId.has(targetId)) return;
            modelEdges.push({
                from: `t:${sourceId}`,
                to: `t:${targetId}`,
                kind: "data",
            });
        });

        metaByNode.forEach((metaNode, nodeId) => {
            const gradNode = gradByNode.get(nodeId);
            modelEdges.push(
                {
                    from: `t:${nodeId}`,
                    to: metaNode.id,
                    kind: "meta",
                    label: "autograd_meta",
                },
                {
                    from: metaNode.id,
                    to: gradNode.id,
                    kind: "meta",
                    label: "grad_node",
                },
            );
        });

        rawNodes.forEach((item) => {
            const gradNode = gradByNode.get(item.id);
            if (!gradNode) return;
            const spec = specByNode.get(item.id);
            (preds.get(item.id) || []).forEach((predId, index) => {
                const sourceGrad = gradByNode.get(predId);
                if (sourceGrad) {
                    modelEdges.push({
                        from: gradNode.id,
                        to: sourceGrad.id,
                        kind: "grad",
                        label: `Edge[${index}]`,
                    });
                }
                if (spec.saved) {
                    modelEdges.push({
                        from: gradNode.id,
                        to: `t:${predId}`,
                        kind: "saved",
                        label: `saved[${index}]`,
                    });
                }
            });
        });

        // 5. Planned backward engine entry.
        if (gradByNode.size) {
            const lastGrad = [...gradByNode.values()].sort((a, b) => b.x - a.x)[0];
            const engineNode = engine(DATA_X + (maxLevel + 1) * STAGE_GAP, gradY);
            modelNodes.push(engineNode);
            modelEdges.push({
                from: engineNode.id,
                to: lastGrad.id,
                kind: "entry",
                label: "backward()",
            });
        }

        const name = ir.graph_meta?.name || "未命名网络";
        const valid = payload?.analysis?.valid;
        return {
            title: name,
            sub: `${framework} · ${rawNodes.length} 节点 · ${rawEdges.length} 连线${valid === false ? " · 结构异常" : ""}`,
            nodes: modelNodes,
            edges: modelEdges,
            net: {
                name,
                framework,
                nodes: rawNodes.length,
                flows: rawEdges.length,
                valid,
                view: payload?.view?.label || "根图",
            },
        };
    }

    const EMPTY_MODEL = {
        title: "C 计算图",
        sub: "从 NetBrick 打开当前网络",
        nodes: [],
        edges: [],
        net: null,
    };

    const state = {
        model: EMPTY_MODEL,
        showPointers: true,
        showSaved: false,
        showParams: true,
        onlyImplemented: false,
        selectedNodeId: null,
        selectedCodeId: null,
        selectedFromIndex: false,
        suppressClick: false,
        scale: 1,
        tx: 0,
        ty: 0,
        userMoved: false,
        worldW: 0,
        worldH: 0,
        visibleNodes: [],
        visibleEdges: [],
        fitScale: 1,
        initialPositions: new Map(),
    };

    const el = {};

    function cacheElements() {
        const ids = [
            "fgApp",
            "fgClock",
            "fgTheme",
            "fgEmbedClose",
            "fgNetName",
            "fgNetSub",
            "fgNetNodes",
            "fgNetEdges",
            "fgNetTarget",
            "fgCanvasEmpty",
            "fgPointers",
            "fgSaved",
            "fgParams",
            "fgOnlyImpl",
            "fgIndexCount",
            "fgSearch",
            "fgIndexList",
            "fgGraphTitle",
            "fgGraphSub",
            "fgStats",
            "fgCanvas",
            "fgWorld",
            "fgEdges",
            "fgNodes",
            "fgTicker",
            "fgCodePanel",
            "fgCodeKind",
            "fgCodeTitle",
            "fgCodePtr",
            "fgCodeClose",
            "fgCodeTabs",
            "fgCodeStatus",
            "fgCodeScroll",
            "fgCodeGutter",
            "fgCodePre",
            "fgCodeFile",
            "fgCopy",
            "fgRailResize",
            "fgCodeResize",
        ];
        ids.forEach((id) => {
            el[id] = document.getElementById(id);
        });
    }

    function escapeHtml(value) {
        return String(value)
            .replaceAll("&", "&amp;")
            .replaceAll("<", "&lt;")
            .replaceAll(">", "&gt;")
            .replaceAll('"', "&quot;")
            .replaceAll("'", "&#39;");
    }

    function escapeAttr(value) {
        return escapeHtml(value).replaceAll("\n", "&#10;");
    }

    function unique(values) {
        return [...new Set(values.filter(Boolean))];
    }

    function statusLabel(status) {
        return STATUS_TEXT[status] || status;
    }

    function nodeById(id) {
        return state.model.nodes.find((item) => item.id === id);
    }

    function snippetById(id) {
        return id ? SNIPPETS[id] : null;
    }

    function shortTitle(id) {
        const snippet = snippetById(id);
        if (!snippet) return id;
        return snippet.title;
    }

    function renderNetworkInfo() {
        const net = state.model.net;
        if (!el.fgNetName) return;
        el.fgNetName.textContent = net?.name || "等待 NetBrick 网络";
        const validity =
            net?.valid === true
                ? "结构可用"
                : net?.valid === false
                  ? "结构检查未通过"
                  : "未验证";
        el.fgNetSub.textContent = net
            ? `${net.framework} · ${validity} · ${net.view || "根图"}`
            : "从 NetBrick 的 C 计算图入口打开";
        el.fgNetNodes.textContent = String(net?.nodes || 0);
        el.fgNetEdges.textContent = String(net?.flows || 0);
        el.fgNetTarget.textContent = net ? net.framework : "—";
    }

    function loadPayload(payload) {
        const model = buildNetbrickModel(payload);
        state.model = model || EMPTY_MODEL;
        state.initialPositions = new Map(
            state.model.nodes.map((item) => [item.id, { x: item.x, y: item.y }]),
        );
        state.selectedNodeId = null;
        state.selectedCodeId = null;
        state.userMoved = false;
        renderNetworkInfo();
        renderGraph({ fit: true });
        renderEmptyCode();
        el.fgCodePanel.classList.remove("is-open");
        if (typeof buildIndex === "function") buildIndex();
        const focusId = payload?.focusNodeId
            ? nodeById(payload.focusNodeId)
                ? payload.focusNodeId
                : nodeById(`t:${payload.focusNodeId}`)
                    ? `t:${payload.focusNodeId}`
                    : null
            : null;
        if (focusId) {
            const item = nodeById(focusId);
            const creation = item.rows.find((entry) => entry.k === "created_by");
            window.setTimeout(() => {
                selectNode(focusId, creation?.code || item.code);
                focusNode(focusId);
            }, 120);
            return;
        }
        const hashState = readHash();
        if (hashState.node) {
            const item = nodeById(hashState.node);
            if (item) {
                window.setTimeout(() => selectNode(hashState.node, hashState.code || item.code), 80);
            }
        } else if (hashState.code) {
            openCode(hashState.code, null, { fromHash: true });
        }
    }

    // ------------------------------------------------------------------
    // clock + theme
    // ------------------------------------------------------------------

    function tickClock() {
        if (!el.fgClock) return;
        const now = new Date();
        el.fgClock.textContent =
            now.toLocaleTimeString("en-GB", { hour12: false }) + " LOCAL";
    }

    function applyTheme(theme) {
        const next = theme === "dark" ? "dark" : "light";
        if (el.fgApp) el.fgApp.dataset.theme = next;
        if (el.fgTheme) {
            el.fgTheme.setAttribute(
                "aria-label",
                next === "dark" ? "切换到浅色主题" : "切换到深色主题",
            );
        }
    }

    function initTheme() {
        // The C graph is a NetBrick sub-view; NetBrick itself is light-only.
        applyTheme("light");
    }

    // ------------------------------------------------------------------
    // graph rendering
    // ------------------------------------------------------------------

    function visibleGraph() {
        const scenario = state.model;
        const hiddenKinds = state.showPointers
            ? new Set()
            : new Set(["meta", "grad", "accum", "engine"]);
        let nodes = scenario.nodes.filter((item) => {
            if (hiddenKinds.has(item.kind)) return false;
            if (!state.showParams && (item.id.startsWith("p:") || item.id.startsWith("a:"))) {
                return false;
            }
            if (state.onlyImplemented && item.status === "planned") return false;
            return true;
        });
        const visibleIds = new Set(nodes.map((item) => item.id));
        nodes = nodes.filter((item) => !item.ownerId || visibleIds.has(item.ownerId));
        const nodeIds = new Set(nodes.map((item) => item.id));
        const edges = scenario.edges.filter((edge) => {
            if (!nodeIds.has(edge.from) || !nodeIds.has(edge.to)) return false;
            if (!state.showPointers && edge.kind !== "data") return false;
            if (edge.kind === "saved" && !state.showSaved) return false;
            if (!state.showPointers && edge.kind === "saved") return false;
            const source = nodeById(edge.from);
            const target = nodeById(edge.to);
            if (state.onlyImplemented && (source?.status === "planned" || target?.status === "planned")) {
                return false;
            }
            return true;
        });
        return { nodes, edges };
    }

    function nodeMarkup(item) {
        const rows = item.rows
            .map((entry) => {
                const codeAttr = entry.code
                    ? ` data-code="${escapeAttr(entry.code)}"`
                    : "";
                return `<button type="button" class="fg-row" data-status="${entry.status}"${codeAttr}>
                    <span class="fg-row__k">${escapeHtml(entry.k)}</span>
                    <span class="fg-row__v">${escapeHtml(entry.v)}</span>
                </button>`;
            })
            .join("");
        return `<article class="fg-node fg-node--${item.kind} is-${item.status}" data-node-id="${escapeAttr(item.id)}" style="left:${item.x}px;top:${item.y}px;width:${item.w}px;height:${item.h}px">
            <header class="fg-node__head" data-code="${escapeAttr(item.code)}" title="查看 ${escapeAttr(shortTitle(item.code))}">
                <span class="fg-node__kind">${escapeHtml(item.kindLabel)}</span>
                <span class="fg-node__chip">${STATUS_CHIP[item.status] || item.status}</span>
            </header>
            <div class="fg-node__body">
                <div class="fg-node__title">${escapeHtml(item.title)}</div>
                <div class="fg-node__ptr">${escapeHtml(item.ptr)}</div>
                ${rows ? `<div class="fg-node__rows">${rows}</div>` : ""}
            </div>
        </article>`;
    }

    function anchorPoints(from, to) {
        const fromCx = from.x + from.w / 2;
        const fromCy = from.y + from.h / 2;
        const toCx = to.x + to.w / 2;
        const toCy = to.y + to.h / 2;

        if (to.x >= from.x + from.w) {
            return {
                x1: from.x + from.w,
                y1: fromCy,
                x2: to.x,
                y2: toCy,
                axis: "h",
                dir: 1,
            };
        }
        if (to.x + to.w <= from.x) {
            return {
                x1: from.x,
                y1: fromCy,
                x2: to.x + to.w,
                y2: toCy,
                axis: "h",
                dir: -1,
            };
        }
        if (toCy >= fromCy) {
            return {
                x1: fromCx,
                y1: from.y + from.h,
                x2: toCx,
                y2: to.y,
                axis: "v",
                dir: 1,
            };
        }
        return {
            x1: fromCx,
            y1: from.y,
            x2: toCx,
            y2: to.y + to.h,
            axis: "v",
            dir: -1,
        };
    }

    function edgePath(edge, from, to) {
        const a = anchorPoints(from, to);
        const { x1, y1, x2, y2, axis, dir } = a;

        if (edge.lane === "bottom") {
            const laneY = state.worldH - 14;
            const targetY = to.y + to.h;
            return {
                d: `M ${x1} ${y1} C ${x1} ${y1 + 30}, ${x1} ${laneY}, ${x1 + 24} ${laneY} L ${x2 - 24} ${laneY} C ${x2} ${laneY}, ${x2} ${targetY + 30}, ${x2} ${targetY}`,
                mx: (x1 + x2) / 2,
                my: laneY - 3,
                endX: x2,
                endY: targetY,
            };
        }

        if (edge.kind === "grad" && axis === "h" && dir === -1) {
            const laneY = Math.max(from.y + from.h, to.y + to.h) + 24;
            return {
                d: `M ${x1} ${y1} C ${x1} ${laneY}, ${x2} ${laneY}, ${x2} ${y2}`,
                mx: (x1 + x2) / 2,
                my: laneY,
                endX: x2,
                endY: y2,
            };
        }

        if (axis === "h") {
            const midX = (x1 + x2) / 2;
            return {
                d: `M ${x1} ${y1} C ${midX} ${y1}, ${midX} ${y2}, ${x2} ${y2}`,
                mx: midX,
                my: (y1 + y2) / 2,
                endX: x2,
                endY: y2,
            };
        }

        const midY = (y1 + y2) / 2;
        return {
            d: `M ${x1} ${y1} C ${x1} ${midY}, ${x2} ${midY}, ${x2} ${y2}`,
            mx: (x1 + x2) / 2,
            my: midY,
            endX: x2,
            endY: y2,
        };
    }

    function edgeMarkup(edge, from, to) {
        const geometry = edgePath(edge, from, to);
        const label = edge.label
            ? `<text class="fg-edge-label fg-edge-label--${edge.kind}" x="${geometry.mx}" y="${geometry.my - 5}" text-anchor="middle">${escapeHtml(edge.label)}</text>`
            : "";
        return `<g class="fg-edge-group" data-edge-from="${escapeAttr(edge.from)}" data-edge-to="${escapeAttr(edge.to)}">
            <path class="fg-edge fg-edge--${edge.kind}" d="${geometry.d}"></path>
            <circle class="fg-edge-dot fg-edge-dot--${edge.kind}" cx="${geometry.endX}" cy="${geometry.endY}" r="2.6"></circle>
            ${label}
        </g>`;
    }

    function computeWorld(nodes) {
        let maxX = 0;
        let maxY = 0;
        nodes.forEach((item) => {
            maxX = Math.max(maxX, item.x + item.w);
            maxY = Math.max(maxY, item.y + item.h);
        });
        state.worldW = maxX + 50;
        state.worldH = maxY + 50;
        el.fgEdges.setAttribute("width", String(state.worldW));
        el.fgEdges.setAttribute("height", String(state.worldH));
        el.fgNodes.style.width = `${state.worldW}px`;
        el.fgNodes.style.height = `${state.worldH}px`;
    }

    function renderStats(nodes, edges) {
        const implemented = nodes.filter((item) => item.status === "implemented").length;
        const planned = nodes.filter((item) => item.status === "planned").length;
        const items = [
            { value: nodes.length, label: "NODES" },
            { value: edges.length, label: "POINTERS" },
            { value: implemented, label: "C READY" },
            { value: planned, label: "TODO" },
        ];
        el.fgStats.innerHTML = items
            .map(
                (item) =>
                    `<span class="fg-stat"><b>${item.value}</b><span>${item.label}</span></span>`,
            )
            .join("");
    }

    function renderTicker(nodes) {
        if (!nodes.length) {
            const waiting = "WAITING FOR NETBRICK IR · Tensor* → AutogradMeta* → GradNode* → Edge* → AccumulateGrad* · APACHE-2.0 · READ-ONLY SNAPSHOT";
            el.fgTicker.innerHTML = `<span class="fg-ticker__track"><span>${escapeHtml(waiting)}</span><span aria-hidden="true">${escapeHtml(waiting)}</span></span>`;
            return;
        }
        const ready = nodes
            .filter((item) => item.status === "implemented")
            .map((item) => shortTitle(item.code))
            .slice(0, 8)
            .join(" · ");
        const text = `Tensor* → AutogradMeta* → GradNode* → Edge* → AccumulateGrad* · ${ready} · Apache-2.0 · read-only snapshot`;
        el.fgTicker.innerHTML = `<span class="fg-ticker__track"><span>${escapeHtml(text)}</span><span aria-hidden="true">${escapeHtml(text)}</span></span>`;
    }

    function renderEdges(nodes = state.visibleNodes) {
        const byId = new Map(nodes.map((item) => [item.id, item]));
        el.fgEdges.innerHTML = state.visibleEdges
            .map((edge) => {
                const from = byId.get(edge.from);
                const to = byId.get(edge.to);
                return from && to ? edgeMarkup(edge, from, to) : "";
            })
            .join("");
    }

    function renderGraph({ fit = false } = {}) {
        const scenario = state.model;
        const { nodes, edges } = visibleGraph();
        state.visibleNodes = nodes;
        state.visibleEdges = edges;

        el.fgGraphTitle.textContent = scenario.title;
        el.fgGraphSub.textContent =
            (state.showPointers ? "" : "算子视图 · ") + scenario.sub;

        const empty = nodes.length === 0;
        if (el.fgCanvasEmpty) {
            el.fgCanvasEmpty.hidden = !empty;
        }
        if (empty) {
            el.fgNodes.innerHTML = "";
            el.fgEdges.innerHTML = "";
            renderStats([], []);
            renderTicker([]);
            state.worldW = 100;
            state.worldH = 100;
            return;
        }

        computeWorld(nodes);
        el.fgNodes.innerHTML = nodes.map(nodeMarkup).join("");

        renderEdges(nodes);

        renderStats(nodes, edges);
        renderTicker(nodes);

        if (state.selectedNodeId && !byId.has(state.selectedNodeId)) {
            state.selectedNodeId = null;
            state.selectedCodeId = null;
        }

        if (fit || !state.userMoved) {
            fitView();
        } else {
            applyTransform();
        }

        if (state.selectedNodeId) {
            applySelection(state.selectedNodeId);
        }
    }

    // ------------------------------------------------------------------
    // pan / zoom
    // ------------------------------------------------------------------

    function applyTransform() {
        el.fgWorld.style.transform = `translate(${state.tx}px, ${state.ty}px) scale(${state.scale})`;
    }

    function fitView() {
        const width = el.fgCanvas.clientWidth;
        const height = el.fgCanvas.clientHeight;
        if (!width || !height || !state.worldW || !state.worldH) return;
        const next = Math.min(
            (width - 54) / state.worldW,
            (height - 54) / state.worldH,
            1.05,
        );
        const minScale = window.innerWidth < 620 ? 0.22 : 0.42;
        state.scale = Math.max(minScale, next);
        state.fitScale = state.scale;
        state.tx = (width - state.worldW * state.scale) / 2;
        state.ty = (height - state.worldH * state.scale) / 2;
        state.userMoved = false;
        applyTransform();
    }

    function zoomAt(clientX, clientY, factor) {
        const rect = el.fgCanvas.getBoundingClientRect();
        const px = clientX - rect.left;
        const py = clientY - rect.top;
        const nextScale = Math.max(0.25, Math.min(2.2, state.scale * factor));
        const ratio = nextScale / state.scale;
        state.tx = px - (px - state.tx) * ratio;
        state.ty = py - (py - state.ty) * ratio;
        state.scale = nextScale;
        state.userMoved = true;
        applyTransform();
    }

    function zoomCenter(factor) {
        const rect = el.fgCanvas.getBoundingClientRect();
        zoomAt(rect.left + rect.width / 2, rect.top + rect.height / 2, factor);
    }

    function initPanZoom() {
        let drag = null;
        el.fgCanvas.addEventListener("pointerdown", (event) => {
            if (event.button !== 0) return;
            if (event.target.closest(".fg-node")) return;
            drag = {
                x: event.clientX,
                y: event.clientY,
                tx: state.tx,
                ty: state.ty,
                pointerId: event.pointerId,
            };
            el.fgCanvas.setPointerCapture(event.pointerId);
            state.userMoved = true;
        });
        el.fgCanvas.addEventListener("pointermove", (event) => {
            if (!drag || event.pointerId !== drag.pointerId) return;
            state.tx = drag.tx + event.clientX - drag.x;
            state.ty = drag.ty + event.clientY - drag.y;
            applyTransform();
        });
        const endDrag = (event) => {
            if (!drag) return;
            if (el.fgCanvas.hasPointerCapture(drag.pointerId)) {
                el.fgCanvas.releasePointerCapture(drag.pointerId);
            }
            drag = null;
        };
        el.fgCanvas.addEventListener("pointerup", endDrag);
        el.fgCanvas.addEventListener("pointercancel", endDrag);

        el.fgCanvas.addEventListener(
            "wheel",
            (event) => {
                event.preventDefault();
                zoomAt(event.clientX, event.clientY, event.deltaY < 0 ? 1.1 : 0.9);
            },
            { passive: false },
        );

        document.querySelector(".fg-zoom").addEventListener("click", (event) => {
            const button = event.target.closest("button");
            if (!button) return;
            const action = button.dataset.zoom;
            if (action === "in") zoomCenter(1.18);
            else if (action === "out") zoomCenter(0.85);
            else if (action === "layout") {
                state.model.nodes.forEach((item) => {
                    const initial = state.initialPositions.get(item.id);
                    if (initial) {
                        item.x = initial.x;
                        item.y = initial.y;
                    }
                });
                state.userMoved = false;
                renderGraph({ fit: true });
            } else fitView();
        });

        el.fgCanvas.addEventListener("keydown", (event) => {
            if (event.key === "0") {
                event.preventDefault();
                fitView();
            } else if (event.key === "+" || event.key === "=") {
                event.preventDefault();
                zoomCenter(1.15);
            } else if (event.key === "-") {
                event.preventDefault();
                zoomCenter(0.87);
            } else if (event.key === "Escape") {
                clearSelection();
            }
        });

        let resizeTimer = 0;
        const observer = new ResizeObserver(() => {
            window.clearTimeout(resizeTimer);
            resizeTimer = window.setTimeout(() => {
                if (!state.userMoved) {
                    fitView();
                } else {
                    const width = el.fgCanvas.clientWidth;
                    const height = el.fgCanvas.clientHeight;
                    state.tx = Math.min(state.tx, width - 100);
                    state.ty = Math.min(state.ty, height - 100);
                    applyTransform();
                }
            }, 120);
        });
        observer.observe(el.fgCanvas);
    }

    // ------------------------------------------------------------------
    // selection + highlighting
    // ------------------------------------------------------------------

    function connectedEdges(nodeId) {
        return [...el.fgEdges.querySelectorAll(".fg-edge-group")].filter(
            (group) =>
                group.dataset.edgeFrom === nodeId || group.dataset.edgeTo === nodeId,
        );
    }

    function applySelection(nodeId) {
        el.fgNodes.querySelectorAll(".fg-node").forEach((element) => {
            element.classList.toggle("is-selected", element.dataset.nodeId === nodeId);
        });
        const related = new Set();
        connectedEdges(nodeId).forEach((group) => {
            related.add(group);
            group.classList.add("is-active");
        });
        el.fgEdges.querySelectorAll(".fg-edge-group").forEach((group) => {
            group.classList.toggle("is-dimmed", !related.has(group));
            if (!related.has(group)) group.classList.remove("is-active");
        });
        const neighbours = new Set([nodeId]);
        related.forEach((group) => {
            neighbours.add(group.dataset.edgeFrom);
            neighbours.add(group.dataset.edgeTo);
        });
        el.fgNodes.querySelectorAll(".fg-node").forEach((element) => {
            element.classList.toggle(
                "is-dimmed",
                !neighbours.has(element.dataset.nodeId),
            );
        });
    }

    function clearSelection() {
        state.selectedNodeId = null;
        state.selectedCodeId = null;
        state.selectedFromIndex = false;
        el.fgNodes.querySelectorAll(".fg-node").forEach((element) => {
            element.classList.remove("is-selected", "is-dimmed");
        });
        el.fgEdges.querySelectorAll(".fg-edge-group").forEach((group) => {
            group.classList.remove("is-active", "is-dimmed");
        });
        renderEmptyCode();
        writeHash();
    }

    function selectNode(nodeId, codeId) {
        const item = nodeById(nodeId);
        if (!item) return;
        state.selectedNodeId = nodeId;
        state.selectedFromIndex = false;
        applySelection(nodeId);
        openCode(codeId || item.code, nodeId);
        writeHash();
    }

    function focusNode(nodeId) {
        const item = nodeById(nodeId);
        if (!item) return;
        const width = el.fgCanvas.clientWidth;
        const height = el.fgCanvas.clientHeight;
        state.scale = Math.max(0.82, Math.min(1.35, state.scale));
        state.tx = width / 2 - (item.x + item.w / 2) * state.scale;
        state.ty = height / 2 - (item.y + item.h / 2) * state.scale;
        state.userMoved = true;
        applyTransform();
    }

    function initNodeEvents() {
        el.fgNodes.addEventListener("click", (event) => {
            if (state.suppressClick) {
                state.suppressClick = false;
                event.stopPropagation();
                return;
            }
            const rowElement = event.target.closest(".fg-row");
            const nodeElement = event.target.closest(".fg-node");
            if (!nodeElement) return;
            event.stopPropagation();
            const nodeId = nodeElement.dataset.nodeId;
            const item = nodeById(nodeId);
            if (!item) return;
            if (rowElement && rowElement.dataset.code) {
                state.selectedNodeId = nodeId;
                state.selectedFromIndex = false;
                applySelection(nodeId);
                openCode(rowElement.dataset.code, nodeId);
                writeHash();
                return;
            }
            const header = event.target.closest(".fg-node__head");
            const codeId = header?.dataset.code || item.code;
            selectNode(nodeId, codeId);
        });

        let dragState = null;
        el.fgNodes.addEventListener("pointerdown", (event) => {
            if (event.button !== 0) return;
            if (event.target.closest(".fg-row")) return;
            const nodeElement = event.target.closest(".fg-node");
            if (!nodeElement) return;
            const item = nodeById(nodeElement.dataset.nodeId);
            if (!item) return;
            dragState = {
                nodeElement,
                item,
                pointerId: event.pointerId,
                startX: event.clientX,
                startY: event.clientY,
                origX: item.x,
                origY: item.y,
                moved: false,
            };
            try {
                nodeElement.setPointerCapture?.(event.pointerId);
            } catch (error) {
                /* synthetic pointers may not support capture */
            }
            event.preventDefault();
        });

        el.fgNodes.addEventListener("pointermove", (event) => {
            if (!dragState || event.pointerId !== dragState.pointerId) return;
            const dx = event.clientX - dragState.startX;
            const dy = event.clientY - dragState.startY;
            if (!dragState.moved && Math.hypot(dx, dy) < 4) return;
            dragState.moved = true;
            const scale = state.scale || 1;
            dragState.item.x = dragState.origX + dx / scale;
            dragState.item.y = dragState.origY + dy / scale;
            dragState.nodeElement.classList.add("is-dragging");
            dragState.nodeElement.style.left = `${dragState.item.x}px`;
            dragState.nodeElement.style.top = `${dragState.item.y}px`;
            renderEdges();
        });

        const endDrag = (event) => {
            if (!dragState) return;
            const { nodeElement, moved, pointerId } = dragState;
            try {
                if (nodeElement.hasPointerCapture?.(pointerId)) {
                    nodeElement.releasePointerCapture(pointerId);
                }
            } catch (error) {
                /* ignore */
            }
            nodeElement.classList.remove("is-dragging");
            if (moved) {
                state.suppressClick = true;
                state.userMoved = true;
                computeWorld(state.visibleNodes);
                if (state.selectedNodeId) {
                    applySelection(state.selectedNodeId);
                }
                window.setTimeout(() => {
                    state.suppressClick = false;
                }, 160);
            }
            dragState = null;
        };
        el.fgNodes.addEventListener("pointerup", endDrag);
        el.fgNodes.addEventListener("pointercancel", endDrag);

        el.fgNodes.addEventListener("dblclick", (event) => {
            const nodeElement = event.target.closest(".fg-node");
            if (!nodeElement) return;
            event.preventDefault();
            focusNode(nodeElement.dataset.nodeId);
        });

        el.fgNodes.addEventListener("pointerover", (event) => {
            const nodeElement = event.target.closest(".fg-node");
            if (!nodeElement) return;
            connectedEdges(nodeElement.dataset.nodeId).forEach((group) => {
                group.classList.add("is-active");
            });
        });
        el.fgNodes.addEventListener("pointerout", (event) => {
            const nodeElement = event.target.closest(".fg-node");
            if (!nodeElement) return;
            if (nodeElement.dataset.nodeId === state.selectedNodeId) return;
            connectedEdges(nodeElement.dataset.nodeId).forEach((group) => {
                if (!group.classList.contains("is-dimmed")) {
                    group.classList.remove("is-active");
                }
            });
        });

        el.fgCanvas.addEventListener("click", (event) => {
            if (event.target.closest(".fg-node")) return;
            clearSelection();
        });
    }

    // ------------------------------------------------------------------
    // code panel
    // ------------------------------------------------------------------

    function renderEmptyCode() {
        if (!el.fgCodeKind) return;
        el.fgCodeKind.textContent = "C SOURCE";
        el.fgCodeTitle.textContent = "选择一个节点";
        el.fgCodePtr.textContent = "点击图中节点，查看该指针对象对应的 C 定义。";
        el.fgCodeTabs.innerHTML = "";
        el.fgCodeStatus.innerHTML = "";
        el.fgCodeStatus.removeAttribute("data-status");
        el.fgCodeScroll.classList.add("is-empty");
        el.fgCodeGutter.textContent = "";
        el.fgCodePre.innerHTML = `<div class="fg-empty">
            <span class="fg-empty__stamp">FLOWMATRIX · READ ONLY</span>
            <h3>完整图，部分源码</h3>
            <p>图中保留完整的指针关系；只有 内置 FlowMatrix 快照里真实存在的 C 定义才会显示源码。</p>
            <ul>
                <li><strong>C</strong> = 已有实现，可查看对应函数或结构体</li>
                <li><strong>WIP / PART</strong> = 已写但未完成，或只绑定了部分接口</li>
                <li><strong>TODO</strong> = 节点保留，源码不存在</li>
            </ul>
        </div>`;
        el.fgCodeFile.textContent = "FlowMatrix · 内置只读快照";
        el.fgCopy.disabled = true;
    }

    function snippetTabs(nodeItem) {
        if (!nodeItem) return state.selectedCodeId ? [state.selectedCodeId] : [];
        return unique([
            nodeItem.code,
            ...nodeItem.rows.map((entry) => entry.code),
        ]).filter((id) => snippetById(id));
    }

    function renderCodePanel() {
        const snippet = snippetById(state.selectedCodeId);
        const nodeItem = state.selectedNodeId ? nodeById(state.selectedNodeId) : null;

        if (!snippet) {
            renderEmptyCode();
            return;
        }

        el.fgCodeKind.textContent = nodeItem
            ? `${KIND_LABEL[nodeItem.kind] || "NODE"} · ${statusLabel(snippet.status)}`
            : `C SOURCE · ${statusLabel(snippet.status)}`;
        el.fgCodeTitle.textContent = snippet.title;
        el.fgCodePtr.textContent = nodeItem
            ? `${nodeItem.ptr}${nodeItem.sub ? ` · ${nodeItem.sub}` : ""}`
            : snippet.subtitle;

        const tabs = snippetTabs(nodeItem);
        el.fgCodeTabs.innerHTML = tabs
            .map(
                (id) =>
                    `<button type="button" class="fg-code__tab${id === state.selectedCodeId ? " is-active" : ""}" data-code="${escapeAttr(id)}">${escapeHtml(shortTitle(id))}</button>`,
            )
            .join("");

        const statusNote = snippet.note
            ? `${statusLabel(snippet.status)} · ${snippet.note}`
            : statusLabel(snippet.status);
        el.fgCodeStatus.dataset.status = snippet.status;
        const location = snippet.file
            ? `${snippet.file} : ${snippet.startLine}-${snippet.endLine}`
            : "内置 FlowMatrix 快照没有对应定义";
        el.fgCodeStatus.innerHTML = `<i aria-hidden="true"></i><span>${escapeHtml(location)} · ${escapeHtml(statusNote)}</span>`;

        if (snippet.code) {
            const code = snippet.code;
            const lineCount = code.split("\n").length;
            const startLine = snippet.startLine || 1;
            el.fgCodeScroll.classList.remove("is-empty");
            el.fgCodeGutter.textContent = Array.from(
                { length: lineCount },
                (_, index) => String(startLine + index),
            ).join("\n");
            el.fgCodePre.innerHTML = highlightC(code);
            el.fgCodeFile.textContent = `FlowMatrix/${snippet.file}`;
            el.fgCopy.disabled = false;
            el.fgCodeScroll.scrollTop = 0;
            el.fgCodeScroll.scrollLeft = 0;
        } else {
            el.fgCodeScroll.classList.add("is-empty");
            el.fgCodeGutter.textContent = "";
            el.fgCodePre.innerHTML = `<div class="fg-empty">
                <span class="fg-empty__stamp">NOT IMPLEMENTED</span>
                <h3>这个节点还没有 C 实现</h3>
                <p>${escapeHtml(snippet.note || "内置 FlowMatrix 快照没有对应的源码定义。")}</p>
                <ul>
                    <li>节点仍然保留在完整指针图中，因此可以看清它未来挂载的位置。</li>
                    <li>这里不会展示不存在的源码，也不推测尚未实现的接口。</li>
                    <li>已实现的 <code>Tensor</code>、<code>AutogradMeta</code>、<code>GradNode</code>、<code>_add</code>、<code>_mul</code> 节点可以正常查看。</li>
                </ul>
            </div>`;
            el.fgCodeFile.textContent = "FlowMatrix · 内置快照无定义";
            el.fgCopy.disabled = true;
        }
    }

    function ensureNodeVisible(nodeId) {
        if (!nodeId || window.innerWidth <= 1180) return;
        const nodeElement = el.fgNodes.querySelector(`[data-node-id="${nodeId}"]`);
        if (!nodeElement) return;
        const canvasRect = el.fgCanvas.getBoundingClientRect();
        const nodeRect = nodeElement.getBoundingClientRect();
        const panelOpen = el.fgCodePanel.classList.contains("is-open");
        const panelWidth = Math.min(480, window.innerWidth * 0.92);
        const panelLeft = window.innerWidth - panelWidth;
        const visibleRight = panelOpen
            ? Math.min(canvasRect.right, panelLeft)
            : canvasRect.right;
        const visibleLeft = canvasRect.left;
        const visibleTop = canvasRect.top;
        const visibleBottom = canvasRect.bottom;
        let dx = 0;
        let dy = 0;
        if (nodeRect.right > visibleRight - 22) {
            dx = visibleRight - 22 - nodeRect.right;
        }
        if (nodeRect.left + dx < visibleLeft + 22) {
            dx = visibleLeft + 22 - nodeRect.left;
        }
        if (nodeRect.bottom > visibleBottom - 22) {
            dy = visibleBottom - 22 - nodeRect.bottom;
        }
        if (nodeRect.top + dy < visibleTop + 22) {
            dy = visibleTop + 22 - nodeRect.top;
        }
        if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) {
            state.tx += dx;
            state.ty += dy;
            state.userMoved = true;
            applyTransform();
        }
    }

    function openCode(codeId, nodeId, { fromHash = false } = {}) {
        if (!codeId) return;
        const snippet = snippetById(codeId);
        if (!snippet) return;
        state.selectedCodeId = codeId;
        if (nodeId) state.selectedNodeId = nodeId;
        if (!nodeId) {
            state.selectedFromIndex = true;
            state.selectedNodeId = null;
            el.fgNodes.querySelectorAll(".fg-node").forEach((element) => {
                element.classList.remove("is-selected", "is-dimmed");
            });
            el.fgEdges.querySelectorAll(".fg-edge-group").forEach((group) => {
                group.classList.remove("is-active", "is-dimmed");
            });
        }
        el.fgCodePanel.classList.add("is-open");
        renderCodePanel();
        markIndexSelection();
        if (nodeId) {
            window.requestAnimationFrame(() => ensureNodeVisible(nodeId));
        }
        if (!fromHash) writeHash();
    }

    function highlightC(code) {
        const keywords = new Set(
            "if else for while do return break continue switch case default goto sizeof typedef struct union enum static const extern inline volatile register restrict signed unsigned void char short int long float double".split(
                " ",
            ),
        );
        const types = new Set(
            "Tensor Dtype BaseNode GradNode AccumulateGrad AutogradMeta Edge DimIndex IndexKind DtypeOps PyObject PyTypeObject PyObject_HEAD ShapeBuf _cTensor".split(
                " ",
            ),
        );
        const constants = new Set(["NULL", "true", "false"]);
        const tokenPattern =
            /(\/\*[\s\S]*?\*\/|\/\/[^\n]*|^[ \t]*#[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b[A-Za-z_]\w*\b|\b\d+(?:\.\d+)?[fF]?\b)/gm;
        let output = "";
        let last = 0;
        let match;
        while ((match = tokenPattern.exec(code)) !== null) {
            output += escapeHtml(code.slice(last, match.index));
            const token = match[0];
            let cls = "";
            if (token.startsWith("/*") || token.startsWith("//")) cls = "tok-comment";
            else if (/^[ \t]*#/.test(token)) cls = "tok-pre";
            else if (token.startsWith('"') || token.startsWith("'")) cls = "tok-str";
            else if (/^\d/.test(token)) cls = "tok-num";
            else if (keywords.has(token)) cls = "tok-key";
            else if (types.has(token)) cls = "tok-type";
            else if (constants.has(token)) cls = "tok-const";
            else if (code[match.index + token.length] === "(") cls = "tok-fn";
            output += cls
                ? `<span class="${cls}">${escapeHtml(token)}</span>`
                : escapeHtml(token);
            last = tokenPattern.lastIndex;
        }
        output += escapeHtml(code.slice(last));
        return output;
    }

    async function copyCode() {
        const snippet = snippetById(state.selectedCodeId);
        if (!snippet?.code) return;
        try {
            await navigator.clipboard.writeText(snippet.code);
            el.fgCopy.textContent = "已复制";
            window.setTimeout(() => {
                el.fgCopy.textContent = "复制源码";
            }, 1600);
        } catch (error) {
            const area = document.createElement("textarea");
            area.value = snippet.code;
            document.body.appendChild(area);
            area.select();
            document.execCommand("copy");
            area.remove();
            el.fgCopy.textContent = "已复制";
        }
    }

    function initCodePanel() {
        el.fgCodeTabs.addEventListener("click", (event) => {
            const button = event.target.closest("[data-code]");
            if (!button) return;
            state.selectedCodeId = button.dataset.code;
            renderCodePanel();
            markIndexSelection();
            writeHash();
        });
        el.fgCodeClose.addEventListener("click", () => {
            clearSelection();
            el.fgCodePanel.classList.remove("is-open");
        });
        el.fgCopy.addEventListener("click", copyCode);
    }

    // ------------------------------------------------------------------
    // source index
    // ------------------------------------------------------------------

    function buildIndex() {
        const items = Object.values(SNIPPETS).filter((item) => item && item.id);
        const groups = new Map();
        items.forEach((item) => {
            const file = item.file || "规划中 · 尚无源码";
            if (!groups.has(file)) groups.set(file, []);
            groups.get(file).push(item);
        });
        const files = [...groups.keys()].sort((a, b) => {
            const aPlanned = a.startsWith("规划中");
            const bPlanned = b.startsWith("规划中");
            if (aPlanned !== bPlanned) return aPlanned ? 1 : -1;
            return a.localeCompare(b);
        });
        el.fgIndexCount.textContent = String(items.length);
        el.fgIndexList.innerHTML = files
            .map((file) => {
                const entries = groups.get(file);
                const open = file.startsWith("规划中") ? "" : " open";
                return `<details class="fg-index-group"${open}>
                    <summary><span>${escapeHtml(file)}</span><span>${entries.length}</span></summary>
                    ${entries
                        .map(
                            (item) =>
                                `<button type="button" class="fg-index-item" data-code="${escapeAttr(item.id)}" data-status="${item.status}">
                                    <i aria-hidden="true"></i><span>${escapeHtml(item.title)}</span>
                                </button>`,
                        )
                        .join("")}
                </details>`;
            })
            .join("");
        markIndexSelection();
    }

    function markIndexSelection() {
        el.fgIndexList.querySelectorAll(".fg-index-item").forEach((item) => {
            item.classList.toggle(
                "is-selected",
                item.dataset.code === state.selectedCodeId,
            );
        });
    }

    function filterIndex(query) {
        const needle = query.trim().toLowerCase();
        el.fgIndexList.querySelectorAll(".fg-index-group").forEach((group) => {
            let visible = 0;
            group.querySelectorAll(".fg-index-item").forEach((item) => {
                const snippet = snippetById(item.dataset.code);
                const haystack = [
                    item.textContent,
                    snippet?.subtitle,
                    snippet?.file,
                    snippet?.id,
                ]
                    .filter(Boolean)
                    .join(" ")
                    .toLowerCase();
                const show = !needle || haystack.includes(needle);
                item.hidden = !show;
                if (show) visible += 1;
            });
            group.hidden = visible === 0;
            if (needle) group.open = true;
        });
    }

    function initIndex() {
        buildIndex();
        el.fgIndexList.addEventListener("click", (event) => {
            const item = event.target.closest(".fg-index-item");
            if (!item) return;
            openCode(item.dataset.code, null);
        });
        el.fgSearch.addEventListener("input", (event) => {
            filterIndex(event.target.value);
        });
    }

    // ------------------------------------------------------------------
    // controls
    // ------------------------------------------------------------------

    function syncControls() {
        el.fgPointers.checked = state.showPointers;
        el.fgSaved.checked = state.showSaved;
        el.fgParams.checked = state.showParams;
        el.fgOnlyImpl.checked = state.onlyImplemented;
    }

    function initControls() {
        el.fgPointers.addEventListener("change", () => {
            state.showPointers = el.fgPointers.checked;
            state.userMoved = false;
            renderGraph({ fit: true });
            writeHash();
        });
        el.fgSaved.addEventListener("change", () => {
            state.showSaved = el.fgSaved.checked;
            renderGraph();
            writeHash();
        });
        el.fgParams.addEventListener("change", () => {
            state.showParams = el.fgParams.checked;
            state.userMoved = false;
            renderGraph({ fit: true });
            writeHash();
        });
        el.fgOnlyImpl.addEventListener("change", () => {
            state.onlyImplemented = el.fgOnlyImpl.checked;
            state.userMoved = false;
            renderGraph({ fit: true });
            writeHash();
        });
    }

    function initPanelResize() {
        const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
        const applyStored = () => {
            try {
                const rail = Number(localStorage.getItem("fg-rail-w"));
                const code = Number(localStorage.getItem("fg-code-w"));
                if (rail) el.fgApp.style.setProperty("--fg-rail-w", `${clamp(rail, 210, 440)}px`);
                if (code) el.fgApp.style.setProperty("--fg-code-w", `${clamp(code, 340, 760)}px`);
            } catch (error) {
                /* storage may be unavailable */
            }
        };
        const save = (key, value) => {
            try {
                localStorage.setItem(key, String(Math.round(value)));
            } catch (error) {
                /* ignore */
            }
        };
        const bind = (handle, side) => {
            if (!handle) return;
            handle.addEventListener("pointerdown", (event) => {
                if (event.button !== 0) return;
                event.preventDefault();
                const startX = event.clientX;
                const rail = document.querySelector(".fg-rail");
                const code = el.fgCodePanel;
                const startWidth =
                    side === "rail"
                        ? rail.getBoundingClientRect().width
                        : code.getBoundingClientRect().width;
                handle.classList.add("is-resizing");
                try {
                    handle.setPointerCapture?.(event.pointerId);
                } catch (error) {
                    /* ignore */
                }
                const onMove = (moveEvent) => {
                    const dx = moveEvent.clientX - startX;
                    const next =
                        side === "rail"
                            ? clamp(startWidth + dx, 210, 440)
                            : clamp(startWidth - dx, 340, 760);
                    el.fgApp.style.setProperty(
                        side === "rail" ? "--fg-rail-w" : "--fg-code-w",
                        `${next}px`,
                    );
                };
                const onUp = () => {
                    handle.classList.remove("is-resizing");
                    window.removeEventListener("pointermove", onMove);
                    window.removeEventListener("pointerup", onUp);
                    const finalWidth =
                        side === "rail"
                            ? document.querySelector(".fg-rail").getBoundingClientRect().width
                            : el.fgCodePanel.getBoundingClientRect().width;
                    save(side === "rail" ? "fg-rail-w" : "fg-code-w", finalWidth);
                };
                window.addEventListener("pointermove", onMove);
                window.addEventListener("pointerup", onUp);
            });
        };
        applyStored();
        bind(el.fgRailResize, "rail");
        bind(el.fgCodeResize, "code");
    }

    // ------------------------------------------------------------------
    // hash links
    // ------------------------------------------------------------------

    function readHash() {
        const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
        if (params.get("pointers") === "0") state.showPointers = false;
        if (params.get("saved") === "1") state.showSaved = true;
        if (params.get("params") === "0") state.showParams = false;
        if (params.get("impl") === "1") state.onlyImplemented = true;
        return {
            node: params.get("node"),
            code: params.get("code"),
        };
    }

    function writeHash() {
        const params = new URLSearchParams();
        if (!state.showPointers) params.set("pointers", "0");
        if (state.showSaved) params.set("saved", "1");
        if (!state.showParams) params.set("params", "0");
        if (state.onlyImplemented) params.set("impl", "1");
        if (state.selectedNodeId) params.set("node", state.selectedNodeId);
        if (state.selectedCodeId) params.set("code", state.selectedCodeId);
        const hash = params.toString();
        const next = hash ? `#${hash}` : window.location.pathname;
        window.history.replaceState(null, "", next);
    }

    // ------------------------------------------------------------------
    // boot
    // ------------------------------------------------------------------

    function init() {
        cacheElements();
        const embed = new URLSearchParams(window.location.search).get("embed") === "1";
        document.body.classList.toggle("fg-embed", embed);
        if (el.fgEmbedClose) {
            el.fgEmbedClose.hidden = !embed;
            el.fgEmbedClose.addEventListener("click", () => {
                window.parent.postMessage(
                    { type: "flowmatrix:close" },
                    window.location.origin,
                );
            });
        }
        syncControls();
        initTheme();
        tickClock();
        window.setInterval(tickClock, 1000);
        const license = document.querySelector(".fg-license");
        if (license && SNAPSHOT.generatedAt) {
            license.textContent = `APACHE-2.0 · © 2026 SHUO LIU · SNAPSHOT ${SNAPSHOT.generatedAt}`;
        }
        renderNetworkInfo();
        renderGraph({ fit: true });
        initPanZoom();
        initNodeEvents();
        initControls();
        initCodePanel();
        initIndex();
        initPanelResize();
        renderEmptyCode();

        window.addEventListener("message", (event) => {
            if (event.origin !== window.location.origin) return;
            const data = event.data;
            if (data && data.type === "flowmatrix:ir") {
                loadPayload(data.payload);
            }
        });

        let stored = null;
        try {
            stored = window.sessionStorage.getItem("netbrick:flowmatrix:ir");
        } catch (error) {
            stored = null;
        }
        if (stored) {
            try {
                loadPayload(JSON.parse(stored));
            } catch (error) {
                /* ignore malformed stored IR */
            }
        }

        if (window.parent && window.parent !== window) {
            window.parent.postMessage(
                { type: "flowmatrix:ready" },
                window.location.origin,
            );
        }

        if (window.matchMedia("(max-width: 1180px)").matches) {
            el.fgCodePanel.classList.remove("is-open");
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
