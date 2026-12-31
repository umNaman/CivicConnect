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


def test_privileged_roles_and_promote_cli_removed(test_app):
    client = test_app.app.test_client()
    res = client.post('/api/auth/register', json={
        'name': 'Regular User',
        'email': 'admin@civic.local',
        'password': 'password123',
        'role': 'Authority',
    })
    assert res.status_code == 201
    assert res.get_json()['user']['role'] == 'Resident'

    # promote-authority CLI command has been removed
    runner = test_app.app.test_cli_runner()
    cmd = runner.invoke(args=['promote-authority', 'admin@civic.local'])
    assert cmd.exit_code != 0

    me = client.get('/api/auth/me').get_json()['user']
    assert me['role'] == 'Resident'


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


def test_invalid_volunteers_needed_in_create_initiative(seeded_client):
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    base = {
        'title': 'New Garden',
        'description': 'Add garden',
        'category': 'Environment',
        'location': 'Central Park',
        'date_time': 'Sun, 10 AM',
    }
    assert seeded_client.post('/api/initiatives', json=dict(base, volunteers_needed='abc')).status_code == 400
    assert seeded_client.post('/api/initiatives', json=dict(base, volunteers_needed=0)).status_code == 400
    # Legacy schedule-initiative endpoint returns 404
    assert seeded_client.post('/api/posts/SCP-1055/schedule-initiative', json={'volunteers_needed': 5}).status_code == 404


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

    # Google Places endpoints are also rate-limited
    for _ in range(30):
        seeded_client.get('/api/places/autocomplete?q=Indirapuram')
    assert seeded_client.get('/api/places/autocomplete?q=Indirapuram').status_code == 429
    for _ in range(30):
        seeded_client.get('/api/places/details?place_id=ChIJ1234567890')
    assert seeded_client.get('/api/places/details?place_id=ChIJ1234567890').status_code == 429


def test_photon_helpers_geojson_india_filter_dedupe_and_ranking():
    import shutil
    import subprocess
    if not shutil.which('node'):
        return
    script = r'''
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const code = fs.readFileSync('static/app.js', 'utf8');
const ctx = {
  window: { location: { hash: '' }, dispatchEvent: () => {}, csrfHeaders: h => h },
  document: { getElementById: () => null, addEventListener: () => {} },
  React: { createElement: () => null, useEffect: () => {}, useState: () => [null, () => {}], useRef: () => ({ current: null }), Fragment: 'Fragment' },
  ReactDOM: { createRoot: () => ({ render: () => {} }) },
  CustomEvent: function() {},
  console,
  setTimeout,
  clearTimeout,
  encodeURIComponent,
};
ctx.window = ctx;
vm.runInNewContext(code, ctx);

// 1. Photon URL includes India bbox and optional soft bias
const uNoBias = ctx.buildPhotonSearchUrl('Park Gate', null);
assert(uNoBias.includes('bbox=68.1,6.5,97.4,35.7'), 'Missing India bbox');
assert(!uNoBias.includes('&lat='), 'Should omit lat when center is null');
const uBias = ctx.buildPhotonSearchUrl('Park Gate', { lat: 28.6415, lng: 77.3714 });
assert(uBias.includes('lat=28.6415&lon=77.3714'), 'Missing soft location bias');

// 2. Non-Indian results filtered out, [lng, lat] order preserved, nearby OSM duplicates collapsed
const sample = {
  type: 'FeatureCollection',
  features: [
    { properties: { osm_type: 'N', osm_id: 1, name: 'First Public School', city: 'Ottawa', countrycode: 'CA' }, geometry: { coordinates: [-75.68, 45.40] } },
    { properties: { osm_type: 'N', osm_id: 2, name: 'Border Place', city: 'Lahore', countrycode: 'PK' }, geometry: { coordinates: [74.34, 31.52] } },
    { properties: { osm_type: 'W', osm_id: 3, name: 'Central Park', street: 'Main Road', city: 'Ghaziabad', state: 'Uttar Pradesh', postcode: '201014', countrycode: 'IN' }, geometry: { coordinates: [77.3714, 28.6415] } },
    { properties: { osm_type: 'N', osm_id: 4, name: 'Central Park', street: 'Main Road', city: 'Ghaziabad', state: 'Uttar Pradesh', postcode: '201014', countrycode: 'IN' }, geometry: { coordinates: [77.3716, 28.6416] } },
    { properties: { osm_type: 'W', osm_id: 5, name: 'Phoenix Marketcity', city: 'Bengaluru', state: 'Karnataka', countrycode: 'IN' }, geometry: { coordinates: [77.6966, 12.9958] } },
    { properties: { osm_type: 'N', osm_id: 6, name: 'Invalid Coords', countrycode: 'IN' }, geometry: { coordinates: [999, 28.5] } },
  ]
};
const res = ctx.normalizePhotonResults(sample, 'Phoenix Marketcity Bengaluru', { lat: 28.64, lng: 77.37 });
assert.strictEqual(res.length, 2, 'Expected only 2 deduplicated valid Indian results');
assert.strictEqual(res[0].city, 'Bengaluru', 'Explicit distant city query must rank first');
assert.strictEqual(res[0].lat, 12.9958, 'GeoJSON latitude must come from coordinates[1]');
assert.strictEqual(res[0].lng, 77.6966, 'GeoJSON longitude must come from coordinates[0]');
assert.strictEqual(res[1].city, 'Ghaziabad');
assert(res.every(r => r.provider === 'photon'));
assert(code.includes('countrycodes=in'), 'Nominatim fallback must keep countrycodes=in');

// 3. Typo tolerance: missing letters, extra spaces, phonetic variation, exact > approx, unrelated not promoted
const typoSample = {
  type: 'FeatureCollection',
  features: [
    { properties: { osm_type: 'N', osm_id: 10, name: 'Random Cafe', city: 'Delhi', state: 'Delhi', countrycode: 'IN' }, geometry: { coordinates: [77.21, 28.61] } },
    { properties: { osm_type: 'W', osm_id: 11, name: 'Indirapuram Public School', city: 'Ghaziabad', state: 'Uttar Pradesh', countrycode: 'IN' }, geometry: { coordinates: [77.4182, 28.6463] } },
    { properties: { osm_type: 'W', osm_id: 12, name: 'Indrapuram Gate', city: 'Ghaziabad', state: 'Uttar Pradesh', countrycode: 'IN' }, geometry: { coordinates: [77.4190, 28.6469] } },
  ]
};
const typoRes = ctx.normalizePhotonResults(typoSample, '  indrapuram   public school ', { lat: 28.64, lng: 77.37 });
assert.strictEqual(typoRes[0].display_name.includes('Indirapuram Public School') || typoRes[0].display_name.includes('Indrapuram Gate'), true);
assert.notStrictEqual(typoRes[0].display_name, 'Random Cafe, Delhi', 'Unrelated result must not rank first');
assert.strictEqual(typoRes.length, 3, 'Valid IN results must not be hidden');

// Exact spelling must strictly outrank approximate spelling
const exactScore = ctx.scoreLocationMatch('Indirapuram', 'Indirapuram, Ghaziabad', 'Indirapuram', null, 28.64, 77.37);
const approxScore = ctx.scoreLocationMatch('indrapuram', 'Indirapuram, Ghaziabad', 'Indirapuram', null, 28.64, 77.37);
assert(exactScore > approxScore, 'Exact spelling must rank higher than approximate match');

// Minor spelling mistake & phonetic match in locality names
assert(ctx.scoreLocationMatch('Vaishli', 'Vaishali, Ghaziabad', 'Vaishali', null, 28.64, 77.33) > 0, 'Missing letter should match');
assert(ctx.scoreLocationMatch('Gaziabad', 'Ghaziabad, Uttar Pradesh', 'Ghaziabad', null, 28.66, 77.45) > 0, 'Minor typo should match');
assert(ctx.scoreLocationMatch('Bengaluru', 'Bangaluru, Karnataka', 'Bangaluru', null, 12.97, 77.59) > 0, 'Minor vowel mistake should match');
assert.strictEqual(ctx.scoreLocationMatch('Indrapuram', 'Random Cafe, Delhi', 'Random Cafe', null, 28.61, 77.21), 0, 'Unrelated result should score 0');
console.log('PHOTON_NODE_TESTS_OK');
'''
    proc = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert 'PHOTON_NODE_TESTS_OK' in proc.stdout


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
    assert issue_items[0]['community_name'] == 'Green Park Society'

    # Out-of-range, boolean, empty, and partial coordinates rejected
    for bad_payload in (
        {'lat': 120.0, 'lng': 77.39},
        {'lat': 28.5, 'lng': ''},
        {'lat': True, 'lng': 77.39},
        {'lat': 28.5},
    ):
        resp = seeded_client.post('/api/posts', json=dict({
            'type': 'ISSUE',
            'title': 'Bad Coords',
            'description': 'Desc',
            'category': 'Water',
            'public_location': 'Park',
            'community_id': 1,
        }, **bad_payload))
        assert resp.status_code == 400, f'Expected 400 for {bad_payload}, got {resp.status_code}'

    # Manual issue with omitted coordinates stores None (no silent Noida fallback) and is omitted from map pins
    no_coords = seeded_client.post('/api/posts', json={
        'type': 'ISSUE',
        'title': 'Manual No Coords Issue',
        'description': 'Desc',
        'category': 'Roads',
        'public_location': 'Main Market',
        'community_id': 1,
    })
    assert no_coords.status_code == 201
    nc_tid = no_coords.get_json()['tracking_id']
    nc_detail = seeded_client.get(f'/api/posts/{nc_tid}').get_json()
    assert nc_detail['lat'] is None and nc_detail['lng'] is None
    assert not any(i.get('title') == 'Manual No Coords Issue' for i in seeded_client.get('/api/map-items').get_json())

    # Public vs authorized coordinate rounding & Representative community boundary
    priv_tid = next(i['tracking_id'] for i in items if i.get('title') == 'Private Corner Issue')
    # Author sees unrounded 4+ decimal coordinates and exact_location
    author_detail = seeded_client.get(f'/api/posts/{priv_tid}').get_json()
    assert author_detail['lat'] == 28.536491 and author_detail['exact_location'] == 'Flat 99 Secret'

    # Guest sees 3-decimal rounded coordinates and redacted exact_location
    seeded_client.post('/api/auth/logout')
    guest_detail = seeded_client.get(f'/api/posts/{priv_tid}').get_json()
    assert guest_detail['lat'] == round(28.536491, 3) and guest_detail['lng'] == round(77.391492, 3)
    assert guest_detail['exact_location'] is None

    # Cross-community Representative (Priya joins community 2 as Member) cannot see community 2 exact_location or unrounded coords
    seeded_client.post('/api/auth/login', json={'email': 'priya@civic.org', 'password': 'password123'})
    seeded_client.post('/api/communities/join', json={'community_id': 2})
    cross_detail = seeded_client.get('/api/posts/SCP-1055').get_json()
    assert cross_detail['exact_location'] is None

    # Re-login as Naman for impact check
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})

    impact = seeded_client.get('/api/user/impact')
    assert impact.status_code == 200
    impact_json = impact.get_json()
    assert 'volunteering_hours' not in impact_json
    assert all('hours_logged' not in item for item in impact_json['volunteered_initiatives'])
    assert impact_json['impact_level'] in ('Active Contributor', 'Community Champion')

    # New user with 0 activity does not receive Active Contributor
    seeded_client.post('/api/auth/register', json={'name': 'Zero User', 'email': 'zero@example.com', 'password': 'password123'})
    zero_impact = seeded_client.get('/api/user/impact').get_json()
    assert zero_impact['impact_level'] == 'New Member'

    apt = seeded_client.post('/api/appointments', json={'department': 'Water', 'date': '2026-10-01', 'time': '10:00'})
    assert apt.status_code == 501
    pay = seeded_client.post('/api/payments', json={'service': 'Water Tax', 'reference_no': 'REF-1', 'amount': 100})
    assert pay.status_code == 501

    # Non-dict JSON payloads return 400 (never unhandled 500)
    for ep in ('/api/auth/login', '/api/auth/register', '/api/posts', '/api/communities', '/api/initiatives'):
        for raw_body in ('[]', 'null', '"str"', '{bad'):
            r = seeded_client.post(ep, data=raw_body, content_type='application/json')
            assert r.status_code == 400, f'Expected 400 for {ep} with {raw_body}, got {r.status_code}'

    # Length limits on discussions, replies, and comments
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    assert seeded_client.post('/api/communities/1/discussions', json={'topic': 'T' * 201, 'content': 'ok'}).status_code == 400
    assert seeded_client.post('/api/communities/1/discussions', json={'topic': 'ok', 'content': 'C' * 5001}).status_code == 400
    d_ok = seeded_client.post('/api/communities/1/discussions', json={'topic': 'Valid', 'content': 'Valid content'})
    assert d_ok.status_code == 201
    did = d_ok.get_json()['id']
    assert seeded_client.post(f'/api/discussions/{did}/replies', json={'content': 'R' * 2001}).status_code == 400
    pub = seeded_client.post('/api/posts', json={'type': 'ISSUE', 'title': 'Len Check', 'description': 'Desc', 'public_location': 'Park'})
    assert pub.status_code == 201
    assert seeded_client.post(f"/api/posts/{pub.get_json()['id']}/comments", json={'content': 'C' * 2001}).status_code == 400

    # Cross-community tracking_id linking rejected with 403 for non-member
    seeded_client.post('/api/auth/register', json={'name': 'Outsider', 'email': 'outsider@example.com', 'password': 'password123'})
    cross_init = seeded_client.post('/api/initiatives', json={'tracking_id': 'SCP-1055', 'date_time': 'Sun 9 AM', 'volunteers_needed': 5})
    assert cross_init.status_code == 403
    # General public tracking_id remains linkable by any authenticated Resident
    pub_init = seeded_client.post('/api/initiatives', json={'tracking_id': pub.get_json()['tracking_id'], 'date_time': 'Sun 9 AM', 'volunteers_needed': 5})
    assert pub_init.status_code == 201

    # Maps config never exposes keys; Google Places returns 503 cleanly when unconfigured
    mcfg = seeded_client.get('/api/config/maps').get_json()
    assert 'google_places_enabled' in mcfg
    assert 'api_key' not in mcfg
    if not mcfg['google_places_enabled']:
        assert seeded_client.get('/api/places/autocomplete?q=Indirapuram').status_code == 503
