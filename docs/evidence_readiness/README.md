# Admission readiness in the browser

Docker stack at commit `13417e8`, 25 December 2026. Two synthetic accounts and an invented transcript, no language model. Program 4, Technical University of Munich.

| Step | Result |
|---|---|
| New student opens the program | Academic 0 of 1, language 0 of 1, documents 0 of 8, with the reason for each item (`1-empty.png`) |
| Uploads a transcript | Documents 1 of 8, marked as not verified. Academic rule unchanged |
| Opens "Documents" | Grade, scale, degree, field and year are offered with the wording from the file. Nothing is saved yet |
| Confirms the values | Academic 1 of 1, transcript satisfied (`2-documents.png`, `3-confirmed.png`) |
| Asks "What documents am I missing for program 4?" | Same counts and the same 7 missing documents as the page (`4-chat.png`) |
| Asks which programs have the fewest missing requirements | Ranked list of the 32 programs with a complete official list |
| Second student tries to open or delete the file by its number | 404 both times, own list empty, documents 0 of 8 |

`journey.js` holds the steps for the Playwright browser tool.
