"""
Repeatable, read-only SQLite -> PostgreSQL migration utility for CivicConnect.

Usage:
  DATABASE_URL="postgresql://..." python scripts/migrate_sqlite_to_pg.py --sqlite civic.db --dry-run
  DATABASE_URL="postgresql://..." python scripts/migrate_sqlite_to_pg.py --sqlite civic.db --exclude-demo

Note: Production deployments intended to start clean should run `flask init-db`
without running this migration script against demo/QA SQLite databases.
"""

import argparse
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as civic_app
import db as db_layer

DEMO_EMAILS = {
    'naman@civic.org',
    'priya@civic.org',
    'inspector@civic.org',
    'arjun@civic.org',
    'sneha@civic.org',
}
DEMO_TRACKING_IDS = {'SCP-1042', 'SCP-1038', 'SCP-1029', 'SCP-1015', 'SCP-1008', 'SCP-1055', 'SCP-1060'}

TABLE_ORDER = [
    ('communities', 'id'),
    ('users', 'id'),
    ('user_communities', 'id'),
    ('posts', 'id'),
    ('post_support', 'id'),
    ('initiatives', 'id'),
    ('initiative_volunteers', 'id'),
    ('comments', 'id'),
    ('complaint_activities', 'id'),
    ('community_discussions', 'id'),
    ('discussion_replies', 'id'),
    ('discussion_upvotes', 'id'),
    ('appointments', 'id'),
    ('payments', 'id'),
]


def build_filtered_plan(src, exclude_demo):
    """Load tables in dependency order, filtering child rows to match kept parents."""
    raw = {}
    for table, _ in TABLE_ORDER:
        exists = src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if not exists:
            raw[table] = []
        else:
            raw[table] = [dict(r) for r in src.execute(f'SELECT * FROM {table} ORDER BY id ASC').fetchall()]

    if not exclude_demo:
        return raw

    plan = {}
    plan['communities'] = raw['communities']
    kept_comm_ids = {r['id'] for r in plan['communities']}

    plan['users'] = [r for r in raw['users'] if r['email'] not in DEMO_EMAILS]
    kept_user_ids = {r['id'] for r in plan['users']}

    plan['user_communities'] = [
        r for r in raw['user_communities']
        if r['user_id'] in kept_user_ids and r['community_id'] in kept_comm_ids
    ]

    plan['posts'] = [
        r for r in raw['posts']
        if r['tracking_id'] not in DEMO_TRACKING_IDS
        and (r['author_id'] is None or r['author_id'] in kept_user_ids)
        and r['community_id'] in kept_comm_ids
    ]
    kept_post_ids = {r['id'] for r in plan['posts']}
    kept_tracking_ids = {r['tracking_id'] for r in plan['posts']}

    plan['post_support'] = [
        r for r in raw['post_support']
        if r['post_id'] in kept_post_ids and r['user_id'] in kept_user_ids
    ]

    plan['initiatives'] = [
        r for r in raw['initiatives']
        if r['community_id'] in kept_comm_ids and (r['post_id'] is None or r['post_id'] in kept_post_ids)
    ]
    kept_init_ids = {r['id'] for r in plan['initiatives']}

    plan['initiative_volunteers'] = [
        r for r in raw['initiative_volunteers']
        if r['initiative_id'] in kept_init_ids and r['user_id'] in kept_user_ids
    ]

    plan['comments'] = [
        r for r in raw['comments']
        if r['post_id'] in kept_post_ids and r['user_id'] in kept_user_ids
    ]

    plan['complaint_activities'] = [
        r for r in raw['complaint_activities']
        if r['tracking_id'] in kept_tracking_ids
    ]

    plan['community_discussions'] = [
        r for r in raw['community_discussions']
        if r['community_id'] in kept_comm_ids and r['user_id'] in kept_user_ids
    ]
    kept_disc_ids = {r['id'] for r in plan['community_discussions']}

    plan['discussion_replies'] = [
        r for r in raw['discussion_replies']
        if r['discussion_id'] in kept_disc_ids and r['user_id'] in kept_user_ids
    ]

    plan['discussion_upvotes'] = [
        r for r in raw['discussion_upvotes']
        if r['discussion_id'] in kept_disc_ids and r['user_id'] in kept_user_ids
    ]

    plan['appointments'] = raw['appointments']
    plan['payments'] = raw['payments']
    return plan


def main():
    parser = argparse.ArgumentParser(description='Migrate SQLite data to PostgreSQL safely.')
    parser.add_argument('--sqlite', default=db_layer.get_sqlite_path(), help='Path to source SQLite database')
    parser.add_argument('--exclude-demo', action='store_true', default=True, help='Skip known demo users and demo posts')
    parser.add_argument('--include-demo', action='store_true', help='Include all rows including demo records')
    parser.add_argument('--dry-run', action='store_true', help='Inspect source counts without writing to PostgreSQL')
    args = parser.parse_args()

    exclude_demo = not args.include_demo
    if not os.path.exists(args.sqlite):
        raise SystemExit(f'Source SQLite file not found: {args.sqlite}')

    src = sqlite3.connect(f'file:{args.sqlite}?mode=ro', uri=True)
    src.row_factory = sqlite3.Row

    plan = build_filtered_plan(src, exclude_demo)

    print('Migration plan (read-only inspection):')
    for table, _ in TABLE_ORDER:
        print(f'  {table}: {len(plan[table])} rows')

    if args.dry_run:
        src.close()
        print('Dry run complete. No changes written.')
        return

    if not db_layer.is_postgres():
        src.close()
        raise SystemExit('DATABASE_URL must be set to a PostgreSQL connection string.')

    civic_app.init_schema()
    pg_conn = db_layer.get_connection()
    try:
        for table, pk_col in TABLE_ORDER:
            rows = plan[table]
            if not rows:
                continue
            cols = list(rows[0].keys())
            col_list = ', '.join(cols)
            placeholders = ', '.join(['%s'] * len(cols))
            sql = f'INSERT INTO {table} ({col_list}) VALUES ({placeholders}) ON CONFLICT DO NOTHING'
            for r in rows:
                pg_conn.execute(sql, tuple(r[c] for c in cols))
            pg_conn.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', '{pk_col}'), COALESCE((SELECT MAX({pk_col}) FROM {table}), 1))"
            )
        pg_conn.commit()
        print('Migration committed successfully.')
    except Exception:
        pg_conn.rollback()
        raise
    finally:
        db_layer.release_connection(pg_conn)
        src.close()


if __name__ == '__main__':
    main()
