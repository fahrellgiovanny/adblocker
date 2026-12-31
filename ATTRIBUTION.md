# Filter list attribution

Open Adblocker compiles rules from these community projects. This file, the
`data/lists.json` metadata and the Settings page credit them at runtime too.

| List | Used for | License | Source |
|---|---|---|---|
| **EasyList** | Ad network blocking (59k+ rules) | CC BY-SA 3.0 | https://easylist.to/easylist/easylist.txt |
| **EasyPrivacy** | Tracker/analytics blocking (57k+ rules) | CC BY-SA 3.0 | https://easylist.to/easylist/easyprivacy.txt |
| **URLhaus** (via malware-filter mirror) | Malware domain blocking | CC0 1.0 (abuse.ch data) | https://urlhaus.abuse.ch / https://malware-filter.gitlab.io/malware-filter/ |
| **StevenBlack/hosts** | Extra ad/tracker/malware domains (off by default) | MIT (aggregation; constituent lists keep their own terms, see that repo's `licences/` folder) | https://github.com/StevenBlack/hosts |
| **Open Adblocker curated** | YouTube endpoints + cosmetics | MIT (this repo) | `tools/curated/` |

## License interaction

- The **code** in this repository is MIT (see `LICENSE`).
- The **generated rules** under `extension/rules/` derived from
  EasyList/EasyPrivacy are derivative works of CC BY-SA 3.0 data and carry
  those terms (attribution + share-alike). Redistributing this repo keeps
  everyone compliant.
- StevenBlack/hosts aggregates many lists (AdAway, Peter Lowe's, Disconnect,
  and more); some constituents carry non-commercial clauses for specific
  uses. If you reuse the `hosts` ruleset commercially, review the licenses in
  the upstream repository's `licences/` directory first.
- URLhaus data by abuse.ch is released under CC0 1.0.

Thank you to the thousands of maintainers who keep these lists current.
