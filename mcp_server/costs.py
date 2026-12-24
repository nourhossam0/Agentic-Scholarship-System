"""What a program costs for a group of applicants, from the official pages stored in program_costs.

A program with official costs is described only by them. When we reviewed a program and found no official fee, its older
catalogue value is kept in the database but never shown, filtered or compared. Unreviewed programs show it, named as such.
"""
from __future__ import annotations

from .countries import country_code

EU_EEA = set("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE IS LI NO".split())
GROUP_TEXT = {"all": "all students", "eu_eea": "EU/EEA students", "non_eu_eea": "students from outside the EU/EEA",
              "home": "UK (home) students", "international": "international students"}
PERIOD_TEXT = {"year": "per year", "semester": "per semester", "quarter": "per quarter", "credit": "per credit", "program": "for the whole program"}
GAP_TEXT = {"not_published": "The official page we checked does not state the fee. Ask the university.",
            "inaccessible": "We could not open the official fee page automatically. Check it yourself.",
            "extraction_failed": "The official page has a fee that we could not read reliably. Check it yourself."}
YEARLY = "CASE WHEN c.status = 'no_tuition' THEN 0 WHEN c.period = 'year' THEN c.amount WHEN c.period = 'semester' THEN c.amount * 2 END"
# One row per program: the highest yearly fee of the groups that apply. A fee per credit, quarter or whole program is not converted.
JOIN = f"""LEFT JOIN LATERAL (
    SELECT count(*) AS n, count(DISTINCT c.applicant_group) AS groups, CASE WHEN bool_and({YEARLY} IS NOT NULL) THEN max({YEARLY}) END AS yearly
    FROM program_costs c WHERE c.program_id = p.program_id AND c.applicant_group = ANY(%(groups)s)) cost ON true
    LEFT JOIN program_reviews review ON review.program_id = p.program_id"""
AMOUNT = "CASE WHEN cost.n > 0 THEN cost.yearly WHEN review.program_id IS NULL THEN p.tuition_amount END"
CURRENCY = "CASE WHEN cost.n > 0 THEN CASE u.country WHEN 'DE' THEN 'EUR' WHEN 'GB' THEN 'GBP' WHEN 'US' THEN 'USD' END WHEN review.program_id IS NULL THEN p.tuition_currency END"


UNVERIFIED = "Not verified. Check the official page."


def groups_for(nationality: str | None) -> list[str]:
    """Groups that can apply. All of them when the nationality is unknown. The UK decides on residence, so this is only a first guess."""
    code = country_code(nationality)
    if code is None:
        return list(GROUP_TEXT)
    return ["all", "eu_eea" if code in EU_EEA else "non_eu_eea", "home" if code in {"GB", "IE"} else "international"]


def read_costs(conn, program_ids: list[int]) -> dict[int, list[dict]]:
    rows = conn.execute("""SELECT program_id, applicant_group, status, amount, currency, period, academic_year, semester_contribution, note,
                                  source_url, excerpt, checked_on
                           FROM program_costs WHERE program_id = ANY(%s) ORDER BY program_id, applicant_group DESC""", (program_ids,)).fetchall()
    out: dict[int, list[dict]] = {}
    for r in rows:
        item = {k: v for k, v in r.items() if k != "program_id"}
        item |= {"amount": float(r["amount"]) if r["amount"] is not None else None, "checked_on": r["checked_on"].isoformat(),
                 "semester_contribution": float(r["semester_contribution"]) if r["semester_contribution"] is not None else None}
        out.setdefault(r["program_id"], []).append(item | {"text": describe(item)})
    return out


def describe(cost: dict) -> str:
    if cost["status"] in GAP_TEXT:
        return GAP_TEXT[cost["status"]]
    if cost["status"] == "no_tuition":
        extra = cost["semester_contribution"]
        return "No tuition fee" + (f", about {extra:,.2f} EUR semester contribution".replace(".00 ", " ") if extra else ", only the semester contribution")
    return f"{cost['amount']:,.2f}".removesuffix(".00") + f" {cost['currency']} {PERIOD_TEXT[cost['period']]}" + \
        (f" ({cost['academic_year']})" if cost["academic_year"] else "")


def yearly(costs: list[dict], nationality: str | None) -> tuple[float, str] | None:
    """Highest yearly fee of the groups that apply, with its currency; None when it cannot be given per year."""
    mine = [c for c in costs if c["applicant_group"] in groups_for(nationality)]
    values = [0.0 if c["status"] == "no_tuition" else c["amount"] * {"year": 1, "semester": 2}[c["period"]]
              if c["period"] in ("year", "semester") else None for c in mine]
    if not values or None in values:
        return None
    return max(values), next((c["currency"] for c in mine if c["currency"]), "EUR")


def tuition_text(program: dict, costs: list[dict] | None, nationality: str | None = None) -> str:
    """One line for a card, a table cell or the model."""
    if costs:
        mine = [c for c in costs if c["applicant_group"] in groups_for(nationality)] or costs
        if len(mine) == 1:
            return mine[0]["text"]
        return "; ".join(f"{c['text']} for {GROUP_TEXT[c['applicant_group']]}" for c in mine)
    if program.get("review_status"):
        return UNVERIFIED
    if program["tuition_amount"] is not None:
        return f"{float(program['tuition_amount']):,.0f} {program['tuition_currency']} (older catalogue value, period not recorded)"
    return "Not recorded yet"
