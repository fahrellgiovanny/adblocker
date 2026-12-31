# Open Adblocker 🛡

A free, open-source ad blocker for Chromium browsers (Chrome, Edge, Brave,
Opera, Vivaldi). Blocks ads, trackers and known malware domains, with
minimal permissions and no telemetry about you.

- **200,000+ network rules** compiled from EasyList, EasyPrivacy, URLhaus and
  StevenBlack hosts, plus curated YouTube rules
- **Cosmetic filtering**: hides leftover ad placeholders (13k+ generic
  selectors, 15k+ domain-specific ones)
- **Malware domain blocking** (URLhaus feeds)
- **Per-site pause**, per-tab counters, per-list toggles
- **Zero dependencies**: plain JS + Python 3 stdlib build tooling

```
┌────────────────────────────────────────────────────────────┐
│  manifest.json        MV3, minimal permissions, no hosts   │
│  sw.js                service worker: stats, pause, badge  │
│  rules/*.json         declarativeNetRequest static rules   │
│  cosmetics.js         domain-keyed element hiding          │
│  youtube.js           auto-skip ad breaks on YouTube       │
│  tools/build_rules.py compile filter lists → DNR rules    │
└────────────────────────────────────────────────────────────┘
```

## Install (works in every Chromium browser)

Chrome only allows one-click installs from the Web Store. Installing from
GitHub takes one extra step, once:

1. Download this repository (`Code ▾ → Download ZIP`) and unzip it.
2. Open `chrome://extensions` (Edge: `edge://extensions`, Brave: `brave://extensions`).
3. Turn on **Developer mode** (toggle, top-right).
4. Click **Load unpacked** and select the `extension/` folder
   (the folder containing `manifest.json`).
5. Done. Pin the shield icon to the toolbar.

> Why "Load unpacked" and not a `.crx` file? Chrome blocks third-party CRX
> installs outside the Web Store (policy `CRX_REQUIRED_PROOF_MISSING`).
> Developer-mode unpacked installs are the standard open-source path.

### Verify it works

Serve the bundled test page and open it in the browser:

```bash
python3 -m http.server 8123 --directory test
# then open http://localhost:8123/
```

Every row should read **BLOCKED ✓**, and the extension badge should start
counting. Then browse youtube.com: feed ad slots disappear and in-player ad
breaks auto-skip.

## Updating the filter lists

Rules are pre-generated, but lists change daily. Refresh and rebuild with:

```bash
python3 tools/build_rules.py --refresh   # downloads + compiles
python3 tools/validate.py                # sanity-check the output
```

Then click the ↻ reload button on the extension's card in `chrome://extensions`.

## Permissions: full transparency

| Permission | Why |
|---|---|
| `declarativeNetRequest` | The blocking engine itself. Blocks network requests by rule; it never reads page content. |
| `declarativeNetRequestFeedback` | Matched-request counters (badge + popup stats). Only active on unpacked installs, which is exactly how this repo installs. |
| `storage` | Your settings and the blocked-counter, stored locally. |
| `activeTab` | Shows the current site in the popup so you can pause blocking for it. |
| `webNavigation` | Resets the per-tab counter when you navigate. |

No `host_permissions`, no `tabs`, no `history`, no remote code.

## Limitations (read before filing issues)

- **Manifest V3** caps what any adblocker can do: rules are pre-compiled, so
  this is closest in spirit to uBlock Origin Lite. Complex dynamic filters
  (scriptlets, `$csp`, `$popup`) are not supported; they're counted and
  skipped at build time.
- **YouTube is cat-and-mouse.** If an ad slips through: rebuild lists
  (`--refresh`), then open an issue with the video URL.
- ~3.6k regex-heavy EasyList filters need `regexFilter` and are skipped
  (they would consume Chrome's limited regex budget).

## Filter list licenses

This project compiles community lists; see [ATTRIBUTION.md](ATTRIBUTION.md).
Rules derived from EasyList/EasyPrivacy are CC BY-SA 3.0; code is MIT.

## Repository layout

```
extension/     load this folder in your browser
  rules/       generated DNR rulesets (commit them; users don't need Python)
  css/, data/  generated cosmetic rules + metadata
tools/         build_rules.py, validate.py, make_icons.py, curated/
test/          post-install blocking test page
```

## Contributing

Issues with concrete reproduction steps (site + what leaked) are gold.
PRs for the compiler (`tools/build_rules.py`) should include
`python3 tools/validate.py --selftest` coverage for new filter syntax.

## License

MIT for the code. Filter data keeps its upstream licenses: attribution
required, share-alike applies to EasyList/EasyPrivacy-derived rules.
