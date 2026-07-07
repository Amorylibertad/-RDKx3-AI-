const PAGE_TITLES = {
  overview: "看护概览",
  events: "关怀事件",
  live: "实时查看",
  controls: "机器人控制",
  settings: "设备与隐私",
};

const IS_HOSTED = location.protocol === "http:" || location.protocol === "https:";
const IS_LAN_HOST = /^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(location.hostname);
const DEFAULT_API_BASE = IS_HOSTED ? `${location.origin}/api/v1` : "https://api.example.com/api/v1";
const DEFAULT_WS_BASE = IS_HOSTED
  ? (IS_LAN_HOST ? "" : `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws/devices`)
  : "wss://api.example.com/ws/devices";

const DEFAULT_CONFIG = {
  deviceId: "rdk-x5-living-room",
  apiBase: DEFAULT_API_BASE,
  wsUrl: DEFAULT_WS_BASE,
  adminToken: "",
  demoMode: !IS_HOSTED,
};

const DEMO_EVENTS = [
  {
    id: "evt-20260706-1032",
    type: "happy_detected",
    title: "持续愉快表情",
    description: "检测到稳定愉快表情，机器人已用微笑动画自然回应。",
    time: "今天 10:32",
    confidence: 0.88,
    status: "resolved",
    icon: "☺",
    tone: "mint",
  },
  {
    id: "evt-20260706-0821",
    type: "long_silence",
    title: "主动温和问候",
    description: "检测到人物在场且长时间没有互动，机器人进行了一次轻声问候。",
    time: "今天 08:21",
    confidence: 1,
    status: "pending",
    icon: "♡",
    tone: "peach",
  },
  {
    id: "evt-20260705-1946",
    type: "sad_detected",
    title: "可能出现低落情绪",
    description: "负面表情持续达到阈值，机器人已进行简短安慰。请结合实际情况判断。",
    time: "昨天 19:46",
    confidence: 0.91,
    status: "pending",
    icon: "◡",
    tone: "violet",
  },
  {
    id: "evt-20260705-1420",
    type: "waving_detected",
    title: "挥手互动",
    description: "识别到挥手动作，机器人已向用户打招呼。",
    time: "昨天 14:20",
    confidence: 0.82,
    status: "resolved",
    icon: "⌁",
    tone: "sky",
  },
];

class CloudAdapter {
  constructor(config, onState, onConnection, onEvents) {
    this.config = config;
    this.onState = onState;
    this.onConnection = onConnection;
    this.onEvents = onEvents;
    this.socket = null;
    this.timer = null;
    this.eventsTimer = null;
    this.restOnline = false;
    this.stateRequestInFlight = false;
    this.eventsRequestInFlight = false;
    this.lastStateErrorToast = 0;
    this.lastEventsErrorToast = 0;
  }

  connect() {
    this.disconnect();
    if (this.config.demoMode) {
      this.onConnection({ online: true, demo: true, latency: 42 });
      this.startDemoFeed();
      return;
    }

    if (this.config.wsUrl) {
      const url = `${this.config.wsUrl.replace(/\/$/, "")}/${encodeURIComponent(this.config.deviceId)}`;
      try {
        this.socket = new WebSocket(url);
        this.socket.addEventListener("open", () => {
          this.socket.send(JSON.stringify({ type: "auth", token: this.config.adminToken }));
          this.onConnection({ online: true, demo: false, transport: "websocket" });
        });
        this.socket.addEventListener("message", (event) => {
          try {
            this.onState(JSON.parse(event.data));
          } catch {
            showToast("云端消息格式错误", "收到的 WebSocket 数据不是有效 JSON。");
          }
        });
        this.socket.addEventListener("close", () => {
          if (!this.restOnline) this.onConnection({ online: false, demo: false });
        });
        this.socket.addEventListener("error", () => {
          if (!this.restOnline) this.onConnection({ online: false, demo: false });
        });
      } catch (error) {
        this.onConnection({ online: false, demo: false });
        showToast("连接失败", error.message);
      }
    }
    this.fetchLatestState();
    this.fetchLatestEvents();
    this.timer = window.setInterval(() => {
      this.fetchLatestState();
    }, 750);
    this.eventsTimer = window.setInterval(() => {
      this.fetchLatestEvents();
    }, 4000);
  }

  disconnect() {
    if (this.timer) window.clearInterval(this.timer);
    if (this.eventsTimer) window.clearInterval(this.eventsTimer);
    if (this.socket) this.socket.close();
    this.timer = null;
    this.eventsTimer = null;
    this.socket = null;
    this.restOnline = false;
    this.stateRequestInFlight = false;
    this.eventsRequestInFlight = false;
  }

  authHeaders(extra = {}) {
    return this.config.adminToken
      ? { ...extra, Authorization: `Bearer ${this.config.adminToken}` }
      : extra;
  }

  async fetchLatestState() {
    if (this.stateRequestInFlight) return;
    this.stateRequestInFlight = true;
    const base = this.config.apiBase.replace(/\/$/, "");
    try {
      const response = await fetch(`${base}/devices/${encodeURIComponent(this.config.deviceId)}/state`, {
        headers: this.authHeaders({ Accept: "application/json" }),
        cache: "no-store",
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      this.restOnline = true;
      this.onConnection({
        online: true,
        demo: false,
        transport: this.socket?.readyState === WebSocket.OPEN ? "websocket" : "polling",
      });
      this.onState(await response.json());
    } catch (error) {
      this.restOnline = false;
      this.onConnection({ online: false, demo: false });
      if (Date.now() - this.lastStateErrorToast > 8000) {
        this.lastStateErrorToast = Date.now();
        showToast("暂时无法读取设备状态", `${error.message}。请检查 RDK 地址和局域网连接。`);
      }
    } finally {
      this.stateRequestInFlight = false;
    }
  }

  async fetchLatestEvents() {
    if (this.eventsRequestInFlight) return;
    this.eventsRequestInFlight = true;
    const base = this.config.apiBase.replace(/\/$/, "");
    try {
      const response = await fetch(`${base}/devices/${encodeURIComponent(this.config.deviceId)}/events?limit=100`, {
        headers: this.authHeaders({ Accept: "application/json" }),
        cache: "no-store",
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      this.onEvents(await response.json());
    } catch (error) {
      if (Date.now() - this.lastEventsErrorToast > 12000) {
        this.lastEventsErrorToast = Date.now();
        showToast("暂时无法读取事件", `${error.message}。系统将自动重试。`);
      }
    } finally {
      this.eventsRequestInFlight = false;
    }
  }

  async acknowledgeEvent(eventId) {
    const base = this.config.apiBase.replace(/\/$/, "");
    const response = await fetch(
      `${base}/devices/${encodeURIComponent(this.config.deviceId)}/events/${encodeURIComponent(eventId)}`,
      {
        method: "PATCH",
        headers: this.authHeaders({ "Content-Type": "application/json", Accept: "application/json" }),
        body: JSON.stringify({ status: "resolved" }),
      },
    );
    if (!response.ok) throw new Error(`事件确认失败：HTTP ${response.status}`);
    const result = await response.json();
    this.fetchLatestState();
    window.setTimeout(() => this.fetchLatestState(), 350);
    window.setTimeout(() => this.fetchLatestState(), 1000);
    return result;
  }

  async sendCommand(type, parameters = {}) {
    const command = {
      command_id: crypto.randomUUID ? crypto.randomUUID() : `cmd-${Date.now()}`,
      device_id: this.config.deviceId,
      command_type: type,
      parameters,
      expires_at: new Date(Date.now() + 30_000).toISOString(),
    };

    if (this.config.demoMode) {
      await new Promise((resolve) => window.setTimeout(resolve, 520));
      return { ...command, status: "demo_acknowledged" };
    }

    const base = this.config.apiBase.replace(/\/$/, "");
    const response = await fetch(`${base}/devices/${encodeURIComponent(this.config.deviceId)}/commands`, {
      method: "POST",
      headers: this.authHeaders({ "Content-Type": "application/json", Accept: "application/json" }),
      body: JSON.stringify(command),
    });
    if (!response.ok) throw new Error(`命令发送失败：HTTP ${response.status}`);
    return response.json();
  }

  startDemoFeed() {
    const emotions = [
      ["平静", 0.86],
      ["愉快", 0.89],
      ["平静", 0.83],
      ["惊讶", 0.78],
    ];
    let index = 0;
    this.onState({ emotion: { name_cn: "平静", confidence: 0.86 }, action: { name_cn: "坐姿", confidence: 0.91 } });
    this.timer = window.setInterval(() => {
      index = (index + 1) % emotions.length;
      this.onState({
        emotion: { name_cn: emotions[index][0], confidence: emotions[index][1] },
        action: { name_cn: index === 3 ? "站立" : "坐姿", confidence: index === 3 ? 0.87 : 0.91 },
        updated_at: new Date().toISOString(),
      });
    }, 9000);
  }
}

let config = loadConfig();
let currentFilter = "all";
let selectedEmote = "smile";
let careEvents = [...DEMO_EVENTS];
let liveStreamPath = "";
let liveStreamActive = false;
let adapter = new CloudAdapter(config, updateRobotState, updateConnection, updateCareEvents);

function loadConfig() {
  try {
    return {
      ...DEFAULT_CONFIG,
      ...JSON.parse(localStorage.getItem("rdk-care-cloud-config") || "{}"),
      adminToken: sessionStorage.getItem("rdk-care-cloud-token") || "",
    };
  } catch {
    return { ...DEFAULT_CONFIG };
  }
}

function updateCareEvents(events) {
  const styles = {
    fall_detected: ["!", "peach"],
    sad_detected: ["◡", "violet"],
    negative_emotion: ["◡", "violet"],
    long_silence: ["♡", "peach"],
    waving_detected: ["⌁", "sky"],
    happy_detected: ["☺", "mint"],
  };
  careEvents = events.map((event) => {
    const [icon, tone] = styles[event.type] || ["◇", "sky"];
    return {
      id: event.event_id,
      type: event.type,
      title: event.title || event.type,
      description: event.description || "设备上报了一条关怀事件。",
      time: formatEventTime(event.occurred_at),
      confidence: Number.isFinite(Number(event.confidence)) ? Number(event.confidence) : 0,
      status: event.status,
      icon,
      tone,
    };
  });
  renderEvents();
  updateUnreadBadge();
}

function formatEventTime(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "时间未知";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function updateRobotState(state) {
  const emotion = state.emotion || {};
  const action = state.action || {};
  const emotionName = emotion.name_cn || translateEmotion(emotion.name) || "未知";
  const actionName = action.name_cn || translateAction(action.name) || "未知";
  const emotionConfidence = normalizeConfidence(emotion.confidence);
  const actionConfidence = normalizeConfidence(action.confidence);

  setText("emotion-value", emotionName);
  setText("emotion-confidence", `${emotionConfidence}%`);
  setText("action-value", actionName);
  setText("action-confidence", `${actionConfidence}%`);
  setWidth("emotion-progress", emotionConfidence);
  setWidth("action-progress", actionConfidence);
  setText("last-update", "刚刚");
  setText("live-action", `${actionName} · ${actionConfidence}%`);
  setText("live-emotion", `${emotionName} · ${emotionConfidence}%`);
  setText("live-light", state.vision?.low_light ? "偏暗" : "良好");
  setText("current-screen-emote", `当前：${translateEmote(state.target_emote)}`);

  const lan = state._lan;
  if (lan) {
    const capabilities = lan.capabilities || {};
    liveStreamPath = lan.camera_stream || "";
    const screenEnabled = Boolean(capabilities.screen_emote);
    const quickSmile = document.querySelector('[data-command="screen_smile"]');
    if (quickSmile) {
      quickSmile.disabled = !screenEnabled;
      quickSmile.title = screenEnabled ? "" : "屏幕控制尚未接入";
    }
    const applyEmote = document.getElementById("apply-emote");
    applyEmote.disabled = !screenEnabled;
    applyEmote.title = screenEnabled ? "" : "屏幕控制尚未接入";
    const demoEnabled = Boolean(capabilities.demo_events);
    document.querySelectorAll("[data-demo-event]").forEach((button) => {
      button.disabled = !demoEnabled;
      button.title = demoEnabled ? "" : "初赛演示模式尚未接入";
    });
    ["xiaozhi_wake", "privacy_mode"].forEach((command) => {
      const button = document.querySelector(`[data-command="${command}"]`);
      if (button) {
        button.disabled = !capabilities[command];
        button.title = capabilities[command] ? "" : "该功能尚未接入";
      }
    });
  }
}

function updateConnection(status) {
  const pill = document.querySelector("#mode-pill");
  pill.classList.toggle("live", !status.demo && status.online);
  pill.innerHTML = `<i></i>${status.demo ? "演示数据" : status.online ? "真实云端" : "云端离线"}`;
  setText("cloud-value", status.online ? "在线" : "离线");
  setText(
    "cloud-note",
    status.demo
      ? `延迟 ${status.latency || 42} ms · 演示模式`
      : status.online
        ? (status.transport === "polling" ? "局域网轮询已连接" : "WebSocket 已连接")
        : "正在等待重连",
  );
  setText("sidebar-device-status", status.demo ? "演示在线" : status.online ? "云端在线" : "云端离线");
}

function normalizeConfidence(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return 0;
  return Math.max(0, Math.min(100, Math.round(number <= 1 ? number * 100 : number)));
}

function translateEmotion(name) {
  return { neutral: "平静", happy: "高兴", sad: "悲伤", angry: "愤怒", surprised: "惊讶" }[name];
}

function translateAction(name) {
  return { standing: "站立", sitting: "坐着", falling: "摔倒", waving: "挥手", hugging: "拥抱", touching_head: "摸头" }[name];
}

function translateEmote(name) {
  return {
    angry: "愤怒",
    cry: "大哭",
    sad: "悲伤",
    sigh: "叹气",
    investigate: "打量",
    mute: "沉默",
    smile: "微笑",
    laugh: "大笑",
    leisure: "悠闲",
    confident: "自信",
    yummy: "美味",
    music: "听音乐",
    badminton: "运动",
    ponder: "思考",
    question: "疑惑",
    static: "待机",
    asleep: "睡着",
    yawn: "打哈欠",
    shy: "害羞",
    mock: "嘲讽",
    snigger: "窃笑",
    panic: "惊慌",
    shocked: "震惊",
    auto: "自动",
  }[name] || name || "自动";
}

function setText(id, value) {
  const node = document.getElementById(id);
  if (node) node.textContent = value;
}

function setWidth(id, value) {
  const node = document.getElementById(id);
  if (node) node.style.width = `${value}%`;
}

function navigate(view) {
  if (!PAGE_TITLES[view]) return;
  document.querySelectorAll(".view").forEach((node) => node.classList.toggle("active", node.id === `view-${view}`));
  document.querySelectorAll("[data-view]").forEach((node) => node.classList.toggle("active", node.dataset.view === view));
  setText("page-title", PAGE_TITLES[view]);
  history.replaceState(null, "", `#${view}`);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function renderEvents() {
  const list = document.getElementById("event-list");
  const events = careEvents.filter((event) => currentFilter === "all" || event.status === currentFilter);
  list.innerHTML = events.map((event) => `
    <article class="event-card ${event.status}" data-event-id="${event.id}">
      <span class="event-symbol ${event.tone}">${event.icon}</span>
      <div class="event-copy">
        <h3>${escapeHtml(event.title)}</h3>
        <p>${escapeHtml(event.description)}</p>
        <div class="event-meta"><span>${escapeHtml(event.time)}</span><span>置信度 ${Math.round(event.confidence * 100)}%</span><span>${escapeHtml(event.id)}</span></div>
      </div>
      <div class="event-state">
        <span>${event.status === "pending" ? "等待家人确认" : "已处理"}</span>
        ${event.status === "pending" ? `<button class="ack-button" data-ack="${event.id}">确认已了解</button>` : ""}
      </div>
    </article>
  `).join("") || `<article class="panel"><p class="subtle-copy">当前筛选下没有事件。</p></article>`;

  document.querySelectorAll("[data-ack]").forEach((button) => {
    button.addEventListener("click", () => acknowledgeEvent(button.dataset.ack));
  });
}

async function acknowledgeEvent(id) {
  const event = careEvents.find((item) => item.id === id);
  if (!event) return;
  try {
    if (!config.demoMode) await adapter.acknowledgeEvent(id);
    event.status = "resolved";
    renderEvents();
    updateUnreadBadge();
    showToast("事件已确认", `${event.title} 已标记为“家人已了解”。`);
  } catch (error) {
    showToast("确认失败", error.message);
  }
}

function updateUnreadBadge() {
  const count = careEvents.filter((event) => event.status === "pending").length;
  const badge = document.getElementById("unread-badge");
  badge.textContent = count;
  badge.hidden = count === 0;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
}

function showToast(title, message) {
  const region = document.getElementById("toast-region");
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.innerHTML = `<strong>${escapeHtml(title)}</strong>${escapeHtml(message)}`;
  region.appendChild(toast);
  window.setTimeout(() => toast.remove(), 4200);
}

async function executeCommand(type, parameters, successText) {
  try {
    showToast("正在发送", "等待云端接收命令……");
    const result = await adapter.sendCommand(type, parameters);
    const queued = result.status === "queued";
    if (queued && type === "set_screen_emote" && parameters.emote) {
      setText("current-screen-emote", `当前：${translateEmote(parameters.emote)}`);
    }
    const mode = result.status === "demo_acknowledged" ? "演示回执" : queued ? "云端已排队" : "设备回执";
    showToast(mode, queued ? `${successText} 等待设备执行回执。` : successText);
  } catch (error) {
    showToast("命令失败", error.message);
  }
}

function hydrateSettings() {
  document.getElementById("device-id").value = config.deviceId;
  document.getElementById("api-base").value = config.apiBase;
  document.getElementById("ws-url").value = config.wsUrl;
  document.getElementById("admin-token").value = config.adminToken;
  document.getElementById("demo-mode").checked = config.demoMode;
  setText("form-status", config.demoMode ? "演示模式" : "真实云端");
}

function setGreeting() {
  const hour = new Date().getHours();
  setText("greeting", hour < 11 ? "上午好" : hour < 14 ? "中午好" : hour < 18 ? "下午好" : "晚上好");
}

document.addEventListener("DOMContentLoaded", () => {
  setGreeting();
  hydrateSettings();
  renderEvents();
  updateUnreadBadge();
  adapter.connect();

  const initialView = location.hash.slice(1);
  navigate(PAGE_TITLES[initialView] ? initialView : "overview");

  document.querySelectorAll("[data-view]").forEach((button) => button.addEventListener("click", () => navigate(button.dataset.view)));
  document.querySelectorAll("[data-go]").forEach((button) => button.addEventListener("click", () => navigate(button.dataset.go)));
  window.addEventListener("hashchange", () => {
    const view = location.hash.slice(1);
    if (PAGE_TITLES[view] && document.querySelector(".view.active")?.id !== `view-${view}`) navigate(view);
  });

  document.getElementById("collapse-button")?.addEventListener("click", () => document.body.classList.toggle("sidebar-collapsed"));

  document.querySelectorAll(".filter-pill").forEach((button) => {
    button.addEventListener("click", () => {
      currentFilter = button.dataset.filter;
      document.querySelectorAll(".filter-pill").forEach((item) => item.classList.toggle("active", item === button));
      renderEvents();
    });
  });

  document.querySelectorAll("[data-command]").forEach((button) => {
    button.addEventListener("click", () => {
      const type = button.dataset.command;
      const messages = {
        screen_smile: "微笑动画命令已提交。",
        xiaozhi_wake: "小智唤醒命令已提交。",
        privacy_mode: "隐私模式命令已提交。",
      };
      executeCommand(type, {}, messages[type]);
    });
  });

  document.querySelectorAll("[data-demo-event]").forEach((button) => {
    button.addEventListener("click", () => {
      const scenario = button.dataset.demoEvent;
      const names = {
        angry: "愤怒",
        happy: "高兴",
        sad: "悲伤",
        surprised: "惊讶",
        neutral: "平静",
        standing: "站立",
        sitting: "坐着",
        touching_head: "摸头",
        waving: "挥手",
        hugging: "拥抱",
        falling: "摔倒",
        auto: "恢复自动",
      };
      const duration = scenario === "auto" ? 0 : 8;
      executeCommand(
        "demo_event",
        { scenario, duration_seconds: duration },
        scenario === "auto"
          ? "初赛演示模式已关闭，恢复自动识别。"
          : `初赛演示已触发：${names[scenario] || scenario}，保持 ${duration} 秒。`,
      );
      adapter.fetchLatestEvents();
      window.setTimeout(() => adapter.fetchLatestEvents(), 1200);
      window.setTimeout(() => adapter.fetchLatestEvents(), 4000);
    });
  });

  document.querySelectorAll(".emote-option").forEach((button) => {
    button.addEventListener("click", () => {
      selectedEmote = button.dataset.emote;
      document.querySelectorAll(".emote-option").forEach((item) => item.classList.toggle("active", item === button));
    });
  });

  document.getElementById("apply-emote").addEventListener("click", () => {
    const duration = Number(document.getElementById("emote-duration").value);
    executeCommand("set_screen_emote", { emote: selectedEmote, duration_seconds: duration }, `屏幕表情命令已提交，目标时长 ${duration} 秒。`);
  });

  const liveImage = document.getElementById("live-camera");
  const livePlaceholder = document.getElementById("camera-placeholder");
  const stopLiveButton = document.getElementById("stop-live-button");
  const fullscreenLiveButton = document.getElementById("fullscreen-live-button");
  const streamStatus = document.getElementById("camera-stream-status");

  const stopLiveStream = () => {
    liveStreamActive = false;
    liveImage.removeAttribute("src");
    liveImage.hidden = true;
    livePlaceholder.hidden = false;
    stopLiveButton.disabled = true;
    fullscreenLiveButton.disabled = true;
    streamStatus.innerHTML = '<i class="status-dot offline"></i>实时画面未开启';
  };

  document.getElementById("start-live-button").addEventListener("click", () => {
    if (!liveStreamPath) {
      showToast("实时画面不可用", "网关尚未返回摄像头视频能力，请确认融合服务已更新。");
      return;
    }
    liveStreamActive = true;
    livePlaceholder.hidden = true;
    liveImage.hidden = false;
    stopLiveButton.disabled = false;
    fullscreenLiveButton.disabled = false;
    streamStatus.innerHTML = '<i class="status-dot"></i>正在连接实时画面';
    const streamUrl = new URL(liveStreamPath, location.origin);
    streamUrl.searchParams.set("_", Date.now());
    liveImage.src = streamUrl.toString();
  });
  liveImage.addEventListener("load", () => {
    if (liveStreamActive) streamStatus.innerHTML = '<i class="status-dot"></i>局域网实时画面';
  });
  liveImage.addEventListener("error", () => {
    if (!liveStreamActive) return;
    stopLiveStream();
    showToast("摄像头连接失败", "请确认融合流水线的视频流已经启动。");
  });
  stopLiveButton.addEventListener("click", stopLiveStream);
  fullscreenLiveButton.addEventListener("click", () => {
    if (liveImage.requestFullscreen) liveImage.requestFullscreen().catch(() => {});
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && liveStreamActive) stopLiveStream();
    if (!document.hidden) {
      adapter.fetchLatestState();
      adapter.fetchLatestEvents();
    }
  });

  document.getElementById("notification-button").addEventListener("click", () => {
    navigate("events");
    showToast("关怀提醒", "有 2 条事件等待家人确认。");
  });

  document.getElementById("cloud-settings-form").addEventListener("submit", (event) => {
    event.preventDefault();
    config = {
      deviceId: document.getElementById("device-id").value.trim(),
      apiBase: document.getElementById("api-base").value.trim(),
      wsUrl: document.getElementById("ws-url").value.trim(),
      adminToken: document.getElementById("admin-token").value.trim(),
      demoMode: document.getElementById("demo-mode").checked,
    };
    const persistentConfig = { ...config };
    delete persistentConfig.adminToken;
    localStorage.setItem("rdk-care-cloud-config", JSON.stringify(persistentConfig));
    if (config.adminToken) sessionStorage.setItem("rdk-care-cloud-token", config.adminToken);
    else sessionStorage.removeItem("rdk-care-cloud-token");
    setText("form-status", config.demoMode ? "演示模式" : "真实云端");
    adapter = new CloudAdapter(config, updateRobotState, updateConnection, updateCareEvents);
    adapter.connect();
    showToast("配置已保存", config.demoMode ? "当前继续使用演示数据。" : "正在尝试连接真实云端。");
  });

  if ("serviceWorker" in navigator && location.protocol.startsWith("http")) {
    navigator.serviceWorker.register("./sw.js").catch(() => {});
  }
});
