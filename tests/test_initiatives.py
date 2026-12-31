def test_society_wide_initiatives_and_resident_creation(seeded_client):
    # Any signed-in Resident can create an independent society-wide initiative (no Authority/proposal gate)
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    created = seeded_client.post('/api/initiatives', json={
        'title': 'Solar Bench Cleanup Drive',
        'description': 'Clean and paint benches across the city park',
        'category': 'Environment',
        'location': 'Central Park, Noida',
        'city': 'Noida',
        'date_time': 'Sat, 10 Oct • 8:00 AM',
        'volunteers_needed': 1,
        'lat': 28.5355,
        'lng': 77.3910,
    })
    assert created.status_code == 201
    init_id = created.get_json()['id']

    # Community-linked initiative created for Community 3
    comm3_init = seeded_client.post('/api/initiatives', json={
        'title': 'Community 3 Tree Planting',
        'description': 'Plant 50 saplings',
        'category': 'Environment',
        'location': 'Sector 62 Park',
        'city': 'Noida',
        'community_id': 3,
        'date_time': 'Sun, 11 Oct • 7:30 AM',
        'volunteers_needed': 5,
        'lat': 28.6279,
        'lng': 77.3649,
    })
    assert comm3_init.status_code == 201
    comm3_init_id = comm3_init.get_json()['id']

    # Another Resident who only follows Community 1 sees initiatives across ALL communities & independent
    seeded_client.post('/api/auth/register', json={
        'name': 'Comm1 Follower',
        'email': 'comm1only@example.com',
        'password': 'password123',
        'community_id': 1,
    })
    all_inits = seeded_client.get('/api/initiatives').get_json()
    init_ids = {i['id'] for i in all_inits}
    assert init_id in init_ids
    assert comm3_init_id in init_ids

    # That Resident can join Community 3's initiative without joining Community 3
    assert seeded_client.post(f'/api/initiatives/{comm3_init_id}/join').status_code == 200
    assert seeded_client.post(f'/api/initiatives/{comm3_init_id}/join').status_code == 409

    # Capacity limit enforced on the 1-slot initiative
    assert seeded_client.post(f'/api/initiatives/{init_id}/join').status_code == 200
    seeded_client.post('/api/auth/login', json={'email': 'priya@civic.org', 'password': 'password123'})
    assert seeded_client.post(f'/api/initiatives/{init_id}/join').status_code == 409

    # Closest sorting works with valid coordinates only
    sorted_inits = seeded_client.get('/api/initiatives?sort=closest&lat=28.628&lng=77.365').get_json()
    assert sorted_inits[0]['id'] == comm3_init_id
    assert sorted_inits[0]['distance_km'] is not None

    # Geolocated initiatives appear on Activity Map
    map_items = seeded_client.get('/api/map-items?scope=all').get_json()
    assert any(i['type'] == 'INITIATIVE' and i['db_id'] == init_id for i in map_items)
    assert any(i['type'] == 'INITIATIVE' and i['db_id'] == comm3_init_id for i in map_items)

    # Removed completion triage endpoint returns 404
    assert seeded_client.put(f'/api/initiatives/{init_id}/complete', json={'completion_proof': 'https://example.com/done.jpg'}).status_code == 404
