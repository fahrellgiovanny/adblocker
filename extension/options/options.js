// Open Adblocker — options page

const $ = (id) => document.getElementById(id);

async function loadSettings() {
  const d = await chrome.storage.local.get(['protection', 'cosmetics', 'youtubeBoost']);
  $('protection').checked = d.protection !== false;
  $('cosmetics').checked = d.cosmetics !== false;
  $('youtubeBoost').checked = d.youtubeBoost !== false;
}

async function renderLists() {
  const res = await fetch(chrome.runtime.getURL('data/lists.json'));
  const lists = await res.json();
  const enabledIds = new Set(await chrome.declarativeNetRequest.getEnabledRulesets());
  const protectionOn = $('protection').checked;

  const hint = $('listsHint');
  hint.textContent = protectionOn
    ? 'Each list can be toggled independently. Counts are rules currently compiled into this build.'
    : 'Protection is paused — list switches are applied when you resume protection.';

  const box = $('lists');
  box.innerHTML = '';
  for (const l of lists) {
    const row = document.createElement('div');
    row.className = 'list-row';

    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = l.rulesetIds.some((id) => enabledIds.has(id));
    cb.disabled = !protectionOn;
    cb.addEventListener('change', async () => {
      const update = cb.checked
        ? { enableRulesetIds: l.rulesetIds }
        : { disableRulesetIds: l.rulesetIds };
      try {
        await chrome.declarativeNetRequest.updateEnabledRulesets(update);
      } catch (e) {
        cb.checked = !cb.checked;
        alert(String(e));
      }
    });

    const meta = document.createElement('div');
    meta.className = 'list-meta';
    const name = document.createElement('div');
    name.className = 'list-name';
    name.textContent = l.label;
    const sub = document.createElement('div');
    sub.className = 'list-sub';
    sub.textContent = `${l.rules.toLocaleString()} rules · ${l.license} · ${l.source}`;
    meta.append(name, sub);

    row.append(cb, meta);
    box.appendChild(row);
  }
}

document.addEventListener('DOMContentLoaded', async () => {
  await loadSettings();
  await renderLists();

  $('protection').addEventListener('change', async (e) => {
    await chrome.runtime.sendMessage({ type: 'toggleProtection', value: e.target.checked });
    renderLists().catch(console.error);
  });

  for (const key of ['cosmetics', 'youtubeBoost']) {
    $(key).addEventListener('change', async (e) => {
      await chrome.runtime.sendMessage({ type: 'toggleSetting', key, value: e.target.checked });
    });
  }

  $('resetStats').addEventListener('click', async () => {
    await chrome.runtime.sendMessage({ type: 'resetStats' });
    $('resetStats').textContent = 'Reset ✓';
    setTimeout(() => ($('resetStats').textContent = 'Reset counter'), 1200);
  });

  $('repoLink').href = chrome.runtime.getManifest().homepage_url;
});
