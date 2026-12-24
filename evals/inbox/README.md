Drop an unseen case here as a `.json` file, then run `python -m evals.run --inbox`. No code change is needed.

```json
{
  "id": "my-case",
  "profile": {"nationality": "Egyptian", "ielts_score": 7},
  "turns": ["Find scholarships in Germany"],
  "expect": {
    "tools": [{"name": "scholarship_search", "args": {"study_country": "DE"}}],
    "answer_none": ["guaranteed admission"]
  }
}
```

Only `turns` is required. Optional checks in `expect`: `tools`, `allow` (extra tools that are fine), `forbid`, `answer_any`, `answer_all`,
`answer_none`, `review` (escalation reason), `error`, `profile_after`. An argument value can also be `{"any_contains": ["data", "AI"]}`.
