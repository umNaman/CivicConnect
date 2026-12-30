def test_comments_discussions_and_voting(seeded_client):
    # Arjun is only in community 2, cannot comment or vote in community 1
    seeded_client.post('/api/auth/login', json={'email': 'arjun@civic.org', 'password': 'password123'})
    assert seeded_client.post('/api/posts/1/comments', json={'content': 'Hello'}).status_code == 403
    assert seeded_client.post('/api/posts/SCP-1042/support').status_code == 403
    assert seeded_client.post('/api/communities/1/discussions', json={'topic': 'T', 'content': 'C'}).status_code == 403

    # Naman is in community 1
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    comm = seeded_client.post('/api/posts/1/comments', json={'content': 'Still dark tonight'})
    assert comm.status_code == 201
    assert len(seeded_client.get('/api/posts/1/comments').get_json()) >= 1

    # Already supported SCP-1042 in seed -> 409; can support SCP-1029 once
    assert seeded_client.post('/api/posts/SCP-1042/support').status_code == 409
    assert seeded_client.post('/api/posts/SCP-1029/support').status_code == 200
    assert seeded_client.post('/api/posts/SCP-1029/support').status_code == 409

    # Create discussion, reply, and upvote (duplicate upvote -> 409)
    disc = seeded_client.post('/api/communities/1/discussions', json={'topic': 'Park Lighting', 'content': 'Add LEDs'})
    assert disc.status_code == 201
    did = disc.get_json()['id']

    rep = seeded_client.post(f'/api/discussions/{did}/replies', json={'content': 'Great idea'})
    assert rep.status_code == 201

    up1 = seeded_client.post(f'/api/discussions/{did}/upvote')
    assert up1.status_code == 200
    assert up1.get_json()['upvotes'] == 1
    assert seeded_client.post(f'/api/discussions/{did}/upvote').status_code == 409
