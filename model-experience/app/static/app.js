const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

/* ------------------------------------------------------------------ */
/* 基础工具                                                           */
/* ------------------------------------------------------------------ */
function toast(message, type = "info", ms = 2600) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.toggle("error", type === "error");
  el.classList.add("show");
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => el.classList.remove("show"), ms);
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("已复制");
  } catch {
    toast("复制失败，请手动选择", "error");
  }
}

async function api(path, options = {}) {
  const resp = await fetch(path, {
    headers: options.body ? { "Content-Type": "application/json" } : undefined,
    ...options,
  });
  if (resp.status === 401) {
    location.href = "/login";
    throw new Error("未登录");
  }
  if (!resp.ok) {
    let detail = resp.statusText;
    try { detail = (await resp.json()).detail || detail; } catch { /* ignore */ }
    throw new Error(detail);
  }
  const type = resp.headers.get("content-type") || "";
  return type.includes("application/json") ? resp.json() : resp.text();
}

async function* readSSE(resp) {
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const raw = buf.slice(0, idx).trim();
      buf = buf.slice(idx + 2);
      for (const line of raw.split("\n")) {
        if (!line.startsWith("data:")) continue;
        const data = line.slice(5).trim();
        if (!data) continue;
        try { yield JSON.parse(data); } catch { /* 忽略坏帧 */ }
      }
    }
  }
}

async function streamRequest(url, options, { onMeta, onDelta, signal } = {}) {
  const resp = await fetch(url, { ...options, signal });
  if (!resp.ok) {
    let detail = resp.statusText;
    try { detail = (await resp.json()).detail || detail; } catch { /* ignore */ }
    throw new Error(detail);
  }
  let full = "";
  for await (const ev of readSSE(resp)) {
    if (ev.meta) onMeta && onMeta(ev.meta);
    if (ev.delta) { full += ev.delta; onDelta && onDelta(full); }
    if (ev.error) throw new Error(ev.error);
    if (ev.done) break;
  }
  return full;
}

function fillSelect(sel, items, valueKey = "id", labelKey = "label") {
  const el = $(sel);
  el.innerHTML = "";
  for (const item of items) {
    const opt = document.createElement("option");
    opt.value = item[valueKey];
    opt.textContent = item[labelKey] || item[valueKey];
    el.appendChild(opt);
  }
}

function chip(sel, ready, hint) {
  const el = $(sel);
  const base = el.dataset.base || (el.dataset.base = el.textContent.trim());
  el.classList.toggle("on", !!ready);
  el.classList.toggle("off", !ready);
  el.textContent = ready ? base : `${base} · 未配置`;
  el.title = ready ? "已配置" : hint || "未配置";
}

function bindRange(id) {
  const input = $(id);
  const out = input.parentElement.querySelector("output");
  const sync = () => { if (out) out.textContent = input.value; };
  input.addEventListener("input", sync);
  sync();
}

function activateTab(name) {
  const tab = document.querySelector(`.tab[data-tab="${name}"]`);
  const panel = document.querySelector(`#panel-${name}`);
  if (!tab || !panel || tab.hidden) return;
  $$(".tab").forEach((t) => t.classList.remove("active"));
  $$(".panel").forEach((p) => p.classList.remove("active"));
  tab.classList.add("active");
  panel.classList.add("active");
  window.history.replaceState(null, "", `#${name}`);
  if (name === "conversations") loadConversations();
  if (name === "courses") loadCourses();
  if (name === "training") loadJobs();
  if (name === "competition") loadCompetitions();
  if (name === "users") loadUsers();
  if (name === "health") loadHealth();
  if (name === "resources") loadResources();
}

function escapeHtml(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

/* ------------------------------------------------------------------ */
/* 初始化                                                             */
/* ------------------------------------------------------------------ */
let config = null;
let me = null;

async function init() {
  config = await api("/api/config");
  me = config.user;

  $("#user-name").textContent = me.display_name || me.username;
  $("#user-role").textContent = { admin: "管理员", teacher: "教师", student: "学生" }[me.role] || me.role;
  $("#user-avatar").textContent = (me.display_name || me.username).slice(0, 1).toUpperCase();
  $("#logout").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" });
    location.href = "/login";
  });
  if (me.role === "admin") {
    $$(".admin-tab").forEach((t) => { t.hidden = false; });
    $("#admin-group").hidden = false;
  }
  if (me.role === "student") {
    $("#course-create-toggle").hidden = true;
    $("#comp-create-toggle").hidden = true;
  }

  fillSelect("#text-model", config.models.text);
  fillSelect("#vision-model", config.models.vision);
  fillSelect("#omni-model", config.models.omni);
  fillSelect("#tts-voice", config.voices, "vcn", "label");

  chip("#chip-dashscope", config.status.dashscope, config.hints.dashscope);
  chip("#chip-ark", config.status.ark, config.hints.ark);
  chip("#chip-iflytek", config.status.iflytek, config.hints.iflytek);
  chip("#chip-oss", config.status.oss, config.hints.oss);

  bindRange("#temperature");
  bindRange("#top-p");
  bindRange("#tts-speed");

  bindCommon();
  bindText();
  bindSpeech();
  bindVision();
  bindOmni();
  bindPlatform();

  const initial = (location.hash || "").replace("#", "") || "text";
  activateTab(initial);

  window.addEventListener("hashchange", () => {
    const name = (location.hash || "").replace("#", "");
    if (name) activateTab(name);
  });
}

function bindCommon() {
  $$(".preset").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("#temperature").value = btn.dataset.temp;
      $("#temperature").dispatchEvent(new Event("input"));
      $("#top-p").value = btn.dataset.topp;
      $("#top-p").dispatchEvent(new Event("input"));
      toast(`已切换参数：温度 ${btn.dataset.temp} / Top-P ${btn.dataset.topp}`);
    });
  });

  $$(".tpl").forEach((btn) => {
    btn.addEventListener("click", () => { $("#vision-question").value = btn.dataset.text; });
  });

  $$(".tab").forEach((tab) => {
    if (tab.hidden) return;
    tab.addEventListener("click", () => activateTab(tab.dataset.tab));
  });

  $("#oss-file").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    $("#oss-result").textContent = "上传中…";
    try {
      const data = await uploadFile(file);
      const label = data.storage === "oss" ? "OSS" : "本地";
      $("#oss-result").textContent = `${label}：${data.url}`;
      toast(`已上传到 ${label}`);
    } catch (err) {
      $("#oss-result").textContent = "上传失败：" + err.message;
      toast("上传失败：" + err.message, "error");
    }
  });
}

async function uploadFile(file) {
  const fd = new FormData();
  fd.append("file", file);
  const resp = await fetch("/api/upload", { method: "POST", body: fd });
  if (!resp.ok) {
    let detail = resp.statusText;
    try { detail = (await resp.json()).detail || detail; } catch { /* ignore */ }
    throw new Error(detail);
  }
  return resp.json();
}

function bindDrop(dropSel, inputSel) {
  const drop = $(dropSel);
  const input = $(inputSel);
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("dragover"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("dragover"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("dragover");
    if (!e.dataTransfer.files[0]) return;
    input.files = e.dataTransfer.files;
    input.dispatchEvent(new Event("change"));
  });
}

/* ------------------------------------------------------------------ */
/* 文本 + 会话                                                        */
/* ------------------------------------------------------------------ */
let chatMessages = [];
let currentConversationId = null;
let textAbort = null;

function bindText() {
  $("#text-send").addEventListener("click", sendText);
  $("#text-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendText(); }
  });
  $("#text-stop").addEventListener("click", () => { if (textAbort) textAbort.abort(); });
  $("#text-clear").addEventListener("click", () => {
    chatMessages = [];
    currentConversationId = null;
    $("#text-chat").innerHTML = "";
    $("#conv-indicator").textContent = "";
    toast("已开始新会话");
  });
  $("#conv-new").addEventListener("click", () => {
    chatMessages = [];
    currentConversationId = null;
    $("#text-chat").innerHTML = "";
    $("#conv-indicator").textContent = "";
    activateTab("text");
    toast("新会话");
  });
  $("#conv-refresh").addEventListener("click", loadConversations);
}

function renderMessages(messages) {
  const chat = $("#text-chat");
  chat.innerHTML = "";
  for (const m of messages) {
    const el = document.createElement("div");
    el.className = `msg ${m.role === "user" ? "user" : "assistant"}`;
    el.textContent = m.content;
    chat.appendChild(el);
  }
  chat.scrollTop = chat.scrollHeight;
}

function addMsg(role, text) {
  const el = document.createElement("div");
  el.className = `msg ${role}`;
  el.textContent = text;
  $("#text-chat").appendChild(el);
  $("#text-chat").scrollTop = $("#text-chat").scrollHeight;
  return el;
}

function addTools(bubble) {
  const tools = document.createElement("div");
  tools.className = "msg-tools";
  const copy = document.createElement("button");
  copy.className = "link";
  copy.textContent = "复制";
  copy.addEventListener("click", () => copyText(bubble.textContent));
  tools.appendChild(copy);
  $("#text-chat").appendChild(tools);
  $("#text-chat").scrollTop = $("#text-chat").scrollHeight;
}

async function sendText() {
  const input = $("#text-input");
  const text = input.value.trim();
  if (!text || textAbort) return;
  input.value = "";

  if (!currentConversationId) {
    try {
      const conv = await api("/api/conversations", {
        method: "POST",
        body: JSON.stringify({ title: text.slice(0, 20), model: $("#text-model").value }),
      });
      currentConversationId = conv.id;
    } catch (err) {
      toast("创建会话失败：" + err.message, "error");
      return;
    }
  }

  chatMessages.push({ role: "user", content: text });
  addMsg("user", text);
  const bubble = addMsg("assistant", "正在生成…");
  const btn = $("#text-send");
  const stop = $("#text-stop");
  btn.disabled = true;
  stop.hidden = false;
  textAbort = new AbortController();

  const payload = {
    model: $("#text-model").value,
    system: $("#system-prompt").value,
    messages: chatMessages,
    temperature: parseFloat($("#temperature").value),
    top_p: parseFloat($("#top-p").value),
    max_tokens: parseInt($("#max-tokens").value, 10) || null,
    conversation_id: currentConversationId,
  };

  try {
    await streamRequest(
      "/api/text/chat",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: textAbort.signal,
      },
      {
        onDelta: (full) => {
          bubble.textContent = full;
          bubble.parentElement.scrollTop = bubble.parentElement.scrollHeight;
        },
      }
    );
    chatMessages.push({ role: "assistant", content: bubble.textContent });
    addTools(bubble);
    $("#conv-indicator").textContent = `会话 #${currentConversationId}`;
  } catch (err) {
    if (err.name === "AbortError") {
      toast("已停止生成");
    } else {
      bubble.classList.add("error");
      bubble.textContent = "出错：" + err.message;
      toast(err.message, "error", 4000);
    }
  } finally {
    textAbort = null;
    btn.disabled = false;
    stop.hidden = true;
  }
}

async function loadConversations() {
  const list = $("#conv-list");
  list.innerHTML = "<div class='hint'>加载中…</div>";
  try {
    const items = await api("/api/conversations");
    if (!items.length) {
      list.innerHTML = "<div class='hint'>还没有会话。去「文本」页聊一句就自动建一个。</div>";
      return;
    }
    list.innerHTML = items.map((c) => `
      <div class="row-item">
        <div class="grow">
          <div class="item-title">${escapeHtml(c.title)}</div>
          <div class="hint">${escapeHtml(c.model || "")} · ${c.message_count} 条 · ${escapeHtml(c.updated_at)}</div>
        </div>
        <button class="ghost" data-open="${c.id}">打开</button>
        <button class="ghost danger" data-del="${c.id}">删除</button>
      </div>`).join("");
    list.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => openConversation(+b.dataset.open)));
    list.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("删除这个会话？")) return;
      await api(`/api/conversations/${b.dataset.del}`, { method: "DELETE" });
      toast("已删除");
      loadConversations();
    }));
  } catch (err) {
    list.innerHTML = `<div class="hint">加载失败：${escapeHtml(err.message)}</div>`;
  }
}

async function openConversation(id) {
  const conv = await api(`/api/conversations/${id}`);
  currentConversationId = conv.id;
  chatMessages = conv.messages.map((m) => ({ role: m.role, content: m.content }));
  renderMessages(conv.messages);
  $("#conv-indicator").textContent = `会话 #${conv.id}`;
  activateTab("text");
}

/* ------------------------------------------------------------------ */
/* 语音 / 视觉 / 全模态（与之前一致）                                   */
/* ------------------------------------------------------------------ */
let recorder = null;
let recTimer = null;

function toPcm16(float32) {
  const out = new Int16Array(float32.length);
  for (let i = 0; i < float32.length; i++) {
    const s = Math.max(-1, Math.min(1, float32[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

function resample(data, from, to) {
  if (from === to) return data;
  const ratio = from / to;
  const outLen = Math.max(1, Math.floor(data.length / ratio));
  const out = new Float32Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const pos = i * ratio;
    const i0 = Math.floor(pos);
    const i1 = Math.min(i0 + 1, data.length - 1);
    const frac = pos - i0;
    out[i] = data[i0] * (1 - frac) + data[i1] * frac;
  }
  return out;
}

function toBase64(int16) {
  const bytes = new Uint8Array(int16.buffer);
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function bindSpeech() {
  $("#rec-btn").addEventListener("click", toggleRecord);
  $("#asr-copy").addEventListener("click", () => {
    const text = $("#asr-output").textContent.trim();
    if (text && !text.startsWith("识别结果会显示")) copyText(text);
  });
  $("#asr-clear").addEventListener("click", () => {
    $("#asr-output").textContent = "识别结果会显示在这里";
    $("#asr-output").classList.remove("error");
    $("#rec-status").textContent = "未开始";
  });
  $("#tts-text").addEventListener("input", () => {
    $("#tts-count").textContent = `${$("#tts-text").value.length}/1000`;
  });
  $("#tts-btn").addEventListener("click", speak);
}

function startTimer() {
  const started = Date.now();
  const el = $("#rec-timer");
  const tick = () => {
    const sec = Math.floor((Date.now() - started) / 1000);
    el.textContent = `${String(Math.floor(sec / 60)).padStart(2, "0")}:${String(sec % 60).padStart(2, "0")}`;
    if (sec >= 60) { toast("录音超过 60 秒，先停一下分段识别", "error"); stopRecording(false); }
  };
  tick();
  recTimer = setInterval(tick, 500);
}

function stopTimer() { if (recTimer) { clearInterval(recTimer); recTimer = null; } }

async function toggleRecord() {
  const btn = $("#rec-btn");
  if (recorder) { await stopRecording(true); return; }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
    const ctx = new AudioContext();
    const src = ctx.createMediaStreamSource(stream);
    const proc = ctx.createScriptProcessor(4096, 1, 1);
    const chunks = [];
    proc.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
    src.connect(proc);
    proc.connect(ctx.destination);
    recorder = { stream, ctx, src, proc, chunks, rate: ctx.sampleRate };
    btn.textContent = "结束录音";
    btn.classList.add("recording");
    $("#rec-status").textContent = "录音中…再点一次结束";
    $("#asr-output").textContent = "";
    $("#asr-output").classList.remove("error");
    startTimer();
  } catch (err) {
    toast("打不开麦克风：" + err.message, "error");
  }
}

async function stopRecording(doRequest) {
  const btn = $("#rec-btn");
  const status = $("#rec-status");
  const r = recorder;
  if (!r) return;
  recorder = null;
  stopTimer();
  btn.classList.remove("recording");
  btn.textContent = "开始录音";
  r.proc.disconnect();
  r.src.disconnect();
  r.stream.getTracks().forEach((t) => t.stop());
  await r.ctx.close();

  if (!doRequest) { status.textContent = "已停止"; return; }

  const total = r.chunks.reduce((n, c) => n + c.length, 0);
  if (!total) { status.textContent = "没有录到声音"; toast("没有录到声音", "error"); return; }

  const merged = new Float32Array(total);
  let offset = 0;
  for (const c of r.chunks) { merged.set(c, offset); offset += c.length; }
  const pcm16 = toPcm16(resample(merged, r.rate, 16000));

  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>识别中';
  status.textContent = "上传识别…";

  try {
    const data = await api("/api/speech/asr", {
      method: "POST",
      body: JSON.stringify({ audio: toBase64(pcm16) }),
    });
    $("#asr-output").textContent = data.text || "（没有识别到内容）";
    status.textContent = "识别完成";
    toast("识别完成");
  } catch (err) {
    $("#asr-output").textContent = "识别失败：" + err.message;
    $("#asr-output").classList.add("error");
    status.textContent = "失败";
    toast("识别失败：" + err.message, "error", 4000);
  } finally {
    btn.disabled = false;
    btn.textContent = "开始录音";
  }
}

async function speak() {
  const text = $("#tts-text").value.trim();
  if (!text) { toast("先写点要朗读的文字", "error"); return; }
  const btn = $("#tts-btn");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>合成中';
  try {
    const resp = await fetch("/api/speech/tts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        voice: $("#tts-voice").value,
        speed: parseInt($("#tts-speed").value, 10),
      }),
    });
    if (!resp.ok) {
      let detail = resp.statusText;
      try { detail = (await resp.json()).detail || detail; } catch { /* ignore */ }
      throw new Error(detail);
    }
    const blob = await resp.blob();
    const audio = $("#tts-audio");
    audio.src = URL.createObjectURL(blob);
    audio.play();
    const link = $("#tts-download");
    link.href = audio.src;
    link.hidden = false;
    toast("合成完成");
  } catch (err) {
    toast("合成失败：" + err.message, "error", 4000);
  } finally {
    btn.disabled = false;
    btn.textContent = "合成并播放";
  }
}

function bindVision() {
  $("#vision-file").addEventListener("change", (e) => {
    const file = e.target.files[0];
    const img = $("#vision-preview");
    if (!file) { img.classList.remove("show"); return; }
    img.src = URL.createObjectURL(file);
    img.classList.add("show");
  });
  $("#vision-send").addEventListener("click", sendVision);
  bindDrop("#vision-drop", "#vision-file");
}

async function sendVision() {
  const file = $("#vision-file").files[0];
  const question = $("#vision-question").value.trim();
  if (!file) { toast("先选一张图片", "error"); return; }
  if (!question) { toast("写一下问题", "error"); return; }

  const fd = new FormData();
  fd.append("question", question);
  fd.append("model", $("#vision-model").value);
  fd.append("image", file);

  const out = $("#vision-output");
  out.classList.remove("error");
  out.textContent = "正在分析…";
  const btn = $("#vision-send");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>分析中';

  try {
    await streamRequest("/api/vision/chat", { method: "POST", body: fd }, {
      onMeta: (meta) => {
        if (meta && meta.url) $("#vision-storage").textContent = `图片地址（${meta.storage}）：${meta.url}`;
      },
      onDelta: (full) => { out.textContent = full; },
    });
  } catch (err) {
    out.classList.add("error");
    out.textContent = "出错：" + err.message;
    toast(err.message, "error", 4000);
  } finally {
    btn.disabled = false;
    btn.textContent = "发送";
  }
}

function bindOmni() {
  $("#omni-image").addEventListener("change", (e) => {
    $("#omni-image-name").textContent = e.target.files[0] ? `已选：${e.target.files[0].name}` : "";
  });
  $("#omni-audio").addEventListener("change", (e) => {
    $("#omni-audio-name").textContent = e.target.files[0] ? `已选：${e.target.files[0].name}` : "";
  });
  $("#omni-send").addEventListener("click", sendOmni);
}

async function sendOmni() {
  const text = $("#omni-text").value.trim();
  const image = $("#omni-image").files[0];
  const audio = $("#omni-audio").files[0];
  if (!text && !image && !audio) { toast("至少给文字、图片、音频中的一样", "error"); return; }

  const fd = new FormData();
  fd.append("text", text);
  fd.append("model", $("#omni-model").value);
  if (image) fd.append("image", image);
  if (audio) fd.append("audio", audio);

  const out = $("#omni-output");
  out.classList.remove("error");
  out.textContent = "正在分析…";
  const btn = $("#omni-send");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>分析中';

  try {
    await streamRequest("/api/omni/chat", { method: "POST", body: fd }, {
      onMeta: (meta) => {
        const parts = [];
        if (meta.image) parts.push(`图片：${meta.image.url}`);
        if (meta.audio) parts.push(`音频：${meta.audio.url}`);
        $("#omni-storage").textContent = parts.join(" ｜ ");
      },
      onDelta: (full) => { out.textContent = full; },
    });
  } catch (err) {
    out.classList.add("error");
    out.textContent = "出错：" + err.message;
    toast(err.message, "error", 4000);
  } finally {
    btn.disabled = false;
    btn.textContent = "发送";
  }
}

/* ------------------------------------------------------------------ */
/* 平台：课程 / 训练 / 竞赛 / 用户                                     */
/* ------------------------------------------------------------------ */
function bindPlatform() {
  $("#course-create-toggle").addEventListener("click", () => {
    $("#course-form").hidden = !$("#course-form").hidden;
  });
  $("#course-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/courses", {
        method: "POST",
        body: JSON.stringify({
          title: $("#course-title").value.trim(),
          description: $("#course-desc").value.trim(),
          level: $("#course-level").value,
          category: $("#course-category").value,
          hours: parseInt($("#course-hours").value, 10) || 0,
        }),
      });
      $("#course-form").hidden = true;
      $("#course-title").value = "";
      $("#course-desc").value = "";
      toast("课程已创建");
      loadCourses();
    } catch (err) { toast(err.message, "error"); }
  });
  $("#course-search").addEventListener("input", debounce(() => {
    courseFilter.q = $("#course-search").value.trim();
    loadCourses();
  }, 250));
  $$("#panel-courses .chip-btn[data-level]").forEach((btn) => btn.addEventListener("click", () => {
    $$("#panel-courses .chip-btn[data-level]").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    courseFilter.level = btn.dataset.level;
    loadCourses();
  }));
  $$("#panel-courses .chip-btn[data-category]").forEach((btn) => btn.addEventListener("click", () => {
    $$("#panel-courses .chip-btn[data-category]").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    courseFilter.category = btn.dataset.category;
    loadCourses();
  }));
  $("#course-back").addEventListener("click", () => {
    $("#course-detail").hidden = true;
    $("#course-list").hidden = false;
    $("#course-back").hidden = true;
  });

  $("#job-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/training/jobs", {
        method: "POST",
        body: JSON.stringify({
          model: $("#job-model").value,
          dataset: $("#job-dataset").value.trim() || "demo",
          epochs: parseInt($("#job-epochs").value, 10) || 3,
          lr: $("#job-lr").value.trim() || "1e-5",
        }),
      });
      toast("任务已提交");
      loadJobs();
    } catch (err) { toast(err.message, "error"); }
  });

  $("#comp-create-toggle").addEventListener("click", () => {
    $("#comp-form").hidden = !$("#comp-form").hidden;
  });
  $("#comp-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/competitions", {
        method: "POST",
        body: JSON.stringify({
          title: $("#comp-title").value.trim(),
          description: $("#comp-desc").value.trim(),
        }),
      });
      $("#comp-form").hidden = true;
      $("#comp-title").value = "";
      $("#comp-desc").value = "";
      toast("竞赛已创建");
      loadCompetitions();
    } catch (err) { toast(err.message, "error"); }
  });
  $("#comp-back").addEventListener("click", () => {
    $("#comp-detail").hidden = true;
    $("#comp-list").hidden = false;
    $("#comp-back").hidden = true;
  });

  $("#user-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/admin/users", {
        method: "POST",
        body: JSON.stringify({
          username: $("#user-username").value.trim(),
          password: $("#user-password").value,
          display_name: $("#user-display").value.trim(),
          role: $("#user-role-sel").value,
        }),
      });
      $("#user-username").value = "";
      $("#user-password").value = "";
      $("#user-display").value = "";
      toast("用户已创建");
      loadUsers();
    } catch (err) { toast(err.message, "error"); }
  });

  setInterval(() => {
    if ($("#panel-training").classList.contains("active")) loadJobs();
    if ($("#panel-health").classList.contains("active")) loadHealth();
  }, 2500);

  $("#health-refresh").addEventListener("click", loadHealth);

  $$("#resource-tabs .chip-btn").forEach((btn) => btn.addEventListener("click", () => {
    $$("#resource-tabs .chip-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    resourceTab = btn.dataset.resTab;
    renderResources();
  }));
}

let courseFilter = { level: "", category: "", q: "" };

function debounce(fn, ms) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

async function loadCourses() {
  const grid = $("#course-list");
  grid.innerHTML = "<div class='hint'>加载中…</div>";
  const params = new URLSearchParams();
  if (courseFilter.level) params.set("level", courseFilter.level);
  if (courseFilter.category) params.set("category", courseFilter.category);
  if (courseFilter.q) params.set("q", courseFilter.q);
  try {
    const items = await api(`/api/courses?${params.toString()}`);
    if (!items.length) { grid.innerHTML = "<div class='hint'>没有匹配的课程</div>"; return; }
    grid.innerHTML = items.map((c) => `
      <div class="course-card" data-course="${c.id}">
        <div class="course-tags">
          <span class="tag level">${escapeHtml(c.level)}</span>
          <span class="tag cat">${escapeHtml(c.category)}</span>
        </div>
        <h3>${escapeHtml(c.title)}</h3>
        <p>${escapeHtml(c.description)}</p>
        <div class="course-meta">
          <span>📖 ${c.lesson_count} 章节课时</span>
          <span>⏱ ${c.hours} 学时</span>
        </div>
        <div class="course-meta">
          <span>${escapeHtml(c.owner_name)}</span>
          <span>${c.student_count} 人报名${c.enrolled ? " · 已报名" : ""}</span>
        </div>
      </div>`).join("");
    grid.querySelectorAll("[data-course]").forEach((el) => {
      el.addEventListener("click", () => openCourse(+el.dataset.course));
    });
  } catch (err) {
    grid.innerHTML = `<div class="hint">加载失败：${escapeHtml(err.message)}</div>`;
  }
}

async function openCourse(id) {
  const data = await api(`/api/courses/${id}`);
  $("#course-list").hidden = true;
  $("#course-back").hidden = false;
  $("#course-detail").hidden = false;
  const done = new Set(data.completed);
  let activeId = data.lessons.length ? data.lessons[0].id : null;

  const renderLesson = () => {
    const lesson = data.lessons.find((l) => l.id === activeId);
    $("#course-detail").innerHTML = `
      <aside class="lesson-nav">
        <div class="course-name">${escapeHtml(data.course.title)}</div>
        ${data.lessons.map((l) => `
          <button class="lesson-item ${l.id === activeId ? "active" : ""}" data-lesson="${l.id}">
            ${done.has(l.id) ? "✓ " : ""}${escapeHtml(l.title)}
          </button>`).join("")}
      </aside>
      <div class="lesson-main">
        ${lesson ? `
          <h3>${escapeHtml(lesson.title)}</h3>
          ${lesson.video_url
            ? `<video class="lesson-video" controls src="${escapeHtml(lesson.video_url)}"></video>`
            : `<div class="video-placeholder">本节暂未配置视频（加课时可填视频地址）</div>`}
          <div class="lesson-content">${escapeHtml(lesson.content)}</div>
          <div class="row">
            <button class="ghost" id="lesson-complete">${done.has(lesson.id) ? "✓ 已完成" : "标记完成"}</button>
            <button class="ghost" id="course-enroll">报名课程</button>
          </div>` : "<div class='hint'>还没有课时</div>"}
        ${data.owner ? `
          <form class="inline-form" id="lesson-form">
            <input id="lesson-title" placeholder="课时标题" required />
            <input id="lesson-content" placeholder="课时内容" />
            <input id="lesson-video" placeholder="视频地址（可选，mp4 直链）" />
            <button type="submit">加课</button>
          </form>` : ""}
      </div>`;

    $("#course-detail").querySelectorAll("[data-lesson]").forEach((b) => {
      b.addEventListener("click", () => { activeId = +b.dataset.lesson; renderLesson(); });
    });
    const complete = $("#lesson-complete");
    if (complete && lesson) complete.addEventListener("click", async () => {
      await api(`/api/lessons/${lesson.id}/complete`, { method: "POST" });
      done.add(lesson.id);
      toast("已标记完成");
      renderLesson();
    });
    $("#course-enroll").addEventListener("click", async () => {
      await api(`/api/courses/${id}/enroll`, { method: "POST" });
      toast("报名成功");
    });
    const form = $("#lesson-form");
    if (form) form.addEventListener("submit", async (e) => {
      e.preventDefault();
      await api(`/api/courses/${id}/lessons`, {
        method: "POST",
        body: JSON.stringify({
          title: $("#lesson-title").value.trim(),
          content: $("#lesson-content").value.trim(),
          video_url: $("#lesson-video").value.trim(),
        }),
      });
      toast("已加课");
      openCourse(id);
    });
  };

  renderLesson();
}

async function loadJobs() {
  const list = $("#job-list");
  try {
    const items = await api("/api/training/jobs");
    if (!items.length) { list.innerHTML = "<div class='hint'>还没有训练任务</div>"; return; }
    list.innerHTML = items.map((j) => {
      const cls = j.status === "completed" ? "ok" : j.status === "running" ? "warn" : "";
      return `
        <div class="row-item">
          <div class="grow">
            <div class="item-title">#${j.id} ${escapeHtml(j.model)} · ${escapeHtml(j.dataset)} <span class="badge ${cls}">${j.status}</span></div>
            <div class="hint">${j.progress}% · ${escapeHtml(j.owner_name || "")} · ${escapeHtml(j.created_at)}</div>
            <div class="progress"><div style="width:${j.progress}%"></div></div>
            <details><summary class="hint">日志</summary><pre class="output">${escapeHtml(j.logs || "")}</pre></details>
          </div>
        </div>`;
    }).join("");
  } catch (err) {
    list.innerHTML = `<div class="hint">加载失败：${escapeHtml(err.message)}</div>`;
  }
}

async function loadCompetitions() {
  const list = $("#comp-list");
  list.innerHTML = "<div class='hint'>加载中…</div>";
  try {
    const items = await api("/api/competitions");
    if (!items.length) { list.innerHTML = "<div class='hint'>还没有竞赛</div>"; return; }
    list.innerHTML = items.map((c) => `
      <div class="row-item">
        <div class="grow">
          <div class="item-title">${escapeHtml(c.title)} ${c.submitted ? "<span class='badge ok'>已提交</span>" : ""}</div>
          <div class="hint">${c.entry_count} 份作品</div>
        </div>
        <button class="ghost" data-comp="${c.id}">查看</button>
      </div>`).join("");
    list.querySelectorAll("[data-comp]").forEach((b) => b.addEventListener("click", () => openCompetition(+b.dataset.comp)));
  } catch (err) {
    list.innerHTML = `<div class="hint">加载失败：${escapeHtml(err.message)}</div>`;
  }
}

async function openCompetition(id) {
  const data = await api(`/api/competitions/${id}`);
  $("#comp-list").hidden = true;
  $("#comp-back").hidden = false;
  $("#comp-detail").hidden = false;

  const entries = data.entries.map((e) => `
    <div class="lesson">
      <div class="lesson-head">
        <strong>${escapeHtml(e.title)}</strong>
        <span class="hint">${escapeHtml(e.owner_name)} ${e.score !== null && e.score !== undefined ? "· 得分 " + e.score : ""}</span>
      </div>
      <pre class="output">${escapeHtml(e.content)}</pre>
      ${data.can_score ? `<div class="row"><input type="number" step="0.5" min="0" max="100" placeholder="分数" data-score-input="${e.id}" /><button class="ghost" data-score="${e.id}">评分</button></div>` : ""}
    </div>`).join("");

  $("#comp-detail").innerHTML = `
    <div class="detail-head">
      <h3>${escapeHtml(data.competition.title)}</h3>
      <p class="hint">${escapeHtml(data.competition.description)}</p>
    </div>
    <form class="inline-form" id="entry-form">
      <input id="entry-title" placeholder="作品标题" required />
      <input id="entry-content" placeholder="作品内容 / 提示词 / 链接" />
      <button type="submit">提交作品</button>
    </form>
    ${entries || "<div class='hint'>还没有作品</div>"}`;

  $("#entry-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api(`/api/competitions/${id}/entries`, {
      method: "POST",
      body: JSON.stringify({
        title: $("#entry-title").value.trim(),
        content: $("#entry-content").value.trim(),
      }),
    });
    toast("已提交");
    openCompetition(id);
  });

  $("#comp-detail").querySelectorAll("[data-score]").forEach((b) => b.addEventListener("click", async () => {
    const input = $(`[data-score-input="${b.dataset.score}"]`);
    await api(`/api/competitions/entries/${b.dataset.score}/score`, {
      method: "POST",
      body: JSON.stringify({ score: parseFloat(input.value) || 0 }),
    });
    toast("已评分");
    openCompetition(id);
  }));
}

async function loadUsers() {
  const list = $("#user-list");
  list.innerHTML = "<div class='hint'>加载中…</div>";
  try {
    const users = await api("/api/admin/users");
    list.innerHTML = `
      <table class="table">
        <thead><tr><th>ID</th><th>用户名</th><th>显示名</th><th>角色</th><th>创建时间</th><th>操作</th></tr></thead>
        <tbody>
          ${users.map((u) => `
            <tr>
              <td>${u.id}</td>
              <td>${escapeHtml(u.username)}</td>
              <td>${escapeHtml(u.display_name)}</td>
              <td>
                <select data-role="${u.id}">
                  ${["student", "teacher", "admin"].map((r) => `<option value="${r}" ${u.role === r ? "selected" : ""}>${r}</option>`).join("")}
                </select>
              </td>
              <td class="hint">${escapeHtml(u.created_at)}</td>
              <td>
                <button class="ghost" data-role-save="${u.id}">保存角色</button>
                <button class="ghost" data-pwd="${u.id}">重置密码</button>
              </td>
            </tr>`).join("")}
        </tbody>
      </table>`;

    list.querySelectorAll("[data-role-save]").forEach((b) => b.addEventListener("click", async () => {
      const id = b.dataset.roleSave;
      const role = list.querySelector(`[data-role="${id}"]`).value;
      await api(`/api/admin/users/${id}`, { method: "PATCH", body: JSON.stringify({ role }) });
      toast("角色已更新");
    }));
    list.querySelectorAll("[data-pwd]").forEach((b) => b.addEventListener("click", async () => {
      const pwd = prompt("新密码（至少 4 位）");
      if (!pwd) return;
      await api(`/api/admin/users/${b.dataset.pwd}`, { method: "PATCH", body: JSON.stringify({ password: pwd }) });
      toast("密码已重置");
    }));
  } catch (err) {
    list.innerHTML = `<div class="hint">加载失败：${escapeHtml(err.message)}</div>`;
  }
}

/* ------------------------------------------------------------------ */
/* 管理：健康监控 / 资源分配                                          */
/* ------------------------------------------------------------------ */
function fmtBytes(n) {
  if (!n) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i += 1; }
  return `${v.toFixed(v >= 10 ? 0 : 1)} ${units[i]}`;
}

function barLevel(pct) {
  if (pct >= 85) return "bad";
  if (pct >= 65) return "warn";
  return "";
}

const healthHistory = { cpu: [], gpu: [] };

function drawChart(canvas, values, color) {
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  ctx.strokeStyle = "#eef0f7";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i += 1) {
    const y = 8 + ((h - 24) * i) / 4;
    ctx.beginPath();
    ctx.moveTo(40, y);
    ctx.lineTo(w - 8, y);
    ctx.stroke();
  }

  ctx.fillStyle = "#9aa3b8";
  ctx.font = "10px sans-serif";
  for (let i = 0; i <= 4; i += 1) {
    const y = 8 + ((h - 24) * i) / 4;
    ctx.fillText(String(100 - i * 25), 8, y + 3);
  }

  if (!values.length) return;
  const maxN = 24;
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  ctx.beginPath();
  values.forEach((v, i) => {
    const x = 40 + ((w - 48) * i) / Math.max(1, Math.min(maxN, values.length) - 1);
    const y = 8 + (h - 24) * (1 - Math.min(100, Math.max(0, v)) / 100);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();

  const lastX = 40 + ((w - 48) * (values.length - 1)) / Math.max(1, Math.min(maxN, values.length) - 1);
  const lastY = 8 + (h - 24) * (1 - Math.min(100, Math.max(0, values[values.length - 1])) / 100);
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.arc(lastX, lastY, 3, 0, Math.PI * 2);
  ctx.fill();
}

async function loadHealth() {
  const box = $("#health-metrics");
  try {
    const d = await api("/api/admin/health");
    const cpu = d.cpu.percent;
    const gpu = d.gpu.available ? Math.max(...d.gpu.gpus.map((g) => g.util)) : 0;
    healthHistory.cpu.push(cpu);
    healthHistory.gpu.push(gpu);
    if (healthHistory.cpu.length > 24) healthHistory.cpu.shift();
    if (healthHistory.gpu.length > 24) healthHistory.gpu.shift();
    drawChart($("#cpu-chart"), healthHistory.cpu, "#22a06b");
    drawChart($("#gpu-chart"), healthHistory.gpu, "#2f6fed");

    const up = d.uptime_seconds;
    box.innerHTML = [
      metricCard("CPU", `${cpu}%`, `${d.cpu.cores} 核`, cpu),
      metricCard("内存", `${d.memory.percent}%`, `${fmtBytes(d.memory.used)} / ${fmtBytes(d.memory.total)}`, d.memory.percent),
      metricCard("磁盘", `${d.disk.percent}%`, `${fmtBytes(d.disk.used)} / ${fmtBytes(d.disk.total)}`, d.disk.percent),
      metricCard("GPU", d.gpu.available ? `${gpu}%` : "不可用", d.gpu.available ? "" : "未检测到 GPU", d.gpu.available ? gpu : null),
      metricCard("在线（15 分钟）", `${d.online.student + d.online.teacher + d.online.admin}`, `学生 ${d.online.student} · 教师 ${d.online.teacher}`),
      metricCard("已运行", `${Math.floor(up / 3600)}h ${Math.floor((up % 3600) / 60)}m`, `DB ${fmtBytes(d.db_bytes)}`),
    ].join("");

    $("#dashboard").innerHTML = `
      <div class="dash-item"><div class="label">总教师数</div><div class="value blue">${d.users.teacher}</div></div>
      <div class="dash-item"><div class="label">总学生数</div><div class="value green">${d.users.student}</div></div>
      <div class="dash-item"><div class="label">在线教师数</div><div class="value">${d.online.teacher}</div></div>
      <div class="dash-item"><div class="label">在线学生数</div><div class="value">${d.online.student}</div></div>
      <div class="dash-item"><div class="label">CPU 使用率</div><div class="value green">${cpu}%</div></div>
      <div class="dash-item"><div class="label">GPU 使用率</div><div class="value blue">${d.gpu.available ? gpu : 0}%</div></div>`;

    const used = d.disk.used;
    const total = d.disk.total;
    const free = total - used;
    const pct = Math.round((used / total) * 100);
    $("#storage-monitor").innerHTML = `
      <div style="font-size:26px;font-weight:600;color:var(--warn);text-align:center">${pct}%</div>
      <div class="hint" style="text-align:center">存储使用率</div>
      <div class="storage-bar"><div style="width:${pct}%"></div></div>
      <div class="storage-meta"><span style="color:#d24b4b">已用 ${fmtBytes(used)}</span><span>总量 ${fmtBytes(total)}</span><span style="color:#1f9d63">剩余 ${fmtBytes(free)}</span></div>`;

    const svc = d.services;
    const svcChip = (label, ok) => `<span class="badge ${ok ? "ok" : "warn"}">${label}${ok ? " 已配置" : " 未配置"}</span>`;
    $("#health-extra").innerHTML = `
      <div class="row" style="gap:8px;flex-wrap:wrap">
        ${svcChip("百炼", svc.dashscope)}
        ${svcChip("火山方舟", svc.ark)}
        ${svcChip("讯飞", svc.iflytek)}
        ${svcChip("OSS", svc.oss)}
        <span class="badge">存储：${svc.storage}</span>
      </div>
      ${d.gpu.available ? "" : `<p class="hint">${escapeHtml(d.gpu.note || "")}</p>`}`;
  } catch (err) {
    box.innerHTML = `<div class="hint">加载失败：${escapeHtml(err.message)}</div>`;
  }
}
function metricCard(label, value, sub = "", pct = null) {
  const bar = pct === null ? "" : `<div class="bar"><div style="width:${Math.min(100, pct)}%"></div></div>`;
  return `
    <div class="metric ${pct === null ? "" : barLevel(pct)}">
      <div class="label">${label}</div>
      <div class="value">${value}</div>
      ${sub ? `<div class="sub">${sub}</div>` : ""}
      ${bar}
    </div>`;
}

let resourceData = null;
let resourceTab = "system";

async function loadResources() {
  const list = $("#resource-list");
  const audit = $("#audit-list");
  list.innerHTML = "<div class='hint'>加载中…</div>";
  try {
    resourceData = await api("/api/admin/resources");
    renderResources();
    audit.innerHTML = `<div class="section-title">最近操作</div>` + (
      resourceData.audit.length
        ? resourceData.audit.map((a) => `<div class="audit-item">${escapeHtml(a.created_at)} · ${escapeHtml(a.actor_name || "")} · ${escapeHtml(a.action)} ${escapeHtml(a.target)} ${escapeHtml(a.detail)}</div>`).join("")
        : "<div class='hint'>暂无操作记录</div>"
    );
  } catch (err) {
    list.innerHTML = `<div class="hint">加载失败：${escapeHtml(err.message)}</div>`;
  }
}

function renderResources() {
  const list = $("#resource-list");
  if (!resourceData) return;

  if (resourceTab === "user") {
    list.innerHTML = `
      <table class="table">
        <thead>
          <tr>
            <th>ID</th><th>用户</th><th>角色</th><th>会话 / 字符</th><th>训练</th>
            <th>Token 配额</th><th>GPU 工时(h)</th><th>存储(GB)</th><th>备注</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          ${resourceData.users.map((u) => `
            <tr data-user="${u.id}">
              <td>${u.id}</td>
              <td>${escapeHtml(u.username)}<div class="hint">${escapeHtml(u.display_name)}</div></td>
              <td>${u.role}</td>
              <td>${u.conv_count} 个<div class="hint">${u.used_chars} 字符</div></td>
              <td>${u.job_count}</td>
              <td><input type="number" min="0" data-q="tokens" value="${u.token_quota}" /></td>
              <td><input type="number" min="0" step="0.5" data-q="gpu" value="${u.gpu_hours}" /></td>
              <td><input type="number" min="0" step="0.5" data-q="storage" value="${u.storage_gb}" /></td>
              <td><input type="text" data-q="note" value="${escapeHtml(u.note)}" /></td>
              <td><button class="ghost" data-save="${u.id}">保存</button></td>
            </tr>`).join("")}
        </tbody>
      </table>`;

    list.querySelectorAll("[data-save]").forEach((btn) => btn.addEventListener("click", async () => {
      const tr = btn.closest("tr");
      const body = {
        token_quota: parseInt(tr.querySelector('[data-q="tokens"]').value, 10) || 0,
        gpu_hours: parseFloat(tr.querySelector('[data-q="gpu"]').value) || 0,
        storage_gb: parseFloat(tr.querySelector('[data-q="storage"]').value) || 0,
        note: tr.querySelector('[data-q="note"]').value.trim(),
      };
      try {
        await api(`/api/admin/resources/${btn.dataset.save}`, { method: "PUT", body: JSON.stringify(body) });
        toast("配额已保存");
        loadResources();
      } catch (err) { toast(err.message, "error"); }
    }));
    return;
  }

  const isSystem = resourceTab === "system";
  list.innerHTML = `
    <table class="table">
      <thead>
        <tr>
          <th>ID</th><th>资源名称</th><th>资源类型</th>
          <th>${isSystem ? "总数量" : "已分配"}</th>
          <th>${isSystem ? "" : "可用"}</th>
          <th>单位</th><th>创建时间</th>
        </tr>
      </thead>
      <tbody>
        ${resourceData.inventory.map((r) => `
          <tr>
            <td>${r.id}</td>
            <td>${escapeHtml(r.name)}</td>
            <td>${escapeHtml(r.type)}</td>
            <td>${isSystem ? r.total : r.allocated}</td>
            <td>${isSystem ? "" : r.available}</td>
            <td>${escapeHtml(r.unit)}</td>
            <td class="hint">${escapeHtml(r.created_at)}</td>
          </tr>`).join("")}
      </tbody>
    </table>`;
}

init().catch((err) => {
  document.body.insertAdjacentHTML(
    "afterbegin",
    `<div style="padding:12px;background:#fdecec;color:#d24b4b">初始化失败：${err.message}</div>`
  );
});
