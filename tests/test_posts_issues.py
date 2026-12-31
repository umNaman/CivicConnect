def test_issue_lifecycle_privacy_and_permissions(seeded_client):
    # Non-member cannot post to community 3
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    forbidden = seeded_client.post('/api/posts', json={
        'type': 'ISSUE',
        'title': 'Broken gate',
        'description': 'Gate hinge broken',
        'category': 'Roads',
        'public_location': 'Main Gate',
        'exact_location': 'Flat 101 Private Lane',
        'community_id': 3,
    })
    assert forbidden.status_code == 403

    # SVG XSS image rejected
    bad_img = seeded_client.post('/api/posts', json={
        'type': 'ISSUE',
        'title': 'Broken gate',
        'description': 'Gate hinge broken',
        'category': 'Roads',
        'public_location': 'Main Gate',
        'community_id': 1,
        'before_image': 'data:image/svg+xml;base64,PHN2Zz4=',
    })
    assert bad_img.status_code == 400

    # Member creates issue in community 1
    created = seeded_client.post('/api/posts', json={
        'type': 'ISSUE',
        'title': 'Water pipe leak',
        'description': 'Continuous leak',
        'category': 'Water',
        'public_location': 'Near Park, Sector 12',
        'exact_location': 'House 44 Basement Valve',
        'community_id': 1,
    })
    assert created.status_code == 201
    tid = created.get_json()['tracking_id']

    # Guest cannot see exact_location
    seeded_client.post('/api/auth/logout')
    guest_view = seeded_client.get(f'/api/posts/{tid}').get_json()
    assert guest_view['exact_location'] is None
    assert guest_view['public_location'] == 'Near Park, Sector 12'
    assert guest_view['community_name'] == 'Green Park Society'

    # Authority/Representative triage endpoint is removed
    seeded_client.post('/api/auth/login', json={'email': 'priya@civic.org', 'password': 'password123'})
    assert seeded_client.put(f'/api/posts/{tid}', json={'status': 'Forwarded to Authority'}).status_code == 404
    seeded_client.post('/api/auth/login', json={'email': 'inspector@civic.org', 'password': 'password123'})
    assert seeded_client.put(f'/api/posts/{tid}', json={'status': 'Resolved', 'after_image': 'https://example.com/fixed.jpg'}).status_code == 404


def test_general_public_issue_and_community_feed_scoping(seeded_client):
    # Resident with zero communities can immediately publish a General Public issue
    seeded_client.post('/api/auth/register', json={
        'name': 'Solo Resident',
        'email': 'solo@example.com',
        'password': 'password123',
    })
    pub = seeded_client.post('/api/posts', json={
        'type': 'ISSUE',
        'title': 'Broken Streetlight Near Metro',
        'description': 'Dark footpath outside station',
        'category': 'Electricity',
        'public_location': 'Indirapuram Metro Gate',
        'lat': 28.6415,
        'lng': 77.3714,
    })
    assert pub.status_code == 201
    tid = pub.get_json()['tracking_id']
    pid = pub.get_json()['id']

    # Visible in public scope, all scope, single detail, stats, and map
    detail = seeded_client.get(f'/api/posts/{tid}').get_json()
    assert detail['community_id'] is None
    assert detail['community_name'] == 'General Public'
    assert any(p['tracking_id'] == tid for p in seeded_client.get('/api/posts?scope=public').get_json())
    assert any(p['tracking_id'] == tid for p in seeded_client.get('/api/posts?scope=all').get_json())
    assert any(i.get('tracking_id') == tid for i in seeded_client.get('/api/map-items?scope=public').get_json())
    assert seeded_client.get('/api/stats').get_json()['active_issues'] >= 1

    # Another Resident who only follows Community 1 can support & comment on General Public issue
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    assert seeded_client.post(f'/api/posts/{tid}/support').status_code == 200
    assert seeded_client.post(f'/api/posts/{pid}/comments', json={'content': 'Affected too!'}).status_code == 201

    # Default feed (scope=following) includes followed communities (1, 2) AND General Public (None), excludes Community 3
    default_feed = seeded_client.get('/api/posts').get_json()
    assert all(p['community_id'] in (1, 2, None) for p in default_feed)
    assert any(p['tracking_id'] == tid for p in default_feed)
    assert not any(p['community_id'] == 3 for p in default_feed)

    # Map scope=following matches identical visibility rules
    map_following = seeded_client.get('/api/map-items?scope=following').get_json()
    map_issues = [i for i in map_following if i['type'] == 'ISSUE']
    assert all(i['community_id'] in (1, 2, None) for i in map_issues)
    assert any(i.get('tracking_id') == tid for i in map_issues)

    # Closest sorting keeps null-coord items last instead of treating them as (0, 0)
    no_coord = seeded_client.post('/api/posts', json={
        'type': 'ISSUE',
        'title': 'No Coords Public Issue',
        'description': 'Manual text only',
        'category': 'Roads',
        'public_location': 'Local Lane',
    })
    nc_tid = no_coord.get_json()['tracking_id']
    sorted_pub = seeded_client.get('/api/posts?scope=public&sort=closest&lat=28.641&lng=77.371').get_json()
    assert sorted_pub[0]['tracking_id'] == tid
    assert sorted_pub[-1]['tracking_id'] == nc_tid
    assert sorted_pub[-1]['distance_km'] is None
