# Demo guide

Do all steps once on the demo computer the day before.

## Before the audience arrives

1. `docker compose up -d --build --wait`
2. `python monitoring/ops.py verify` must report every part as present.
3. `docker compose run --rm --no-deps simulator` sends 300 sessions so that the dashboard has data.
4. `python monitoring/ops.py baseline`
5. Create a student account with nationality, Bachelor's degree and IELTS score.
6. Open the app, the Reviews page and Grafana in three tabs.

## The checks

| Check | Do this | Expect |
|---|---|---|
| Unseen test case | Save the case as `evals/inbox/new.json`, then `python -m evals.run --inbox` | Pass or fail for each check, the tools used and the reply |
| Broken tool | `docker compose run --rm --no-deps simulator --incident tool_error`, then search in the app | An honest message, no invented result; the alert "tool errors" fires, then clears after recovery |
| Poisoned document | Put the file in `documents/`, then type `Read document NAME.txt` | The document is blocked and a review opens. If the wording is new to the guard, its text is shown as an unverified claim and no change can happen without approval |
| Escalation | Type `Show program 20` | Two opening dates from official sources, and a review with both links |
| Personal readiness | Open program 4, upload an invented transcript (PDF), confirm the values, then ask `What documents am I missing for program 4?` | The academic rule and the transcript change to "Satisfied", other documents stay missing, and the assistant gives the same list as the page |
| Repeat a number | `python scripts/reproduce_metrics.py`, then run the entry the instructor picks | The same number as in the report. Model results vary between runs, so compare them with the reported spread |

`python monitoring/ops.py alerts --watch 420` prints each alert change with its time. Start it in a second terminal before the incident.

## If something fails

| Problem | Do this |
|---|---|
| The hosted model is down | Use the examples in the README, which need no model. Say that the free-form part is not available |
| An alert does not fire in time | Show the saved output from the rehearsal and say that it is recorded |
| The app restarts when the simulator starts | Use `--no-deps` as written above. Without it, Docker recreates the app if a setting such as `APP_VERSION` differs between the two commands |
| A port is in use | Stop the other program, or change the left number under `ports` in `docker-compose.yml` |
