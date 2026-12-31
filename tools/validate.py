#!/usr/bin/env python3
"""
Open Adblocker — build validator.

Checks the generated extension against declarativeNetRequest constraints and
internal consistency. Exits non-zero on failure.

    python3 tools/validate.py            # validate the build
    python3 tools/validate.py --selftest # run converter unit tests only
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
sys.path.insert(0, str(ROOT / "tools"))

VALID_TYPES = {
    "main_frame", "sub_frame", "stylesheet", "script", "image", "font",
    "object", "xmlhttprequest", "ping", "csp_report", "media", "websocket",
    "webtransport", "webbundle", "other",
}
VALID_CONDITION_KEYS = {
    "urlFilter", "regexFilter", "initiatorDomains", "excludedInitiatorDomains",
    "domainType", "resourceTypes", "excludedResourceTypes", "requestDomains",
    "excludedRequestDomains", "tabIds", "excludedTabIds", "domains",
    "excludedDomains", "responseHeaders", "requestHeaders", "urlFilterCaseSensitive",
}
VALID_ACTIONS = {"block", "allow", "allowAllRequests", "redirect", "modifyHeaders", "upgradeScheme"}
CHUNK_LIMIT = 30_000
ENABLED_RULESETS_LIMIT = 50
MAX_TOTAL_ENABLED = 200_000

ERRORS: list[str] = []
WARNINGS: list[str] = []


def err(msg):
    ERRORS.append(msg)


def warn(msg):
    WARNINGS.append(msg)


def validate_manifest():
    manifest = json.loads((EXT / "manifest.json").read_text())
    if manifest.get("manifest_version") != 3:
        err("manifest_version must be 3")
    resources = manifest.get("declarative_net_request", {}).get("rule_resources", [])
    if not resources:
        err("no rule_resources — run tools/build_rules.py first")
    enabled = [r for r in resources if r.get("enabled")]
    if len(enabled) > ENABLED_RULESETS_LIMIT:
        err(f"{len(enabled)} enabled rulesets > limit {ENABLED_RULESETS_LIMIT}")
    for r in resources:
        path = EXT / r["path"]
        if not path.exists():
            err(f"missing ruleset file {r['path']}")
    for rel in [
        "sw.js", "cosmetics.js", "youtube.js",
        "css/element-hiding.css", "data/cosmetics-keyed.json", "data/lists.json",
        "popup/popup.html", "popup/popup.js", "popup/popup.css",
        "options/options.html", "options/options.js", "options/options.css",
    ]:
        if not (EXT / rel).exists():
            err(f"missing extension file {rel}")
    for size in (16, 32, 48, 128):
        if not (EXT / f"icons/icon{size}.png").exists():
            err(f"missing icon icons/icon{size}.png")
    return resources


def validate_rulesets(resources):
    total_rules = 0
    total_enabled_rules = 0
    seen_rules = set()
    for r in resources:
        path = EXT / r["path"]
        if not path.exists():
            continue
        rules = json.loads(path.read_text())
        if len(rules) > CHUNK_LIMIT:
            err(f"{r['path']}: {len(rules)} rules exceeds per-file limit {CHUNK_LIMIT}")
        total_rules += len(rules)
        if r.get("enabled"):
            total_enabled_rules += len(rules)
        # rule ids must be unique within each ruleset file, not globally
        file_ids = set()
        for rule in rules:
            rid = rule.get("id")
            if not isinstance(rid, int) or rid < 1:
                err(f"{r['path']}: bad id {rid!r}")
            elif rid in file_ids:
                err(f"{r['path']}: duplicate rule id {rid}")
            file_ids.add(rid)

            extra = set(rule) - {"id", "priority", "condition", "action"}
            if extra:
                err(f"{r['path']}#{rid}: unexpected keys {extra}")

            cond = rule.get("condition", {})
            bad_keys = set(cond) - VALID_CONDITION_KEYS
            if bad_keys:
                err(f"{r['path']}#{rid}: unknown condition keys {bad_keys}")
            if "urlFilter" in cond:
                uf = cond["urlFilter"]
                if not isinstance(uf, str) or not uf:
                    err(f"{r['path']}#{rid}: empty urlFilter")
                elif len(uf) > 500:
                    err(f"{r['path']}#{rid}: urlFilter too long")
            has_url = isinstance(cond.get("urlFilter"), str) and bool(cond["urlFilter"])
            has_regex = isinstance(cond.get("regexFilter"), str) and bool(cond["regexFilter"])
            if not has_url and not has_regex:
                allow_ok = (
                    rule.get("action", {}).get("type") == "allow"
                    and cond.get("initiatorDomains")
                )
                if not allow_ok:
                    err(f"{r['path']}#{rid}: no urlFilter/regexFilter in condition")
            if "resourceTypes" in cond:
                bad = set(cond["resourceTypes"]) - VALID_TYPES
                if bad:
                    err(f"{r['path']}#{rid}: bad resourceTypes {bad}")
            if "domainType" in cond and cond["domainType"] not in ("firstParty", "thirdParty"):
                err(f"{r['path']}#{rid}: bad domainType")
            for key in ("initiatorDomains", "excludedInitiatorDomains"):
                if key in cond and not cond[key]:
                    err(f"{r['path']}#{rid}: empty {key}")

            action = rule.get("action", {})
            if action.get("type") not in VALID_ACTIONS:
                err(f"{r['path']}#{rid}: bad action type {action.get('type')!r}")
            if action.get("type") == "allowAllRequests":
                rts = cond.get("resourceTypes")
                if not rts:
                    err(f"{r['path']}#{rid}: allowAllRequests must specify resourceTypes")
                elif not set(rts) <= {"main_frame", "sub_frame"}:
                    err(f"{r['path']}#{rid}: allowAllRequests resourceTypes must be "
                        f"main_frame/sub_frame, got {rts}")
            prio = rule.get("priority", 1)
            if not isinstance(prio, int) or prio < 1:
                err(f"{r['path']}#{rid}: bad priority {prio!r}")

            key = json.dumps([cond, action, prio], sort_keys=True)
            if key in seen_rules:
                warn(f"{r['path']}#{rid}: exact duplicate rule")
            seen_rules.add(key)

    if total_enabled_rules > MAX_TOTAL_ENABLED:
        err(f"{total_enabled_rules:,} enabled rules exceeds safety budget {MAX_TOTAL_ENABLED:,}")
    return total_rules, total_enabled_rules


def validate_cosmetics():
    css = (EXT / "css" / "element-hiding.css").read_text()
    body = "\n".join(
        ln for ln in css.splitlines() if not ln.startswith("//")
    )
    if body.count("{") != body.count("}"):
        err("element-hiding.css: unbalanced braces")
    keyed = json.loads((EXT / "data" / "cosmetics-keyed.json").read_text())
    sel_re = re.compile(r"""^[A-Za-z0-9_\-\s#.\[\]=^$*~"'()|,:>+%.!]+$""")
    for domain, sels in keyed.items():
        if not re.match(r"^[a-z0-9.-]+$", domain):
            err(f"cosmetics-keyed.json: suspicious domain key {domain!r}")
        for sel in sels:
            if not sel_re.match(sel):
                err(f"cosmetics-keyed.json: invalid selector for {domain}: {sel[:60]!r}")
    return len(keyed)


def selftest():
    """Unit-test the converters in build_rules.py."""
    import build_rules as br  # noqa: E402

    stats = br.Stats()
    plain = set()

    def one(line):
        return br.adblock_line_to_rule(line, stats, plain)

    r = one("||ads.example.com^")
    assert r and r["action"]["type"] == "block" and r["condition"]["urlFilter"] == "||ads.example.com^", r

    r = one("@@||good.example.com^$script")
    assert r and r["action"]["type"] == "allow" and r["condition"]["resourceTypes"] == ["script"], r

    r = one("@@||safe.example.com^$document")
    assert r and r["action"]["type"] == "allowAllRequests", r

    r = one("ad.example.net/foo^$domain=foo.com|~bar.com,third-party,script")
    assert r, r
    assert r["condition"]["initiatorDomains"] == ["foo.com"], r
    assert r["condition"]["excludedInitiatorDomains"] == ["bar.com"], r
    assert r["condition"]["domainType"] == "thirdParty", r
    assert r["condition"]["resourceTypes"] == ["script"], r

    r = one("|https://ads.example/sp$")
    assert r and r["condition"]["urlFilter"] == "|https://ads.example/sp|", r

    r = one("||x.com^$removeparam=ref")
    assert r is None, r

    r = one("||x.com^$popup")
    assert r is None, r

    r = one("||x.com^$important")
    assert r and r["priority"] == br.PRIORITY_IMPORTANT, r

    # dedupe: same plain domain from two sources
    plain2 = set()
    r1 = br.adblock_line_to_rule("||dup.example.com^", br.Stats(), plain2)
    r2 = br.adblock_line_to_rule("||dup.example.com^", br.Stats(), plain2)
    assert r1 and r2 is None

    hosts = br.Stats()
    plain3 = set()
    r = br.hosts_line_to_rule("0.0.0.0 malwaretest.com", hosts, plain3)
    assert r and r["condition"]["urlFilter"] == "||malwaretest.com^", r
    assert br.hosts_line_to_rule("127.0.0.1 localhost", hosts, plain3) is None
    assert br.hosts_line_to_rule("# comment", hosts, plain3) is None

    gen, gen_allow, keyed = set(), set(), {}
    br.parse_cosmetic_lines(
        ["##.banner-ad", "example.com##.ad", "example.com#@#.ad", "bad$#snippet(x)"],
        gen, gen_allow, keyed, br.Stats(),
    )
    assert ".banner-ad" in gen
    assert "example.com" in keyed and ".ad" not in keyed.get("example.com", set()), keyed

    # :has() selectors survive (Chromium supports :has in CSS)
    br.parse_cosmetic_lines(["yt.com##item:has(.ad)"], set(), set(), keyed2 := {}, br.Stats())
    assert "item:has(.ad)" in keyed2.get("yt.com", set()), keyed2

    print("selftest: ALL PASS")


def main():
    if "--selftest" in sys.argv:
        selftest()
        return 0
    if not (EXT / "manifest.json").exists():
        print("FATAL: extension/manifest.json missing", file=sys.stderr)
        return 1

    resources = validate_manifest()
    total, enabled_total = validate_rulesets(resources)
    keyed_domains = validate_cosmetics()

    print("===== validate =====")
    print(f"  network rules:        {total:>9,}")
    print(f"  enabled by default:   {enabled_total:>9,}")
    print(f"  keyed cosmetic domains: {keyed_domains:>7,}")
    for w in WARNINGS:
        print(f"  WARN: {w}")
    for e in ERRORS:
        print(f"  FAIL: {e}")
    if ERRORS:
        print(f"validate: FAIL ({len(ERRORS)} errors, {len(WARNINGS)} warnings)")
        return 1
    print(f"validate: PASS ({len(WARNINGS)} warnings)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
