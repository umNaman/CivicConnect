def test_initiative_scheduling_volunteering_and_completion(seeded_client):
    # Resident creates proposal in community 1
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    prop = seeded_client.post('/api/posts', json={
        'type': 'PROPOSAL',
        'title': 'Solar Bench Installation',
        'description': 'Install 4 solar charging benches',
        'category': 'Environment',
        'public_location': 'Central Park',
        'community_id': 1,
    })
    assert prop.status_code == 201
    tid = prop.get_json()['tracking_id']

    # Representative requests permission
    seeded_client.post('/api/auth/login', json={'email': 'priya@civic.org', 'password': 'password123'})
    assert seeded_client.put(f'/api/posts/{tid}', json={'status': 'Permission Requested'}).status_code == 200

    # Authority approves proposal
    seeded_client.post('/api/auth/login', json={'email': 'inspector@civic.org', 'password': 'password123'})
    assert seeded_client.put(f'/api/posts/{tid}', json={'status': 'Approved'}).status_code == 200

    # Representative schedules initiative with capacity 1
    seeded_client.post('/api/auth/login', json={'email': 'priya@civic.org', 'password': 'password123'})
    sched = seeded_client.post('/api/initiatives', json={
        'tracking_id': tid,
        'date_time': 'Sat, 10 Oct • 8:00 AM',
        'volunteers_needed': 1,
    })
    assert sched.status_code == 201
    init_id = sched.get_json()['id']

    # Duplicate schedule blocked
    dup_sched = seeded_client.post('/api/initiatives', json={
        'tracking_id': tid,
        'date_time': 'Sat, 10 Oct • 8:00 AM',
        'volunteers_needed': 1,
    })
    assert dup_sched.status_code == 409

    # Resident joins as volunteer
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    assert seeded_client.post(f'/api/initiatives/{init_id}/join').status_code == 200
    assert seeded_client.post(f'/api/initiatives/{init_id}/join').status_code == 409

    # Another member blocked when capacity reached
    seeded_client.post('/api/auth/login', json={'email': 'priya@civic.org', 'password': 'password123'})
    assert seeded_client.post(f'/api/initiatives/{init_id}/join').status_code == 409

    # Representative completes initiative
    comp = seeded_client.put(f'/api/initiatives/{init_id}/complete', json={'completion_proof': 'https://example.com/done.jpg'})
    assert comp.status_code == 200
    assert comp.get_json()['status'] == 'Completed'
