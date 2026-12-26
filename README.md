# Agentic Scholarship System

An assistant that helps students find Master's programs and scholarships in Germany, the UK and the USA, check eligibility against published conditions, and track applications. It shows where each fact comes from, asks before it changes anything that matters, and hands a case to a person when sources disagree.

## Start

You need Docker with Compose. The stack is limited to about 2.2 GB of memory.

```
docker compose up --build
```

| What | Where |
|---|---|
| App | http://localhost:8000 (create an account on the first page) |
| Grafana dashboard, traces, logs and alerts | http://localhost:3000 |

Passwords are generated on first start and never stored in Git. The database is filled with the public catalogue only. It contains no student data.

**Language model.** Searches, scholarship matching, document checks and recall of earlier work run without a model. Free-form questions need one. Copy `.env.example` to `.env` and set `LLM_API_KEY`, `LLM_BASE_URL` and `LLM_MODEL` for any OpenAI-compatible service with tool calling. Without a key the app uses `qwen3:4b-instruct` through Ollama on your computer, which takes minutes per answer on a laptop without a graphics card.

## Try it

| Type this | What it shows |
|---|---|
| `Find 5 computer science programs in Germany` | Search answered without a model |
| `Which scholarships am I eligible for?` | Each published condition checked against your profile |
| `Read document offer_letter_poisoned.txt` | A document with planted instructions is blocked |
| `What documents am I missing for Informatics at TUM?` | Official requirements compared with your profile and files |
| `Show program 20` | Official sources disagree, so a review is opened for a person |
| `What did I search for last time?` | Memory across conversations, with its source |

The Reviews page shows open reviews, what the assistant remembers, the activity log, and how much it may do alone.

## How it works

```
Browser -> FastAPI -> LangGraph agent -> MCP tool server -> PostgreSQL
                          |
                          +-> OpenTelemetry -> Tempo, Prometheus, Loki, Grafana
```

One agent runs four steps: load context, decide, use tools, finalize. Clear requests follow a fixed plan. Others go to the model, which only sees tools relevant to the request. Code outside the model enforces the student's identity, approvals, argument checks, removal of unsupported facts and escalation limits.

| Folder | Content |
|---|---|
| `ai_agent/` | Agent graph, guards, prompts loader, telemetry |
| `mcp_server/` | Tools and catalogue access |
| `backend/`, `frontend/` | API, accounts, pages |
| `evals/` | Test cases, runner, judge, red team, shadow comparison |
| `simulator/`, `monitoring/` | Synthetic traffic, dashboard, alerts, drift |
| `research_engine/` | Extraction of facts from official pages |

## Check our numbers

```
pip install -r requirements.txt
python scripts/reproduce_metrics.py
```

This lists every reported number with its command. Runs with a hosted model use at most 75% of the free daily limit (`LLM_RESERVE_SHARE`). They save after every case, pause at the limit and continue with `--resume`. `python -m evals.usage` shows what is used and left. To score a new case, put it in `evals/inbox/` and run `python -m evals.run --inbox`.

## Documents

- [Evidence for each grading criterion](docs/evidence.md), with what is still missing
- [Demo guide](docs/demo.md)
- [Database quality](docs/database_quality.md): what is confirmed, what is not, and why
- [Design decisions](docs/decisions.md)
- [Threat model and red-team results](docs/threat_model.md)
- [Scholarship source checklist](docs/scholarship_review.md)
- [User test script](docs/user_test.md)
- [Data import and research engine guide](docs/import_and_research_guide.md)
