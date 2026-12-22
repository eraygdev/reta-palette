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
    fetch("/api/heartbeat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clientId }),
      keepalive: true,
    }).catch(() => {});
  }

  function sendBye(event) {
    if (event && event.persisted) return;
    if (byeSent) return;
    byeSent = true;
    const url = `/api/bye?id=${encodeURIComponent(clientId)}`;
    if (navigator.sendBeacon) {
      navigator.sendBeacon(url);
    } else {
      fetch(url, { method: "POST", keepalive: true }).catch(() => {});
    }
  }

  function resumeLifecycle() {
    byeSent = false;
    sendHeartbeat();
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
  window.addEventListener("pageshow", resumeLifecycle);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") resumeLifecycle();
  });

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
    dispose: () => clearInterval(intervalId),
  };
}
