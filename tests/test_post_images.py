import io


# Minimal valid magic-byte payloads for JPEG, PNG, and WebP
JPEG_BYTES = b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9'
PNG_BYTES = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde'
WEBP_BYTES = b'RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00\x30\x01\x00\x9d\x01\x2a\x01\x00\x01\x00\x00\x00'


def _register_resident(client, email='photo.resident@example.com'):
    resp = client.post('/api/auth/register', json={
        'name': 'Photo Resident',
        'email': email,
        'password': 'StrongPassword123!',
    })
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()['user']


def _set_cloudinary_env(monkeypatch):
    monkeypatch.setenv('CLOUDINARY_CLOUD_NAME', 'test-cloud')
    monkeypatch.setenv('CLOUDINARY_API_KEY', 'test-key')
    monkeypatch.setenv('CLOUDINARY_API_SECRET', 'test-secret')


def _clear_cloudinary_env(monkeypatch):
    monkeypatch.delenv('CLOUDINARY_CLOUD_NAME', raising=False)
    monkeypatch.delenv('CLOUDINARY_API_KEY', raising=False)
    monkeypatch.delenv('CLOUDINARY_API_SECRET', raising=False)


def _issue_form_data(images=None, **overrides):
    data = {
        'type': 'ISSUE',
        'title': 'Broken streetlight near park',
        'description': 'The streetlight outside the east gate has been out for three days.',
        'category': 'Electricity',
        'public_location': 'Sector 4 Park, Indirapuram',
        'locality': 'Indirapuram',
        'city': 'Ghaziabad',
    }
    data.update(overrides)
    if images is not None:
        data['images'] = images
    return data


def test_upload_valid_jpeg_png_webp_and_retrieve(test_app, client, monkeypatch):
    _set_cloudinary_env(monkeypatch)
    _register_resident(client)

    uploaded = []
    def fake_upload(raw_bytes, mime_type, public_id):
        uploaded.append((mime_type, public_id, len(raw_bytes)))
        return {
            'image_url': f'https://res.cloudinary.com/test-cloud/image/upload/civicconnect/issues/{public_id}.jpg',
            'storage_key': f'civicconnect/issues/{public_id}',
        }

    monkeypatch.setattr(test_app, 'upload_image_to_cloudinary', fake_upload)

    resp = client.post(
        '/api/posts',
        data=_issue_form_data(images=[
            (io.BytesIO(JPEG_BYTES), 'photo1.jpg'),
            (io.BytesIO(PNG_BYTES), 'photo2.png'),
            (io.BytesIO(WEBP_BYTES), 'photo3.webp'),
        ]),
        content_type='multipart/form-data',
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    body = resp.get_json()
    assert len(uploaded) == 3
    assert [u[0] for u in uploaded] == ['image/jpeg', 'image/png', 'image/webp']
    assert len(body['images']) == 3
    assert all(img['image_url'].startswith('https://res.cloudinary.com/') for img in body['images'])
    assert [img['mime_type'] for img in body['images']] == ['image/jpeg', 'image/png', 'image/webp']

    tid = body['tracking_id']
    # Confirm storage_key persisted in DB
    conn = test_app.db()
    rows = conn.execute('SELECT storage_key, mime_type, file_size FROM post_images ORDER BY id ASC').fetchall()
    conn.close()
    assert len(rows) == 3
    assert all(r['storage_key'].startswith('civicconnect/issues/issue_') for r in rows)

    # GET single post returns images without exposing storage_key
    detail = client.get(f'/api/posts/{tid}')
    assert detail.status_code == 200
    detail_images = detail.get_json()['images']
    assert len(detail_images) == 3
    assert 'storage_key' not in detail_images[0]

    # GET list endpoint returns images too
    listing = client.get('/api/posts?scope=all')
    assert listing.status_code == 200
    items = listing.get_json()
    matched = [item for item in items if item['tracking_id'] == tid]
    assert len(matched) == 1
    assert len(matched[0]['images']) == 3


def test_reject_disguised_non_image_content(test_app, client, monkeypatch):
    _set_cloudinary_env(monkeypatch)
    _register_resident(client)

    called = False
    def fake_upload(*args, **kwargs):
        nonlocal called
        called = True
        return {'image_url': 'https://example.com/x.jpg', 'storage_key': 'x'}

    monkeypatch.setattr(test_app, 'upload_image_to_cloudinary', fake_upload)

    fake_jpg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    resp = client.post(
        '/api/posts',
        data=_issue_form_data(images=[(io.BytesIO(fake_jpg), 'evil.jpg')]),
        content_type='multipart/form-data',
    )
    assert resp.status_code == 400
    assert not called


def test_reject_oversized_image(test_app, client, monkeypatch):
    _set_cloudinary_env(monkeypatch)
    _register_resident(client)

    called = False
    def fake_upload(*args, **kwargs):
        nonlocal called
        called = True
        return {'image_url': 'https://example.com/x.jpg', 'storage_key': 'x'}

    monkeypatch.setattr(test_app, 'upload_image_to_cloudinary', fake_upload)

    oversized = JPEG_BYTES + b'\x00' * (test_app.MAX_ISSUE_IMAGE_BYTES + 1)
    resp = client.post(
        '/api/posts',
        data=_issue_form_data(images=[(io.BytesIO(oversized), 'huge.jpg')]),
        content_type='multipart/form-data',
    )
    assert resp.status_code == 400
    assert not called


def test_reject_more_than_three_images(test_app, client, monkeypatch):
    _set_cloudinary_env(monkeypatch)
    _register_resident(client)

    called = False
    def fake_upload(*args, **kwargs):
        nonlocal called
        called = True
        return {'image_url': 'https://example.com/x.jpg', 'storage_key': 'x'}

    monkeypatch.setattr(test_app, 'upload_image_to_cloudinary', fake_upload)

    resp = client.post(
        '/api/posts',
        data=_issue_form_data(images=[
            (io.BytesIO(JPEG_BYTES), f'img{i}.jpg') for i in range(4)
        ]),
        content_type='multipart/form-data',
    )
    assert resp.status_code == 400
    assert not called


def test_unauthenticated_upload_rejected(test_app, client, monkeypatch):
    _set_cloudinary_env(monkeypatch)

    called = False
    def fake_upload(*args, **kwargs):
        nonlocal called
        called = True
        return {'image_url': 'https://example.com/x.jpg', 'storage_key': 'x'}

    monkeypatch.setattr(test_app, 'upload_image_to_cloudinary', fake_upload)

    resp = client.post(
        '/api/posts',
        data=_issue_form_data(images=[(io.BytesIO(JPEG_BYTES), 'photo.jpg')]),
        content_type='multipart/form-data',
    )
    assert resp.status_code == 401
    assert not called


def test_missing_cloudinary_credentials_returns_503(test_app, client, monkeypatch):
    _clear_cloudinary_env(monkeypatch)
    _register_resident(client)

    resp = client.post(
        '/api/posts',
        data=_issue_form_data(images=[(io.BytesIO(JPEG_BYTES), 'photo.jpg')]),
        content_type='multipart/form-data',
    )
    assert resp.status_code == 503

    conn = test_app.db()
    post_count = conn.execute('SELECT COUNT(*) AS c FROM posts').fetchone()['c']
    img_count = conn.execute('SELECT COUNT(*) AS c FROM post_images').fetchone()['c']
    conn.close()
    assert post_count == 0
    assert img_count == 0


def test_partial_upload_failure_cleans_up_and_creates_no_post(test_app, client, monkeypatch):
    _set_cloudinary_env(monkeypatch)
    _register_resident(client)

    calls = {'count': 0}
    deleted = []

    def fake_upload(raw_bytes, mime_type, public_id):
        calls['count'] += 1
        if calls['count'] == 2:
            raise RuntimeError('Simulated Cloudinary outage')
        return {
            'image_url': f'https://res.cloudinary.com/test-cloud/image/upload/{public_id}.jpg',
            'storage_key': f'civicconnect/issues/{public_id}',
        }

    def fake_delete(storage_key):
        deleted.append(storage_key)

    monkeypatch.setattr(test_app, 'upload_image_to_cloudinary', fake_upload)
    monkeypatch.setattr(test_app, 'delete_cloudinary_asset', fake_delete)

    resp = client.post(
        '/api/posts',
        data=_issue_form_data(images=[
            (io.BytesIO(JPEG_BYTES), 'first.jpg'),
            (io.BytesIO(PNG_BYTES), 'second.png'),
        ]),
        content_type='multipart/form-data',
    )
    assert resp.status_code == 502
    assert len(deleted) == 1
    assert deleted[0].startswith('civicconnect/issues/issue_')

    conn = test_app.db()
    post_count = conn.execute('SELECT COUNT(*) AS c FROM posts').fetchone()['c']
    img_count = conn.execute('SELECT COUNT(*) AS c FROM post_images').fetchone()['c']
    conn.close()
    assert post_count == 0
    assert img_count == 0


def test_db_insert_failure_cleans_up_uploaded_assets(test_app, client, monkeypatch):
    _set_cloudinary_env(monkeypatch)
    _register_resident(client)

    deleted = []

    def fake_upload(raw_bytes, mime_type, public_id):
        return {
            'image_url': f'https://res.cloudinary.com/test-cloud/image/upload/{public_id}.jpg',
            'storage_key': f'civicconnect/issues/{public_id}',
        }

    def fake_delete(storage_key):
        deleted.append(storage_key)

    monkeypatch.setattr(test_app, 'upload_image_to_cloudinary', fake_upload)
    monkeypatch.setattr(test_app, 'delete_cloudinary_asset', fake_delete)

    # Force a database failure when inserting into post_images
    orig_db = test_app.db
    class FailingConnWrapper:
        def __init__(self, inner):
            self._inner = inner
        def execute(self, sql, params=()):
            if 'INSERT INTO post_images' in sql:
                raise RuntimeError('Simulated DB error on post_images insert')
            return self._inner.execute(sql, params)
        def __getattr__(self, name):
            return getattr(self._inner, name)

    monkeypatch.setattr(test_app, 'db', lambda: FailingConnWrapper(orig_db()))

    resp = client.post(
        '/api/posts',
        data=_issue_form_data(images=[(io.BytesIO(JPEG_BYTES), 'only.jpg')]),
        content_type='multipart/form-data',
    )
    assert resp.status_code == 500
    assert len(deleted) == 1
    assert deleted[0].startswith('civicconnect/issues/issue_')

    conn = orig_db()
    post_count = conn.execute('SELECT COUNT(*) AS c FROM posts').fetchone()['c']
    img_count = conn.execute('SELECT COUNT(*) AS c FROM post_images').fetchone()['c']
    conn.close()
    assert post_count == 0
    assert img_count == 0


def test_json_issue_without_images_still_works(test_app, client):
    _register_resident(client)
    resp = client.post('/api/posts', json={
        'type': 'ISSUE',
        'title': 'Pothole near bus stop',
        'description': 'Deep pothole making cycling unsafe.',
        'category': 'Roads',
        'public_location': 'Vaishali Sector 4',
    })
    assert resp.status_code == 201, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body['images'] == []
    detail = client.get(f"/api/posts/{body['tracking_id']}")
    assert detail.status_code == 200
    assert detail.get_json()['images'] == []
