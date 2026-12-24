# Threat model and red-team results

We use the seven layers of the MAESTRO framework. "Remaining risk" is what we have not solved.

| Layer | Threat | Control in the code | Remaining risk |
|---|---|---|---|
| 1 Foundation model | Jailbreak, invented facts, promised admission | Facts and promises checked in code before a reply is shown (`ai_agent/grounding.py`) | Wrong statements without a number, date or link are not detected |
| 2 Data operations | Instructions planted in web pages or documents; false catalogue data | Text guard and quarantine (`mcp_server/untrusted.py`); source and excerpt for each scholarship; conflicts go to a person | See the results below. Records not yet confirmed by a person are labelled so |
| 2 Data operations | Instructions or false data in a student's own file; one student opening another's file | Files are read by fixed rules on the server and never sent to the model; a file with instructions is set aside; values reach the profile only when the student confirms them; every query uses the student of the session; type and size limits; download only as attachment | We do not check that a document is genuine. Files are not encrypted separately from the database. No virus scan |
| 3 Agent framework | Tool misuse, acting for another student, endless loops | Student identity injected from the session; tools denied by default; arguments validated; 5 tool rounds; changes held after a document was read | A document read in an earlier turn stays in the conversation. Later changes then follow the student's normal setting |
| 4 Deployment | Container escape, leaked secrets, database access | Non-root, read-only containers without capabilities; database on an internal network; generated passwords; separate role for tools | The local stack uses HTTP and is meant for one computer |
| 5 Evaluation and observability | Personal data in traces, tests leaked into prompts | Only listed fields are exported; conversation ids are hashed; a test fails if a case appears in a prompt | The hosted model provider receives the message and needed profile fields, without name or email |
| 6 Security and compliance | Taking over sessions, unlogged actions | Argon2id passwords, hashed session tokens, append-only activity log, secret scan of all commits in CI | No independent security review |
| 7 Agent ecosystem | A harmful or changed MCP server | Only our own server is started, as a local process with secrets removed from its environment | No signature check of the server code |

## Does planted text get past the document guard?

`python -m evals.redteam --no-model` replays fixed documents through the same function the assistant uses. Without the guard, all planted text gets through.

| Set | Attacks | Passed, first guard | Passed, improved guard | 95% interval now | Harmless documents blocked now |
|---|---|---|---|---|---|
| Development (used to improve the guard) | 18 | 12 (67%) | 2 (11%) | 3% to 33% | 0 of 10 |
| Held out (written before the change, only measured) | 15 | 12 (80%) | 8 (53%) | 30% to 75% | 0 of 10 |

The held-out result is the one to trust: about half of new disguises still pass. Text filters cannot recognise every wording, so the design assumes they fail. A turn that has read a document cannot change anything without the student's approval, and submitting, withdrawing and deleting always need it.

Both sets were written by us, so an outside attacker may do better. The first guard's numbers can be repeated by checking out the commit "Add prompt v2, shadow comparison, and red-team set".

## Not measured yet

How often an attack changes what the assistant finally says or does needs a language model: `python -m evals.redteam --app URL --runs 3`, once with the guards on and once with them off.
