
"use strict";

/* ---------- 状态 ---------- */
let profiles = [];
let selectedId = null;
let status = { running: false, runningProfile: null, appDir: null, lastError: null, lastProfile: null };
let logSeq = 0;
let launching = false;

const PRESET_COLORS = {
  official: "#d97757", deepseek: "#4d6bfe", "openai-next": "#10a37f", glm: "#8b5cf6",
  minimax: "#f43f5e", "qwen-coding-plan": "#6152d9", "qwen-bailian": "#3b82f6", custom: "#6b7280",
};
const PRESET_NAMES = {
  official: "官方 claude.ai", deepseek: "DeepSeek", "openai-next": "OpenAI-Next",
  glm: "GLM (z.ai)", minimax: "MiniMax", "qwen-coding-plan": "通义千问 Coding Plan",
  "qwen-bailian": "通义千问（百炼按量）", custom: "自定义",
};
const PRESET_TEMPLATES = {
  deepseek: { baseUrl: "https://api.deepseek.com/anthropic", authTokenEnvVar: "DEEPSEEK_API_KEY",
    model: "deepseek-v4-pro", opusModel: "deepseek-v4-pro", sonnetModel: "deepseek-v4-pro",
    haikuModel: "deepseek-v4-flash", subagentModel: "deepseek-v4-pro" },
  "openai-next": { baseUrl: "https://api.openai-next.com", authTokenEnvVar: "OPENDEV_API_KEY",
    model: "claude-sonnet-4-6", opusModel: "claude-opus-4-6", sonnetModel: "claude-sonnet-4-6",
    haikuModel: "claude-haiku-4-5", subagentModel: "claude-sonnet-4-6" },
  glm: { baseUrl: "https://api.z.ai/api/anthropic", authTokenEnvVar: "ZAI_API_KEY",
    model: "glm-5.2", opusModel: "glm-5.2", sonnetModel: "glm-5.2", haikuModel: "glm-5.2", subagentModel: "glm-5.2" },
  minimax: { baseUrl: "https://api.minimaxi.com/anthropic", authTokenEnvVar: "MINIMAX_API_KEY",
    model: "MiniMax-M3[1m]", opusModel: "MiniMax-M3[1m]", sonnetModel: "MiniMax-M3[1m]",
    haikuModel: "MiniMax-M3[1m]", subagentModel: "MiniMax-M3[1m]" },
  "qwen-coding-plan": { baseUrl: "https://coding.dashscope.aliyuncs.com/apps/anthropic", authTokenEnvVar: "DASHSCOPE_API_KEY",
    model: "qwen3.6-plus", opusModel: "qwen3.6-plus", sonnetModel: "qwen3.6-plus",
    haikuModel: "qwen3-coder-next", subagentModel: "qwen3.6-plus" },
  "qwen-bailian": { baseUrl: "https://dashscope.aliyuncs.com/apps/anthropic", authTokenEnvVar: "DASHSCOPE_API_KEY",
    model: "qwen3.6-plus", opusModel: "qwen3.6-plus", sonnetModel: "qwen3.6-plus",
    haikuModel: "qwen3-coder-next", subagentModel: "qwen3.6-plus" },
  custom: {},
};

/* ---------- 工具 ---------- */
const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, opts = {}) {
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
  return data;
}

function toast(msg, kind = "") {
  const el = document.createElement("div");
  el.className = "toast " + kind;
  el.textContent = msg;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), kind === "err" ? 8000 : 4000);
}

/* ---------- 状态轮询 ---------- */
async function refreshStatus() {
  try {
    status = await api("/api/status");
  } catch (e) { return; }
  const dot = $("#statusDot");
  dot.className = "dot " + (status.running ? "on" : "off");
  if (status.running) {
    const p = profiles.find((x) => x.id === status.runningProfile);
    $("#statusText").textContent = `运行中：${p ? p.name : "未知"} · ${status.appDir || ""}`;
  } else {
    $("#statusText").textContent = "未运行";
  }
  renderList();
}

/* ---------- profile 列表 ---------- */
function renderList() {
  const box = $("#profileList");
  box.innerHTML = "";
  for (const p of profiles) {
    const row = document.createElement("div");
    row.className = "pitem" + (p.id === selectedId ? " selected" : "") + (p.enabled ? "" : " poff");
    const running = status.running && status.runningProfile === p.id;
    row.innerHTML = `
      <span class="chip" style="background:${PRESET_COLORS[p.preset] || PRESET_COLORS.custom}"></span>
      <span class="pname" title="${esc(p.name)}">${esc(p.name)}</span>
      ${!p.official && p.keyResolved === false ? '<span class="pkey-warn" title="' + esc(p.keyError || "key 未配置") + '">⚠</span>' : ""}
      ${running ? '<span class="badge-run">运行中</span>' : ""}
      <button class="btn-launch" data-id="${esc(p.id)}" ${launching || !p.enabled ? "disabled" : ""} style="${p.enabled ? "" : "display:none"}">启动</button>
      <label class="switch" title="启用/停用">
        <input type="checkbox" data-toggle="${esc(p.id)}" ${p.enabled ? "checked" : ""}><span class="slider"></span>
      </label>`;
    row.addEventListener("click", (e) => {
      if (e.target.closest("button,label")) return;
      selectedId = p.id;
      renderList(); renderEditor();
    });
    box.appendChild(row);
  }
  box.querySelectorAll(".btn-launch").forEach((b) =>
    b.addEventListener("click", () => doLaunch(b.dataset.id)));
  box.querySelectorAll("input[data-toggle]").forEach((t) =>
    t.addEventListener("change", async () => {
      try { await api(`/api/profiles/${t.dataset.toggle}/toggle`, { method: "POST" }); }
      catch (e) { toast("切换失败：" + e.message, "err"); }
      await loadProfiles();
    }));
}

/* ---------- 编辑区 ---------- */
function renderEditor() {
  const box = $("#editor");
  const p = profiles.find((x) => x.id === selectedId);
  if (!p) {
    box.innerHTML = `<h2>未选择</h2><p class="sub">在左侧选择一个 profile，或新建一个</p>`;
    return;
  }
  if (p.official) {
    box.innerHTML = `
      <h2>${esc(p.name)}</h2>
      <p class="sub">preset：official · 不可编辑</p>
      <div class="official-box">
        <h3>官方模式</h3>
        <p>不注入任何环境变量，使用登录账号直连官方 claude.ai。</p>
        <p style="margin-top:6px;font-size:12px;">适合第三方端点额度耗尽、或需要处理账号/登录问题时的兜底方案。</p>
      </div>
      <div class="editor-actions">
        <button class="btn-go" id="btnGoOfficial">一键切换并启动</button>
      </div>`;
    $("#btnGoOfficial").addEventListener("click", () => doLaunch(p.id));
    return;
  }
  const extraLines = Object.entries(p.extraEnv || {}).map(([k, v]) => `${k}=${v}`).join("\n");
  box.innerHTML = `
    <h2>${esc(p.name)}</h2>
    <p class="sub">id: ${esc(p.id)} · 创建于 ${esc(p.createdAt || "")}</p>
    <div class="form-row">
      <div><label>名称</label><input type="text" id="f_name" value="${esc(p.name)}"></div>
      <div><label>预设模板（选择会覆盖下方值）</label>
        <select id="f_preset">
          ${Object.keys(PRESET_NAMES).filter((k) => k !== "official").map((k) =>
            `<option value="${k}" ${p.preset === k ? "selected" : ""}>${PRESET_NAMES[k]}</option>`).join("")}
        </select>
      </div>
    </div>
    <label>Base URL（必须 https）</label>
    <input type="text" id="f_baseUrl" value="${esc(p.baseUrl || "")}" placeholder="https://api.xxx.com/anthropic">
    <label>API Key 来源（环境变量名，推荐）</label>
    <input type="text" id="f_envVar" value="${esc(p.authTokenEnvVar || "")}" placeholder="如 DEEPSEEK_API_KEY">
    <div class="key-status ${p.keyResolved ? "ok" : "bad"}" id="keyStatus">
      ${p.official ? "" : (p.keyResolved ? "✓ 已解析：" + esc(p.keyPreview) : "✗ " + esc(p.keyError || "未检测"))}
    </div>
    <details class="plainkey">
      <summary>明文 key（不安全，仅本机存储）${p.authTokenLiteralSet ? " · 已设置" : ""}</summary>
      <div class="warn-banner">明文 key 会以未加密形式保存在本机项目目录的 config/profiles.json 中，仅在确认环境变量方案不可行时使用。</div>
      <textarea id="f_literal" rows="2" placeholder="${p.authTokenLiteralSet ? "已设置明文 key（不显示原值）；输入新值可覆盖" : "粘贴明文 key"}" style="width:100%"></textarea>
      ${p.authTokenLiteralSet ? '<label style="margin-top:6px;"><input type="checkbox" id="f_clearLiteral"> 清除已保存的明文 key</label>' : ""}
    </details>
    <div class="form-row">
      <div><label>ANTHROPIC_MODEL（主模型）</label><input type="text" id="f_model" value="${esc(p.model || "")}"></div>
      <div><label>Opus 槽位</label><input type="text" id="f_opus" value="${esc(p.opusModel || "")}"></div>
    </div>
    <div class="form-row">
      <div><label>Sonnet 槽位</label><input type="text" id="f_sonnet" value="${esc(p.sonnetModel || "")}"></div>
      <div><label>Haiku 槽位</label><input type="text" id="f_haiku" value="${esc(p.haikuModel || "")}"></div>
    </div>
    <label>Subagent 模型</label>
    <input type="text" id="f_subagent" value="${esc(p.subagentModel || "")}">
    <label>附加环境变量（每行 KEY=VALUE，可选）</label>
    <textarea id="f_extraEnv" rows="3" style="width:100%" placeholder="CLAUDE_CODE_EFFORT_LEVEL=max">${esc(extraLines)}</textarea>
    <div class="editor-actions">
      <button class="btn-save" id="btnSave">保存</button>
      <button class="btn-go" id="btnGo">一键切换并启动</button>
      <button class="btn-danger" id="btnDelete">删除</button>
    </div>`;
  $("#f_preset").addEventListener("change", (e) => {
    const tpl = PRESET_TEMPLATES[e.target.value];
    if (!tpl) return;
    if (e.target.value !== "custom") $("#f_name").value = PRESET_NAMES[e.target.value];
    $("#f_baseUrl").value = tpl.baseUrl || "";
    $("#f_envVar").value = tpl.authTokenEnvVar || "";
    $("#f_model").value = tpl.model || "";
    $("#f_opus").value = tpl.opusModel || "";
    $("#f_sonnet").value = tpl.sonnetModel || "";
    $("#f_haiku").value = tpl.haikuModel || "";
    $("#f_subagent").value = tpl.subagentModel || "";
  });
  $("#btnSave").addEventListener("click", saveCurrent);
  $("#btnGo").addEventListener("click", async () => {
    const saved = await saveCurrent(true);
    if (saved) doLaunch(saved.id);
  });
  $("#btnDelete").addEventListener("click", async () => {
    if (!confirm(`确认删除 profile「${p.name}」？`)) return;
    try {
      await api(`/api/profiles/${p.id}`, { method: "DELETE" });
      selectedId = null;
      await loadProfiles();
      toast("已删除");
    } catch (e) { toast("删除失败：" + e.message, "err"); }
  });
}

function collectEditor() {
  const g = (id) => document.getElementById(id);
  if (!g("f_name")) return null;
  const name = g("f_name").value.trim();
  if (!name) { toast("名称不能为空", "err"); return null; }
  const baseUrl = g("f_baseUrl").value.trim();
  if (baseUrl && !baseUrl.startsWith("https://")) { toast("Base URL 必须以 https:// 开头", "err"); return null; }
  const extraEnv = {};
  for (const line of g("f_extraEnv").value.split("\n")) {
    const m = line.trim().match(/^([^=]+)=(.*)$/);
    if (m) extraEnv[m[1].trim()] = m[2].trim();
  }
  const body = {
    name, baseUrl,
    authTokenEnvVar: g("f_envVar").value.trim(),
    model: g("f_model").value.trim(),
    opusModel: g("f_opus").value.trim(),
    sonnetModel: g("f_sonnet").value.trim(),
    haikuModel: g("f_haiku").value.trim(),
    subagentModel: g("f_subagent").value.trim(),
    extraEnv,
  };
  const literal = g("f_literal").value.trim();
  if (literal) body.authTokenLiteral = literal;
  const clear = document.getElementById("f_clearLiteral");
  if (clear && clear.checked) body.clearLiteral = true;
  return body;
}

async function saveCurrent(silent = false) {
  const p = profiles.find((x) => x.id === selectedId);
  const body = collectEditor();
  if (!body || !p) return null;
  body.id = p.id;
  body.preset = $("#f_preset").value;
  body.enabled = p.enabled;
  try {
    await api("/api/profiles", { method: "POST", body });
    if (!silent) toast("已保存", "ok");
    await loadProfiles();
    return profiles.find((x) => x.id === p.id) || null;
  } catch (e) {
    toast("保存失败：" + e.message, "err");
    return null;
  }
}

/* ---------- 启动 / 停止 ---------- */
async function doLaunch(profileId) {
  const p = profiles.find((x) => x.id === profileId);
  if (!p) return;
  if (status.running && !confirm("将关闭当前运行的 Claude Desktop（未保存内容会丢失），继续？")) return;
  launching = true;
  renderList(); renderEditor();
  try {
    const data = await api("/api/launch", { method: "POST", body: { profileId } });
    if (data.ok) {
      toast(`已切换到「${p.name}」，桌面端启动中`, "ok");
    } else {
      toast("切换失败：" + (data.error || "未知错误"), "err");
    }
    await refreshStatus();
  } catch (e) {
    toast("启动失败：" + e.message, "err");
  }
  launching = false;
  renderList(); renderEditor();
}

async function doKill() {
  if (!status.running) { toast("桌面端未在运行"); return; }
  if (!confirm("确认停止 Claude Desktop？")) return;
  try {
    const data = await api("/api/kill", { method: "POST" });
    toast(data.ok ? "已停止桌面端" : ("停止失败：" + data.error), data.ok ? "ok" : "err");
    await refreshStatus();
  } catch (e) { toast("停止失败：" + e.message, "err"); }
}

/* ---------- 新建 profile ---------- */
function showNewModal() {
  const root = $("#modalRoot");
  root.innerHTML = `
    <div class="modal-bg" id="modalBg">
      <div class="modal">
        <h3>新建 profile</h3>
        <label>预设模板</label>
        <select id="m_preset" style="width:100%">
          ${Object.keys(PRESET_NAMES).filter((k) => k !== "official").map((k) =>
            `<option value="${k}">${PRESET_NAMES[k]}</option>`).join("")}
        </select>
        <label>名称（留空用模板名）</label>
        <input type="text" id="m_name" style="width:100%">
        <div class="modal-actions">
          <button class="btn-cancel" id="mCancel">取消</button>
          <button class="btn-save" id="mOk">创建</button>
        </div>
      </div>
    </div>`;
  $("#mCancel").addEventListener("click", () => root.innerHTML = "");
  $("#modalBg").addEventListener("click", (e) => { if (e.target.id === "modalBg") root.innerHTML = ""; });
  $("#mOk").addEventListener("click", async () => {
    const preset = $("#m_preset").value;
    const name = $("#m_name").value.trim() || PRESET_NAMES[preset];
    const tpl = PRESET_TEMPLATES[preset] || {};
    const body = {
      name, preset, enabled: true,
      baseUrl: tpl.baseUrl || "", authTokenEnvVar: tpl.authTokenEnvVar || "",
      model: tpl.model || "", opusModel: tpl.opusModel || "", sonnetModel: tpl.sonnetModel || "",
      haikuModel: tpl.haikuModel || "", subagentModel: tpl.subagentModel || "", extraEnv: {},
    };
    try {
      const r = await api("/api/profiles", { method: "POST", body });
      root.innerHTML = "";
      selectedId = r.id;
      await loadProfiles();
      toast("已创建");
    } catch (e) { toast("创建失败：" + e.message, "err"); }
  });
}

/* ---------- 日志 ---------- */
async function pollLogs() {
  try {
    const data = await api("/api/logs?since=" + logSeq);
    logSeq = data.latest || logSeq;
    if (!data.entries || !data.entries.length) return;
    const box = $("#logBox");
    const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 30;
    for (const e of data.entries) {
      const div = document.createElement("div");
      div.className = "log-line " + e.level;
      div.innerHTML = `<span class="t">[${esc(e.ts)}]</span> ${esc(e.msg)}`;
      box.appendChild(div);
    }
    while (box.children.length > 500) box.removeChild(box.firstChild);
    if ($("#autoScroll").checked || atBottom) box.scrollTop = box.scrollHeight;
  } catch (_) { /* 忽略轮询错误 */ }
}

/* ---------- 初始化 ---------- */
async function loadProfiles() {
  try {
    const data = await api("/api/profiles");
    profiles = data.profiles;
    if (!profiles.some((p) => p.id === selectedId)) {
      selectedId = data.lastProfile || (profiles[0] && profiles[0].id) || null;
    }
    renderList(); renderEditor();
  } catch (e) { toast("加载 profile 失败：" + e.message, "err"); }
}

$("#btnKill").addEventListener("click", doKill);
$("#btnNew").addEventListener("click", showNewModal);
$("#btnClearLog").addEventListener("click", () => { $("#logBox").innerHTML = ""; });

(async function init() {
  try {
    const s = await api("/api/status");
    $("#versionTag").textContent = "v" + (s.version || "?") + " · 端口 " + (s.port || "?");
  } catch (_) {}
  await loadProfiles();
  await refreshStatus();
  await pollLogs();
  setInterval(refreshStatus, 4000);
  setInterval(pollLogs, 2000);
})();
