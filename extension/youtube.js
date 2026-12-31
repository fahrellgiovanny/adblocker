// Open Adblocker — YouTube helper ("boost" mode).
// Network rules strip YouTube's ad-telemetry endpoints and hide ad slots;
// this script handles the in-player ad breaks that are served from the same
// infrastructure as the video itself: it auto-clicks Skip and fast-forwards
// ad pods. Ad blocking on YouTube is cat-and-mouse — if one trick stops
// working, report it and the curated rules get updated.

(async () => {
  try {
    const d = await chrome.storage.local.get('youtubeBoost');
    if (d.youtubeBoost === false) return;

    const PLAYER = '#movie_player, #shorts-player';
    const VIDEO = '#movie_player video, #shorts-player video';
    const SKIP_BUTTONS = [
      'button.ytp-ad-skip-button',
      'button.ytp-ad-skip-button-modern',
      '.ytp-skip-ad-button',
      '.ytp-ad-skip-button-slot button',
      'button.ytp-ad-overlay-close-button'
    ].join(',');

    let mutedByUs = false;

    function adShowing() {
      const p = document.querySelector(PLAYER);
      return !!p && (p.classList.contains('ad-showing') || p.classList.contains('ad-interrupting'));
    }

    function tick() {
      try {
        if (adShowing()) {
          document.querySelectorAll(SKIP_BUTTONS).forEach((b) => {
            try {
              b.click();
            } catch (e) {
              /* ignore */
            }
          });
          const v = document.querySelector(VIDEO);
          if (v && v.duration > 0 && v.currentTime < v.duration - 0.05) {
            try {
              v.currentTime = v.duration;
            } catch (e) {
              /* ignore */
            }
          }
          if (v && !v.muted) {
            v.muted = true;
            mutedByUs = true;
          }
        } else if (mutedByUs) {
          const v = document.querySelector(VIDEO);
          if (v) v.muted = false;
          mutedByUs = false;
        }
      } catch (e) {
        /* never break playback */
      }
    }

    setInterval(tick, 500);
    new MutationObserver(tick).observe(document.documentElement, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ['class']
    });
  } catch (e) {
    /* ignore */
  }
})();
