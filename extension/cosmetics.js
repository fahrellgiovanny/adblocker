// Open Adblocker — domain-keyed cosmetic filtering.
// Generic element hiding ships as a stylesheet via the manifest; this script
// injects selectors that only apply to specific domains.

(async () => {
  try {
    const d = await chrome.storage.local.get('cosmetics');
    if (d.cosmetics === false) return;

    const res = await fetch(chrome.runtime.getURL('data/cosmetics-keyed.json'));
    if (!res.ok) return;
    const map = await res.json();

    const host = location.hostname;
    const selectors = new Set();
    for (const [domain, sels] of Object.entries(map)) {
      if (host === domain || host.endsWith('.' + domain)) {
        for (const s of sels) selectors.add(s);
      }
    }
    if (selectors.size === 0) return;

    const style = document.createElement('style');
    style.setAttribute('data-open-adblocker', 'cosmetic');
    style.textContent = [...selectors]
      .map((s) => `${s}{display:none!important}`)
      .join('\n');
    (document.head || document.documentElement).appendChild(style);
  } catch (e) {
    /* never break the page */
  }
})();
