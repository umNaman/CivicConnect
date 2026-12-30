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

    # Representative forwards issue
    seeded_client.post('/api/auth/login', json={'email': 'priya@civic.org', 'password': 'password123'})
    fwd = seeded_client.put(f'/api/posts/{tid}', json={'status': 'Forwarded to Authority'})
    assert fwd.status_code == 200

    # Cross-community Representative cannot moderate community 2
    seeded_client.post('/api/communities/join', json={'community_id': 2})
    cross = seeded_client.put('/api/posts/SCP-1055', json={'status': 'Forwarded to Authority'})
    assert cross.status_code == 403

    # Authority assigns, progresses, and resolves (requires proof)
    seeded_client.post('/api/auth/login', json={'email': 'inspector@civic.org', 'password': 'password123'})
    assert seeded_client.put(f'/api/posts/{tid}', json={'status': 'Assigned'}).status_code == 200
    assert seeded_client.put(f'/api/posts/{tid}', json={'status': 'In Progress'}).status_code == 200
    assert seeded_client.put(f'/api/posts/{tid}', json={'status': 'Resolved'}).status_code == 400
    assert seeded_client.put(f'/api/posts/{tid}', json={'status': 'Resolved', 'after_image': 'https://example.com/fixed.jpg'}).status_code == 200

    # Original author verifies resolution -> Closed
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    ver = seeded_client.post(f'/api/posts/{tid}/verify', json={'verification': 'resolved'})
    assert ver.status_code == 200
    assert ver.get_json()['status'] == 'Closed'
