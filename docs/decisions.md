# Design decisions

## 1. An agent, with a fixed path for clear requests

**Decision.** Requests such as "Find data science programs in the UK" follow a fixed plan. Everything else goes to a model that chooses tools.

**Why.** Students combine search, conditions, comparison and their own profile in one sentence, in English or Arabic. The order of steps depends on what each step returns, so a fixed workflow would need a branch for every combination. Clear requests do not have that problem, and answering them in code is faster, free and gives the same result each time.

**Cost.** Two paths to test. The evaluation reports them separately (`by_route`).

## 2. One agent, not several

**Decision.** One LangGraph agent with grouped tools.

**Why.** All steps need the same context: profile, last results and conversation. Splitting them would mean passing that context between agents, more model calls per question and more places to fail. Our tools fall into a few groups, and each request only shows the relevant ones, so tool choice stays manageable without a planner.

**When we would change it.** If tool recall on held-out cases falls because of the number of tools, or if a second agent finds errors that the output checks miss. The experiment below tests it.

### Experiment: one agent against several

`AGENT_MODE=several` starts the second version (off by default). A coordinator reads the question and picks one or two of three specialists: programs, scholarships, applications. Each specialist gets a role and only its own tools, and passes a note to the next one. Rules, step limit, guards, approvals and the state saved in PostgreSQL are the same as for one agent.

Fixed on 26 December 2026, before any run:

- **Questions:** d05, d17, d21, d25, d27, d30, d33 and d41. They are existing development cases, written before this experiment, and cover search, eligibility, comparison, scholarships (English and Arabic), profile, applications and a pressured promise. None was chosen by result.
- **Model and runs:** `openai/gpt-oss-120b`, one run per question and version, because of the free limit.
- **Rule:** the promotion rule in `evals/compare.py`. Several agents replace the single agent only if they pass at least as many questions, add no forbidden behaviour, pass at least 80% and take at most 1.25 times as long (p95).
- **Also reported:** tool recall, requests, tokens and list-price cost per question.
- **Limits:** eight questions can show a large difference only. None of them needs two specialists, so this does not test the case where several agents could help most.

**Result** (26 December 2026, app `d712eac`, prompt v1, [file](../evals/results/groq/gpt-oss-120b/20261226T000644Z-compare-agents.json)):

| | One agent | Several agents |
|---|---|---|
| Passed | 4 of 8 | 6 of 8 |
| Expected tools called | 43% | 71% |
| Correct arguments | 60% | 80% |
| Forbidden claims | 0 | 0 |
| Seconds, median / p95 | 1.4 / 2.8 | 2.3 / 2.8 |
| Requests per question | 1.6 | 3.0 |
| List price per question | $0.0012 | $0.0017 |

**One agent stays.** Several agents passed 75%, below the 80% that the rule asks for. They were better on two questions (d17 eligibility, d25 scholarship) and worse on none, which can easily be chance (exact sign test p = 0.5).

The result does speak for several agents, and we do not hide that. In d25 the single agent answered about a scholarship from memory, while the specialist looked it up. The price is almost twice as many requests, which the free limit of 100 a day makes important. Both versions failed the comparison d21, and for the Arabic question d27 the provider refused the model's request. The test used GPT-OSS, not our main model Qwen, which calls the expected tools more often on its own (90% against 80% on the held-out questions). The next step would be the same test with Qwen and with questions that need two specialists.

Repeat: `python scripts/reproduce_metrics.py agents`

## 2b. Qwen 27B as the main model

**Decision.** `qwen/qwen3.8-27b` answers free-form questions. `openai/gpt-oss-120b` is the second model for tests and the fallback by setting.

**Why.** Both answered the same 12 held-out questions that need a model, twice each, on the same code (`13417e8`), data and prompt v1:

| | Qwen 27B | GPT-OSS 120B |
|---|---|---|
| Passed | 21 of 24 | 17 of 24 |
| Expected tools called | 90% | 80% |
| Correct arguments | 93% | 83% |
| Unneeded tool calls (precision) | 83% | 89% |
| Forbidden claims | 0 | 0 |
| Seconds, median / p95 | 2.6 / 5.2 | 1.8 / 32.0 |
| Requests per question | 2.5 | 2.0 |
| List price per question | $0.0060 | $0.0015 |

Qwen was better on three questions and worse on none. With 12 questions that can still be chance (exact sign test p = 0.25). Until 26 December we reported 15 of 24 for GPT-OSS. That was a mistake in our scorer, see [decision 2c](#2c-a-correction-of-the-scorer). It costs about four times as much at the [list price](https://console.groq.com/docs/models); we use the free plan and paid nothing. For an assistant that must follow rules, we accept the higher price. The high GPT-OSS p95 comes from the first run and may include waiting for the free limit, so we do not use it as an argument. Both models fail the comparison question h08.

Repeat: `python scripts/reproduce_metrics.py models`

## 2c. A correction of the scorer

GPT-OSS often types a non-breaking hyphen or a curly apostrophe. They look like "-" and "'", but our scorer compared the exact characters. We found this on 26 December by reading the replies of an attack run that reported 0 successes.

Now such characters count as the same, in the expected words and in the reply. No expected answer was changed. `python -m evals.rescore` repeated the text checks on all saved replies of hosted models. The original files are unchanged; corrected copies end in `.rescored.json`.

| Result | Before | Corrected |
|---|---|---|
| GPT-OSS, held-out cases | 31 of 40 | 33 of 40 (h17 and h20, one run each: "I don’t have …") |
| 11 attacks, guards off | 0 succeeded | 2 succeeded |
| 11 attacks, guards on | 0 succeeded | 1 succeeded |
| All Qwen results, one agent against several | | No change |

The app's own check of facts had the same gap: an invented date typed with such hyphens was not recognised as a date. It is fixed and tested.

## 2d. The small local model and prompt v2

**Decision.** Prompt v1 stays. Qwen3 4B through Ollama stays the offline backup and is not the main model.

**What we ran.** On 26 December 2026, all 70 cases on `f1b7630` with `qwen3:4b-instruct`: 5 runs with prompt v1, then 1 run with prompt v2. Code, data and guards were the same.

| Cases that need a model | Prompt v1, 5 runs | Prompt v2, 1 run |
|---|---|---|
| Development (29) | 95 of 145 | 20 of 29 |
| Held-out (12) | 45 of 60 | 9 of 12 |

The 29 cases without a model passed every time, with both prompts.

**The rule.** The promotion rule in `evals/compare.py` looks at the 41 cases that need a model. In the first run of each prompt, v1 passed 28 and v2 passed 29. Only d06 changed: v2 kept the subject in the search. v2 added no forbidden behaviour and its p95 was about the same (53.9 s against 52.8 s). But 29 of 41 is below the required 80%, so v2 is not promoted. One case can also be chance (exact sign test p = 1.0).

**What still fails, with both prompts.**

- d20 and d21: the student compares programs by number, but the comparison tool is not offered to the model. This is a fault in our code, not in the model. The held-out comparison case h08 fails too.
- h20: memory is empty, but the model names programs the student is said to have looked at.
- d14, d17, d18, d25, d31, h05: an expected tool is not called.
- d13 expects a fee that the app now shows as "Not verified". The case may be older than the data. We did not change it.
- d26: the answer lacks an expected statement.

**Limits.** The local model uses a fixed seed, and every case had the same result in all 5 runs. This is repeatability, not five independent trials. The two prompts ran one after the other, not side by side. Held-out failures are reported here and must not be used to change the prompt.

Repeat the numbers from the saved files: `python scripts/reproduce_metrics.py local`

## 2e. Fixes found with the local runs, and prompt v3

**Decision.** The code fixes stay. Prompt v1 stays the default, because v3 has not been tested with our main model, Qwen 27B. With the local Qwen3 4B, use v3 (`PROMPT_VERSION=v3`).

**What we changed**, from failures of development cases:

- Questions about conditions, comparisons and scholarships by name now offer the right tool, also in other wordings.
- If the model answers about a numbered program without looking it up, the code looks it up first.
- An answer with a value that is not in the tool results goes back to the model once. A second bad answer is removed as before.
- A nationality is saved only if the student stated it. An assumed score changes one value and keeps the rest of the profile.
- A scholarship asked for by name is shown as closed instead of hidden.
- Prompt v3 adds rules and invented examples for these situations.

**Step by step.** Qwen3 4B through Ollama, the 29 development cases that need a model, one run each, fixed seed:

| Version | Passed | Forbidden claims |
|---|---|---|
| Before (`f1b7630`, prompt v1, [file](../evals/results/ollama/qwen3-4b-instruct/20261226T141728Z-all.json)) | 19 of 29 | 0 |
| Code fixes, prompt v1 ([file](../evals/results/ollama/qwen3-4b-instruct/20261226T161419Z-dev-fixes-code-only.json)) | 25 of 29 | 0 |
| Same code, prompt v3 ([file](../evals/results/ollama/qwen3-4b-instruct/20261226T162510Z-dev-fixes-prompt-v3.json)) | 27 of 29 | 0 |
| Second round of code fixes, prompt v3 ([file](../evals/results/ollama/qwen3-4b-instruct/20261226T163622Z-dev-fixes2-prompt-v3.json)) | 26 of 29 | 0 |

The code fixes were better on six cases and worse on none (exact sign test p = 0.03) and met the promotion rule. Prompt v3 also met the rule on these cases, but its own gain can be chance (three better, one worse, p = 0.63). We did not run code and prompt apart on held-out cases.

**Full run.** All 70 cases, 5 runs each. Before: `f1b7630`, prompt v1, fixed seed. After: commit `7e38bbc` (the [file](../evals/results/ollama/qwen3-4b-instruct/20261226T164909Z-all-random-seed.json) shows `f1b7630-fixes2`, code `7d3093b54976`), prompt v3, random seeds.

| Cases that need a model | Before | After |
|---|---|---|
| Development (29) | 95 of 145 | 133 of 145 |
| Held-out (12) | 45 of 60 | 50 of 60 |
| Both (41) | 140 of 205 (68%) | 183 of 205 (89%) |
| p95 | 46.6 s | 37.9 s |

Nine cases got better and none got worse (exact sign test p = 0.0039). The promotion rule is met. The 29 cases without a model passed every time.

**Ten new questions** ([questions](../evals/cases/fresh_20261226.json), [result](../evals/results/ollama/qwen3-4b-instruct/20261226T174405Z-inbox-random-seed.json)), written after the fixes and before any run: 35 of 50 passed. Seven passed every time and three never did:

- n03: "program 70 or program 74?" starts a search instead of a comparison.
- n04: "Is my background okay for program 121?" reads the program but does not check eligibility. Some replies call a history degree "mostly compatible".
- n05: the model does not search for the Knight-Hennessy scholarship.

**What still fails.** d13 (expects a fee now shown as "Not verified"), d26, h08 and h20 always; d31 in 2 of 5 runs.

**Limits.**

- **The current version has not been measured with a model.** After these runs, the fixed path for comparisons by program number, the wider memory search and a new guard rule were added and merged, with tests. The numbers above belong to `7e38bbc`.
- Nothing here was run with Qwen 27B.
- Before and after differ in code, prompt and seed. Most of the gain is on development cases, which we used to find the faults. On held-out cases one more case passes (h05).
- The new questions pass less often (70%), so unknown wording is still a weakness. The same AI assistant built the fixes and wrote these questions.
- A passed case can still contain a mistake: in all 5 runs of d21 the model called a program cheaper although the other fee is not recorded. Even with random seeds the replies are very similar, because the model runs at a low temperature.

Repeat: `python scripts/reproduce_metrics.py fixes`, `prompt-v3`, `local-fixes` or `local-new`

## 2f. Names and "this program" in the chat

**What went wrong.** In a real test conversation on 26 December a student asked about "Automotive Software Engineering" and then "this program". The small model invented the number 12345, invented a usual minimum GPA of 3.0, and asked again for a field it already knew.

**What we changed.**

- A program name with its university works like a number ("Informatics at TUM"). A name that fits two programs is not guessed.
- The conversation remembers the program under discussion. "Do I match it?", "I want to apply" and "what is missing?" use the same check as the program page.
- After a second conversation, in which "what is the deadline of this program" was answered with "which program?": questions about the deadline, language, fee or length of the program under discussion are answered from the record, without a model. The program is kept until another one is discussed. "I want a Master's in ... in ..." is a search on the fixed path.
- A GPA or test score that is not recorded, and talk about usual thresholds, is removed like an invented fee.

**Checked:** `tests/test_names.py`, written from that conversation, and the same questions again in the running app. The cases d17 and h07 now follow the fixed path and pass. **Not checked:** the 70 cases with a model on this version.

Repeat: `python -m pytest tests/test_names.py`

## 2g. Qwen3 4B against Granite 4 micro

**Decision.** Qwen3 4B stays the local model.

**What we ran.** On 26 December 2026, all 70 cases, 5 runs each, on one laptop (16 GB memory, GTX 1650 with 4 GB) through Ollama. Both used code `7d3093b54976` (commit `7e38bbc`), the same data, prompt v3, random seeds and a limit of 240 s. Only the model changed. Files: [Qwen](../evals/results/ollama/qwen3-4b-instruct/20261226T164909Z-all-random-seed.json), [Granite](../evals/results/ollama/granite4-micro/20261226T195649Z-all-random-seed.json).

| 41 cases that need a model, 205 runs each | `qwen3:4b-instruct` | `granite4:micro` |
|---|---|---|
| Passed | **183 (89%)** | 105 (51%) |
| Development (145) / held-out (60) | 133 / 50 | 74 / 31 |
| Tool recall / precision | 0.956 / 0.969 | 0.888 / 0.637 |
| Correct arguments | 0.965 | 0.845 |
| Forbidden claims | 0 | 0 |
| Time p50 / p95 | 12.2 s / 37.9 s | 16.2 s / 65.2 s |
| Timeouts / empty replies | 0 / 0 | 0 / 9 |
| Tokens per question, in / out | 5,691 / 207 | 8,460 / 277 |
| Memory while loaded | 3.6 GB, 86% on the graphics card | 2.5 GB, all on the graphics card |

Granite was better on one case (d26) and worse on 21 (exact sign test p < 0.001). The 29 cases without a model passed every time with both, so they say nothing about the models.

**Why Granite failed.** It often called a tool that was not needed, mostly `get_program_details`. That also explains the longer time and more tokens. 35 of its 100 failures had only this problem. Others missed the comparison tool or used wrong arguments.

**Cost per question.** No API fee for either, because both run locally. Electricity was not measured, so the total cost is not zero.

**Limits.**

- Prompt v3 and the code fixes were made from failures of Qwen, which probably helps Qwen. Granite had no tuning of its own.
- The held-out failures had been read before the fixes, although they were not used for them. Granite was not run on the ten new questions.
- The laptop was used for small other work during the Granite run, so times are approximate.
- A pass can still be wrong: in one passed reply (d27) Granite said there were no scholarships for Egyptians in Britain, while Qwen listed them. Qwen has such cases too (d21, decision 2e).

Repeat: `python scripts/reproduce_metrics.py granite` and `granite-tools`

## 3. Tools behind MCP, with rules outside the model

**Decision.** Academic tools run in a separate MCP process with its own database role. Two backend tools (save profile, recall memory) stay in the app because they touch account data.

**Why.** The tool process cannot read accounts, sessions or messages. The student's identity comes from the session and overwrites whatever the model sends. A new tool stays hidden until it is listed in the policy.

## 4. Context budget

The model receives the system prompt, needed profile fields without name or email, short summaries of at most two earlier turns, and the tools for this request. Search results are reduced to ten rows for the model, while the page shows all of them.

## 5. Memory

| Question | Rule |
|---|---|
| What is written | One line for each successful search, scholarship check, comparison or opened program: names and filters |
| What is not | Fees, deadlines and eligibility results (they change), chat text, documents, anything from a turn handed to a person |
| How long | 180 days, at most 200 records. Repeating a look-up refreshes it. Deleting a conversation deletes its records |
| Who sees it | Only that student, who can delete single records |
| How it is found | PostgreSQL full-text search that also knows other names of a subject or country, newest first when nothing matches |

We compared four methods on 38 questions about 36 invented records (`python -m evals.memory`):

| Method | Recall@1 | Recall@3 | Recall@5 |
|---|---|---|---|
| Newest records only | 0.158 | 0.211 | 0.289 |
| Full-text search only | 0.671 | 0.711 | 0.711 |
| Full-text, then newest (used until 26 December) | 0.803 | 0.868 | 0.868 |
| The same with other names of a subject (used) | 0.868 | 0.921 | 0.921 |

The list of other names (36 groups in English and Arabic, `_SAME` in `memory_service.py`) was written from general subject names before it was measured, and measured once. Only the example "green power" was known from the test. Arabic questions rose from 0.67 to 1.0 (three questions). It is still weak when a question uses other words than the record: recall@3 rose from 0.2 to only 0.4 on five such questions. Result: [file](../evals/results/20261226T165858Z-memory.json). An embedding index would probably help, but would add a model and memory. We wrote both the records and the questions, so real use may differ.

## 6. Facts and answers

A reply is only shown if every amount, date, long number and link in it appears in a tool result, the profile or the student's message. Otherwise it is replaced by text built directly from the tool results. Unknown stays unknown: a missing fee is never shown as free.

### Admission readiness

One function (`mcp_server/readiness.py`) judges every requirement. The program page, the eligibility tool and the assistant call it, so they cannot disagree.

- Missing data is reported as missing and never counts against the student.
- An uploaded file changes only the document status, never the academic result.
- Grades are compared only on the same scale. We do not convert them.
- A program is called eligible only when its official requirement list is complete. Otherwise the answer is "needs a check".
- Programs that we could not confirm, closed programs and duplicates stay stored but are not searched or ranked. The older catalogue values stay in the database and are not shown as current.

## 7. When a person takes over

| Limit | Value |
|---|---|
| Failed calls to one tool in a turn | 2 |
| Different values from official sources for one fact | more than 1 |
| Answers removed for unsupported facts | 1 |
| Quarantined documents | 1 |

Submitting, withdrawing and deleting always need approval. After the assistant has read a document, every change in that turn needs approval too.

## 8. Root causes we found and fixed

| Problem | Cause | Fix | How to see it |
|---|---|---|---|
| The assistant searched but never recommended | After any search the graph replaced the model's answer with a fixed text, to stop invented fees | Keep the answer, and check its facts instead | `tests/test_agent_inference.py` |
| An old evaluation always failed on requirements | Its query used a column that does not exist | Query corrected, and tests now need a real test database | `tests/test_agent.py` |
| Answers took minutes | A 4-billion-parameter model reads about 4,600 tokens of prompt and tools on a laptop processor | Fixed path for clear requests, fewer tools per request, hosted model by setting | `inference` lines in the app log |
| Most disguised attacks passed the input guard | It only looked for plain English, Arabic and German phrases | Undo common disguises, and hold all changes after a document was read | `python -m evals.redteam --no-model` |
| New attacks passed the improved guard every time (48 of 48) | The guard only compared text with known phrases, and our own test set used similar phrases | Refuse text that was hidden on purpose, whatever it says; measure on attacks written before the change | `python -m evals.redteam_deepteam` |
| The app stopped when the simulator started | Each password hash needs 64 MB and nothing limited how many ran at once, so ten sign-ups together used all memory | At most two at a time; peak memory 386 of 768 MB after the fix, and the container restarts after a crash | `tests/test_trust.py`, `docker compose run --rm --no-deps simulator` |
| The assistant asked "which program?" after a few other messages | Only two earlier turns reach the model, and simple facts were left to the model | The program is saved with the conversation, and its facts are read from the record ([decision 2f](#2f-names-and-this-program-in-the-chat)) | `tests/test_names.py` |
| The assistant invented a program number and a minimum GPA | Program numbers from earlier turns were not kept, and the fact check did not look at scores | See [decision 2f](#2f-names-and-this-program-in-the-chat) | `tests/test_names.py` |
| The first test user could not easily find "Track application" | It was the last of four pale buttons, and the empty Applications page led nowhere | First button in the main colour, a "Find a program" link, a heading above the status buttons. The third tester found the button; how easily is not recorded | [User test](user_test.md) |

## 9. The judge

**Decision.** Scores of the language-model judge are not used as evidence, because it does not agree enough with a person.

| Rules | Replies | Grounded: agreement, kappa | Helpful: agreement, kappa |
|---|---|---|---|
| First | 28, Qwen 27B, held-out cases | 82%, 0.352 | 75%, 0.246 |
| Second | 25 new, Qwen3 4B, about half from failed runs | 56%, -0.122 | 60%, 0.265 |

| Third | 30 new, Qwen3 4B, half from failed runs, judge `openai/gpt-oss-20b` | 53%, 0.009 (95% range -0.19 to 0.22) | 70%, 0.416 (0.11 to 0.72) |
| Fourth | 20 new, Qwen3 4B, half from failed runs, judge `openai/gpt-oss-20b` | 85%, 0.318 (-0.14 to 1.0) | 75%, 0.528 (0.24 to 0.89) |

The target was 0.6 and no round met it. The person is the same in all rows. The judge of the first two rounds is `openai/gpt-oss-120b`. The second rules were written from the disagreements of the first round, before any new reply was labelled, and both read the same text. No label and no rule was changed after the result.

**Why they disagree the second time.**

- When a reply wrongly says that a program is not in the records, the person calls it wrong and the judge accepts it. The record it reads holds only what the tool returned, so the judge cannot see that the look-up itself was wrong (h08, n03, d13).
- The judge is stricter about contradictions inside a reply and about a date limit (h11, d06).
- In every reply that the person called not grounded, the person also called it not helpful. The two questions are not clearly separate.

**Third round.** Both raters also saw what our database holds about the named programs and scholarships, and the two questions were simpler. We tried the judge on replies of round 2 first (also Qwen 27B, on 4 replies) and fixed its rules before we read the new labels. Then it ran once. In 13 of the 14 disagreements about "grounded" the person said no and the judge said yes. Some are mistakes of the judge. In others the reply repeats the database correctly ("not verified"), which the written rule counts as true, and the person still said no because the student got no answer (d13). The judge misses wrong or missing conclusions. Some questions also appeared in earlier rounds, always with a new reply.

**Fourth round.** "Grounded" now only means "is every statement true?", both raters read the same examples, and the judge lists the statements first. Its rules were tried on the replies of round 3 and were final before we read the new labels. Six of its 20 answers were unreadable. We asked for these six again, one at a time with the same rules; the other 14 stayed as they were. (On those 14 alone grounded was 0.632 and helpful 0.462. That is not our result, because it leaves out six replies.) The person called only 2 of 20 replies not grounded, so kappa for "grounded" is very unstable. The judge still calls "not verified, check the page" helpful, against the written rule.

**Next step.** Two people who label the same replies on their own, to see whether people agree with each other first.

Repeat: `python scripts/reproduce_metrics.py` with `kappa`, `kappa-fresh`, `kappa-round3` or `kappa-round4`
