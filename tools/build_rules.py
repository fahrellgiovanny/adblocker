#!/usr/bin/env python3
"""
Open Adblocker — filter list compiler.

Downloads community filter lists and compiles them into:

  extension/rules/*.json              MV3 declarativeNetRequest static rulesets
  extension/css/element-hiding.css    generic cosmetic (element hiding) CSS
  extension/data/cosmetics-keyed.json domain-keyed cosmetic selectors
  extension/data/lists.json           metadata for the options page / service worker
  extension/manifest.json             declarative_net_request.rule_resources section

Python 3.8+, standard library only. Re-run any time to refresh filters:

    python3 tools/build_rules.py            # uses cached downloads (6 h TTL)
    python3 tools/build_rules.py --refresh  # force re-download

Design notes
------------
* Adblock network filters are translated to declarativeNetRequest rules
  (urlFilter keeps the adblock subset syntax: ||, |, ^, *).
* Rules that need features DNR cannot express (regex-heavy patterns, $popup,
  $csp, $removeparam, procedural snippets...) are skipped and counted.
* Element-hiding rules become CSS, not network rules.
* Sources are enabled by default in priority order until the enabled-rule
  budget (MAX_TOTAL_ENABLED) is reached; later sources still ship but start
  disabled (users can enable them in Settings).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
CACHE = ROOT / ".cache" / "lists"

# ------------------------------------------------------------------ limits
CHUNK_SIZE = 30_000          # rules per static-ruleset file (conservative)
MAX_TOTAL_ENABLED = 150_000  # default-on budget across all enabled rulesets
MAX_URLFILTER_LEN = 500
CACHE_TTL_SECONDS = 6 * 3600

PRIORITY_BLOCK = 1
PRIORITY_IMPORTANT = 1_000
PRIORITY_ALLOW = 100_000
PRIORITY_ALLOW_ALL = 100_001

UA = (
    "Mozilla/5.0 (compatible; OpenAdblocker-build/0.1; "
    "+https://github.com/fahrellgiovanny/adblocker)"
)

SOURCES = [
    {
        "key": "youtube",
        "label": "YouTube — curated rules",
        "category": "youtube",
        "kind": "adblock",
        "local": ["curated/youtube-network.txt"],
        "url": None,
        "license": "MIT (this repo)",
        "default": True,
    },
    {
        "key": "easylist",
        "label": "EasyList — ads",
        "category": "ads",
        "kind": "adblock",
        "url": "https://easylist.to/easylist/easylist.txt",
        "license": "CC BY-SA 3.0",
        "default": True,
    },
    {
        "key": "easyprivacy",
        "label": "EasyPrivacy — trackers",
        "category": "privacy",
        "kind": "adblock",
        "url": "https://easylist.to/easylist/easyprivacy.txt",
        "license": "CC BY-SA 3.0",
        "default": True,
    },
    {
        "key": "malware",
        "label": "Malware domains — URLhaus",
        "category": "malware",
        "kind": "hosts",
        "url_candidates": [
            "https://malware-filter.gitlab.io/malware-filter/urlhaus-filter-hosts-online.txt",
            "https://raw.githubusercontent.com/curbengh/urlhaus-filter/master/urlhaus-filter-hosts-online.txt",
            "https://urlhaus.abuse.ch/downloads/hostfile/",  # legacy location
        ],
        "license": "CC0 1.0 (abuse.ch URLhaus data)",
        "default": True,
    },
    {
        "key": "hosts",
        "label": "StevenBlack unified hosts — extra ad/tracker/malware domains",
        "category": "hosts",
        "kind": "hosts",
        "url": "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts",
        "license": "MIT aggregation (see ATTRIBUTION.md)",
        "default": True,
    },
]

CURATED_COSMETICS = "curated/youtube-cosmetics.txt"

# ------------------------------------------------------------------ regexes
DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))*\.[a-z]{2,}$"
)
HOSTS_LINE_RE = re.compile(r"^(?:0\.0\.0\.0|127\.0\.0\.1|::1|::)\s+(\S+)")
OPTION_SAFE_RE = re.compile(r"^[a-z0-9~|=.,_-]*$")
URLFILTER_OK_RE = re.compile(r"^[A-Za-z0-9./?&=%~+_:,;@#!|^*_'\-]*$")
LOCAL_DOMAINS_RE = re.compile(
    r"^(localhost[0-9.]*|.*\.local|.*\.localdomain|.*\.lan|.*\.home|.*\.corp|"
    r".*\.test|.*\.example|.*\.invalid|.*\.localhost|.*\.localdomain|.*\.arpa)$"
)

TYPE_MAP = {
    "script": ["script"],
    "image": ["image"],
    "css": ["stylesheet"],
    "stylesheet": ["stylesheet"],
    "subdocument": ["sub_frame"],
    "frame": ["sub_frame"],
    "iframe": ["sub_frame"],
    "object": ["object"],
    "object-subrequest": ["object"],
    "xmlhttprequest": ["xmlhttprequest"],
    "xhr": ["xmlhttprequest"],
    "doc": ["main_frame"],
    "document": ["main_frame"],
    "media": ["media"],
    "font": ["font"],
    "websocket": ["websocket"],
    "ping": ["ping"],
    "beacon": ["ping"],
    "other": ["other"],
}

# options we cannot faithfully translate -> skip the rule
UNSUPPORTED_OPTS = {
    "popup", "csp", "removeparam", "webrtc", "rewrite", "replace", "redirect",
    "badfilter", "jsonprune", "hls", "mp4", "uritransform", "dnsrewrite",
    "dnstype", "stealth", "app", "elemhide", "ghide", "ctag", "echo",
}

# markers inside element-hiding selectors we cannot translate
COSMETIC_REJECT_SUBSTRINGS = (
    ":style(", "-abp-", ":has-text", ":matches-css", ":matches-path",
    ":remove", ":if(", ":while(", "min-text-length", "watching-",
)
COSMETIC_SELECTOR_RE = re.compile(r"""^[A-Za-z0-9_\-\s#.\[\]=^$*~"'()|,:>+%.!]+$""")

COSMETIC_TOKENS = ["#@?#", "#@#", "#?#", "##"]  # longest-first at same index
# element-hiding lines are compiled to CSS elsewhere — never to network rules
COSMETIC_LINE_RE = re.compile(r"#@?#|#\?#|##")


class Stats:
    def __init__(self):
        self.skip = defaultdict(int)
        self.cosmetic_generic = 0
        self.cosmetic_keyed = 0

    def skip_reason(self, reason):
        self.skip[reason] += 1


# ------------------------------------------------------------------ fetching
def fetch_to_cache(name: str, urls: list, args) -> Path:
    dest = CACHE / f"{name}.txt"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if (
        not args.refresh
        and dest.exists()
        and time.time() - dest.stat().st_mtime < CACHE_TTL_SECONDS
        and dest.stat().st_size > 0
    ):
        return dest
    errors = []
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = resp.read()
            if len(data) < 512:
                raise RuntimeError(f"response too small ({len(data)} bytes)")
            dest.write_bytes(data)
            print(f"  downloaded {name}: {len(data) / 1e6:.1f} MB  <- {url}")
            return dest
        except Exception as e:  # noqa: BLE001 - try the next mirror
            errors.append(f"{url} -> {e}")
    raise RuntimeError("all mirrors failed:\n    " + "\n    ".join(errors))


# ------------------------------------------------------------------ adblock parsing
def parse_options(opts: str):
    """Parse an adblock option string. Returns (types, domain_type, initiator,
    excluded_initiator, important, skip_reason)."""
    types = set()
    third_party = False
    first_party = False
    important = False
    initiator = []
    excluded_initiator = []

    for opt in opts.split(","):
        opt = opt.strip().lower()
        if not opt:
            continue
        if opt.startswith("~"):
            val = opt[1:]
            if val in TYPE_MAP:
                return None, None, None, None, None, f"negated-type:{val}"
            if val == "third-party":
                first_party = True
                continue
            return None, None, None, None, None, f"unknown-option:{opt}"
        if "=" in opt:
            key, value = opt.split("=", 1)
            if key == "domain":
                for d in value.split("|"):
                    d = d.strip().lower()
                    if not d:
                        continue
                    if d.startswith("~"):
                        if DOMAIN_RE.match(d[1:]):
                            excluded_initiator.append(d[1:])
                        else:
                            return None, None, None, None, None, "bad-domain-opt"
                    elif DOMAIN_RE.match(d):
                        initiator.append(d)
                    else:
                        return None, None, None, None, None, "bad-domain-opt"
                continue
            if key == "important":
                important = True
                continue
            return None, None, None, None, None, f"unsupported-opt:{key}"
        if opt in TYPE_MAP:
            types.update(TYPE_MAP[opt])
        elif opt == "third-party":
            third_party = True
        elif opt == "important":
            important = True
        elif opt == "all":
            pass  # matches everything: leave types empty
        elif opt == "match-case":
            pass  # DNR matching is case-insensitive; acceptable superset
        else:
            return None, None, None, None, None, f"unsupported-opt:{opt}"

    if third_party and first_party:
        return None, None, None, None, None, "contradictory-party"
    domain_type = None
    if third_party:
        domain_type = "thirdParty"
    elif first_party:
        domain_type = "firstParty"
    return types, domain_type, initiator, excluded_initiator, important, None


def adblock_line_to_rule(line: str, stats: Stats, plain_domains: set):
    """Translate one network filter line into a DNR rule dict, or None."""
    line = line.strip()
    if not line or line.startswith("!") or line.startswith("[Adblock"):
        return None
    if COSMETIC_LINE_RE.search(line):
        stats.skip_reason("skip:cosmetic-line")
        return None

    exception = line.startswith("@@")
    body = line[2:] if exception else line

    opts = None
    if "$" in body:
        head, tail = body.rsplit("$", 1)
        if OPTION_SAFE_RE.match(tail):
            if tail == "":
                # '$' with no options is an end anchor: .../path$
                body = head + "|"
            else:
                body, opts = head, tail
        elif "csp=" in tail or "removeparam" in tail:
            stats.skip_reason("skip:unsupported-opt:csp")
            return None
        else:
            stats.skip_reason("skip:dollar-in-pattern")
            return None

    types, domain_type, initiator, excluded_initiator, important, why = (
        parse_options(opts) if opts is not None else (set(), None, [], [], False, None)
    )
    if why:
        stats.skip_reason(why)
        return None

    # ---- pattern -> urlFilter
    pattern = body.strip()
    if not pattern:
        pattern = "*"  # options-only filter: matches any URL
    if pattern.endswith("$"):  # stray end anchor not caught above
        pattern = pattern[:-1] + "|"
    if len(pattern) > MAX_URLFILTER_LEN:
        stats.skip_reason("skip:too-long")
        return None
    if not URLFILTER_OK_RE.match(pattern):
        stats.skip_reason("skip:regex-or-unsafe-chars")
        return None

    condition = {"urlFilter": pattern}
    if domain_type:
        condition["domainType"] = domain_type
    if types:
        condition["resourceTypes"] = sorted(types)
    if initiator:
        condition["initiatorDomains"] = sorted(set(initiator))
    if excluded_initiator:
        condition["excludedInitiatorDomains"] = sorted(set(excluded_initiator))

    if exception:
        # $document exceptions allow the whole request chain for that site
        has_document = opts and ("document" in opts.split(",") or "doc" in opts.split(","))
        action_type = "allowAllRequests" if has_document else "allow"
        priority = PRIORITY_ALLOW_ALL if has_document else PRIORITY_ALLOW
    else:
        action_type = "block"
        priority = PRIORITY_IMPORTANT if important else PRIORITY_BLOCK

    if action_type == "allowAllRequests":
        # DNR: allowAllRequests conditions MUST carry resourceTypes,
        # restricted to main_frame + sub_frame.
        condition = {
            k: v
            for k, v in condition.items()
            if k in ("urlFilter", "initiatorDomains", "excludedInitiatorDomains")
        }
        condition["resourceTypes"] = ["main_frame", "sub_frame"]

    rule = {
        "priority": priority,
        "condition": condition,
        "action": {"type": action_type},
    }

    # plain ||domain^ blocks are deduplicated across sources
    if (
        not exception
        and len(condition) == 1
        and pattern.startswith("||")
        and pattern.endswith("^")
    ):
        dom = pattern[2:-1].lower()
        if DOMAIN_RE.match(dom):
            if dom in plain_domains:
                stats.skip_reason("skip:dedupe-domain")
                return None
            plain_domains.add(dom)

    return rule


def hosts_line_to_rule(line: str, stats: Stats, plain_domains: set):
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    m = HOSTS_LINE_RE.match(line)
    if not m:
        stats.skip_reason("hosts:unparsed")
        return None
    dom = m.group(1).strip().lower().rstrip(".")
    if not DOMAIN_RE.match(dom) or LOCAL_DOMAINS_RE.match(dom):
        stats.skip_reason("hosts:bad-domain")
        return None
    if dom in plain_domains:
        stats.skip_reason("skip:dedupe-domain")
        return None
    plain_domains.add(dom)
    return {
        "priority": PRIORITY_BLOCK,
        "condition": {"urlFilter": f"||{dom}^"},
        "action": {"type": "block"},
    }


def _rule_key(rule):
    return json.dumps([rule.get("condition"), rule["action"], rule.get("priority")], sort_keys=True)


def compile_adblock_lines(lines, stats: Stats, plain_domains: set):
    rules = []
    seen = set()
    for line in lines:
        rule = adblock_line_to_rule(line, stats, plain_domains)
        if not rule:
            continue
        key = _rule_key(rule)
        if key in seen:
            stats.skip_reason("skip:identical-rule")
            continue
        seen.add(key)
        rules.append(rule)
    return rules


def compile_hosts_lines(lines, stats: Stats, plain_domains: set):
    rules = []
    seen = set()
    for line in lines:
        rule = hosts_line_to_rule(line, stats, plain_domains)
        if not rule:
            continue
        key = rule["condition"]["urlFilter"]
        if key in seen:
            stats.skip_reason("skip:identical-rule")
            continue
        seen.add(key)
        rules.append(rule)
    return rules


# ------------------------------------------------------------------ cosmetics
def cosmetic_split(line: str):
    """Split an element-hiding line into (domains|None, selector, exception)."""
    if "$#" in line or "@$$#" in line:
        return None  # snippet / adguard script rules
    best_idx, best_tok = None, None
    for tok in COSMETIC_TOKENS:
        idx = line.find(tok)
        if idx == -1:
            continue
        if best_idx is None or idx < best_idx or (idx == best_idx and len(tok) > len(best_tok)):
            best_idx, best_tok = idx, tok
    if best_tok is None:
        return None
    domains_part = line[:best_idx].strip().lower()
    selector = line[best_idx + len(best_tok):].strip()
    exception = best_tok.startswith("#@")
    domains = None
    if domains_part:
        domains = [d for d in domains_part.split(",") if d]
        if any(not DOMAIN_RE.match(d) for d in domains):
            return None
    return domains, selector, exception


def selector_ok(sel: str) -> bool:
    if not sel or len(sel) > 400:
        return False
    if any(sub in sel.lower() for sub in COSMETIC_REJECT_SUBSTRINGS):
        return False
    if "\\" in sel or ";" in sel or "{" in sel or "}" in sel or "`" in sel:
        return False
    return bool(COSMETIC_SELECTOR_RE.match(sel))


def parse_cosmetic_lines(lines, generic, generic_allow, keyed, stats: Stats):
    for line in lines:
        split = cosmetic_split(line)
        if split is None:
            continue
        domains, selector, exception = split
        if not selector_ok(selector):
            stats.skip_reason("cosmetic:bad-selector")
            continue
        if domains is None:
            if exception:
                generic_allow.add(selector)
                generic.discard(selector)
            else:
                generic.add(selector)
                stats.cosmetic_generic += 1
        else:
            for dom in domains:
                bucket = keyed.setdefault(dom, set())
                if exception:
                    bucket.discard(selector)
                else:
                    bucket.add(selector)
                    stats.cosmetic_keyed += 1


# ------------------------------------------------------------------ output
def write_rulesets(key: str, rules, manifest_enabled: bool):
    """Write chunked ruleset files; return (ruleset_ids, enabled, chunk_paths)."""
    ids, paths = [], []
    n_chunks = max(1, (len(rules) + CHUNK_SIZE - 1) // CHUNK_SIZE)
    for i in range(n_chunks):
        chunk = rules[i * CHUNK_SIZE:(i + 1) * CHUNK_SIZE]
        for j, rule in enumerate(chunk, start=1):
            rule["id"] = j
        ruleset_id = key if n_chunks == 1 else f"{key}_{i + 1}"
        path = EXT / "rules" / f"{ruleset_id}.json"
        path.write_text(json.dumps(chunk, separators=(",", ":")))
        ids.append(ruleset_id)
        paths.append(path)
    return ids, n_chunks


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--refresh", action="store_true", help="re-download lists")
    parser.add_argument("--max-total", type=int, default=MAX_TOTAL_ENABLED,
                        help="max rules enabled by default across sources")
    args = parser.parse_args()

    stats = Stats()
    plain_domains = set()
    generic, generic_allow = set(), set()
    keyed = defaultdict(set)

    compiled = {}  # key -> list[rule]
    available = []

    for src in SOURCES:
        key = src["key"]
        print(f"processing {key} ...")
        try:
            if src.get("local"):
                lines = []
                for rel in src["local"]:
                    lines.extend((ROOT / "tools" / rel).read_text().splitlines())
            else:
                urls = [src["url"]] if src.get("url") else src["url_candidates"]
                try:
                    path = fetch_to_cache(key, urls, args)
                    lines = path.read_text(errors="replace").splitlines()
                except RuntimeError as e:
                    print(f"  WARNING: {key} unavailable, skipping:\n    {e}")
                    continue
            if src["kind"] == "adblock":
                compiled[key] = compile_adblock_lines(lines, stats, plain_domains)
                parse_cosmetic_lines(lines, generic, generic_allow, keyed, stats)
            else:
                compiled[key] = compile_hosts_lines(lines, stats, plain_domains)
            available.append(src)
        except Exception as e:  # noqa: BLE001
            print(f"  WARNING: {key} failed: {e}")
            continue

    # curated cosmetic rules (keyed, YouTube-focused)
    curated_cos = ROOT / "tools" / CURATED_COSMETICS
    if curated_cos.exists():
        parse_cosmetic_lines(
            curated_cos.read_text().splitlines(), generic, generic_allow, keyed, stats
        )

    # ---- budget: enable sources in priority order up to --max-total
    total_enabled = 0
    lists_meta = []
    rule_resources = []
    global_seen = set()

    for src in available:
        key = src["key"]
        rules = compiled[key]
        if not rules:
            continue
        # cross-source dedupe: earlier (higher-priority) sources win
        deduped = []
        for rule in rules:
            k = _rule_key(rule)
            if k in global_seen:
                continue
            global_seen.add(k)
            deduped.append(rule)
        compiled[key] = rules = deduped
        enabled = src["default"] and (total_enabled + len(rules) <= args.max_total)
        if src["default"] and not enabled:
            print(
                f"  NOTE: {key} ships but starts disabled "
                f"(+{len(rules)} rules would exceed the {args.max_total:,} "
                f"default-on budget; enable it in Settings)"
            )
        ids, _chunks = write_rulesets(key, rules, enabled)
        if enabled:
            total_enabled += len(rules)
        for rs_id in ids:
            rule_resources.append(
                {
                    "id": rs_id,
                    "enabled": bool(enabled),
                    "path": f"rules/{rs_id}.json",
                }
            )
        lists_meta.append(
            {
                "id": key,
                "label": src["label"],
                "category": src["category"],
                "license": src["license"],
                "source": src.get("url") or (src.get("url_candidates") or ["curated"])[0],
                "rules": len(rules),
                "rulesetIds": ids,
                "default": bool(enabled),
            }
        )

    # ---- write outputs
    (EXT / "css").mkdir(parents=True, exist_ok=True)
    css_lines = sorted(f"{s}{{display:none!important}}" for s in generic)
    css_body = "\n".join(css_lines) or "/* no generic element-hiding rules */"
    (EXT / "css" / "element-hiding.css").write_text(
        "// Generated by tools/build_rules.py — do not edit.\n" + css_body + "\n"
    )

    (EXT / "data").mkdir(parents=True, exist_ok=True)
    keyed_out = {dom: sorted(sels) for dom, sels in sorted(keyed.items()) if sels}
    (EXT / "data" / "cosmetics-keyed.json").write_text(json.dumps(keyed_out, separators=(",", ":")))
    (EXT / "data" / "lists.json").write_text(json.dumps(lists_meta, indent=2) + "\n")

    manifest_path = EXT / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["declarative_net_request"]["rule_resources"] = rule_resources
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")

    # ---- summary
    print("\n===== build summary =====")
    for meta in lists_meta:
        state = "on " if meta["default"] else "off"
        print(f"  [{state}] {meta['id']:<12} {meta['rules']:>7,} rules  ({len(meta['rulesetIds'])} file(s))")
    total = sum(m["rules"] for m in lists_meta)
    print(f"  total: {total:,} network rules "
          f"({total_enabled:,} enabled by default, budget {args.max_total:,})")
    print(f"  generic element-hiding selectors: {len(generic):,}")
    print(f"  domain-keyed selectors:           {sum(len(v) for v in keyed_out.values()):,} "
          f"across {len(keyed_out):,} domains")
    if stats.skip:
        print("  skipped (top reasons):")
        for reason, n in sorted(stats.skip.items(), key=lambda kv: -kv[1])[:8]:
            print(f"    {reason:<34} {n:,}")
    print("\nnext: python3 tools/validate.py  (then load extension/ in Chrome)")

    if total == 0:
        print("FATAL: no rules were compiled — check network access", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
