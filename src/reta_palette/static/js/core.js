const HEX6_PATTERN = /^#[0-9a-fA-F]{6}$/;
const DEFAULT_TOAST_MS = 1800;
const DEFAULT_HEARTBEAT_MS = 2000;

export function normalizeHex6(raw) {
  if (typeof raw !== "string") return "";
  const trimmed = raw.trim();
  const prefixed = trimmed.startsWith("#") ? trimmed : `#${trimmed}`;
  return HEX6_PATTERN.test(prefixed) ? prefixed.toUpperCase() : "";
}

export function hexToRgb(hex) {
  const clean = hex.replace("#", "");
  const num = parseInt(clean, 16);
  return [(num >> 16) & 255, (num >> 8) & 255, num & 255];
}

export async function apiJson(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status})`);
  }
  return data;
}

export function createToaster(toastEl, defaultMs = DEFAULT_TOAST_MS) {
  let timer = null;
  return (message, durationMs = defaultMs) => {
    toastEl.textContent = message;
    toastEl.classList.add("is-visible");
    clearTimeout(timer);
    timer = setTimeout(
      () => toastEl.classList.remove("is-visible"),
      durationMs,
    );
  };
}

export async function openStudioTool({
  launchUrl = "/api/studio/launch",
  target,
  query = "",
  fallbackUrl = "",
  onStatus = null,
  onError = null,
}) {
  const pendingWin = window.open("about:blank", "_blank");
  if (pendingWin) {
    try {
      pendingWin.opener = null;
      pendingWin.document.title = `Starting ${target}...`;
      pendingWin.document.body.textContent = `Starting ${target}...`;
    } catch {}
  }

  if (onStatus) onStatus(`Opening ${target}...`);

  try {
    const res = await apiJson(launchUrl, {
      method: "POST",
      body: JSON.stringify({ target, query }),
    });
    const destUrl = res.url || fallbackUrl;
    if (pendingWin && !pendingWin.closed) {
      pendingWin.location.replace(destUrl);
    } else if (destUrl) {
      window.open(destUrl, "_blank", "noopener");
    }
    if (onStatus) {
      onStatus(res.launched ? `Started ${target}.` : `Opened ${target}.`);
    }
    return res;
  } catch (err) {
    if (pendingWin && !pendingWin.closed) {
      pendingWin.close();
    }
    if (onError) onError(err);
    return null;
  }
}

export function initTabLifecycle({
  onSync = null,
  heartbeatMs = DEFAULT_HEARTBEAT_MS,
  syncChannelName = "",
  syncStorageKey = "",
} = {}) {
  const clientId =
    typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : `tab-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const syncChannel =
    syncChannelName && typeof BroadcastChannel !== "undefined"
      ? new BroadcastChannel(syncChannelName)
      : null;
  let byeSent = false;

  function sendHeartbeat() {
    if (byeSent) return;
    const hidden =
      typeof document !== "undefined" && document.visibilityState === "hidden";
    fetch("/api/heartbeat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clientId, hidden }),
      keepalive: true,
    }).catch(() => {});
  }

  function sendBye(event) {
    if (event && event.persisted) return;
    if (byeSent) return;
    byeSent = true;
    const url = `/api/bye?id=${encodeURIComponent(clientId)}`;
    if (navigator.sendBeacon && navigator.sendBeacon(url)) {
      return;
    }
    fetch(url, { method: "POST", keepalive: true }).catch(() => {});
  }

  function resumeLifecycle() {
    byeSent = false;
    sendHeartbeat();
  }

  function onVisibilityChange() {
    if (document.visibilityState === "visible") {
      resumeLifecycle();
    } else {
      sendHeartbeat();
    }
  }

  function notifySync() {
    const payload = { type: "palettes-updated", ts: Date.now() };
    if (syncChannel) syncChannel.postMessage(payload);
    if (syncStorageKey) {
      try {
        localStorage.setItem(syncStorageKey, String(payload.ts));
      } catch {}
    }
  }

  sendHeartbeat();
  const intervalId = setInterval(sendHeartbeat, heartbeatMs);
  window.addEventListener("pagehide", sendBye);
  window.addEventListener("beforeunload", sendBye);
  window.addEventListener("pageshow", resumeLifecycle);
  document.addEventListener("visibilitychange", onVisibilityChange);

  if (syncChannel && onSync) {
    syncChannel.addEventListener("message", () => onSync());
  }
  if (onSync && syncStorageKey) {
    window.addEventListener("storage", (event) => {
      if (event.key === syncStorageKey) onSync();
    });
  }
  window.addEventListener("focus", () => {
    resumeLifecycle();
    if (onSync) onSync();
  });

  return {
    clientId,
    notifySync,
    dispose: () => {
      clearInterval(intervalId);
      window.removeEventListener("pagehide", sendBye);
      window.removeEventListener("beforeunload", sendBye);
      window.removeEventListener("pageshow", resumeLifecycle);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    },
  };
}
