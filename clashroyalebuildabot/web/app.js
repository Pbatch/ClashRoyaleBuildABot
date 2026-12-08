"use strict";

const $ = (id) => document.getElementById(id);
const WS_BASE = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api`;
const DECK_SIZE = 8;
const MAX_LOG_LINES = 2000;
const STATUS_TEXT = {
  stopped: "Stopped", running: "Running", paused: "Paused",
  stopping: "Stopping…", offline: "Disconnected",
};

let status = "offline";
let config = null;

$("logo")?.addEventListener("error", (e) => e.currentTarget.remove());
$("settings").addEventListener("submit", (e) => e.preventDefault());

// ---- Helpers ----------------------------------------------------------

function pretty(name) {
  return name ? name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()) : "?";
}

let toastTimer;
function toast(message, isError = false) {
  const el = $("toast");
  el.textContent = message;
  el.classList.toggle("error", isError);
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), isError ? 5000 : 2500);
}

async function api(method, path, body) {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    let message = data?.message ?? data?.detail ?? response.statusText;
    if (typeof message !== "string") message = JSON.stringify(message);
    throw new Error(message);
  }
  return data;
}

/** A WebSocket that reconnects, with backoff, until the page closes or the
 *  returned function is called. */
function stream(path, { binary = false, onMessage, onOpen, onClose }) {
  let delay = 500;
  let ws = null;
  let retry = null;
  let stopped = false;
  const connect = () => {
    ws = new WebSocket(WS_BASE + path);
    if (binary) ws.binaryType = "blob";
    ws.onopen = () => { delay = 500; onOpen?.(); };
    ws.onmessage = (event) => {
      if (binary) {
        onMessage(event.data);
        return;
      }
      try {
        onMessage(JSON.parse(event.data));
      } catch {
        // Ignore malformed JSON frames rather than breaking the socket.
      }
    };
    ws.onerror = () => ws?.close();
    ws.onclose = () => {
      if (stopped) return;
      onClose?.();
      retry = setTimeout(connect, delay);
      delay = Math.min(delay * 2, 5000);
    };
  };
  connect();
  return () => {
    stopped = true;
    clearTimeout(retry);
    ws?.close();
  };
}

// ---- Status and controls ------------------------------------------------

function showStatus(next) {
  status = next;
  const pill = $("status");
  pill.dataset.status = next;
  $("status-text").textContent = STATUS_TEXT[next] ?? next;

  const active = next === "running" || next === "paused";
  const startStop = $("startstop");
  startStop.disabled = next === "stopping" || next === "offline";
  startStop.textContent = next === "stopping" ? "Stopping…" : active ? "Stop" : "Start";
  startStop.classList.toggle("primary", !active);
  startStop.classList.toggle("danger", active);

  const pause = $("pause");
  pause.hidden = !active;
  pause.firstChild.textContent = next === "paused" ? "Resume " : "Pause ";

  $("banner").classList.toggle("show", next === "offline");
  showSettingsNote();
  if (!active) {
    drawOpponentDeck(null);
  }
  syncFrames();
}

async function control(action) {
  try {
    showStatus((await api("POST", `/${action}`)).status);
  } catch (e) {
    toast(e.message, true);
  }
}

$("startstop").onclick = () => {
  if (status === "running" || status === "paused") control("stop");
  else if (status === "stopped") control("start");
};
function togglePause() {
  if (status === "running") control("pause");
  else if (status === "paused") control("resume");
}
$("pause").onclick = togglePause;

document.addEventListener("keydown", (e) => {
  if (e.key.toLowerCase() !== "p" || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest("input, select, textarea")) return;
  e.preventDefault();
  togglePause();
});

// ---- Settings -----------------------------------------------------------

const fields = [...document.querySelectorAll("[data-key]")].filter(
  (el) => el.dataset.key !== "bot.deck"
);
const deckBox = $("deck");
let allCards = [];

function getPath(obj, key) {
  return key.split(".").reduce((o, k) => o?.[k], obj);
}

function valueOf(el) {
  if (el.type === "checkbox") return el.checked;
  if (el.type === "number") return Math.round(parseFloat(el.value) * 100) / 100;
  return el.value;
}

function buildDeckSelects(cards) {
  deckBox.replaceChildren();
  for (let i = 0; i < DECK_SIZE; i++) {
    const select = document.createElement("select");
    select.setAttribute("aria-label", `Deck card ${i + 1}`);
    for (const name of cards) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = pretty(name);
      select.append(opt);
    }
    select.addEventListener("change", () => pushDeckSlot(i, select.value));
    deckBox.append(select);
  }
}

function showDeck(deck) {
  if (!Array.isArray(deck)) return;
  if (deckBox.childElementCount !== DECK_SIZE) {
    buildDeckSelects(allCards.length ? allCards : deck);
  }
  for (let i = 0; i < DECK_SIZE; i++) {
    const select = deckBox.children[i];
    if (select && deck[i] !== undefined) select.value = deck[i];
  }
}

async function pushDeckSlot(index, chosen) {
  if (!config?.bot?.deck) return;
  const next = [...config.bot.deck];
  if (next[index] === chosen) return;
  const existing = next.indexOf(chosen);
  if (existing !== -1) next[existing] = next[index];
  next[index] = chosen;
  try {
    showConfig(await api("PATCH", "/config", { bot: { deck: next } }));
  } catch (e) {
    toast(e.message, true);
    try {
      showConfig(await api("GET", "/config"));
    } catch {
      // Server unreachable; keep current UI state until reconnect.
    }
  }
}

function showConfig(next) {
  config = next;
  for (const el of fields) {
    // Leave the field being typed in alone.
    if (el === document.activeElement && el.type !== "checkbox") continue;
    const value = getPath(config, el.dataset.key);
    if (el.type === "checkbox") el.checked = Boolean(value);
    else el.value = value;
  }
  showDeck(config?.bot?.deck);
  showShotMessage();
}

function showSettingsNote() {
  const note = $("settings-note");
  const active = status === "running" || status === "paused";
  note.classList.toggle("warn", active);
  note.textContent = active
    ? "The running bot keeps its settings, apart from the log level. Stop and start it to use the rest."
    : "Changes apply straight away, and last until the bot is closed unless saved.";
}

async function pushSetting(el) {
  const [section, name] = el.dataset.key.split(".");
  const value = valueOf(el);
  if (Number.isNaN(value)) { showConfig(config); return; }
  if (value === getPath(config, el.dataset.key)) return;
  try {
    showConfig(await api("PATCH", "/config", { [section]: { [name]: value } }));
  } catch (e) {
    toast(e.message, true);
    // Back to the value still in use.
    if (document.activeElement === el) el.blur();
    try {
      showConfig(await api("GET", "/config"));
    } catch {
      // Server unreachable; keep current UI state until reconnect.
    }
  }
}

for (const el of fields) {
  el.addEventListener("change", () => pushSetting(el));
  if (el.type === "text") {
    el.addEventListener("keydown", (e) => { if (e.key === "Enter") el.blur(); });
  }
}

$("save").onclick = async () => {
  try {
    await api("POST", "/config/save");
    toast("Saved to config.yaml");
  } catch (e) {
    toast(e.message, true);
  }
};

// ---- Opponent's deck -----------------------------------------------------

const SPELLS_NOTE = "Worked out from the units they put down, so spells never show up.";

/** Their cards seen so far this battle, in the order they were seen, then
 *  a "?" for each card not seen yet. */
function drawOpponentDeck(battle) {
  $("opp-deck").hidden = !battle;
  if (!battle) return;
  const known = battle.opponent_cards;
  const items = known.map((name) => {
    const li = el("li", "", pretty(name));
    li.title = pretty(name);
    return li;
  });
  for (let i = known.length; i < DECK_SIZE; i++) {
    const li = el("li", "unknown", "?");
    li.title = `Not seen yet. ${SPELLS_NOTE}`;
    items.push(li);
  }
  $("opp-deck-cards").replaceChildren(...items);
  const count = $("opp-deck-count");
  count.textContent = `${known.length} of ${DECK_SIZE} seen`;
  count.title = SPELLS_NOTE;
}

// ---- Battle ---------------------------------------------------------------

const SCREENS = {
  lobby: "In the lobby.",
  end_of_game: "The battle is over.",
  unknown: "On a screen the bot doesn't recognise.",
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// States come every frame; draw at most once per animation frame.
let latestState = null;
let drawQueued = false;
stream("/states", {
  onMessage(state) {
    latestState = state;
    if (drawQueued) return;
    drawQueued = true;
    requestAnimationFrame(() => {
      drawQueued = false;
      if (status !== "running" && status !== "paused") return;
      drawOpponentDeck(latestState?.battle);
      if (!$("shot").classList.contains("live")) showShotMessage();
    });
  },
});

// ---- Screenshot ------------------------------------------------------
// The emulator's screen with the bot's detections drawn on it, from
// /api/frames. The bot only encodes frames while someone subscribes, so the
// socket is open only while the bot is running.

let stopFrames = null;
let shotUrl = null;
let pendingUrl = null;
let lastShotAt = 0;

function clearShot() {
  $("shot").classList.remove("live");
  $("shot-img").removeAttribute("src");
  if (pendingUrl) URL.revokeObjectURL(pendingUrl);
  pendingUrl = null;
  if (shotUrl) URL.revokeObjectURL(shotUrl);
  shotUrl = null;
}

/** Open the frame socket while it's wanted, close it otherwise. */
function syncFrames() {
  const want = status === "running" || status === "paused";
  if (want && !stopFrames) {
    stopFrames = stream("/frames", {
      binary: true,
      onMessage(blob) {
        const url = URL.createObjectURL(blob);
        const img = $("shot-img");
        if (pendingUrl) URL.revokeObjectURL(pendingUrl);
        pendingUrl = url;
        img.onload = () => {
          if (pendingUrl === url) pendingUrl = null;
          if (shotUrl && shotUrl !== url) URL.revokeObjectURL(shotUrl);
          shotUrl = url;
        };
        img.onerror = () => {
          if (pendingUrl === url) pendingUrl = null;
          URL.revokeObjectURL(url);
        };
        img.src = url;
        lastShotAt = Date.now();
        $("shot").classList.add("live");
      },
    });
  } else if (!want && stopFrames) {
    stopFrames();
    stopFrames = null;
  }
  if (!want) clearShot();
  showShotMessage();
}

function showShotMessage() {
  const active = status === "running" || status === "paused";
  const annotating = Boolean(config?.visuals?.show_images);
  let message;
  if (!active) message = "Start the bot to see what it sees.";
  else if (!annotating) message = "Annotated frames are off.";
  else if (latestState && !latestState.battle) message = SCREENS[latestState.screen] ?? latestState.screen;
  else message = "Waiting for the first frame… Screenshots show during battles. If none come, restart the bot: it only reads this setting when it starts.";
  $("shot-msg").textContent = message;
  $("shot-enable").hidden = !active || annotating;
}

$("shot-enable").onclick = async () => {
  try {
    showConfig(await api("PATCH", "/config", { visuals: { show_images: true } }));
    toast("Annotated frames on. Stop and start the bot to see them.");
  } catch (e) {
    toast(e.message, true);
  }
};

// Out of battle the last screenshot goes stale; show why instead.
setInterval(() => {
  if (!$("shot").classList.contains("live")) return;
  if (Date.now() - lastShotAt > 3000 && latestState && !latestState.battle) {
    clearShot();
    showShotMessage();
  }
}, 1000);

// ---- Logs -----------------------------------------------------------------

const logBox = $("log");
const filterBox = $("log-filter");

function matchesFilter(line, query = filterBox.value.trim().toLowerCase()) {
  return !query || line.textContent.toLowerCase().includes(query);
}

function appendLog(event) {
  const atBottom = logBox.scrollHeight - logBox.scrollTop - logBox.clientHeight < 30;
  const line = el("div", event.level);
  const time = new Date(event.time).toLocaleTimeString([], { hour12: false });
  line.append(el("span", "t", time), " ",
              el("span", "l", event.level.padEnd(8)), " ",
              el("span", "s", event.source), " ",
              el("span", "m", event.message));
  line.classList.toggle("hidden", !matchesFilter(line));
  logBox.append(line);
  while (logBox.childElementCount > MAX_LOG_LINES) logBox.firstElementChild.remove();
  if (atBottom) logBox.scrollTop = logBox.scrollHeight;
}

let filterTimer;
filterBox.addEventListener("input", () => {
  clearTimeout(filterTimer);
  filterTimer = setTimeout(() => {
    const query = filterBox.value.trim().toLowerCase();
    for (const line of logBox.children) {
      line.classList.toggle("hidden", !matchesFilter(line, query));
    }
  }, 100);
});
$("log-clear").onclick = () => logBox.replaceChildren();

// ---- Events: status, config and logs --------------------------------------

stream("/events", {
  async onOpen() {
    try {
      const [cfg, meta] = await Promise.all([
        api("GET", "/config"),
        api("GET", "/meta"),
      ]);
      if (Array.isArray(meta?.cards)) {
        const nextCards = meta.cards.map((c) => c.name);
        const changed =
          nextCards.length !== allCards.length ||
          nextCards.some((name, i) => name !== allCards[i]);
        if (changed || deckBox.childElementCount !== DECK_SIZE) {
          allCards = nextCards;
          buildDeckSelects(allCards);
        }
      }
      showConfig(cfg);
    } catch (e) {
      toast(e.message, true);
    }
  },
  onMessage(event) {
    if (event.type === "status") showStatus(event.status);
    else if (event.type === "config") showConfig(event.config);
    else if (event.type === "log") appendLog(event);
  },
  onClose() { showStatus("offline"); },
});
