# Evidence for each criterion

Status on 25 December 2026. "Open" lists what we have not shown yet. Numbers come from the files in `evals/results/`, which record the commit they were made with.

| Criterion | Evidence | Open |
|---|---|---|
| C1 Use case (5) | Four scenarios below; [decision 1](decisions.md) | User tests and manual baseline |
| C2 Design (7) | [README](../README.md), [decisions](decisions.md); model chosen by settings; `python -m evals.models` compares models by quality, speed and cost per question at the [official list price](https://console.groq.com/docs/models) (we use the free plan and paid nothing). Same version, data and prompt, 12 held-out questions twice: Qwen 27B 21 of 24, GPT-OSS 120B 15 of 24, at $0.0060 and $0.0015 per question ([decision 2b](decisions.md)) | |
| C3 User experience (5) | Program, scholarship and comparison cards; source links; Reviews page; admission requirements with the student's own status, private documents and next steps ([browser journey](evidence_readiness/README.md)); [one user test](user_test.md) with a page change made from it | Four more user tests |
| C4 Tools (7) | 16 MCP tools and 2 backend tools; strict argument checks; random-argument tests in `tests/test_evals.py` | |
| C5 Orchestration (7) | `ai_agent/graph.py`; fault handling tested in 60 of 300 simulated sessions | |
| C6 Memory (7) | Recall@3 0.868 against 0.211 for newest-only, 38 questions; [write and expiry rules](decisions.md) | Weak on reworded questions |
| C7 Learning (5) | Examples can be switched on (`PROMPT_EXAMPLES=on`). First held-out result with Qwen 27B on `13417e8`: with examples 4 of 4 questions passed ([file](../evals/results/groq/qwen3.8-27b/20261225T221856Z-heldout-examples.json)), without examples the same four passed 8 of 8 runs ([file](../evals/results/groq/qwen3.8-27b/20261225T215116Z-heldout.json)). **No improvement shown:** these four were already right, and the free limit ended the run before the other eight, which include the two that fail without examples. The longer prompt used the limit per minute faster, so examples stay off | The other eight questions |
| C8 Several agents (6) | [Decision 2](decisions.md) explains why there is one | No experiment |
| C9 Validation (15) | 70 cases (20 held out), scorer, 5-run runner, judge, leak check, CI gate. The 29 cases that need no model: 5 runs each, 145 of 145 passed on `ef4ded7` ([file](../evals/results/groq/qwen3.8-27b/20261225T203849Z-compare-release.json)). 29 of 29 cases that needed no model pass on commit `13417e8` ([file](../evals/results/20261224T235244Z-all-nomodel.json)). Held-out cases with Qwen 27B on Groq (commit `e95d0aa`, prompt v1): 52 of 56 case runs passed; 4 of the planned 60 (20 cases, 3 runs) were not run ([file](../evals/results/groq/qwen3.8-27b/20261224T211245Z-heldout.json)). Same cases with `openai/gpt-oss-120b` on Groq (commit `13417e8`, new data, prompt v1, 2 runs): 31 of 40 passed, of these 16 of 16 on the fixed path and 15 of 24 through the model ([file](../evals/results/groq/gpt-oss-120b/20261224T235600Z-heldout.json)). The two results use different code and data, so they do not compare the models. Qwen 27B on that same version (2 runs): 37 of 40 passed, 16 of 16 on the fixed path and 21 of 24 through the model ([file](../evals/results/groq/qwen3.8-27b/20261225T215116Z-heldout.json)). Judge (`gpt-oss-120b`) against one person on 28 Qwen replies: grounded 23 of 28 agree, kappa 0.352; helpful 21 of 28, kappa 0.246; target 0.6 **not met**, so judge scores are not used as evidence ([labels](../evals/labels/20261224T211245Z-heldout.csv), [judge](../evals/labels/20261224T211245Z-heldout.judge.json)). Known causes: the person is stricter on helpful, the rules do not cover statements about the app's own limits, few "no" labels, and tool results cut at 12,000 characters for three replies | 5 runs per case with a model; a better judge needs new labels |
| C10 Monitoring (12) | Traces, dashboard and 4 alerts as code. On the live Grafana stack: on the new version (`13417e8`) 299 of 300 simulated sessions handled as expected, 300 of 300 after a simulator fix, all 4 alerts fired and stopped, drift score 1.55 for shifted and below 0.01 for normal traffic ([files](evidence_monitoring/13417e8/README.md), [first run](evidence_monitoring/README.md)); shadow run of a new release (`ef4ded7`) beside the current one (`13417e8`): 29 cases that need no model, 5 runs each, 145 of 145 passed on both, p95 1.22 s against 1.28 s, promoted by the rule fixed before ([file](../evals/results/groq/qwen3.8-27b/20261225T203849Z-compare-release.json)) | Shadow run with a real model |
| C11 Improvement (8) | [Six root causes](decisions.md); prompt v2; promotion rule written before results; one shadow experiment of a new release ([file](../evals/results/groq/qwen3.8-27b/20261225T203849Z-compare-release.json)) | Result of v2 against v1 |
| C12 Security (10) | [Threat model](threat_model.md); attacks made with DeepTeam that get past the document guard: 48 of 48 without it, 17 of 48 with it (held out, [file](../evals/results/20261225T202036Z-redteam-deepteam.json)); our own held-out attacks 15 of 15 and 6 of 15; limit on password guesses and browser protection headers; no secret found in any commit | Attack success through a model |
| C13 People and agent (6) | Approvals, autonomy setting, numeric limits for handing over, append-only log | User feedback |

## Scenarios and targets

The targets were set before any measurement. Results are for the held-out cases, from `python -m evals.models --scenarios FILE`. They include cases that the fixed path answers, and they are few.

| Scenario | Target | Result |
|---|---|---|
| Find programs matching stated filters | At least 90% correct tool and arguments | **Met.** GPT-OSS 120B (`13417e8`): tool recall 100%, arguments 96%, 8 runs. Qwen 27B (`13417e8`): 100% and 100%, 8 runs |
| Recommend and compare with eligibility | At least 85% tool recall, no admission guarantee | **Not met.** Tool recall 50% for both (4 runs each, `13417e8`): eligibility always worked, the held-out comparison case always failed. No forbidden claim was made |
| Match scholarships to a profile | At least 90% precision on labelled matches, every match cited | **Met, with labels not yet checked by a person.** 103 of 108 shown scholarships fit six invented students (95.4%, 95% range 89.6 to 98.0), all with an official link, none wrongly hidden ([file](../evals/results/20261225T222840Z-scholarships.json)). The five wrong ones come from two scholarships (Aga Khan, Heinrich Böll) whose country rule the app only shows as "check this". The AI assistant wrote the labels from the official excerpts before the run |
| Track an application | 100% of irreversible actions need approval | Enforced in code and covered by tests |

## Limits of the evidence

- The passing cases without a model test our own fixed path. They say nothing about how well a language model chooses tools.
- On our 8 GB laptop the local model needed about 4 minutes for one case, so full runs need a hosted model.
- We wrote the test cases, memory questions and attacks ourselves.
- 77 of 125 stored programs are confirmed on an official page and shown. Of these, 52 have an official fee and 32 a complete requirement list. See [database quality](database_quality.md).
- Admission readiness compares data with published rules. It does not check that a document is genuine and is not a chance of admission.
- Scholarship records come from official pages, but no person has confirmed them yet. The app says so.
