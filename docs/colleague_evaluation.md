# Evaluation with Ollama on your computer

Thank you for helping. Your computer runs the test questions of our assistant with a local model, and you send back one file. You need about 20 minutes of your time. The rest runs alone, for example overnight.

It uses no key, no account and no paid service. Everything stays on your computer until you send the file.

**You need:** 16 GB of memory, about 15 GB of free disk space, and an internet connection for the first steps.

## 1. Prepare (once)

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and start it.
2. Install [Ollama](https://ollama.com/download) and start it.
3. Unpack the zip file. Open a terminal in the unpacked `studyqa` folder (in Windows Explorer: right-click the folder, "Open in Terminal").
4. Download the model (2.5 GB):

```
ollama pull qwen3:4b-instruct
```

## 2. Start the application

```
docker compose up -d --build --wait
```

The first start downloads about 1.2 GB and takes a while. Open http://localhost:8000. If you see the login page, it works.

## 3. Estimate the time

```
docker compose run --rm evals --split heldout --limit 3 --resume
```

This runs three questions and prints the seconds for each. **Please tell us these three numbers.** One full run has 12 questions that need the model, so four times the sum of the three numbers is a good estimate. The other 8 take seconds.

## 4. Run the evaluation

Close other large programs, plug in the power cable and switch off sleep mode. Then:

```
docker compose run --rm evals --split heldout --runs 1 --resume
```

- You can stop it at any time with Ctrl+C. The same command continues where it stopped and repeats nothing.
- If there is time left, use the same command with `--runs 3`, later `--runs 5`. Finished questions are kept.
- `fail` next to a question is a normal result, not a problem with your computer. Please do not repeat it.

## 5. Send back

Send every `.json` file in this folder:

```
studyqa/evals/results/ollama/qwen3-4b-instruct/
```

Please do not change the files or the code. We check that the version and the questions match before we use the result.

## If something goes wrong

| Problem | What to do |
|---|---|
| "The configured model is not reachable" | Start Ollama, run `ollama list`, and check that `qwen3:4b-instruct` is there |
| A port is already in use (3000, 8000) | Close the other program that uses it |
| The start fails or takes very long | Send us the output of `docker compose logs --tail 50 app` |

To finish, run `docker compose down -v`. This removes the application and its test data. The result files stay.
