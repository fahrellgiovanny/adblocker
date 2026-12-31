// Open Adblocker — MV3 service worker
// Handles stats, badge, per-site pause and the global protection toggle.

const LISTS_URL = 'data/lists.json';
const PAUSE_ID_BASE = 900000000; // dynamic rule ids for "paused site" rules
const MAX_PRIORITY = 2147483647;

let listsCache = null;
async function getLists() {
  if (!listsCache) {
    const res = await fetch(chrome.runtime.getURL(LISTS_URL));
    listsCache = await res.json();
  }
  return listsCache;
}

// ---------------------------------------------------------------- settings
async function getSettings() {
  const d = await chrome.storage.local.get(['protection', 'cosmetics', 'youtubeBoost']);
  return {
    protection: d.protection !== false,
    cosmetics: d.cosmetics !== false,
    youtubeBoost: d.youtubeBoost !== false
  };
}

async function defaultEnabledIds() {
  const lists = await getLists();
  return lists.flatMap((l) => (l.default ? l.rulesetIds : []));
}

// Global protection on/off: remembers which rulesets the user had enabled
// so it can restore exactly that set when re-enabled.
async function setProtection(on) {
  const allIds = (await getLists()).flatMap((l) => l.rulesetIds);
  if (on) {
    const d = await chrome.storage.local.get('savedEnabledSets');
    const restore = d.savedEnabledSets || (await defaultEnabledIds());
    await chrome.declarativeNetRequest.updateEnabledRulesets({
      enableRulesetIds: restore.filter((id) => allIds.includes(id))
    });
    await chrome.storage.local.remove('savedEnabledSets');
  } else {
    const enabled = await chrome.declarativeNetRequest.getEnabledRulesets();
    await chrome.storage.local.set({ savedEnabledSets: enabled });
    await chrome.declarativeNetRequest.updateEnabledRulesets({ disableRulesetIds: allIds });
  }
  await chrome.storage.local.set({ protection: on });
}

// ---------------------------------------------------------------- per-site pause
function hostToRuleId(host) {
  // stable djb2 hash -> id in [PAUSE_ID_BASE, PAUSE_ID_BASE + 1e6)
  let h = 5381;
  for (let i = 0; i < host.length; i++) h = ((h << 5) + h + host.charCodeAt(i)) | 0;
  return PAUSE_ID_BASE + Math.abs(h) % 1000000;
}

async function syncPauseRules() {
  const d = await chrome.storage.local.get('pausedHosts');
  const paused = d.pausedHosts || [];
  const existing = await chrome.declarativeNetRequest.getDynamicRules();
  const removeRuleIds = existing
    .filter((r) => r.id >= PAUSE_ID_BASE)
    .map((r) => r.id);
  const seen = new Set();
  const addRules = [];
  for (const host of paused) {
    const id = hostToRuleId(host);
    if (seen.has(id)) continue;
    seen.add(id);
    addRules.push({
      id,
      priority: MAX_PRIORITY,
      action: { type: 'allow' },
      // Allow every request *initiated by* that site (its pages and frames).
      condition: { initiatorDomains: [host] }
    });
  }
  await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds, addRules });
}

async function togglePause(host) {
  const d = await chrome.storage.local.get('pausedHosts');
  const set = new Set(d.pausedHosts || []);
  if (set.has(host)) set.delete(host);
  else set.add(host);
  await chrome.storage.local.set({ pausedHosts: [...set].sort() });
  await syncPauseRules();
}

// ---------------------------------------------------------------- stats + badge
let statsCache = null;
let flushTimer = null;

async function loadStats() {
  if (statsCache) return statsCache;
  const d = await chrome.storage.local.get('stats');
  const today = new Date().toISOString().slice(0, 10);
  statsCache = d.stats || { total: 0, day: today, dayCount: 0, tabStats: {} };
  if (statsCache.day !== today) {
    statsCache.day = today;
    statsCache.dayCount = 0;
  }
  return statsCache;
}

function scheduleFlush() {
  if (flushTimer) return;
  flushTimer = setTimeout(flushStats, 2000);
}

async function flushStats() {
  flushTimer = null;
  if (!statsCache) return;
  await chrome.storage.local.set({ stats: statsCache });
}

function badgeText(n) {
  return n > 999 ? '999+' : String(n);
}

async function bumpStats(tabId) {
  const s = await loadStats();
  s.total += 1;
  s.dayCount += 1;
  if (typeof tabId === 'number' && tabId >= 0) {
    s.tabStats[tabId] = (s.tabStats[tabId] || 0) + 1;
    // hard cap so the map can never grow unbounded across long sessions
    const keys = Object.keys(s.tabStats);
    if (keys.length > 500) {
      statsCache.tabStats = {};
      chrome.action.setBadgeText({ text: '' });
    }
    try {
      chrome.action.setBadgeText({ tabId, text: badgeText(s.tabStats[tabId]) });
    } catch (e) {
      /* tab closed mid-flight */
    }
  }
  scheduleFlush();
}

// Counts only work when the extension is loaded unpacked (which is exactly
// how GitHub installs work). Wrapped defensively for store builds.
function initMatchCounter() {
  try {
    if (chrome.declarativeNetRequest.onRuleMatchedDebug) {
      chrome.declarativeNetRequest.onRuleMatchedDebug.addListener(({ request }) => {
        bumpStats(request && typeof request.tabId === 'number' ? request.tabId : -1);
      });
    }
  } catch (e) {
    /* feedback API unavailable (store build) — stats stay at zero */
  }
}

// Reset a tab's counter when it navigates (badge is auto-cleared per
// navigation by the browser; this keeps the popup number honest too).
chrome.webNavigation.onCommitted.addListener((details) => {
  if (details.frameId !== 0 || !statsCache) return;
  delete statsCache.tabStats[details.tabId];
});

// ---------------------------------------------------------------- messages
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    switch (msg && msg.type) {
      case 'getState': {
        const settings = await getSettings();
        const stats = await loadStats();
        const enabledIds = new Set(await chrome.declarativeNetRequest.getEnabledRulesets());
        const d = await chrome.storage.local.get('pausedHosts');
        const paused = new Set(d.pausedHosts || []);
        sendResponse({
          ...settings,
          enabledIds: [...enabledIds],
          paused: msg.host ? paused.has(msg.host) : false,
          pausedHosts: [...paused],
          tabBlocked: msg.tabId != null ? stats.tabStats[msg.tabId] || 0 : 0,
          todayBlocked: stats.dayCount,
          totalBlocked: stats.total
        });
        break;
      }
      case 'toggleProtection':
        await setProtection(msg.value);
        sendResponse({ ok: true });
        break;
      case 'toggleSetting': {
        await chrome.storage.local.set({ [msg.key]: msg.value });
        sendResponse({ ok: true });
        break;
      }
      case 'togglePause':
        await togglePause(msg.host);
        sendResponse({ ok: true });
        break;
      case 'resetStats':
        statsCache = null;
        await chrome.storage.local.remove('stats');
        sendResponse({ ok: true });
        break;
      default:
        sendResponse({ ok: false, error: 'unknown message' });
    }
  })();
  return true; // async sendResponse
});

// ---------------------------------------------------------------- lifecycle
chrome.runtime.onInstalled.addListener(async () => {
  try {
    chrome.action.setBadgeBackgroundColor({ color: '#b91c1c' });
    if (chrome.runtime.setUninstallURL) {
      chrome.runtime.setUninstallURL('https://github.com/fahrellgiovanny/adblocker#readme');
    }
  } catch (e) {
    /* cosmetic-only */
  }
  await syncPauseRules();
});

initMatchCounter();
