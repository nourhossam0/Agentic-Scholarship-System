"""Long-term memory: what a student looked up in earlier conversations.

Write policy    one record per successful look-up in `KINDS`. Names and filters only: fees, deadlines and
                eligibility verdicts change, so they are looked up again. No chat text, no document text, and
                nothing from a turn that was handed to a person. Repeating a look-up refreshes its record.
Expiry policy   a record expires after RETENTION_DAYS, only the newest MAX_RECORDS are kept, and deleting a
                conversation or an account deletes its records. The student can also delete a single record.
Retrieval       full-text match with other names of the same subject (`_SAME`) first, newest first when nothing matches (compared in evals/memory.py).
Every query is limited to one user.
"""
from __future__ import annotations

import hashlib
import json
import re

from mcp_server.db import get_connection
from mcp_server.errors import NotFound

RETENTION_DAYS = 180
MAX_RECORDS = 200
KINDS = {"program_search": "Searched programs", "get_program_details": "Opened program", "eligibility": "Checked eligibility for",
         "program_comparison": "Compared programs", "scholarship_search": "Searched scholarships", "scholarship_match": "Matched scholarships"}
_COUNTRY = {"DE": "Germany", "US": "United States USA", "GB": "United Kingdom UK", "EU": "Europe"}
_SKIP_ARGS = {"limit", "offset", "sort_by", "sort_order", "program_id", "program_ids", "student_id", "include_closed"}
# Words about remembering, not about the thing remembered.
_TALK = re.compile(r"\b(?:what|which|did|do|does|have|had|i|me|my|you|we|the|a|an|that|those|it|remember|recall|remind|last|latest|recent(?:ly)?|"
                   r"previous(?:ly)?|earlier|before|again|time|ago|yesterday|week|month|look(?:ed|ing)?|see|saw|seen|find|found|show(?:ed)?|"
                   r"search(?:ed|es)?|check(?:ed)?|open(?:ed)?|compar(?:ed?|ing|ison)|about|for|at|up|of|in|on|with|and|was|were|programs?|programmes?)\b", re.I)

# Other names for a subject or country, and their Arabic words. Records are written in English, with the subject as the student or the catalogue named it.
_SAME = tuple((frozenset(names.split("|")), arabic.split("|") if arabic else []) for names, arabic in (
    ("artificial intelligence|ai|machine learning|deep learning|neural networks|intelligent systems", "ذكاء اصطناعي|الذكاء الاصطناعي|تعلم الآلة|تعلم الالة"),
    ("data science|data analytics|big data|statistics|data analysis", "علوم البيانات|علم البيانات|تحليل البيانات|الإحصاء"),
    ("computer science|informatics|computing|software engineering|programming|coding", "علوم الحاسب|علوم الكمبيوتر|حاسبات|البرمجة|المعلوماتية"),
    ("cybersecurity|cyber security|information security|it security|hacking|network security", "الأمن السيبراني|أمن المعلومات"),
    ("robotics|robots|robotic|automation|mechatronics", "روبوت|ميكاترونكس|ميكاترونيات"),
    ("renewable energy|green power|green energy|clean energy|sustainable energy|solar|wind power|energy", "الطاقة"),
    ("environment|environmental|climate|climate change|sustainability|ecology", "البيئة|المناخ|الاستدامة"),
    ("business|management|business administration|mba|entrepreneurship|running a company", "إدارة الأعمال|ادارة الاعمال|الإدارة"),
    ("finance|banking|investment|accounting|money", "التمويل والبنوك|المالية|المحاسبة|البنوك"),
    ("economics|economy|econometrics", "الاقتصاد|اقتصاد"),
    ("medicine|medical|clinical|healthcare|health", "الطب|الصحة|طبية"),
    ("public health|epidemiology|global health|disease", "الصحة العامة"),
    ("biology|biotechnology|life sciences|genetics|molecular", "الأحياء|التكنولوجيا الحيوية|الوراثة"),
    ("biomedical|biomedical engineering|medical engineering|medical devices", "الهندسة الطبية"),
    ("mechanical engineering|mechanical|machines", "الهندسة الميكانيكية|ميكانيكا"),
    ("electrical engineering|electronics|electrical", "الهندسة الكهربائية|كهرباء|الإلكترونيات"),
    ("civil engineering|construction|structural|bridges|buildings", "الهندسة المدنية"),
    ("architecture|urban planning|urban design|city planning", "العمارة|هندسة معمارية|تخطيط المدن"),
    ("automotive|vehicle|cars|automobile|mobility|transport", "السيارات"),
    ("aerospace|aviation|aeronautics|space|aircraft", "الطيران|الفضاء"),
    ("physics|quantum|astrophysics|astronomy", "الفيزياء|فيزياء"),
    ("chemistry|chemical|materials", "الكيمياء|كيمياء"),
    ("mathematics|maths|math", "الرياضيات|رياضيات"),
    ("law|legal|llm|human rights", "القانون|الحقوق"),
    ("politics|political science|international relations|public policy|diplomacy|government", "العلوم السياسية|العلاقات الدولية"),
    ("education|teaching|pedagogy", "التربية|التعليم"),
    ("psychology|mental health|cognitive|mind|neuroscience", "علم النفس"),
    ("media|journalism|communication|film", "الإعلام|الصحافة"),
    ("art|design|fine arts|creative", "الفنون|التصميم"),
    ("marketing|advertising", "التسويق"),
    ("human-computer interaction|hci|user experience|ux|user interface", "تجربة المستخدم"),
    ("germany|german", "ألمانيا|المانيا"), ("united kingdom|uk|britain|british|england", "بريطانيا|المملكة المتحدة|إنجلترا|انجلترا"),
    ("united states|usa|american|america", "أمريكا|امريكا|الولايات المتحدة"),
    ("scholarship|scholarships|funding|grant|grants|financial aid|bursary", "منحة|منح|تمويل"),
    ("compared|comparison|side by side|versus", "قارنت|مقارنة"), ("eligibility|qualify|eligible", "مؤهل|أهلية"),
))


def expand(query: str) -> str:
    """The question plus the other names of every subject or country it mentions."""
    text = " " + re.sub(r"[^\w+-]+", " ", query.lower()) + " "
    return " ".join([query, *(" ".join(sorted(names)) for names, arabic in _SAME if any(f" {n} " in text for n in names) or any(a in text for a in arabic))])


def _words(value) -> str:
    if isinstance(value, list):
        return ", ".join(_words(v) for v in value)
    return _COUNTRY.get(value, str(value)) if isinstance(value, str) else str(value)


def _named(row: dict) -> str:
    university = row.get("university")
    place = (university.get("name") if isinstance(university, dict) else university) or row.get("provider")
    return f"{row['name']} ({place})" if place else str(row["name"])


def records(tools: list[dict]) -> list[dict]:
    """The records one finished turn may write."""
    out = []
    for t in tools:
        name, data = t["name"], t.get("data")
        if name not in KINDS or not t.get("ok") or not isinstance(data, dict):
            continue
        rows = [data["program"]] if name == "eligibility" and data.get("program") else (data.get("programs") or data.get("scholarships") or data.get("matches") or [])
        rows = [r for r in rows if isinstance(r, dict) and r.get("name")]
        filters = {k: v for k, v in (t.get("arguments") or {}).items() if k not in _SKIP_ARGS and v not in (None, "", [], {}) and not isinstance(v, (dict, bool))}
        if not rows and not filters:
            continue
        parts = [KINDS[name]]
        if filters:
            parts.append(", ".join(f"{k.replace('_contains', '').replace('_', ' ')} {_words(v)}" for k, v in sorted(filters.items())))
        if rows:
            parts.append(("results: " if filters else "") + "; ".join(_named(r) for r in rows[:5]))
        ids = [r.get("program_id") or r.get("scholarship_id") or r["name"] for r in rows] if name not in ("program_search", "scholarship_search", "scholarship_match") else []
        key = json.dumps([name, filters, ids], sort_keys=True, ensure_ascii=False, default=str)
        out.append({"kind": name, "summary": ": ".join(parts)[:600], "fingerprint": hashlib.sha256(key.encode()).hexdigest()[:32]})
    return out


def remember(user_id: int, conversation_id: str, tools: list[dict]) -> int:
    found = records(tools)
    if found:
        with get_connection() as conn:
            for r in found:
                conn.execute("""INSERT INTO memories (user_id, conversation_id, kind, summary, fingerprint, expires_at)
                                VALUES (%s, %s, %s, %s, %s, now() + make_interval(days => %s))
                                ON CONFLICT (user_id, fingerprint) DO UPDATE SET conversation_id = excluded.conversation_id,
                                    summary = excluded.summary, created_at = now(), expires_at = excluded.expires_at""",
                             (user_id, conversation_id, r["kind"], r["summary"], r["fingerprint"], RETENTION_DAYS))
            conn.execute("""DELETE FROM memories WHERE user_id = %s AND (expires_at <= now() OR memory_id IN
                              (SELECT memory_id FROM memories WHERE user_id = %s ORDER BY created_at DESC, memory_id DESC OFFSET %s))""",
                         (user_id, user_id, MAX_RECORDS))
    return len(found)


_SELECT = """SELECT m.memory_id, m.kind, m.summary, m.created_at, m.conversation_id::text, c.title AS conversation
             FROM memories m JOIN conversations c USING (conversation_id) WHERE m.user_id = %(user)s AND m.expires_at > now()"""


def _rows(rows: list[dict]) -> list[dict]:
    return [r | {"created_at": r["created_at"].date().isoformat()} for r in rows]


def recent(user_id: int, limit: int = 5) -> list[dict]:
    with get_connection() as conn:
        return _rows(conn.execute(_SELECT + " ORDER BY m.created_at DESC, m.memory_id DESC LIMIT %(limit)s", {"user": user_id, "limit": limit}).fetchall())


def fulltext(user_id: int, query: str, limit: int = 5, same: bool = True) -> list[dict]:
    """Any shared word counts, and with `same` also other names of the subject. Matches of the student's own words rank first."""
    words = _TALK.sub(" ", query)
    wider = _TALK.sub(" ", expand(query)) if same else words
    with get_connection() as conn:
        return _rows(conn.execute(
            f"""WITH q AS (SELECT (SELECT string_agg(quote_literal(lexeme), ' | ')::tsquery FROM unnest(to_tsvector('english', %(wider)s))) AS q,
                                  (SELECT string_agg(quote_literal(lexeme), ' | ')::tsquery FROM unnest(to_tsvector('english', %(words)s))) AS own)
                SELECT found.* FROM ({_SELECT.replace(' AS conversation', ' AS conversation, m.search')}) found, q WHERE found.search @@ q.q
                ORDER BY coalesce(ts_rank(found.search, q.own), 0) DESC, ts_rank(found.search, q.q) DESC, found.created_at DESC, found.memory_id DESC LIMIT %(limit)s""",
            {"user": user_id, "words": words, "wider": wider, "limit": limit}).fetchall())


def recall(user_id: int, query: str, limit: int = 5) -> dict:
    found, method = fulltext(user_id, query, limit), "matching"
    if not found:
        found, method = recent(user_id, limit), "most_recent"
    return {"memories": [{k: r[k] for k in ("memory_id", "created_at", "kind", "summary", "conversation_id", "conversation")} for r in found],
            "method": method, "note": "Names and filters only. Look up fees, deadlines and eligibility again before stating them."}


def forget(user_id: int, memory_id: int) -> None:
    with get_connection() as conn:
        if conn.execute("DELETE FROM memories WHERE memory_id = %s AND user_id = %s", (memory_id, user_id)).rowcount == 0:
            raise NotFound("Memory not found.")
