export const TONE_DEFS = [
  { key: "highlight", label: "HL", cssSuffix: "highlight" },
  { key: "base", label: "BASE", cssSuffix: "base" },
  { key: "dark1", label: "D1", cssSuffix: "dark-1" },
  { key: "dark2", label: "D2", cssSuffix: "dark-2" },
  { key: "dark3", label: "D3", cssSuffix: "dark-3" },
];

const HEX6_PATTERN = /^#[0-9a-fA-F]{6}$/;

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

export function createToaster(toastEl, defaultMs = 1800) {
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
  heartbeatMs = 2000,
  syncChannelName = "reta-palette-sync",
  syncStorageKey = "reta-palette-last-sync",
} = {}) {
  const clientId =
    typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : `tab-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const syncChannel =
    typeof BroadcastChannel !== "undefined"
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
    try {
      localStorage.setItem(syncStorageKey, String(payload.ts));
    } catch {}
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
  if (onSync) {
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
