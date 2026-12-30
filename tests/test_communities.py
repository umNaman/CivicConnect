def test_zero_community_exploration_and_membership_lifecycle(seeded_client):
    reg = seeded_client.post('/api/auth/register', json={
        'name': 'Explorer Resident',
        'email': 'explorer@example.com',
        'password': 'password123',
    })
    assert reg.status_code == 201

    # Can explore public approved communities, posts, initiatives, and stats
    assert seeded_client.get('/api/stats').get_json()['active_issues'] > 0
    assert len(seeded_client.get('/api/posts').get_json()) > 0
    assert len(seeded_client.get('/api/initiatives').get_json()) > 0
    assert len(seeded_client.get('/api/communities').get_json()) == 4

    # Join community 1, then community 2, switch, and leave
    join1 = seeded_client.post('/api/communities/join', json={'community_id': 1})
    assert join1.status_code == 200
    assert join1.get_json()['communities'] == [1]

    join2 = seeded_client.post('/api/communities/join', json={'community_id': 2})
    assert join2.status_code == 200
    assert set(join2.get_json()['communities']) == {1, 2}

    sw = seeded_client.post('/api/communities/switch', json={'community_id': 1})
    assert sw.status_code == 200

    lv = seeded_client.delete('/api/communities/1/leave')
    assert lv.status_code == 200
    assert lv.get_json()['communities'] == [2]
    assert lv.get_json()['community_id'] == 2


def test_community_creation_and_authority_approval_workflow(seeded_client):
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    create = seeded_client.post('/api/communities', json={
        'name': 'Lotus Valley RWA',
        'locality': 'Sector 50',
        'city': 'Noida',
        'description': 'Resident group',
        'reason': 'Neighborhood maintenance',
    })
    assert create.status_code == 201
    cid = create.get_json()['id']
    assert create.get_json()['status'] == 'Pending'

    # Resident cannot approve
    assert seeded_client.post(f'/api/communities/{cid}/approve').status_code == 403

    # Authority approves
    seeded_client.post('/api/auth/login', json={'email': 'inspector@civic.org', 'password': 'password123'})
    app_res = seeded_client.post(f'/api/communities/{cid}/approve')
    assert app_res.status_code == 200
    assert app_res.get_json()['status'] == 'Approved'
