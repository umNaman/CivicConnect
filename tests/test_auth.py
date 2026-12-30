import os
import db as db_layer


def test_clean_schema_starts_with_zero_records(client):
    if 'TEST_DATABASE_URL' not in os.environ:
        assert db_layer.is_postgres() is False
    stats = client.get('/api/stats').get_json()
    assert stats['active_issues'] == 0
    assert stats['active_initiatives'] == 0
    assert stats['pending_permissions'] == 0
    assert stats['volunteering_hours'] == 0.0
    assert client.get('/api/communities').get_json() == []
    assert client.get('/api/posts').get_json() == []
    assert client.get('/api/initiatives').get_json() == []


def test_register_without_community_and_login_flow(client):
    res = client.post(
        '/api/auth/register',
        json={
            'name': 'Maya Lin',
            'email': 'maya@example.com',
            'password': 'strongpassword123',
            'role': 'Authority',  # Must be ignored and forced to Resident
        },
    )
    assert res.status_code == 201
    data = res.get_json()
    assert data['user']['role'] == 'Resident'
    assert data['user']['community_id'] is None
    assert data['user']['communities'] == []
    assert data['csrf_token']

    me = client.get('/api/auth/me').get_json()
    assert me['user']['email'] == 'maya@example.com'

    assert client.post('/api/auth/logout').status_code == 200
    assert client.get('/api/auth/me').get_json()['user'] is None

    bad_login = client.post('/api/auth/login', json={'email': 'maya@example.com', 'password': 'wrongpassword'})
    assert bad_login.status_code == 401

    good_login = client.post('/api/auth/login', json={'email': 'maya@example.com', 'password': 'strongpassword123'})
    assert good_login.status_code == 200
    with db_layer.db_session() as conn:
        row = conn.execute('SELECT last_login_at FROM users WHERE email=?', ('maya@example.com',)).fetchone()
        assert row['last_login_at']


def test_registration_validation_and_duplicate_email(client):
    assert client.post('/api/auth/register', json={'name': 'A', 'email': 'bad-email', 'password': 'password123'}).status_code == 400
    assert client.post('/api/auth/register', json={'name': 'A', 'email': 'a@example.com', 'password': 'short'}).status_code == 400
    assert client.post('/api/auth/register', json={'name': 'A', 'email': 'a@example.com', 'password': 'password123'}).status_code == 201
    dup = client.post('/api/auth/register', json={'name': 'A', 'email': 'a@example.com', 'password': 'password123'})
    assert dup.status_code == 400


def test_csrf_protection_blocks_missing_token_and_allows_valid_token(seeded_app, seeded_client):
    seeded_app.app.config['ENFORCE_CSRF_IN_TESTS'] = True
    login = seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    assert login.status_code == 200
    token = login.get_json()['csrf_token']

    blocked = seeded_client.post('/api/communities/join', json={'community_id': 3})
    assert blocked.status_code == 403

    allowed = seeded_client.post('/api/communities/join', json={'community_id': 3}, headers={'X-CSRF-Token': token})
    assert allowed.status_code == 200
