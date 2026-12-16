const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const KEY_NAMES = { ralt: "Right Alt", lalt: "Left Alt", alt_a: "Alt+A", alt_space: "Alt+Space", f8: "F8" };

const state = {
  cfg: {},
  models: [],
  includeScreen: false,
  actMode: false,
  deepMode: false,
  recording: false,
  streaming: false,
  mode: "studio",
  pendingConfirmId: null,
  obVoice: "af_heart",
};

function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), 2000);
}

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

function setAccent(color) {
  if (color) {
    document.documentElement.style.setProperty("--accent", color);
    $$(".swatch").forEach((s) => s.classList.toggle("active", s.dataset.color === color));
  }
}

function fitOrbWindow() {
  if (state.mode !== "orb") return;
  requestAnimationFrame(() => {
    if (state.mode !== "orb") return;
    const shell = $("#orb-shell");
    if (!shell) return;
    const s = orbScale();
    const need = Math.round(Math.min(320 * s, Math.max(115 * s, shell.scrollHeight + 18)));
    window.pywebview?.api?.resize_orb?.(Math.round(300 * s), need);
  });
}

function setOrb(st, label) {
  const s = st || "idle";
  $$(".orb").forEach((o) => (o.dataset.state = s));
  if (label !== undefined) {
    // Throttle status text: thought events can arrive in showers. Coalesce to
    // one visible update per 220ms, always keeping the latest words.
    if (label === setOrb._lastLabel && s === setOrb._lastState) return;
    const now = Date.now();
    const apply = () => {
      setOrb._lastLabel = label;
      setOrb._lastState = s;
      setOrb._lastAt = Date.now();
      $("#status-text").textContent = label;
      $("#pill-thought").textContent = label;
      const cap = $("#orb-caption");
      const busy = s !== "idle" && label;
      cap.textContent = busy ? label : "";
      cap.classList.toggle("hidden", !busy);
      $("#capsule-text").textContent = label;
      fitOrbWindow();
    };
    if (now - (setOrb._lastAt || 0) < 220) {
      setOrb._pending = [s, label];
      if (!setOrb._timer) {
        setOrb._timer = setTimeout(() => {
          setOrb._timer = 0;
          if (setOrb._pending) {
            const [ps, pl] = setOrb._pending;
            setOrb._pending = null;
            setOrb(ps, pl);
          }
        }, 220);
      }
      return;
    }
    apply();
  }
  updateCapsule(s);
  $("#btn-mute").classList.toggle("hidden", s !== "speaking");
}

function updateCapsule(s) {
  const working = s === "thinking" || s === "acting" || s === "confirm";
  const on = working && state.mode === "orb" && state.agentBusy;
  const shell = $("#orb-shell");
  if (!shell) return;
  const was = shell.classList.contains("capsule");
  shell.classList.toggle("capsule", on);
  $("#orb-capsule").classList.toggle("hidden", !on);
  if (on !== was) {
    const s = orbScale();
    window.pywebview?.api?.resize_orb?.(Math.round((on ? 380 : 300) * s), Math.max(90, Math.round((on ? 100 : 200) * s)));
  }
}

function orbScale() {
  const m = Math.min(window.screen.width || 1920, window.screen.height || 1080);
  return Math.max(0.45, Math.min(1, m / 1080));
}

function setModeUI(mode) {
  state.mode = mode === "pill" ? "pill" : (mode === "orb" ? "orb" : "studio");
  document.body.classList.remove("mode-pill", "mode-studio", "mode-orb");
  document.body.classList.add(`mode-${state.mode}`);
  document.documentElement.style.setProperty("--orb-scale", String(orbScale()));
}

function sizeBalloonWindow() {
  // Balloon is a body-level fixed overlay: visible in pill, orb, and studio.
  // In studio the window is already large, so nothing to resize. In orb/pill
  // the window must grow: one atomic python call morphs and resizes together.
  if (state.mode === "studio") return;
  const balloon = $("#pill-confirm");
  if (!balloon) return;
  const api = window.pywebview?.api;
  if (!api) return;
  const shown = !balloon.classList.contains("hidden");
  if (!shown) {
    if (state.mode === "pill") api.resize_pill?.(112, 400);
    return;
  }
  state.mode = "pill";
  requestAnimationFrame(() => {
    if (state.mode === "studio") return;
    const h = Math.min(580, Math.max(260, balloon.offsetHeight + 138));
    if (api.show_confirm_balloon) api.show_confirm_balloon(440, Math.round(h));
    else if (api.resize_pill) api.resize_pill(Math.round(h), 440);
  });
}

function syncPillDrawerSize() {
  if (state.mode === "studio") return;
  sizeBalloonWindow(); // balloon morphs orb to pill even when the drawer is shut
  const drawer = $("#pill-drawer");
  const open = !$("#pill-genui").classList.contains("hidden")
    || !$("#pill-reply").classList.contains("hidden");
  drawer.classList.toggle("hidden", !open);
  // grow from the orb into the tray when there is something to show
  if (state.mode === "orb") {
    if (!open) return;
    state.mode = "pill";
    window.pywebview?.api?.set_window_mode?.("pill");
  }
  if (window.pywebview?.api?.resize_pill && open) {
    const h = open ? Math.min(440, Math.max(190, drawer.scrollHeight + 130)) : 112;
    setTimeout(() => { if (!$("#pill-confirm").classList.contains("hidden")) sizeBalloonWindow(); else window.pywebview.api.resize_pill(h, 400); }, 60);
  }
}

async function confirmAnswer(approved) {
  const cid = state.pendingConfirmId;
  state.pendingConfirmId = null;
  $("#pill-confirm").classList.add("hidden");
  syncPillDrawerSize();
  if (!cid) return;
  await api("/api/agent/confirm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirm_id: cid, approved: !!approved }),
  });
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function renderMarkdown(md) {
  let html = escapeHtml(md);
  html = html.replace(/```([\w-]*)\n([\s\S]*?)```/g, (_, _lang, code) => `<pre><code>${code.trim()}</code></pre>`);
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/\n/g, "<br>");
  return html;
}

function addMessage(role, text) {
  const empty = $(".empty-state");
  if (empty) empty.remove();
  const wrap = document.createElement("div");
  wrap.className = `msg ${role}`;
  const bubble = document.createElement("div");
  bubble.className = "bubble";

  let thinkDetails = null;
  let thinkBody = null;
  let bodyDiv = bubble;
  if (role === "assistant") {
    thinkDetails = document.createElement("details");
    thinkDetails.className = "think-box hidden";
    const sum = document.createElement("summary");
    sum.textContent = "Thinking";
    thinkBody = document.createElement("div");
    thinkBody.className = "think-body";
    thinkDetails.append(sum, thinkBody);
    bodyDiv = document.createElement("div");
    bodyDiv.innerHTML = renderMarkdown(text);
    bubble.append(thinkDetails, bodyDiv);
  } else {
    bubble.textContent = text;
  }

  wrap.appendChild(bubble);
  if (role === "assistant") {
    const acts = document.createElement("div");
    acts.className = "msg-actions";
    const spk = document.createElement("button");
    spk.className = "msg-act-btn";
    spk.textContent = "Speak";
    spk.onclick = () => fetch("/api/speak", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: bodyDiv.innerText }) });
    const mem = document.createElement("button");
    mem.className = "msg-act-btn";
    mem.textContent = "Remember";
    mem.onclick = async () => {
      await api("/api/memory/note", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: `pin-${Date.now()}`, content: bodyDiv.innerText }) });
      toast("Saved to memory");
    };
    const cpy = document.createElement("button");
    cpy.className = "msg-act-btn";
    cpy.textContent = "Copy";
    cpy.onclick = () => { navigator.clipboard.writeText(bodyDiv.innerText); toast("Copied"); };
    acts.append(spk, mem, cpy);
    wrap.appendChild(acts);
  }
  const box = $("#messages");
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
  return { wrap, bubble, bodyDiv, thinkDetails, thinkBody };
}

function appendOutputCard(meta) {
  const card = document.createElement("div");
  card.className = "output-card";
  const lbl = document.createElement("span");
  lbl.textContent = `${meta.obsidian ? "Obsidian" : "File"}: ${meta.name}`;
  const acts = document.createElement("div");
  acts.className = "output-card-actions";
  const openBtn = document.createElement("button");
  openBtn.className = "ghost-btn sm";
  openBtn.textContent = "Open";
  openBtn.onclick = () => api("/api/open_path", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: meta.path, reveal: false }) });
  const revBtn = document.createElement("button");
  revBtn.className = "ghost-btn sm";
  revBtn.textContent = "Folder";
  revBtn.onclick = () => api("/api/open_path", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: meta.path, reveal: true }) });
  acts.append(openBtn, revBtn);
  card.append(lbl, acts);
  const lastAssistant = Array.from($$("#messages .msg.assistant .bubble")).pop();
  if (lastAssistant) lastAssistant.appendChild(card);
}

function renderGenUI(targetEl, meta) {
  targetEl.innerHTML = "";
  const title = document.createElement("div");
  title.style.cssText = "font-weight:600;margin-bottom:6px;";
  title.textContent = meta.title || "Mimi";
  const body = document.createElement("div");
  body.innerHTML = String(meta.html || "").replace(/<script[\s\S]*?>[\s\S]*?<\/script>/gi, "");
  body.querySelectorAll("[data-ask]").forEach((btn) => {
    btn.addEventListener("click", () => sendMessage(btn.dataset.ask));
  });
  targetEl.append(title, body);
}

async function sendMessage(overrideText, forceSpeak) {
  if (state.streaming) return;
  const input = $("#prompt-input");
  const text = (overrideText !== undefined ? overrideText : input.value).trim();
  if (!text) return;
  if (overrideText === undefined) input.value = "";
  autoGrow(input);

  const looksAction = state.actMode || /\b(open|launch|click|type|press|highlight|annotate|draw|sketch|circle|arrow|teach me|walk me through|brainstorm|show me on screen)\b/i.test(text);
  if (looksAction) {
    addMessage("user", text);
    $("#pill-stop").classList.remove("hidden");
    $("#pill-reply").classList.add("hidden");
    $("#pill-genui").classList.add("hidden");
    await api("/api/agent/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ goal: text }),
    });
    return;
  }

  addMessage("user", text);
  const { bodyDiv, thinkDetails, thinkBody } = addMessage("assistant", "…");
  state.streaming = true;
  $("#btn-send").disabled = true;

  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        include_screen: state.includeScreen,
        use_memory: state.cfg.use_memory !== false,
        speak: forceSpeak !== undefined ? forceSpeak : state.cfg.auto_speak !== false,
        deep: state.deepMode,
      }),
    });
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    let acc = "";
    let thinkAcc = "";
    bodyDiv.textContent = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split("\n\n");
      buf = parts.pop() || "";
      for (const part of parts) {
        if (!part.startsWith("data: ")) continue;
        const msg = JSON.parse(part.slice(6));
        if (msg.type === "think") {
          thinkAcc += msg.text;
          thinkDetails.classList.remove("hidden");
          thinkBody.textContent = thinkAcc;
          $("#messages").scrollTop = $("#messages").scrollHeight;
        } else if (msg.type === "token") {
          acc += msg.text;
          bodyDiv.innerHTML = renderMarkdown(acc);
          $("#messages").scrollTop = $("#messages").scrollHeight;
          if (state.mode !== "studio") {
            $("#pill-reply").classList.remove("hidden");
            $("#pill-reply").innerHTML = renderMarkdown(acc);
            syncPillDrawerSize();
          }
        } else if (msg.type === "done" && thinkAcc) {
          thinkDetails.querySelector("summary").textContent = `Thought for ${msg.elapsed}s`;
        } else if (msg.type === "error") {
          bodyDiv.textContent = `Error: ${msg.error}`;
        }
      }
    }
  } catch (err) {
    bodyDiv.textContent = `Error: ${err.message}`;
  } finally {
    state.streaming = false;
    $("#btn-send").disabled = false;
  }
}

function autoGrow(el) {
  el.style.height = "auto";
  el.style.height = Math.min(120, el.scrollHeight) + "px";
}

async function toggleMic() {
  const btns = [$("#btn-mic"), $("#pill-mic")];
  if (!state.recording) {
    state.recording = true;
    btns.forEach((b) => b?.classList.add("recording"));
    await api("/api/stt/start", { method: "POST" });
  } else {
    state.recording = false;
    btns.forEach((b) => b?.classList.remove("recording"));
    const res = await api("/api/stt/stop", { method: "POST" });
    if (res.text && !state.pendingConfirmId) {
      sendMessage(res.text, true);
    }
  }
}

function renderSkills(skills) {
  const box = $("#skills-list");
  if (!box) return;
  box.innerHTML = "";
  for (const sk of skills || []) {
    const row = document.createElement("div");
    row.className = "skill-row";
    const lbl = document.createElement("span");
    lbl.textContent = sk.name;
    const btn = document.createElement("button");
    btn.className = "ghost-btn sm";
    btn.textContent = sk.enabled ? "Enabled" : "Disabled";
    btn.onclick = async () => {
      const r = await api("/api/skills", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ toggle: sk.name }),
      });
      renderSkills(r.skills);
    };
    row.append(lbl, btn);
    box.appendChild(row);
  }
}

function renderMemorySummary(prof, tasks) {
  const el = $("#mem-summary");
  if (!el) return;
  const p = prof || {};
  const lines = [];
  if (p.user_name) lines.push(`<strong>Name:</strong> ${p.user_name}`);
  if (p.projects?.length) lines.push(`<strong>Active Focus:</strong> ${p.projects.join(" · ")}`);
  if (p.facts?.length) lines.push(`<strong>Known Facts:</strong> ${p.facts.join(" · ")}`);
  if (p.last_summary) lines.push(`<strong>Last Session:</strong> ${p.last_summary}`);
  const pending = (tasks || []).filter((t) => t.status === "pending");
  if (pending.length) lines.push(`<strong>Wake Queue:</strong> ${pending.map((t) => t.goal).join(", ")}`);
  el.innerHTML = lines.length ? lines.join("<br>") : "No consolidated memories yet. Chat naturally or click Sleep Consolidate Now.";
}

async function refreshIntegrations() {
  try {
    const data = await api("/api/integrations");
    $("#mcp-openai-url").value = data.openai_base_url;
    $("#mcp-json-box").value = JSON.stringify(data.mcp_config, null, 2);
  } catch {}
}

async function refreshStatus() {
  const data = await api("/api/status");
  state.cfg = data.config;
  state.models = data.models || [];
  state.includeScreen = !!data.config.include_screen;
  state.deepMode = !!data.config.deep_reasoning;

  const nm = data.config.name || "Mimi";
  const who = data.profile?.user_name ? `, ${data.profile.user_name}` : "";
  document.title = nm;
  $("#brand-name").textContent = nm;
  $("#pill-name").textContent = nm;
  $("#empty-title").textContent = `Hi${who}, I'm ${nm}`;
  $("#hint-key").textContent = KEY_NAMES[data.config.hotkey_key] || "Right Alt";
  setAccent(data.config.accent_color || "#2563EB");

  $("#btn-sight").classList.toggle("active", state.includeScreen);
  $("#btn-deep").classList.toggle("active", state.deepMode);
  setModeUI(data.config.window_mode || "studio");
  const brain = data.openrouter?.active ? "Cloud brain ready" : (data.openrouter?.key_set ? "Cloud brain off (local mode)" : "Local brain");
  $("#sys-info").textContent = `${brain} · Ollama ${data.ollama_ok ? "online" : "starting…"} · ${data.ram_free_gb}/${data.ram_total_gb} GB free`;

  if (!data.ollama_ok) {
    setTimeout(() => refreshStatus().catch(() => {}), 3000);
  }

  for (const sel of [$("#cfg-model"), $("#cfg-deep-model"), $("#cfg-vision-model")]) {
    sel.innerHTML = "";
    const list = [...state.models];
    for (const req of [data.config.llm_model, data.config.deep_model, data.config.vision_model]) {
      if (req && !list.some((m) => m.name === req)) list.unshift({ name: req, size_gb: 0, vision: false });
    }
    for (const m of list) {
      sel.add(new Option(`${m.name}${m.size_gb ? ` (${m.size_gb} GB)` : ""}${m.vision ? " · Vision" : ""}`, m.name));
    }
  }
  $("#cfg-model").value = data.config.llm_model;
  $("#cfg-deep-model").value = data.config.deep_model || "qwen3:4b";
  $("#cfg-vision-model").value = data.config.vision_model || "gemma3:4b";

  const vs = $("#cfg-voice");
  vs.innerHTML = "";
  for (const v of data.voices || []) vs.add(new Option(v, v));
  vs.value = data.config.kokoro_voice || "af_heart";

  $("#cfg-name").value = nm;
  $("#cfg-hotkey-key").value = data.config.hotkey_key || "ralt";
  $("#cfg-confirm").value = data.config.confirm_mode || "sensitive";
  $("#cfg-persona").value = data.config.persona || "friend";
  $("#cfg-persona-custom").value = data.config.persona_custom || "";
  $("#cfg-proactive").value = data.config.proactive || "gentle";
  $("#cfg-proactive-speak").checked = !!data.config.proactive_speak;
  $("#cfg-speed").value = data.config.speech_speed || 1.04;
  $("#val-speed").textContent = `${data.config.speech_speed || 1.04}x`;
  $("#cfg-stt").value = data.config.stt_engine || "whisper.cpp";
  $("#cfg-autospeak").checked = data.config.auto_speak !== false;
  $("#cfg-memory").checked = data.config.use_memory !== false;
  $("#cfg-prompt").value = data.config.system_prompt || "";
  $("#cfg-provider").value = data.config.provider_mode || "openrouter";
  $("#cfg-custom-ep").value = data.config.custom_endpoint || "";
  $("#cfg-custom-key").value = data.config.custom_api_key || "";
  $("#cfg-obsidian").value = data.config.obsidian_vault || "";

  const perms = data.config.permits || {};
  $("#perm-internet").checked = !!perms.internet;
  $("#perm-ui").checked = perms.ui_control !== false;
  $("#perm-shell").checked = !!perms.shell;
  $("#perm-sight").checked = perms.screen_sight !== false;
  $("#perm-mem").checked = perms.memory_write !== false;

  renderSkills(data.skills);
  renderMemorySummary(data.profile, data.tasks);

  if (!data.config.onboarded && state.mode === "studio") {
    state.obVoice = data.config.kokoro_voice || "af_heart";
    $("#onboard-backdrop").classList.remove("hidden");
    setTimeout(() => $("#ob-user-name")?.focus(), 120);
  }
}

async function saveConfigPatch(patch) {
  const cfg = await api("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  state.cfg = cfg;
  const nm = cfg.name || "Mimi";
  $("#brand-name").textContent = nm;
  $("#pill-name").textContent = nm;
  $("#hint-key").textContent = KEY_NAMES[cfg.hotkey_key] || "Right Alt";
  setAccent(cfg.accent_color);
  return cfg;
}

function renderNudgeCard() {
  const ev = state.nudge;
  if (!ev) return;
  const box = $("#pill-genui");
  box.innerHTML = "";
  const p = document.createElement("div");
  p.innerHTML = renderMarkdown(ev.label);
  p.style.marginBottom = "8px";
  box.appendChild(p);
  const row = document.createElement("div");
  row.className = "confirm-btns";
  const done = () => { state.nudge = null; box.classList.add("hidden"); setOrb("idle", "Ready"); syncPillDrawerSize(); };
  for (const a of ev.meta?.actions || []) {
    const b = document.createElement("button");
    b.className = "primary-btn sm";
    b.textContent = a.label;
    b.onclick = () => {
      const [kind, ...rest] = String(a.goal).split(":");
      const arg = rest.join(":");
      done();
      if (kind === "chat") sendMessage(arg);
      else if (kind === "agent") api("/api/agent/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ goal: arg }) });
      else if (kind === "snooze") api(`/api/proactive/snooze?minutes=${parseInt(arg || "10", 10)}`, { method: "POST" });
    };
    row.appendChild(b);
  }
  const no = document.createElement("button");
  no.className = "ghost-btn sm";
  no.textContent = "Not now";
  no.onclick = () => { api("/api/proactive/snooze?minutes=90", { method: "POST" }); done(); };
  row.appendChild(no);
  box.appendChild(row);
  box.classList.remove("hidden");
  syncPillDrawerSize();
}

function showNudge(ev) {
  state.nudge = ev;
  setOrb("nudge", ev.label);
  if (state.mode === "studio") {
    addMessage("assistant", ev.label);
  } else if (state.mode === "pill") {
    renderNudgeCard();
  }
  clearTimeout(state.nudgeTimer);
  state.nudgeTimer = setTimeout(() => { if ($(".orb").dataset.state === "nudge") setOrb("idle", "Ready"); }, 25000);
}

function connectEvents() {
  const es = new EventSource("/api/events");
  es.onmessage = (e) => {
    try {
      const ev = JSON.parse(e.data);
      if (ev.kind === "WINDOW" && ev.meta?.window_mode) {
        setModeUI(ev.meta.window_mode);
        return;
      }
      if (ev.kind === "ERROR" && ev.label) {
        setOrb("idle", "Ready");
        $("#pill-reply").classList.remove("hidden");
        $("#pill-reply").innerHTML = renderMarkdown(ev.label);
        syncPillDrawerSize();
        return;
      }
      if (ev.kind === "PROACTIVE" && ev.label) {
        showNudge(ev);
        return;
      }
      if (ev.kind === "HOTKEY_TRANSCRIPT" && ev.label) {
        sendMessage(ev.label, true);
        return;
      }
      if (ev.kind === "CONFIRM" && ev.meta?.confirm_id) {
        state.pendingConfirmId = ev.meta.confirm_id;
        $("#confirm-text").textContent = String(ev.meta.action || "Confirm action?");
        $("#pill-confirm").classList.remove("hidden");
        setOrb("confirm", "Waiting for confirmation…");
        syncPillDrawerSize();
        return;
      }
      if (ev.kind === "CONFIRM" && !ev.meta?.confirm_id) {
        state.pendingConfirmId = null;
        $("#pill-confirm").classList.add("hidden");
        syncPillDrawerSize();
      }
      if (ev.kind === "GENUI" && ev.meta) {
        $("#pill-genui").classList.remove("hidden");
        renderGenUI($("#pill-genui"), ev.meta);
        syncPillDrawerSize();
        return;
      }
      if (ev.kind === "OUTPUT" && ev.meta) {
        appendOutputCard(ev.meta);
        return;
      }
      if (ev.kind === "WAKE_BRIEF" && ev.label) {
        addMessage("assistant", ev.label);
        return;
      }
      if (ev.kind === "AGENT_START") { state.agentBusy = true; }
      if (ev.kind === "AGENT_DONE") {
        state.agentBusy = false;
        $("#pill-stop").classList.add("hidden");
        $("#pill-confirm").classList.add("hidden");
        state.pendingConfirmId = null;
        if (ev.label) {
          addMessage("assistant", ev.label);
          $("#pill-reply").classList.remove("hidden");
          $("#pill-reply").innerHTML = renderMarkdown(ev.label);
        }
        setOrb("idle", "Done");
        syncPillDrawerSize();
        return;
      }
      if (ev.kind === "TRANSCRIPT_PARTIAL" && ev.label) {
        if (state.recording || state._listening) {
          const pi = $("#pill-input");
          if (pi) pi.value = ev.label;
          const si = $("#prompt-input");
          if (si) { si.value = ev.label; autoGrow(si); }
        }
        return;
      }
      if (ev.kind === "STT") state._listening = ev.state === "listening";
      setOrb(ev.state, ev.label || "Ready");
    } catch {}
  };
}

function wireUI() {
  const input = $("#prompt-input");
  input.addEventListener("input", () => autoGrow(input));
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  $("#btn-send").onclick = () => sendMessage();
  $("#btn-mic").onclick = toggleMic;
  $("#pill-mic").onclick = toggleMic;
  $("#btn-mute").onclick = () => api("/api/speak/stop", { method: "POST" });
  $("#pill-stop").onclick = () => api("/api/agent/stop", { method: "POST" });

  $("#btn-act").onclick = () => {
    state.actMode = !state.actMode;
    $("#btn-act").classList.toggle("active", state.actMode);
    toast(state.actMode ? "Act mode on" : "Chat mode");
  };
  $("#btn-deep").onclick = async () => {
    state.deepMode = !state.deepMode;
    $("#btn-deep").classList.toggle("active", state.deepMode);
    await saveConfigPatch({ deep_reasoning: state.deepMode });
    toast(state.deepMode ? "Deep on" : "Fast");
  };
  $("#btn-sight").onclick = async () => {
    state.includeScreen = !state.includeScreen;
    $("#btn-sight").classList.toggle("active", state.includeScreen);
    await saveConfigPatch({ include_screen: state.includeScreen });
  };

  $("#btn-to-pill").onclick = () => window.pywebview?.api?.minimize_to_top_pill?.();
  $("#pill-expand").onclick = () => window.pywebview?.api?.set_window_mode?.("studio");
  $("#pill-collapse").onclick = () => window.pywebview?.api?.set_window_mode?.("orb");
  $("#pill-orb-btn").onclick = () => window.pywebview?.api?.set_window_mode?.("orb");
  $("#orb-capsule").onclick = () => window.pywebview?.api?.set_window_mode?.("pill");
  $("#capsule-stop").onclick = (e) => { e.stopPropagation(); api("/api/agent/stop", { method: "POST" }); };
  $("#orb-hero").onclick = () => {
    window.pywebview?.api?.set_window_mode?.("pill");
    if (state.nudge) setTimeout(renderNudgeCard, 250);
  };
  const sendFromTray = () => {
    const el = $("#pill-input");
    const v = el.value.trim();
    if (!v) return;
    el.value = "";
    sendMessage(v);
  };
  $("#pill-send").onclick = sendFromTray;
  $("#pill-input").onkeydown = (e) => { if (e.key === "Enter") sendFromTray(); };
  $("#pill-info-tap").onclick = () => {
    if ($("#pill-drawer").classList.contains("hidden") && $("#pill-reply").textContent) {
      $("#pill-reply").classList.remove("hidden");
    } else {
      $("#pill-reply").classList.add("hidden");
      $("#pill-genui").classList.add("hidden");
    }
    syncPillDrawerSize();
  };

  $("#btn-confirm-yes").onclick = () => confirmAnswer(true);
  $("#btn-confirm-no").onclick = () => confirmAnswer(false);

  $$(".swatch").forEach((sw) => { sw.onclick = () => setAccent(sw.dataset.color); });

  // Step-by-step Onboarding
  const showObStep = (n) => {
    [1, 2, 3].forEach((i) => $(`#ob-step-${i}`).classList.toggle("hidden", i !== n));
    $$(".ob-dot").forEach((d) => d.classList.toggle("active", Number(d.dataset.step) <= n));
    if (n === 1) setTimeout(() => $("#ob-user-name")?.focus(), 60);
    if (n === 3) setTimeout(() => $("#ob-focus")?.focus(), 60);
  };
  $("#ob-next-1").onclick = () => {
    const u = $("#ob-user-name").value.trim();
    const m = $("#ob-name").value.trim() || "Mimi";
    $("#ob-greet-2").textContent = u
      ? `Nice to meet you, ${u}. Pick a glow and tap a voice to hear me.`
      : `Pick a glow and tap a voice to hear ${m}.`;
    showObStep(2);
  };
  $("#ob-user-name").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("#ob-next-1").click();
  });
  $("#ob-back-2").onclick = () => showObStep(1);
  $("#ob-next-2").onclick = () => showObStep(3);
  $("#ob-back-3").onclick = () => showObStep(2);

  $$(".f-chip").forEach((fc) => {
    fc.onclick = () => { $("#ob-focus").value = fc.dataset.focus; };
  });

  $$(".v-pill").forEach((vp) => {
    vp.onclick = () => {
      $$(".v-pill").forEach((x) => x.classList.remove("active"));
      vp.classList.add("active");
      state.obVoice = vp.dataset.voice;
      const u = $("#ob-user-name").value.trim();
      const m = $("#ob-name").value.trim() || "Mimi";
      fetch("/api/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: u ? `Hey ${u}, I'm ${m}. How does this sound?` : `Hey, I'm ${m}. How does this sound?`,
          voice: state.obVoice,
        }),
      });
    };
  });

  const finishOnboard = async (focusVal) => {
    await api("/api/onboard", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_name: $("#ob-user-name").value.trim(),
        name: $("#ob-name").value.trim() || "Mimi",
        accent_color: $(".swatch.active")?.dataset.color || "#2563EB",
        kokoro_voice: state.obVoice,
        focus_note: focusVal,
      }),
    });
    $("#onboard-backdrop").classList.add("hidden");
    await refreshStatus();
  };
  $("#ob-exit").onclick = () => finishOnboard("");
  $("#ob-skip-3").onclick = () => finishOnboard("");
  $("#ob-finish").onclick = () => finishOnboard($("#ob-focus").value.trim());

  // Nama Labs Terms & Privacy Modal
  const openTerms = () => $("#terms-backdrop").classList.remove("hidden");
  const closeTerms = () => $("#terms-backdrop").classList.add("hidden");
  $("#btn-open-terms-ob").onclick = openTerms;
  $("#btn-open-terms-cfg").onclick = openTerms;
  $("#btn-close-terms").onclick = closeTerms;
  $("#btn-accept-terms").onclick = closeTerms;
  $("#terms-backdrop").onclick = (e) => { if (e.target.id === "terms-backdrop") closeTerms(); };
  $("#btn-rerun-onboard").onclick = () => {
    $("#settings-backdrop").classList.add("hidden");
    showObStep(1);
    $("#onboard-backdrop").classList.remove("hidden");
  };

  // Settings tabs
  $$(".stab").forEach((b) => {
    b.onclick = () => {
      $$(".stab").forEach((x) => x.classList.remove("active"));
      $$(".spane").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      $(`#stab-${b.dataset.stab}`).classList.add("active");
      if (b.dataset.stab === "mcp") refreshIntegrations();
    };
  });

  $("#btn-settings").onclick = () => {
    refreshStatus().catch(() => {});
    refreshIntegrations();
    $("#settings-backdrop").classList.remove("hidden");
  };
  $("#btn-close-settings").onclick = () => $("#settings-backdrop").classList.add("hidden");
  $("#settings-backdrop").onclick = (e) => {
    if (e.target.id === "settings-backdrop") $("#settings-backdrop").classList.add("hidden");
  };

  $("#btn-clear-chat").onclick = async () => {
    await api("/api/chat/reset", { method: "POST" });
    $("#messages").innerHTML = "";
    $("#settings-backdrop").classList.add("hidden");
    toast("New chat");
  };

  $("#cfg-speed").oninput = (e) => ($("#val-speed").textContent = `${e.target.value}x`);

  $("#btn-save-cfg").onclick = async () => {
    await saveConfigPatch({
      name: $("#cfg-name").value.trim() || "Mimi",
      accent_color: $(".swatch.active")?.dataset.color || "#2563EB",
      provider_mode: $("#cfg-provider").value,
      llm_model: $("#cfg-model").value,
      deep_model: $("#cfg-deep-model").value,
      vision_model: $("#cfg-vision-model").value,
      hotkey_key: $("#cfg-hotkey-key").value,
      confirm_mode: $("#cfg-confirm").value,
      persona: $("#cfg-persona").value,
      persona_custom: $("#cfg-persona-custom").value,
      proactive: $("#cfg-proactive").value,
      proactive_speak: $("#cfg-proactive-speak").checked,
      kokoro_voice: $("#cfg-voice").value,
      speech_speed: parseFloat($("#cfg-speed").value),
      stt_engine: $("#cfg-stt").value,
      auto_speak: $("#cfg-autospeak").checked,
      use_memory: $("#cfg-memory").checked,
      system_prompt: $("#cfg-prompt").value,
      custom_endpoint: $("#cfg-custom-ep").value.trim(),
      custom_api_key: $("#cfg-custom-key").value.trim(),
      obsidian_vault: $("#cfg-obsidian").value.trim(),
      permits: {
        internet: $("#perm-internet").checked,
        ui_control: $("#perm-ui").checked,
        shell: $("#perm-shell").checked,
        screen_sight: $("#perm-sight").checked,
        memory_write: $("#perm-mem").checked,
      },
    });
    $("#settings-backdrop").classList.add("hidden");
    toast("Saved");
  };

  $("#btn-pull").onclick = async () => {
    const model = $("#pull-name").value.trim();
    if (!model) return;
    const st = $("#pull-status");
    st.textContent = `Pulling ${model}…`;
    const res = await fetch("/api/models/pull", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model }),
    });
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split("\n\n");
      buf = parts.pop() || "";
      for (const p of parts) {
        if (!p.startsWith("data: ")) continue;
        const j = JSON.parse(p.slice(6));
        if (j.total && j.completed) {
          st.textContent = `${j.status} (${Math.round((j.completed / j.total) * 100)}%)`;
        } else if (j.status) {
          st.textContent = j.status;
        }
      }
    }
    await refreshStatus();
    toast(`${model} ready`);
  };

  $("#btn-add-skill").onclick = async () => {
    const name = $("#new-skill-name").value.trim();
    const content = $("#new-skill-body").value.trim();
    if (!name || !content) return toast("Enter skill name & instructions");
    const r = await api("/api/skills", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, content }),
    });
    $("#new-skill-name").value = "";
    $("#new-skill-body").value = "";
    renderSkills(r.skills);
    toast("Skill added");
  };

  $("#btn-consolidate").onclick = async () => {
    toast("Consolidating memories…");
    const r = await api("/api/memory/consolidate", { method: "POST" });
    await refreshStatus();
    toast(r.status === "consolidated" ? "Memory consolidated" : `Memory: ${r.status}`);
  };

  $("#btn-save-note").onclick = async () => {
    const title = $("#note-title").value.trim();
    const content = $("#note-body").value.trim();
    if (!title || !content) return toast("Add title and text");
    const res = await api("/api/memory/note", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, content }),
    });
    $("#note-title").value = "";
    $("#note-body").value = "";
    toast(`Saved ${res.file}`);
  };

  $("#file-upload").onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    const res = await api("/api/memory/upload", { method: "POST", body: fd });
    toast(`Indexed ${res.file} (${res.chunks} chunks)`);
  };

  $("#btn-queue-wake").onclick = async () => {
    const goal = $("#wake-task-goal").value.trim();
    if (!goal) return;
    await api("/api/tasks/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ goal, trigger: "wake" }),
    });
    $("#wake-task-goal").value = "";
    await refreshStatus();
    toast("Queued for laptop wake");
  };

  $("#btn-copy-mcp").onclick = () => {
    navigator.clipboard.writeText($("#mcp-json-box").value);
    toast("Copied MCP config");
  };

  const quitMimi = () => window.pywebview?.api?.quit_app?.();
  for (const sel of ["#btn-quit", "#btn-quit-pill", "#btn-quit-studio"]) {
    const b = $(sel);
    if (b) b.onclick = quitMimi;
  }
}

(async () => {
  wireUI();
  connectEvents();
  await refreshStatus();
})();




