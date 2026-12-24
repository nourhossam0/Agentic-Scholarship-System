# Live monitoring evidence

Docker stack at commit `e95d0aa`, evening of 24 December 2026 (all times UTC). Synthetic users only. No language model requests were used, so these files say nothing about model quality.

| Check | Result | File |
|---|---|---|
| 300 sessions, 60 with an injected fault | 300 handled as expected | `20261224T211101Z-normal.json` |
| Tool error alert | Fired 21:45:29, cleared 21:49:08 | `alerts-20261224T220650Z.json` |
| Slow answer alert | Fired 21:50:47, cleared 21:53:36 | same file |
| Language model unavailable alert | Fired 21:55:04, cleared 21:58:55 | same file |
| Request drift alert | Fired 22:01:11, cleared 22:10:53 | same file, cleared in `alerts-20261224T221700Z.json` |
| Drift score, shifted traffic (150 sessions) | PSI 1.1227, "large shift" | `drift-20261224T220048Z.json` |
| Drift score, normal traffic (200 sessions) | PSI 0.0274, "stable" | `drift-20261224T220356Z.json` |

Repeat with `python monitoring/ops.py verify`, `alerts --watch 300`, `baseline` and `drift`.
