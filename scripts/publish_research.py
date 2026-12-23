"""Preview or explicitly publish one extraction to the configured database.

Default is read-only. --publish imports and publishes an unreviewed observation;
it never updates legacy catalogue columns or manufactures a human review.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcp_server.config import get_settings
from research_engine.candidate_store import import_candidate, preview_program
from research_engine.extraction_models import ExtractionResult
from research_engine.observations import publish_observation


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('extraction', type=Path)
    parser.add_argument('--publish', action='store_true', help='Write an unreviewed observation after identity checks')
    args = parser.parse_args()
    try:
        result = ExtractionResult.model_validate_json(args.extraction.read_text(encoding='utf-8-sig'))
        url = get_settings().database_url
        if not url:
            print('DATABASE_URL is not configured.')
            return 1
        kwargs = {'row_factory': dict_row, 'connect_timeout': 5}
        if not args.publish:
            kwargs['options'] = '-c default_transaction_read_only=on'
        with psycopg.connect(url, **kwargs) as conn:
            match = preview_program(conn, result)
            print(f'Match: {match.status}; {match.reason}; program ID: {match.program_id}')
            print(f'Extraction: {result.extraction_status}; research: {result.research_status}; '
                  f'fees: {len(result.financial)}; deadlines: {len(result.deadlines)}; '
                  f'requirement records: {sum(len(getattr(result, x)) for x in ("academic", "language", "professional", "documents"))}')
            if match.status != 'matched':
                print('Unresolved: no publication performed.')
                return 2
            if args.publish:
                stored = import_candidate(conn, result)
                published = publish_observation(conn, stored.candidate_id)
                conn.commit()
                print(f'Published program {published["program_id"]} as automatically extracted and unreviewed.')
            else:
                print('Read-only preview; no database changes.')
        return 0
    except (psycopg.Error, OSError, ValueError) as exc:
        # Database exceptions may contain credentials or private connection details.
        print(f'Operation failed ({type(exc).__name__}); check configuration and migration status.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
