# Evidence for each criterion

Status on 25 December 2026. "Open" lists what we have not shown yet. Numbers come from the files in `evals/results/`, which record the commit they were made with.

| Criterion | Evidence | Open |
|---|---|---|
| C1 Use case (5) | Four scenarios below; [decision 1](decisions.md) | User tests and manual baseline |
| C2 Design (7) | [README](../README.md), [decisions](decisions.md); model chosen by settings | Comparison of models with cost per task |
| C3 User experience (5) | Program, scholarship and comparison cards; source links; Reviews page; admission requirements with the student's own status, private documents and next steps ([browser journey](evidence_readiness/README.md)); [one user test](user_test.md) with a page change made from it | Four more user tests |
| C4 Tools (7) | 16 MCP tools and 2 backend tools; strict argument checks; random-argument tests in `tests/test_evals.py` | |
| C5 Orchestration (7) | `ai_agent/graph.py`; fault handling tested in 60 of 300 simulated sessions | |
| C6 Memory (7) | Recall@3 0.868 against 0.211 for newest-only, 38 questions; [write and expiry rules](decisions.md) | Weak on reworded questions |
| C7 Learning (5) | Examples can be switched on (`PROMPT_EXAMPLES=on`) and compared | Before and after result, needs a model |
| C8 Several agents (6) | [Decision 2](decisions.md) explains why there is one | No experiment |
| C9 Validation (15) | 70 cases (20 held out), scorer, 5-run runner, judge, leak check, CI gate. 29 of 29 cases that needed no model pass on commit `13417e8` ([file](../evals/results/20261224T235244Z-all-nomodel.json)). Held-out cases with Qwen 27B on Groq (commit `e95d0aa`, prompt v1): 52 of 56 case runs passed; 4 of the planned 60 (20 cases, 3 runs) were not run ([file](../evals/results/groq/qwen3.8-27b/20261224T211245Z-heldout.json)). Same cases with `openai/gpt-oss-120b` on Groq (commit `13417e8`, new data, prompt v1, 2 runs): 31 of 40 passed, of these 16 of 16 on the fixed path and 15 of 24 through the model ([file](../evals/results/groq/gpt-oss-120b/20261224T235600Z-heldout.json)). The two results use different code and data, so they do not compare the models. Judge (`gpt-oss-120b`) against one person on 28 Qwen replies: grounded 23 of 28 agree, kappa 0.352; helpful 21 of 28, kappa 0.246; target 0.6 **not met**, so judge scores are not used as evidence ([labels](../evals/labels/20261224T211245Z-heldout.csv), [judge](../evals/labels/20261224T211245Z-heldout.judge.json)). Known causes: the person is stricter on helpful, the rules do not cover statements about the app's own limits, few "no" labels, and tool results cut at 12,000 characters for three replies | Qwen on the new version; a better judge needs new labels |
| C10 Monitoring (12) | Traces, dashboard and 4 alerts as code. On the live Grafana stack: on the new version (`13417e8`) 299 of 300 simulated sessions handled as expected, 300 of 300 after a simulator fix, all 4 alerts fired and stopped, drift score 1.55 for shifted and below 0.01 for normal traffic ([files](evidence_monitoring/13417e8/README.md), [first run](evidence_monitoring/README.md)) | Shadow run |
| C11 Improvement (8) | [Four root causes](decisions.md); prompt v2; promotion rule written before results | Result of v2 against v1 |
| C12 Security (10) | [Threat model](threat_model.md); attacks made with DeepTeam that get past the document guard: 48 of 48 without it, 17 of 48 with it (held out, [file](../evals/results/20261225T202036Z-redteam-deepteam.json)); our own held-out attacks 15 of 15 and 6 of 15; limit on password guesses and browser protection headers; no secret found in any commit | Attack success through a model |
| C13 People and agent (6) | Approvals, autonomy setting, numeric limits for handing over, append-only log | User feedback |

## Scenarios and targets

The targets were set before any measurement.

| Scenario | Target | Result |
|---|---|---|
| Find programs matching stated filters | At least 90% correct tool and arguments | Not measured with a model yet |
| Recommend and compare with eligibility | At least 85% tool recall, no admission guarantee | Not measured with a model yet |
| Match scholarships to a profile | At least 90% precision on labelled matches, every match cited | Not labelled yet |
| Track an application | 100% of irreversible actions need approval | Enforced in code and covered by tests |

## Limits of the evidence

- The passing cases without a model test our own fixed path. They say nothing about how well a language model chooses tools.
- On our 8 GB laptop the local model needed about 4 minutes for one case, so full runs need a hosted model.
- We wrote the test cases, memory questions and attacks ourselves.
- 77 of 125 stored programs are confirmed on an official page and shown. Of these, 52 have an official fee and 32 a complete requirement list. See [database quality](database_quality.md).
- Admission readiness compares data with published rules. It does not check that a document is genuine and is not a chance of admission.
- Scholarship records come from official pages, but no person has confirmed them yet. The app says so.
