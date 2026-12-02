"use strict";

const byId = (id) => document.getElementById(id);
const verdicts = {
    supported: "得到支持", refuted: "存在反证", conflicting: "证据冲突", unsupported: "未获支持"
};
const relations = { support: "支持", refute: "反证", context: "背景证据" };
const reasons = {
    population_mismatch: "人群不同", intervention_mismatch: "干预不同", comparator_mismatch: "对照不同",
    outcome_mismatch: "观察指标不同", method_mismatch: "研究方法不同", dimension_mismatch: "效应量纲不同",
    outside_current_retrieval: "超出本次检索", unverified_quote: "引文无法核回原文",
    confidence_mismatch: "置信水平不同，仅作背景", unit_inconvertible: "量纲不可换算，仅作背景",
    interval_missing: "该证据未报告置信区间", scope_mismatch: "核验范围维度不匹配"
};
const eqStatuses = {
    contained: { label: "完整落在界值内 · 支持等效", short: "完整落入", cls: "eq-contained" },
    touching: { label: "触碰边界 · 端点与界值相等", short: "触碰边界", cls: "eq-touching" },
    crossing: { label: "跨界 · 端点超出界值", short: "跨界", cls: "eq-crossing" },
    outside: { label: "完全在范围外", short: "完全在外", cls: "eq-outside" }
};
const eqOrder = ["contained", "touching", "crossing", "outside"];
const changeKinds = {
    unchanged: "两次审阅无变化",
    evidence_changed: "证据本身变化",
    same_evidence_reclassified: "同一区间在新标准下改判",
    standard_changed_without_reclassification: "标准变化但判定未变",
    evidence_and_standard_changed: "证据与标准同时变化"
};
const scopeFields = {
    population: ["人群", "adult", { adult: "成人步道", school: "学校步道", plaza: "广场" }],
    intervention: ["干预", "canopy", { canopy: "遮阴" }],
    comparator: ["对照", "open", { open: "开放路段", "dual-protocol": "两种测量方案对照" }],
    outcome: ["指标", "surface-cooling", { "surface-cooling": "午间路表降温", "evening-cooling": "傍晚降温", dampness: "地面湿润率", noise: "噪声变化", "equivalence-difference": "方案间温差等效" }],
    method: ["研究方法", "paired-field", { "paired-field": "配对测量", observational: "观察研究" }],
    unit: ["单位", "c", { c: "°C 温差", f: "°F 温差", pp: "百分点", ratio: "相对变化比例", percent: "相对变化百分比" }],
    threshold: ["最低效应（单侧阈值）", "2"]
};
const eqFields = {
    confidence: ["区间置信水平", "95", { "90": "90%", "95": "95%", "99": "99%" }],
    lower: ["等效下界", "-2"],
    upper: ["等效上界", "2"]
};
let manuscript = null;
let editions = {};
const lineageByClaim = {};

function node(tag, text) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    return el;
}

function field(name, caption, initial, choices) {
    const label = node("label", caption);
    const input = node(choices ? "select" : "input");
    input.name = name;
    input.required = true;
    if (choices) {
        for (const [value, labelText] of Object.entries(choices)) {
            const option = node("option", labelText);
            option.value = value;
            input.append(option);
        }
    }
    input.value = initial;
    label.append(input);
    return label;
}

function reasonText(reason) {
    return reasons[reason] || reason;
}

async function request(url, data) {
    const opts = data === undefined ? {} : {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data)
    };
    const response = await fetch(url, opts);
    const body = await response.json();
    if (!response.ok) throw new Error(body.error);
    return body;
}

function onSubmit(form, action) {
    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const button = form.querySelector("button");
        button.disabled = true;
        try {
            await action(new FormData(form));
            byId("status").textContent = manuscript ? "文稿编号 " + manuscript.id : "";
        } catch (error) {
            byId("status").textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });
}

function update(doc) {
    manuscript = doc;
    byId("workspace").hidden = false;
    byId("reference").value = doc.id;
    byId("claims").replaceChildren(...doc.claims.map(claimCard));
}

function actionUrl(claim, action) {
    return "/api/manuscripts/" + manuscript.id + "/claims/" + claim.key + "/" + action;
}

function scopeForm(claim) {
    const form = node("form");
    const layout = node("div");
    layout.className = "layout";
    const modeInitial = claim.scope && claim.scope.mode === "equivalence" ? "equivalence" : "threshold";
    const modeLabel = field("mode", "核验类型", modeInitial, {
        threshold: "单侧阈值（效应至少达到）",
        equivalence: "等效区间（须整体落在双侧界值内）"
    });
    layout.append(modeLabel);
    const labels = {};
    for (const [name, [caption, initial, choices]] of Object.entries(scopeFields)) {
        const value = claim.scope ? (claim.scope[name] ?? initial) : initial;
        const label = field(name, caption, value, choices);
        labels[name] = label;
        layout.append(label);
    }
    for (const [name, [caption, initial, choices]] of Object.entries(eqFields)) {
        const value = claim.scope ? (claim.scope[name] ?? initial) : initial;
        const label = field(name, caption, value, choices);
        labels[name] = label;
        layout.append(label);
    }
    form.append(layout, node("button", "保存核验范围"));

    const modeSelect = modeLabel.querySelector("select");
    const eqOnly = ["confidence", "lower", "upper"];
    const thresholdOnly = ["threshold"];
    function applyMode() {
        const isEquivalence = modeSelect.value === "equivalence";
        for (const name of eqOnly) {
            const label = labels[name];
            label.hidden = !isEquivalence;
            const input = label.querySelector("input,select");
            input.disabled = !isEquivalence;
            input.required = isEquivalence;
        }
        for (const name of thresholdOnly) {
            const label = labels[name];
            label.hidden = isEquivalence;
            const input = label.querySelector("input");
            input.disabled = isEquivalence;
            input.required = !isEquivalence;
        }
    }
    modeSelect.addEventListener("change", applyMode);
    applyMode();

    onSubmit(form, async (data) => update(await request(actionUrl(claim, "scope"), {
        ...Object.fromEntries(data), revision: manuscript.revision
    })));
    return form;
}

function checkForm(claim) {
    const form = node("form");
    const layout = node("div");
    layout.className = "layout";
    for (const [study, published] of Object.entries(editions)) {
        const choices = Object.fromEntries([["latest", "最新"], ...published.map((id) => [id, id])]);
        const used = claim.run?.editions[study];
        layout.append(field(study, study + " 版次", used === published.at(-1) ? "latest" : used ?? "latest", choices));
    }
    form.append(layout, node("button", "检索并核验证据"));
    onSubmit(form, async (data) => {
        const pins = Object.fromEntries([...data].filter(([, edition]) => edition !== "latest"));
        update(await request(actionUrl(claim, "check"), { pins, revision: manuscript.revision }));
    });
    return form;
}

// Mirror of claimtether.equivalence.classify_interval for in-browser
// recomputation from the basis's exact scaled numbers.
function classifyScaled(a, b, lo, hi) {
    if (b < lo || a > hi) return "outside";
    if (a >= lo && b <= hi) return (a === lo || b === hi) ? "touching" : "contained";
    if (b === lo || a === hi) return "touching";
    return "crossing";
}

function basisDetails(basis) {
    const details = node("details");
    details.className = "basis-details";
    details.append(node("summary", "判定依据：原区间 · 换算界值 · 复算"));
    const box = node("div");
    box.className = "basis-box";

    const row = (caption, value) => {
        const line = node("p");
        line.append(node("strong", caption + " "), document.createTextNode(value));
        box.append(line);
    };
    const oi = basis.original_interval;
    const bd = basis.declared_bounds;
    row("原区间（原文报告）：", `[${oi.low}, ${oi.high}] ${oi.unit}，置信水平 ${oi.confidence}%`);
    row("预先声明界值：", `[${bd.lower}, ${bd.upper}] ${bd.unit}（置信 ${basis.confidence.declared}%）`);

    const conv = basis.conversion || {};
    if (conv.interval_scaled) {
        row("换算后区间（公共精确尺度）：", `[${conv.interval_scaled.low}, ${conv.interval_scaled.high}]`);
        row("换算后界值（公共精确尺度）：", `[${conv.bounds_scaled.lower}, ${conv.bounds_scaled.upper}]`);
    }
    if (conv.bounds_in_interval_unit && conv.bounds_in_interval_unit.unit === oi.unit) {
        const b2 = conv.bounds_in_interval_unit;
        row("界值换算至区间单位：", `[${b2.lower}, ${b2.upper}] ${b2.unit}${b2.exact ? "" : "（显示为近似值，判定用精确分数）"}`);
    }
    if (conv.interval_in_scope_unit && conv.interval_in_scope_unit.unit === bd.unit) {
        const i2 = conv.interval_in_scope_unit;
        row("区间换算至声明单位：", `[${i2.low}, ${i2.high}] ${i2.unit}${i2.exact ? "" : "（显示为近似值，判定用精确分数）"}`);
    }

    const checks = node("ul");
    checks.className = "basis-checks";
    for (const check of basis.checks || []) {
        if (["interval_order", "bounds_order"].includes(check.id)) continue;
        const item = node("li");
        item.className = check.pass ? "check-pass" : "check-fail";
        item.textContent = (check.pass ? "✓ " : "✗ ") + check.expression + " （" + check.actual + "）";
        checks.append(item);
    }
    box.append(checks);

    const recomputed = classifyScaled(
        Number(conv.interval_scaled.low), Number(conv.interval_scaled.high),
        Number(conv.bounds_scaled.lower), Number(conv.bounds_scaled.upper));
    const consistent = recomputed === basis.status;
    const recLine = node("p");
    recLine.className = consistent ? "recompute-ok" : "recompute-bad";
    recLine.textContent = `页面依据换算数值复算：${eqStatuses[recomputed]?.short || recomputed}；与记录状态${consistent ? "一致" : "不一致"}。下载文件另含服务端独立复算报告 equivalence_verification。`;
    box.append(recLine);
    details.append(box);
    return details;
}

function equivalenceItem(candidate) {
    const eq = candidate.equivalence;
    if (!eq) return null;
    const wrap = node("div");
    wrap.className = "eq-item " + (eq.formal && eq.status ? eqStatuses[eq.status].cls : "eq-background");
    const badge = node("span");
    badge.className = "eq-badge " + (eq.formal && eq.status ? eqStatuses[eq.status].cls : "eq-bg-badge");
    badge.textContent = eq.formal && eq.status
        ? eqStatuses[eq.status].label
        : "背景证据 · " + reasonText(eq.admission_reason);
    wrap.append(badge);
    if (eq.interval) {
        wrap.append(node("small", `原区间 [${eq.interval.low}, ${eq.interval.high}] ${eq.interval.unit} @ ${eq.interval.confidence}%`));
    }
    if (eq.basis) wrap.append(basisDetails(eq.basis));
    return wrap;
}

function equivalenceSummary(run) {
    const eq = run.equivalence;
    if (!eq) return null;
    const box = node("div");
    box.className = "eq-summary";
    box.append(node("h4", `等效区间判定 · 声明置信水平 ${eq.confidence}% · 界值 [${eq.bounds.lower}, ${eq.bounds.upper}] ${eq.bounds.unit}`));
    const chips = node("div");
    chips.className = "eq-chips";
    for (const status of eqOrder) {
        const chip = node("span");
        chip.className = "eq-chip " + eqStatuses[status].cls;
        chip.textContent = `${eqStatuses[status].short} ${eq.counts[status]}`;
        chips.append(chip);
    }
    const bgChip = node("span");
    bgChip.className = "eq-chip eq-bg-chip";
    bgChip.textContent = `背景 ${eq.counts.background}`;
    chips.append(bgChip);
    box.append(chips);
    const envelope = eq.merged_envelope;
    if (envelope) {
        const line = node("p");
        line.className = "eq-envelope";
        line.textContent = `正式合并（仅同置信、可换算区间的保守包络，不做统计合并）：[${envelope.interval_scaled.low}, ${envelope.interval_scaled.high}]（公共尺度）→ ${eqStatuses[envelope.status].label}。`;
        box.append(line);
    }
    if (eq.background.length) {
        const line = node("p");
        line.className = "eq-bg-list";
        line.textContent = "不参与正式判定的背景：" + eq.background
            .map((item) => `${item.key}（${reasonText(item.reason)}）`).join("；");
        box.append(line);
    }
    return box;
}

function diffPanel(diff) {
    if (!diff) return null;
    const box = node("section");
    box.className = "lineage-diff";
    box.append(node("h4", "与上一次审阅的标准比对"));
    const kind = node("p");
    kind.className = "diff-kind";
    kind.textContent = "变更类型：" + (changeKinds[diff.change_kind] || diff.change_kind);
    box.append(kind);
    box.append(node("p", diff.distinction));
    if (diff.transitions && diff.transitions.length) {
        const table = node("table");
        table.className = "diff-table";
        const head = node("tr");
        for (const text of ["证据", "原状态", "新状态", "区间是否相同"]) head.append(node("th", text));
        table.append(head);
        for (const t of diff.transitions) {
            const tr = node("tr");
            tr.append(node("td", t.key));
            tr.append(node("td", eqStatuses[t.old_status]?.short || (t.old_status || "—")));
            tr.append(node("td", eqStatuses[t.new_status]?.short || (t.new_status || "—")));
            tr.append(node("td", t.same_interval ? "相同（同一区间改判）" : "不同（证据变化）"));
            table.append(tr);
        }
        box.append(table);
    }
    if (diff.added_keys?.length || diff.removed_keys?.length) {
        box.append(node("p", `新增证据：${diff.added_keys.join("、") || "无"}；移除证据：${diff.removed_keys.join("、") || "无"}`));
    }
    return box;
}

function reviewForm(claim) {
    const run = claim.run;
    const form = node("form");
    form.append(node("h4", "核验结果 · " + verdicts[run.recommendation]));
    if (run.abstention) form.append(node("p", "当前候选中没有与声明范围、置信水平和量纲同时匹配的证据。"));
    const summary = equivalenceSummary(run);
    if (summary) form.append(summary);
    const candidates = node("fieldset");
    candidates.append(node("legend", "纳入审阅记录的引文"));
    const list = node("ul");
    for (const candidate of run.candidates) {
        const citation = candidate.citation;
        const row = node("li");
        const label = node("label");
        const check = node("input");
        check.type = "checkbox";
        check.name = "citations";
        check.value = candidate.key;
        label.append(check, document.createTextNode(" " + relations[candidate.relation] + " · " +
            citation.title + " · " + citation.edition + " · " + citation.quote));
        row.append(label);
        if (candidate.reasons.length) row.append(node("small", "（" + candidate.reasons.map(reason => reasons[reason] || reason).join("、") + "）"));
        const eqItem = equivalenceItem(candidate);
        if (eqItem) row.append(eqItem);
        const excerpt = node("details");
        excerpt.append(node("summary", "查看原文与位置"), node("p", citation.passage),
                       node("small", citation.key + " [" + citation.start + ", " + citation.end + ")"));
        row.append(excerpt);
        list.append(row);
    }
    candidates.append(list);
    form.append(candidates);
    for (const rejected of run.rejected) {
        form.append(node("p", rejected.key + " · " + reasons[rejected.reason]));
    }
    form.append(field("verdict", "人工裁决", run.recommendation, verdicts), field("reason", "裁决理由", ""));
    form.append(node("button", "保存人工审阅"));
    onSubmit(form, async (data) => {
        const result = await request(actionUrl(claim, "review"), {
            revision: manuscript.revision, run_id: run.id, verdict: data.get("verdict"),
            reason: data.get("reason"), citations: data.getAll("citations")
        });
        lineageByClaim[claim.key] = result.review?.lineage?.diff || null;
        update(result.manuscript);
    });
    return form;
}

function claimCard(claim) {
    const card = node("article");
    card.append(node("h3", claim.text), node("p", "文稿字符 [" + claim.start + ", " + claim.end + ")"),
                scopeForm(claim));
    if (claim.scope) card.append(checkForm(claim));
    if (claim.run) card.append(reviewForm(claim));
    if (claim.review_id) {
        const link = node("a", "下载人工审阅记录（含原区间、换算界值与复算核验）");
        link.href = "/api/reviews/" + claim.review_id + "/export";
        card.append(link);
    }
    const diff = diffPanel(lineageByClaim[claim.key]);
    if (diff) card.append(diff);
    return card;
}

onSubmit(byId("source-form"), async (data) => {
    editions = await request("/api/editions");
    update(await request("/api/manuscripts", { source: data.get("source") }));
});
onSubmit(byId("resume-form"), async (data) => {
    editions = await request("/api/editions");
    const doc = await request("/api/manuscripts/" + encodeURIComponent(data.get("reference").trim()));
    byId("source").value = doc.source;
    update(doc);
});
