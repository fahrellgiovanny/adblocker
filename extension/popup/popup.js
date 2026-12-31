// Open Adblocker — popup

const $ = (id) => document.getElementById(id);

function fmt(n) {
  return typeof n === 'number' ? n.toLocaleString() : '–';
}

async function render() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const url = tab && tab.url ? tab.url : '';
  const isHttp = /^https?:/i.test(url);
  const host = isHttp ? new URL(url).hostname : null;

  const state = await chrome.runtime.sendMessage({
    type: 'getState',
    host,
    tabId: tab ? tab.id : null
  });

  $('protection').checked = state.protection;
  $('tabBlocked').textContent = fmt(state.tabBlocked);
  $('todayBlocked').textContent = fmt(state.todayBlocked);
  $('totalBlocked').textContent = fmt(state.totalBlocked);
  $('version').textContent = 'v' + chrome.runtime.getManifest().version;
  $('repoLink').href = chrome.runtime.getManifest().homepage_url;

  const card = $('siteCard');
  if (host) {
    card.hidden = false;
    $('siteHost').textContent = host;
    $('siteDot').classList.toggle('paused', state.paused);
    $('pauseBtn').textContent = state.paused ? 'Resume blocking' : 'Pause on this site';
  } else {
    card.hidden = true;
  }
}

document.addEventListener('DOMContentLoaded', () => {
  render().catch(console.error);

  $('protection').addEventListener('change', async (e) => {
    await chrome.runtime.sendMessage({ type: 'toggleProtection', value: e.target.checked });
    render().catch(console.error);
  });

  $('pauseBtn').addEventListener('click', async () => {
    const host = $('siteHost').textContent;
    await chrome.runtime.sendMessage({ type: 'togglePause', host });
    render().catch(console.error);
  });

  $('optionsBtn').addEventListener('click', () => chrome.runtime.openOptionsPage());
});
