# Live monitoring evidence, new version

Docker stack at commit `13417e8`, 25 December 2026 (all times UTC). Synthetic users only, no language model requests. Alert times come from Grafana's own history: `python monitoring/ops.py history --minutes 60`.

| Check | Result | File |
|---|---|---|
| 300 sessions, 60 with an injected fault | 299 handled as expected. In one session the connection closed before an answer | `20261225T001805Z-normal.json` |
| Same 300 sessions after a change in the simulator | 300 handled as expected | `20261225T004332Z-normal.json` |
| Tool error alert | Fired 00:21:40, cleared 00:25:10 | `alerts-20261225T005514Z.json` |
| Slow answer alert | Fired 00:27:00, cleared 00:30:00 | same file |
| Language model unavailable alert | Fired 00:31:30, cleared 00:35:30 | same file |
| Request drift alert | Fired 00:37:40. Stopped at 00:47:20, because the old score had expired; it stayed off after two new "stable" scores | same file |
| Drift score, shifted traffic (150 sessions) | PSI 1.5469, "large shift" | `drift-20261225T003713Z.json` |
| Drift score, normal traffic (300 sessions) | PSI 0.0019 and 0.0028, "stable" | `drift-20261225T004839Z.json`, `drift-20261225T005412Z.json` |

The lost connection happened once in 300 and once in 200 sessions. The likely cause is that the simulator reused an idle connection while the server was closing it. It now drops idle connections earlier, and the repeat had no loss. One repeat does not prove the cause.

The model and tool alerts also fire for a short time during normal simulated traffic, because one session in five has an injected fault.
