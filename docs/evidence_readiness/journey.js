async (page) => {
  const base = "http://127.0.0.1:8000", out = [], log = (s, v) => out.push(`${s}: ${v}`), stamp = Date.now(), errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.context().clearCookies();
  const dir = "outputs/journey/", P = 4;
  const register = async (n) => {
    await page.goto(base + "/#/register"); await page.reload(); await page.waitForSelector("#full_name");
    await page.fill("#full_name", "Synthetic Student " + n); await page.fill("#email", `journey-${stamp}-${n}@studyqa.test`);
    await page.fill("#password", "journey-pass1"); await page.fill("#password_confirm", "journey-pass1");
    await page.click("button[type=submit]"); await page.waitForURL("**/#/onboarding"); await page.waitForSelector("#skip"); await page.click("#skip"); await page.waitForURL("**/#/dashboard");
  };
  const open = async (h) => { await page.goto(base + "/" + h); await page.waitForTimeout(700); };
  const ready = async () => { await page.waitForSelector("#readiness h3"); return page.evaluate(() => ({
    verdict: document.querySelector("#verdict")?.textContent, counts: document.querySelector("#ready-counts")?.innerText.replace(/\s+/g, " "),
    items: [...document.querySelectorAll("#readiness .crit")].map((c) => c.dataset.status + " | " + c.querySelector("strong").textContent.slice(0, 60)) })); };
  await register("a");
  await open("#/program/" + P); let r = await ready(); log("1 empty profile", JSON.stringify(r, null, 1));
  await page.screenshot({ path: dir + "1-empty.png", fullPage: true });
  const upload = async (type, file) => {
    await page.click(`[data-upload="${type}"]`); await page.waitForSelector("[data-docform]");
    await page.setInputFiles("#docfile", dir + file); await page.click("[data-docform] button[type=submit]"); await page.waitForTimeout(900);
  };
  await upload("transcript", "transcript.pdf");
  log("2 values offered", await page.locator("#upbox").innerText()); await page.screenshot({ path: dir + "2-values.png", fullPage: true });
  await open("#/documents"); await open("#/program/" + P); r = await ready(); log("3 uploaded, not confirmed", r.verdict + " " + r.counts);
  await open("#/documents"); log("4 documents page", await page.locator("[data-doc]").first().innerText());
  await page.click("[data-values] button"); await page.waitForTimeout(800); await page.screenshot({ path: dir + "4-documents.png", fullPage: true });
  await open("#/program/" + P); r = await ready(); log("5 confirmed", JSON.stringify(r, null, 1)); await page.screenshot({ path: dir + "5-confirmed.png", fullPage: true });
  await open("#/chat"); await page.waitForSelector("#input");
  for (const q of [`What documents am I missing for program ${P}?`, "Which programs have the fewest missing requirements?", "Which programs need a motivation letter?"]) {
    await page.fill("#input", q); await page.click("#send"); await page.waitForTimeout(500);
    await page.waitForFunction(() => !document.querySelector("#send").disabled, null, { timeout: 25000 }).catch(() => 0);
    log("6 " + q, (await page.locator("#msgs > *").last().innerText()).slice(0, 1500));
  }
  await page.screenshot({ path: dir + "6-chat.png", fullPage: true });
  const id = await page.evaluate(async () => (await (await fetch("/api/documents")).json()).documents[0].document_id);
  await page.click("#logout"); await page.waitForFunction(() => location.hash === "#/"); await page.waitForTimeout(400); await register("b");
  const other = await page.evaluate(async (id) => { const H = { "x-studyqa-request": "1" }; return [(await fetch(`/api/documents/${id}/file`)).status, (await fetch(`/api/documents/${id}?confirm=true`, { method: "DELETE", headers: H })).status,
    (await (await fetch("/api/documents")).json()).documents.length]; }, id);
  log("7 another student: view, delete, own list", other.join(" ")); await open("#/program/" + P); r = await ready(); log("8 other student", r.verdict + " " + r.counts);
  log("script errors", errors.join("; ") || "none");
  return out.join("\n\n");
}
