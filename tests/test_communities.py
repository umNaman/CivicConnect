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


def test_whatsapp_style_community_creation_direct_join_and_suggestions(seeded_client):
    seeded_client.post('/api/auth/login', json={'email': 'naman@civic.org', 'password': 'password123'})
    create = seeded_client.post('/api/communities', json={
        'name': 'Lotus Valley Residents',
        'locality': 'Sector 50',
        'city': 'Noida',
        'description': 'Neighborhood group',
    })
    assert create.status_code == 201
    data = create.get_json()
    cid = data['id']
    assert data['status'] == 'Active'

    # Creator is automatically a member
    me = seeded_client.get('/api/auth/me').get_json()['user']
    assert cid in me['communities']

    # Approval/rejection endpoints are removed
    assert seeded_client.post(f'/api/communities/{cid}/approve').status_code == 404
    assert seeded_client.post(f'/api/communities/{cid}/reject').status_code == 404

    # Duplicate/similar community suggestion endpoint detects match
    similar = seeded_client.get('/api/communities/similar?name=Lotus%20Valley&locality=Sector%2050&city=Noida')
    assert similar.status_code == 200
    matches = similar.get_json()
    assert any(m['id'] == cid for m in matches)

    # Another Resident can immediately discover and join without approval
    seeded_client.post('/api/auth/register', json={
        'name': 'New Neighbour',
        'email': 'neighbour@example.com',
        'password': 'password123',
    })
    assert any(c['id'] == cid and c['status'] == 'Active' for c in seeded_client.get('/api/communities').get_json())
    join_res = seeded_client.post('/api/communities/join', json={'community_id': cid})
    assert join_res.status_code == 200
    assert cid in join_res.get_json()['communities']


def test_legacy_pending_normalized_in_auth_me(seeded_app, seeded_client):
    seeded_client.post('/api/auth/register', json={'name': 'Legacy User', 'email': 'legacy@example.com', 'password': 'password123'})
    conn = seeded_app.db()
    cid = conn.execute(
        "INSERT INTO communities(name, location, locality, city, lat, lng, description, member_count, created_at, status) "
        "VALUES('Old Pending Group','Sec 9, Noida','Sec 9','Noida',28.5,77.3,'desc',1,'2026-01-01','Pending') RETURNING id"
    ).fetchone()['id']
    uid = conn.execute("SELECT id FROM users WHERE email='legacy@example.com'").fetchone()['id']
    conn.execute("INSERT INTO user_communities(user_id, community_id, joined_at) VALUES(?,?,?)", (uid, cid, '2026-01-01'))
    conn.commit()
    conn.close()

    me = seeded_client.get('/api/auth/me').get_json()['user']
    joined = [c for c in me['joined_communities'] if c['id'] == cid]
    assert len(joined) == 1
    assert joined[0]['status'] == 'Active'


def test_empty_community_24h_deletion_rejoin_and_safe_archive(seeded_app, seeded_client):
    seeded_client.post('/api/auth/register', json={'name': 'Owner', 'email': 'owner@example.com', 'password': 'password123'})
    create = seeded_client.post('/api/communities', json={'name': 'Temp Group', 'locality': 'Sec 1', 'city': 'Noida'})
    cid = create.get_json()['id']

    # Create a historical post and initiative inside this community
    post = seeded_client.post('/api/posts', json={
        'type': 'ISSUE',
        'title': 'Historical Issue',
        'description': 'Should survive archival',
        'category': 'Roads',
        'public_location': 'Sec 1 Gate',
        'community_id': cid,
    })
    assert post.status_code == 201
    tid = post.get_json()['tracking_id']

    init_res = seeded_client.post('/api/initiatives', json={
        'title': 'Historical Drive',
        'description': 'Should keep attribution',
        'category': 'Environment',
        'location': 'Sec 1 Park',
        'date_time': 'Sun 9 AM',
        'volunteers_needed': 5,
        'community_id': cid,
    })
    assert init_res.status_code == 201
    init_id = init_res.get_json()['id']

    # Cannot delete a community that still has members
    assert seeded_client.delete(f'/api/communities/{cid}').status_code == 409

    # Last member leaves -> scheduled for deletion after 24h (UTC ISO timestamp)
    lv = seeded_client.delete(f'/api/communities/{cid}/leave')
    assert lv.status_code == 200
    assert lv.get_json()['member_count'] == 0
    sched_ts = lv.get_json()['deletion_scheduled_at']
    assert sched_ts and ('+00:00' in sched_ts or sched_ts.endswith('Z'))

    comms = seeded_client.get('/api/communities').get_json()
    target = next(c for c in comms if c['id'] == cid)
    assert target['is_scheduled_for_deletion'] is True
    assert target['status'] == 'Scheduled for Deletion'

    # Cannot bypass 24h grace period via manual DELETE
    assert seeded_client.delete(f'/api/communities/{cid}').status_code == 409

    # Rejoining cancels scheduled deletion and reactivates
    rj = seeded_client.post('/api/communities/join', json={'community_id': cid})
    assert rj.status_code == 200
    assert rj.get_json()['deletion_cancelled'] is True
    target_after = next(c for c in seeded_client.get('/api/communities').get_json() if c['id'] == cid)
    assert target_after['is_scheduled_for_deletion'] is False
    assert target_after['status'] == 'Active'

    # Leave again, simulate grace period elapsed, then archive -> original attribution preserved as "(Archived)"
    assert seeded_client.delete(f'/api/communities/{cid}/leave').status_code == 200
    conn = seeded_app.db()
    conn.execute("UPDATE communities SET deletion_scheduled_at='2020-01-01T00:00:00+00:00' WHERE id=?", (cid,))
    conn.commit()
    conn.close()
    arch = seeded_client.delete(f'/api/communities/{cid}')
    assert arch.status_code == 200
    assert not any(c['id'] == cid for c in seeded_client.get('/api/communities').get_json())

    # Archived community cannot be rejoined, switched to, or used for discussions/new posts
    assert seeded_client.post('/api/communities/join', json={'community_id': cid}).status_code == 404
    assert seeded_client.post('/api/communities/switch', json={'community_id': cid}).status_code == 403
    assert seeded_client.get(f'/api/communities/{cid}/discussions').status_code == 404
    assert seeded_client.post(f'/api/communities/{cid}/discussions', json={'topic': 'T', 'content': 'C'}).status_code == 409

    # Historical post and initiative keep original community_id with "(Archived)" display name
    preserved_post = seeded_client.get(f'/api/posts/{tid}').get_json()
    assert preserved_post['community_id'] == cid
    assert preserved_post['community_name'] == 'Temp Group (Archived)'

    preserved_init = next(i for i in seeded_client.get('/api/initiatives').get_json() if i['id'] == init_id)
    assert preserved_init['community_id'] == cid
    assert preserved_init['community_name'] == 'Temp Group (Archived)'

    # CLI cleanup-empty-communities handles legacy naive timestamps and is idempotent
    create2 = seeded_client.post('/api/communities', json={'name': 'Expired Group', 'locality': 'Sec 2', 'city': 'Noida'})
    cid2 = create2.get_json()['id']
    assert seeded_client.delete(f'/api/communities/{cid2}/leave').status_code == 200
    conn = seeded_app.db()
    conn.execute("UPDATE communities SET deletion_scheduled_at='2020-01-01T00:00' WHERE id=?", (cid2,))
    conn.commit()
    conn.close()
    runner = seeded_app.app.test_cli_runner()
    assert runner.invoke(args=['cleanup-empty-communities']).exit_code == 0
    assert runner.invoke(args=['cleanup-empty-communities']).exit_code == 0
    assert not any(c['id'] == cid2 for c in seeded_client.get('/api/communities').get_json())

    # Attempting to rejoin an expired empty community (before cron runs) archives it and returns 410
    create3 = seeded_client.post('/api/communities', json={'name': 'Expired Direct Rejoin', 'locality': 'Sec 3', 'city': 'Noida'})
    cid3 = create3.get_json()['id']
    assert seeded_client.delete(f'/api/communities/{cid3}/leave').status_code == 200
    conn = seeded_app.db()
    conn.execute("UPDATE communities SET deletion_scheduled_at='2020-01-01T00:00:00+00:00' WHERE id=?", (cid3,))
    conn.commit()
    conn.close()
    assert seeded_client.post('/api/communities/join', json={'community_id': cid3}).status_code == 410
    assert not any(c['id'] == cid3 for c in seeded_client.get('/api/communities').get_json())
