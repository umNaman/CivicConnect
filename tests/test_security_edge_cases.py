import sqlite3
import db as db_layer
from scripts.migrate_sqlite_to_pg import build_filtered_plan


def test_postgres_ensure_column_rolls_back_on_error(test_app, monkeypatch):
    """Simulate a PostgreSQL ALTER TABLE failure and verify rollback prevents aborted transaction."""
    calls = {'rollbacks': 0, 'commits': 0}

    class FakePgConn:
        def execute(self, sql, params=()):
            if 'information_schema.columns' in sql:
                return type('Cur', (), {'fetchone': lambda self: None})()
            if sql.startswith('ALTER TABLE'):
                raise RuntimeError('simulated pg error')
            return type('Cur', (), {'fetchone': lambda self: None, 'fetchall': lambda self: []})()

        def rollback(self):
            calls['rollbacks'] += 1

        def commit(self):
            calls['commits'] += 1

        def close(self):
            pass

    fake_conn = FakePgConn()
    monkeypatch.setattr(db_layer, 'is_postgres', lambda: True)
    monkeypatch.setattr(test_app, 'db', lambda: fake_conn)
    monkeypatch.setattr(db_layer, 'execute_ddl_statements', lambda conn, stmts: None)

    test_app.init_schema()
    assert calls['rollbacks'] > 0
    assert calls['commits'] >= 1


def test_promote_authority_cli_bootstrap(test_app):
    client = test_app.app.test_client()
    res = client.post('/api/auth/register', json={
        'name': 'First Admin',
        'email': 'admin@civic.local',
        'password': 'password123',
        'role': 'Authority',
    })
    assert res.status_code == 201
    assert res.get_json()['user']['role'] == 'Resident'

    runner = test_app.app.test_cli_runner()
    bad = runner.invoke(args=['promote-authority', 'missing@civic.local'])
    assert bad.exit_code != 0

    good = runner.invoke(args=['promote-authority', 'admin@civic.local'])
    assert good.exit_code == 0
    assert 'Promoted admin@civic.local to Authority' in good.output

    me = client.get('/api/auth/me').get_json()['user']
    assert me['role'] == 'Authority'


def test_connection_cleanup_after_route_exception(seeded_app, monkeypatch):
    tracked = []
    orig_get_conn = db_layer.get_connection

    def spy_get_conn():
        conn = orig_get_conn()
        tracked.append(conn)
        return conn

    def boom(*args, **kwargs):
        raise RuntimeError('simulated route failure')

    monkeypatch.setattr(seeded_app, 'db', spy_get_conn)
    monkeypatch.setattr(seeded_app, 'calculate_priority_and_sla', boom)

    seeded_app.app.config['PROPAGATE_EXCEPTIONS'] = False
    client = seeded_app.app.test_client()
    resp = client.get('/api/posts')
    assert resp.status_code == 500
    assert len(tracked) == 1
    assert tracked[0]._closed is True


def test_invalid_and_null_community_id_query_params(seeded_client):
    for ep in ('/api/posts', '/api/initiatives', '/api/stats'):
        assert seeded_client.get(f'{ep}?community_id=null').status_code == 200
        assert seeded_client.get(f'{ep}?community_id=undefined').status_code == 200
        assert seeded_client.get(f'{ep}?community_id=abc').status_code == 400


def test_invalid_volunteers_needed_in_schedule_initiative(seeded_client):
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    prop = seeded_client.post('/api/posts', json={
        'type': 'PROPOSAL',
        'title': 'New Garden',
        'description': 'Add garden',
        'category': 'Environment',
        'public_location': 'Park',
        'community_id': 1,
    })
    tid = prop.get_json()['tracking_id']

    seeded_client.post('/api/auth/login', json={'email': 'priya@civic.org', 'password': 'password123'})
    seeded_client.put(f'/api/posts/{tid}', json={'status': 'Permission Requested'})
    seeded_client.post('/api/auth/login', json={'email': 'inspector@civic.org', 'password': 'password123'})
    seeded_client.put(f'/api/posts/{tid}', json={'status': 'Approved'})

    seeded_client.post('/api/auth/login', json={'email': 'priya@civic.org', 'password': 'password123'})
    assert seeded_client.post(f'/api/posts/{tid}/schedule-initiative', json={'volunteers_needed': 'abc'}).status_code == 400
    assert seeded_client.post(f'/api/posts/{tid}/schedule-initiative', json={'volunteers_needed': 0}).status_code == 400


def test_migration_filtering_prevents_orphaned_child_rows(seeded_app, tmp_path):
    # Create a real non-demo user + post in the seeded DB, then run build_filtered_plan(exclude_demo=True)
    client = seeded_app.app.test_client()
    client.post('/api/auth/register', json={'name': 'Real Resident', 'email': 'real@resident.org', 'password': 'password123', 'community_id': 1})
    client.post('/api/posts', json={'type': 'ISSUE', 'title': 'Real Issue', 'description': 'Desc', 'category': 'Roads', 'public_location': 'Gate 5', 'community_id': 1})

    src = sqlite3.connect(f'file:{seeded_app.DB_PATH}?mode=ro', uri=True)
    src.row_factory = sqlite3.Row
    plan = build_filtered_plan(src, exclude_demo=True)
    src.close()

    kept_users = {r['id'] for r in plan['users']}
    kept_posts = {r['id'] for r in plan['posts']}
    kept_inits = {r['id'] for r in plan['initiatives']}
    kept_discs = {r['id'] for r in plan['community_discussions']}

    assert all(r['email'] == 'real@resident.org' for r in plan['users'])
    assert all(r['user_id'] in kept_users for r in plan['user_communities'])
    assert all(r['post_id'] in kept_posts and r['user_id'] in kept_users for r in plan['post_support'])
    assert all(r['post_id'] in kept_posts and r['user_id'] in kept_users for r in plan['comments'])
    assert all(r['initiative_id'] in kept_inits and r['user_id'] in kept_users for r in plan['initiative_volunteers'])
    assert all(r['discussion_id'] in kept_discs and r['user_id'] in kept_users for r in plan['discussion_replies'])
    assert all(r['discussion_id'] in kept_discs and r['user_id'] in kept_users for r in plan['discussion_upvotes'])


def test_rate_limiting_returns_429(seeded_app, seeded_client):
    seeded_app.app.config['ENFORCE_RATE_LIMIT_IN_TESTS'] = True
    for i in range(20):
        r = seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'wrongpassword'})
        assert r.status_code == 401
    blocked = seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'wrongpassword'})
    assert blocked.status_code == 429


def test_map_privacy_impact_and_secondary_services(seeded_client):
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    seeded_client.post('/api/posts', json={
        'type': 'ISSUE',
        'title': 'Private Corner Issue',
        'description': 'Desc',
        'category': 'Water',
        'public_location': 'Sector 12 Park',
        'exact_location': 'Flat 99 Secret',
        'lat': 28.536491,
        'lng': 77.391492,
        'community_id': 1,
    })

    items = seeded_client.get('/api/map-items').get_json()
    issue_items = [i for i in items if i.get('title') == 'Private Corner Issue']
    assert len(issue_items) == 1
    assert issue_items[0]['lat'] == round(28.536491, 3)
    assert issue_items[0]['lng'] == round(77.391492, 3)

    impact = seeded_client.get('/api/user/impact')
    assert impact.status_code == 200
    assert impact.get_json()['volunteering_hours'] == 7.5

    apt = seeded_client.post('/api/appointments', json={'department': 'Water', 'date': '2026-10-01', 'time': '10:00'})
    assert apt.status_code == 201
    pay = seeded_client.post('/api/payments', json={'service': 'Water Tax', 'reference_no': 'REF-1', 'amount': 100})
    assert pay.status_code == 201
