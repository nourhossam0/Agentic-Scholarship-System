"""Synthetic-only integration of research promotion into the existing detail page."""
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import httpx
import psycopg
from psycopg.rows import dict_row
import pytest

from mcp_server import db
from mcp_server.tools.program_details import ProgramDetailsInput, get_program_details
from research_engine.candidate_review import record_local_attestation, record_review
from research_engine.local_promotion import confirm_local_promotion, prepare_local_promotion
from test_candidate_store import disposable_database
from test_promotion_preview import prepared


def expand_schema(conn):
    conn.execute('ALTER TABLE universities ADD COLUMN IF NOT EXISTS country text, ADD COLUMN IF NOT EXISTS city text, ADD COLUMN IF NOT EXISTS website text, ADD COLUMN IF NOT EXISTS description text')
    conn.execute('''ALTER TABLE programs ADD COLUMN IF NOT EXISTS language text,
        ADD COLUMN IF NOT EXISTS duration_months numeric, ADD COLUMN IF NOT EXISTS tuition_amount numeric,
        ADD COLUMN IF NOT EXISTS tuition_currency varchar(10), ADD COLUMN IF NOT EXISTS application_deadline date,
        ADD COLUMN IF NOT EXISTS requirements text, ADD COLUMN IF NOT EXISTS description text,
        ADD COLUMN IF NOT EXISTS source_url text, ADD COLUMN IF NOT EXISTS last_verified_at timestamptz''')


def detail_response(url, program_id):
    # Real FastAPI route and detail tool, with an isolated connection and a
    # stub for the agent/MCP transport. Lifespan and authentication are not run.
    from backend.main import app
    from backend.api.deps import current_user

    class DirectTool:
        async def call_tool_direct(self, name, args, student_id):
            assert name == 'get_program_details'
            return {'ok': True, 'data': get_program_details(ProgramDetailsInput(**args)), 'error': None}

    async def call():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.get(f'/api/programs/{program_id}')
            assert response.status_code == 200
            return response.json()

    old_agent = getattr(app.state, 'agent', None)
    old_override = app.dependency_overrides.get(current_user)
    with psycopg.connect(url, row_factory=dict_row, options='-c default_transaction_read_only=on') as conn:
        db.set_connection_factory(lambda: conn)
        app.state.agent = DirectTool()
        app.dependency_overrides[current_user] = lambda: SimpleNamespace(student_id=999)
        try:
            return asyncio.run(call())
        finally:
            db.set_connection_factory(None)
            if old_override is None:
                app.dependency_overrides.pop(current_user, None)
            else:
                app.dependency_overrides[current_user] = old_override
            app.state.agent = old_agent


NODE_RENDER = r"""
const fs = require('fs'), vm = require('vm');
const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
const elements = {};
const element = (id) => elements[id] ||= {innerHTML:'', addEventListener(){}};
const ctx = {URL, document:{getElementById:element, addEventListener(){}},
  window:{addEventListener(){}}, location:{hash:''},
  fetch:async () => ({ok:true, json:async () => payload}), console};
vm.createContext(ctx);
const code = fs.readFileSync('frontend/app.js', 'utf8').replace(/\nrouter\(\);\s*$/, '\n');
vm.runInContext(code, ctx);
ctx.programPage(payload.programs[0].program_id).then(() => {
  process.stdout.write(elements.app.innerHTML);
}).catch((e) => { console.error(e); process.exitCode = 1; });
"""


def render(payload):
    result = subprocess.run(['node', '-e', NODE_RENDER], input=json.dumps(payload), text=True,
                            encoding='utf-8', capture_output=True, check=True, timeout=10)
    return result.stdout


def test_synthetic_research_to_existing_detail_and_ui(prepared):
    url, candidate_id, program_id = prepared
    with psycopg.connect(url, row_factory=dict_row) as conn:
        expand_schema(conn)
        conn.commit()

    # Before migration 005, a normal catalogue detail still works.
    before = detail_response(url, program_id)
    assert before['programs'][0]['field'] == 'Old field'
    assert before['programs'][0]['field_source'] is None

    with psycopg.connect(url, row_factory=dict_row) as conn:
        migration = Path('db/migrations/005_local_promotion.sql').read_text(encoding='utf-8')
        conn.execute(migration)
        record_review(conn, candidate_id, 'program', None, 'field', 0, 'accepted',
                      'SYNTHETIC test reviewer', 'Synthetic fixture: not a real review')
        record_local_attestation(conn, candidate_id, 'program', None, 'field', 0,
                                 operator='SYNTHETIC test operator', source_checked_at=datetime.now(timezone.utc),
                                 official_and_relevant=True, unconditional=True,
                                 scope_notes='Synthetic test conditions', notes='Synthetic evidence only')
        conn.commit()
        receipt = prepare_local_promotion(conn, candidate_id)
        assert receipt['preview']['eligible_for_confirmation']
        result = confirm_local_promotion(conn, receipt['preview_id'], confirmation=receipt['confirmation'],
                                         confirmed=True, operator='SYNTHETIC test operator')
        assert result['status'] == 'applied'
        audit = conn.execute('SELECT * FROM research_promotion_audit WHERE audit_id=%s', (result['audit_id'],)).fetchone()
        assert audit['previous_value'] == 'Old field' and audit['new_value'] == 'Data Engineering'

    response = detail_response(url, program_id)
    program = response['programs'][0]
    source = program['field_source']
    assert program['field'] == 'Data Engineering'
    assert source['review_type'] == 'local_operator_attestation'
    assert source['identity_authenticated'] is False and source['authority_independently_verified'] is False
    assert source['sources'][0]['url'] == audit['evidence_snapshot']['choice']['supporting_sources'][0]['source']['final_url']
    assert source['source_checked_at'] == audit['evidence_snapshot']['choice']['local_attestation']['freshness_checked_at']
    html = render(response)
    assert 'Data Engineering' in html and source['sources'][0]['url'] in html
    assert 'local operator' in html and 'not independently verified' in html

    # A separate legacy program gets no attribution, even when 005 exists.
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute('INSERT INTO programs (program_id,university_id,name,field) SELECT %s,university_id,%s,%s FROM programs WHERE program_id=%s',
                     (program_id + 10, 'Synthetic legacy', 'Physics', program_id))
    legacy = detail_response(url, program_id + 10)
    assert legacy['programs'][0]['field_source'] is None and 'Physics' in render(legacy)
    # An external edit makes the saved promotion inapplicable; never attach it
    # to the new value.
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute('UPDATE programs SET field=%s WHERE program_id=%s', ('Other field', program_id))
    changed = detail_response(url, program_id)
    assert changed['programs'][0]['field_source'] is None


def test_detail_does_not_hide_unrelated_database_errors(monkeypatch):
    class Cursor:
        def __init__(self, result): self.result = result
        def fetchall(self): return []
        def fetchone(self): return self.result
    class BrokenConnection:
        def execute(self, sql, *args):
            if 'to_regclass' in sql: return Cursor({'present': True})
            if 'research_promotion_audit' in sql: raise RuntimeError('audit query failed')
            return Cursor(None)
    @contextmanager
    def fake_connection():
        yield BrokenConnection()
    monkeypatch.setattr('mcp_server.tools.program_details.get_connection', fake_connection)
    with pytest.raises(RuntimeError, match='audit query failed'):
        get_program_details(ProgramDetailsInput(program_ids=[1]))


def test_detail_works_when_audit_table_is_absent(monkeypatch):
    record = {'program_id': 1, 'university_id': 2, 'name': 'Legacy', 'field': 'Physics',
              'degree_level': 'Master', 'language': None, 'duration_months': None,
              'tuition_amount': None, 'tuition_currency': None, 'application_deadline': None,
              'requirements': None, 'description': None, 'program_url': None, 'source_url': None,
              'last_verified_at': None, 'university_name': 'Synthetic university', 'country': None,
              'city': None, 'website': None, 'university_description': None}
    class Cursor:
        def __init__(self, result): self.result = result
        def fetchall(self): return self.result
        def fetchone(self): return self.result
    class LegacyConnection:
        def execute(self, sql, *args):
            if 'to_regclass' in sql: return Cursor({'present': False})
            assert 'research_promotion_audit' not in sql
            return Cursor([] if any(t in sql for t in ('program_costs', 'program_reviews', 'program_requirements', 'program_deadlines', 'FROM scholarships')) else [record])
    @contextmanager
    def fake_connection():
        yield LegacyConnection()
    monkeypatch.setattr('mcp_server.tools.program_details.get_connection', fake_connection)
    data = get_program_details(ProgramDetailsInput(program_ids=[1]))
    assert data['programs'][0]['field'] == 'Physics' and data['programs'][0]['field_source'] is None


def test_source_link_rejects_unsafe_urls():
    from mcp_server.tools.program_details import _public_source_url
    assert _public_source_url('https://example.org/course') == 'https://example.org/course'
    assert _public_source_url('javascript:alert(1)') is None
    assert _public_source_url('https://user:pass@example.org/') is None
