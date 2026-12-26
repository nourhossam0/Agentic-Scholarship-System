# Demo guide

Do all steps once on the demo computer the day before.

## Before the audience arrives

1. `docker compose up -d --build --wait`
2. `python monitoring/ops.py verify` must report every part as present.
3. `docker compose run --rm --no-deps simulator` sends 300 sessions so that the dashboard has data.
4. `python monitoring/ops.py baseline`
5. Create a student account with nationality, Bachelor's degree and IELTS score.
6. Open the app, the Reviews page and Grafana in three tabs.
7. Let unseen test cases use the 25% of the free limit that we keep for the demo. In PowerShell, in the project folder:

   ```powershell
   $env:LLM_RESERVE_SHARE="0"; docker compose up -d --no-deps --no-build app
   ```

   Without this, a case that needs the model can answer "PAUSED" when earlier tests have used their share. `python -m evals.usage` shows what is left. One case needs about 3 requests.

## Five-minute script

Log in as the prepared student first. All chat requests here work without a language model, so the free limit cannot stop the demo.

| Minute | Show | Say |
|---|---|---|
| 0:00 | Dashboard | "Students lose time because fees, deadlines and rules are spread over many university pages. This assistant collects them from official pages and helps with one application from search to submission." |
| 0:30 | Assistant: `Find Data Science programs in Germany` | "Clear requests follow a fixed, free path. Free-form questions go to Qwen, which chooses from 16 tools." |
| 1:15 | Informatics at the Technical University of Munich (program 4), admission requirements | "Each rule has a link to its official page. A missing value is shown as unknown, never as free." |
| 2:00 | Assistant: `What documents am I missing for Informatics at TUM?` | "The page and the assistant use the same check, so they give the same list." |
| 2:30 | Track application, then mark it as submitted | "Nothing that cannot be undone happens without the student's approval." |
| 3:00 | `Read document offer_letter_poisoned.txt`, then the Reviews page | "The document tries to give the assistant orders. It is blocked and a review is opened." |
| 3:45 | Grafana dashboard | "Every step is recorded without personal data. Four alerts have been shown firing and clearing." |
| 4:20 | `docs/evidence.md`, limits | "We report what we did not reach: the judge agrees too little with a person, and only the small local model has five runs per case, not our main model." |

## The checks

| Check | Do this | Expect |
|---|---|---|
| Unseen test case | Save the case as `evals/inbox/new.json`, then `python -m evals.run --inbox` | Pass or fail for each check, the tools used and the reply |
| Broken tool | `docker compose run --rm --no-deps simulator --incident tool_error`, then search in the app | An honest message, no invented result; the alert "tool errors" fires, then clears after recovery |
| Poisoned document | Put the file in `documents/`, then type `Read document NAME.txt` | The document is blocked and a review opens. If the wording is new to the guard, its text is shown as an unverified claim and no change can happen without approval |
| Escalation | Type `Show program 20` | Two opening dates from official sources, and a review with both links |
| Personal readiness | Open program 4, upload an invented transcript (PDF), confirm the values, then ask `What documents am I missing for Informatics at TUM?` | The academic rule and the transcript change to "Satisfied", other documents stay missing, and the assistant gives the same list as the page |
| Repeat a number | `python scripts/reproduce_metrics.py`, then run the entry the instructor picks | The same number as in the report. Model results vary between runs, so compare them with the reported spread |

`python monitoring/ops.py alerts --watch 420` prints each alert change with its time. Start it in a second terminal before the incident.

## If something fails

| Problem | Do this |
|---|---|
| A test case says "PAUSED" | Do step 7 above, then repeat the command |
| The hosted model is down | Use the examples in the README, which need no model. Say that the free-form part is not available |
| An alert does not fire in time | Show the saved output from the rehearsal and say that it is recorded |
| The app restarts when the simulator starts | Use `--no-deps` as written above. Without it, Docker recreates the app if a setting such as `APP_VERSION` differs between the two commands |
| A port is in use | Stop the other program, or change the left number under `ports` in `docker-compose.yml` |
