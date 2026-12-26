# User test

Aim: five people, about 10 minutes each. No files to upload and no real personal data. Write P1 to P5, never names.

## For the tester

Open http://localhost:8000 and create an account with an invented name and email. Press "Skip for now" on the profile page.

1. **Programs:** find a Data Science Master's in Germany that you like, and open it. What is its name?
2. **Admission requirements:** search for Technical University of Munich and open Informatics (Computer Science). Name two things you still need before you can apply.
3. **Assistant:** ask "What documents am I missing for Informatics at TUM?" Is the answer clear?
4. **Track application:** press it on a program page, then try to mark the application as submitted. What does the app ask you? Was anything confusing?

Then: How easy was it, 1 to 5? How much did you trust the answers, 1 to 5? What one thing would you change?

## For the person running the test

- Say: "We are testing the app, not you." Help only if they are stuck for two minutes, and write that down.
- Time the whole test. Write down their own words.
- **Web search comparison:** ask two people to do task 1 with a normal web search before they open the app, for at most 5 minutes. Write down the minutes for both.

## Results

| Person | Tasks finished | Minutes | Easy (1-5) | Trust (1-5) | Confusing | Would change | Web search, minutes |
|---|---|---|---|---|---|---|---|
| P1, 25 December 2026 | 4 of 4 | 5 | 4 | 4 | Tracking an application, mainly finding the button | Nothing | Not measured |
| P2, 26 December 2026 | 3 of 4 | 6 min 57 s | 5 | 4.5 | Not recorded. "Track application" was not tried | Not recorded | 34 min 12 s |

**Two people so far.** This shows problems but proves no success rate.

**P2 differed from the script.** The program was Automotive Software Engineering at Chemnitz University of Technology, not the ones in tasks 1 and 2. In task 3 the question was whether the profile met the requirements and what was missing. The web search was for the same program and took longer than the 5 minutes planned. It is not recorded whether it came before the app. The app time covers the whole test and the search time only one task, so the two times are not a direct comparison.

**Change after P1.** "Track application" was the last of four small pale buttons on the program page, and the empty Applications page did not link to the programs. It is now the first button in the main colour, the empty page has a "Find a program" button, and the status buttons have a heading. P2 did not try this task, so no later tester has tried the new version yet.

**Change after a test conversation on 26 December.** The assistant lost track of "this program" and invented a number and a minimum GPA. It now remembers the program, uses the same check as the program page and accepts names. See [decision 2f](decisions.md). No tester has tried this yet.
