from dotenv import load_dotenv
load_dotenv(override=False)

from flask import Flask, render_template, request, jsonify, session
import click, os, uuid, re, secrets, time, math, json, io
import urllib.request
import urllib.error
import cloudinary
import cloudinary.uploader
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from werkzeug.security import generate_password_hash, check_password_hash
import db as db_layer

IS_PRODUCTION = (
    os.environ.get('RENDER') == 'true'
    or os.environ.get('FLASK_ENV') == 'production'
    or os.environ.get('ENV') == 'production'
)

app = Flask(__name__)
_secret_key = os.environ.get('SECRET_KEY')
if IS_PRODUCTION and not _secret_key:
    raise RuntimeError('SECRET_KEY environment variable must be set in production.')
app.secret_key = _secret_key or 'dev-only-local-secret-change-in-prod'
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
    WTF_CSRF_ENABLED=True,
)
DB_PATH = db_layer.get_sqlite_path()
db_layer.init_app(app)

_AUTH_RATE_BUCKETS = defaultdict(list)
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
MAX_IMAGE_DATA_URL_LEN = 262144  # 256 KB
MAX_ISSUE_IMAGES = 3
MAX_ISSUE_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_IMAGE_MIMES = {'image/jpeg', 'image/png', 'image/webp'}
GOOGLE_MAPS_API_KEY = os.environ.get('GOOGLE_MAPS_API_KEY', '').strip()


def is_cloudinary_configured():
    return all(
        os.environ.get(name, '').strip()
        for name in ('CLOUDINARY_CLOUD_NAME', 'CLOUDINARY_API_KEY', 'CLOUDINARY_API_SECRET')
    )


def configure_cloudinary():
    cloudinary.config(
        cloud_name=os.environ.get('CLOUDINARY_CLOUD_NAME', '').strip(),
        api_key=os.environ.get('CLOUDINARY_API_KEY', '').strip(),
        api_secret=os.environ.get('CLOUDINARY_API_SECRET', '').strip(),
        secure=True,
    )


def detect_image_mime(raw_bytes):
    """Detect JPEG/PNG/WebP from actual file magic bytes (never trusts filename or browser Content-Type)."""
    if not raw_bytes or len(raw_bytes) < 12:
        return None
    if raw_bytes.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if raw_bytes.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if raw_bytes[:4] == b'RIFF' and raw_bytes[8:12] == b'WEBP':
        return 'image/webp'
    return None


def upload_image_to_cloudinary(raw_bytes, mime_type, public_id):
    configure_cloudinary()
    result = cloudinary.uploader.upload(
        io.BytesIO(raw_bytes),
        public_id=public_id,
        folder='civicconnect/issues',
        resource_type='image',
        overwrite=False,
        unique_filename=False,
    )
    url = str(result.get('secure_url') or '').strip()
    storage_key = str(result.get('public_id') or '').strip()
    if not url or not storage_key:
        raise RuntimeError('Cloudinary returned an incomplete upload response.')
    return {'image_url': url, 'storage_key': storage_key}


def delete_cloudinary_asset(storage_key):
    if not storage_key:
        return
    try:
        configure_cloudinary()
        cloudinary.uploader.destroy(storage_key, resource_type='image', invalidate=True)
    except Exception:
        pass


def attach_post_images(conn, post_dicts):
    """Attach ordered post_images metadata to each post dict in a single batched query."""
    if not post_dicts:
        return
    for item in post_dicts:
        item['images'] = []
    ids = [int(item['id']) for item in post_dicts if item.get('id') is not None]
    if not ids:
        return
    p = db_layer.ph()
    placeholders = ','.join(p for _ in ids)
    rows = conn.execute(
        f'''
        SELECT id, post_id, image_url, mime_type, file_size, created_at
        FROM post_images
        WHERE post_id IN ({placeholders})
        ORDER BY id ASC
        ''',
        ids,
    ).fetchall()
    by_post = {}
    for r in rows:
        d = dict(r)
        by_post.setdefault(d['post_id'], []).append({
            'id': d['id'],
            'image_url': d['image_url'],
            'mime_type': d['mime_type'],
            'file_size': d['file_size'],
            'created_at': d['created_at'],
        })
    for item in post_dicts:
        item['images'] = by_post.get(item.get('id'), [])

POST_COMM_NAME_SQL = "CASE WHEN c.id IS NULL THEN 'General Public' WHEN c.status = 'Archived' THEN c.name || ' (Archived)' ELSE c.name END AS community_name"
INIT_COMM_NAME_SQL = "CASE WHEN c.id IS NULL THEN 'Independent Initiative' WHEN c.status = 'Archived' THEN c.name || ' (Archived)' ELSE c.name END AS community_name"


def utc_now():
    return datetime.now(timezone.utc)


def parse_scheduled_utc(ts_str):
    """Parse stored ISO timestamp as timezone-aware UTC (treats legacy naive timestamps as UTC)."""
    raw = str(ts_str or '').strip()
    if not raw:
        return None
    if raw.endswith('Z'):
        raw = raw[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_community_dict(row):
    """Normalize community status without modifying stored DB rows."""
    item = dict(row)
    raw_status = item.get('status') or 'Approved'
    del_at = (item.get('deletion_scheduled_at') or '').strip()
    is_scheduled = bool(del_at) and int(item.get('member_count') or 0) == 0 and raw_status not in ('Rejected', 'Archived')
    item['deletion_scheduled_at'] = del_at
    item['is_scheduled_for_deletion'] = is_scheduled
    if raw_status in ('Rejected', 'Archived'):
        item['status'] = raw_status
    elif is_scheduled:
        item['status'] = 'Scheduled for Deletion'
    else:
        item['status'] = 'Active'
    return item


def is_community_active_for_writes(row):
    """True when a community can accept new posts, discussions, or initiatives."""
    if not row:
        return False
    norm = normalize_community_dict(row)
    return norm['status'] == 'Active'


def archive_community_safely(conn, cid):
    """Archive an empty community while preserving historical community attribution on posts/initiatives/discussions."""
    p = db_layer.ph()
    conn.execute(f'UPDATE users SET community_id=NULL WHERE community_id={p}', (cid,))
    conn.execute(f"UPDATE communities SET status='Archived', member_count=0, deletion_scheduled_at='' WHERE id={p}", (cid,))


def get_or_create_csrf_token():
    token = session.get('_csrf_token')
    if not token:
        token = secrets.token_urlsafe(32)
        session['_csrf_token'] = token
    return token


@app.before_request
def csrf_protect():
    if not app.config.get('WTF_CSRF_ENABLED', True) or app.config.get('TESTING'):
        if not app.config.get('ENFORCE_CSRF_IN_TESTS'):
            return
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and session.get('user_id'):
        expected = session.get('_csrf_token')
        provided = request.headers.get('X-CSRF-Token')
        if not expected or not provided or not secrets.compare_digest(expected, provided):
            return jsonify({'error': 'Invalid or missing CSRF token.'}), 403


def check_rate_limit(bucket_key, limit=20, window_seconds=300):
    if app.config.get('TESTING') and not app.config.get('ENFORCE_RATE_LIMIT_IN_TESTS'):
        return True
    now = time.time()
    if len(_AUTH_RATE_BUCKETS) > 1000:
        stale = [k for k, ts_list in _AUTH_RATE_BUCKETS.items() if not ts_list or now - ts_list[-1] >= window_seconds]
        for k in stale:
            _AUTH_RATE_BUCKETS.pop(k, None)
    hits = [t for t in _AUTH_RATE_BUCKETS[bucket_key] if now - t < window_seconds]
    if len(hits) >= limit:
        _AUTH_RATE_BUCKETS[bucket_key] = hits
        return False
    hits.append(now)
    _AUTH_RATE_BUCKETS[bucket_key] = hits
    return True


def parse_json_object():
    """Parse request body and require a JSON object (dict). Returns (dict, None) or (None, error_response)."""
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return None, (jsonify({'error': 'Invalid request payload. Expected a JSON object.'}), 400)
    return data, None


def parse_optional_int_arg(name):
    """Parse an optional integer query parameter, treating null/undefined/empty as None."""
    raw = request.args.get(name)
    if raw is None:
        return None
    cleaned = str(raw).strip()
    if not cleaned or cleaned.lower() in ('null', 'undefined', 'none'):
        return None
    return int(cleaned)


def parse_optional_coords(raw_lat, raw_lng):
    """Validate an optional lat/lng pair. Returns (None, None) if both omitted/empty."""
    if raw_lat in (None, '') and raw_lng in (None, ''):
        return None, None
    if raw_lat in (None, '') or raw_lng in (None, '') or isinstance(raw_lat, bool) or isinstance(raw_lng, bool):
        raise ValueError('Both latitude and longitude must be valid numbers when provided.')
    try:
        lat = float(raw_lat)
        lng = float(raw_lng)
    except (TypeError, ValueError):
        raise ValueError('Invalid map coordinates.')
    if not (math.isfinite(lat) and -90.0 <= lat <= 90.0 and math.isfinite(lng) and -180.0 <= lng <= 180.0):
        raise ValueError('Map coordinates are out of valid range.')
    return lat, lng


def haversine_km(lat1, lng1, lat2, lng2):
    """Return great-circle distance in kilometers between two valid coordinates."""
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return r * 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def is_valid_coord_pair(raw_lat, raw_lng):
    try:
        lat, lng = parse_optional_coords(raw_lat, raw_lng)
        return lat is not None and lng is not None
    except ValueError:
        return False


def validate_image_ref(value):
    """Validate optional image URL or safe raster data-URL (blocks SVG/XSS and oversized blobs)."""
    val = str(value or '').strip()
    if not val:
        return ''
    if val.startswith(('https://', 'http://')):
        if len(val) > 500:
            raise ValueError('Image URL exceeds 500 characters.')
        return val
    if re.match(r'^data:image/(png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+$', val):
        if len(val) > MAX_IMAGE_DATA_URL_LEN:
            raise ValueError('Uploaded image exceeds maximum allowed size (256 KB).')
        return val
    raise ValueError('Image must be a valid HTTP(S) URL or PNG/JPEG/WEBP/GIF data URL.')

CATEGORY_SLA_DAYS = {
    'Roads': 5,
    'Water': 3,
    'Sanitation': 2,
    'Electricity': 2,
    'Environment': 7,
    'Parks': 4,
    'General': 3
}
DEFAULT_SLA_DAYS = 3


def db():
    return db_layer.get_connection()


def get_current_user():
    """Helper to retrieve the authenticated user from session."""
    user_id = session.get('user_id')
    if not user_id:
        return None
    p = db_layer.ph()
    conn = db()
    user = conn.execute(f'SELECT id, name, email, role, community_id, avatar FROM users WHERE id={p}', (user_id,)).fetchone()
    conn.close()
    if not user:
        session.clear()
        return None
    result = dict(user)
    # Simplified Resident-only product model: legacy stored roles do not grant privileged access.
    result['role'] = 'Resident'
    return result


def is_community_member(conn, user_id, community_id):
    p = db_layer.ph()
    return conn.execute(
        f'SELECT 1 FROM user_communities WHERE user_id={p} AND community_id={p}',
        (user_id, community_id)
    ).fetchone() is not None


def user_has_any_community(conn, user_id):
    p = db_layer.ph()
    return conn.execute(
        f'SELECT 1 FROM user_communities WHERE user_id={p} LIMIT 1',
        (user_id,)
    ).fetchone() is not None


def is_community_representative(conn, user, community_id):
    """Legacy helper kept inert under the simplified Resident-only product model."""
    return False


def calculate_priority_and_sla(row_dict):
    """Deterministic, transparent SLA and priority calculator (No AI)."""
    days_open = 0
    try:
        created_str = row_dict.get('created_at', '')
        dt = datetime.fromisoformat(created_str)
        days_open = max(0, (datetime.now() - dt).days)
    except Exception:
        days_open = 0

    category = row_dict.get('category', 'General')
    target_days = CATEGORY_SLA_DAYS.get(category, DEFAULT_SLA_DAYS)
    status = row_dict.get('status', 'Submitted')
    verification = row_dict.get('verification_status', 'Pending')
    support = int(row_dict.get('support_count') or 1)

    is_resolved = status in ('Resolved', 'Closed', 'Completed')

    if not is_resolved and days_open > target_days:
        is_overdue = True
        overdue_days = days_open - target_days
        overdue_label = f"Overdue by {overdue_days} day{'s' if overdue_days != 1 else ''}"
    elif not is_resolved and days_open == target_days:
        is_overdue = False
        overdue_days = 0
        overdue_label = "Due today"
    elif not is_resolved:
        is_overdue = False
        overdue_days = 0
        remaining = target_days - days_open
        overdue_label = f"Within target window ({remaining} day{'s' if remaining != 1 else ''} remaining)"
    else:
        is_overdue = False
        overdue_days = 0
        overdue_label = "Resolved within target timeframe" if days_open <= target_days else f"Resolved ({days_open}d)"

    if status == 'Reopened' or verification == 'Reopened':
        priority = 'High'
        reason = 'Citizen flagged issue as still existing (Reopened)'
    elif is_overdue:
        priority = 'High'
        reason = f'Unresolved past {target_days}-day target ({overdue_label})'
    elif support >= 4 or days_open >= 3:
        priority = 'High'
        reason = f'High community impact ({support} citizens confirmed)' if support >= 4 else f'Open for {days_open} days'
    elif support >= 2 or days_open >= 1:
        priority = 'Medium'
        reason = f'Supported by {support} citizens' if support >= 2 else 'Open for over 24 hours'
    else:
        priority = 'Low'
        reason = 'Standard community queue'

    row_dict['priority'] = priority
    row_dict['priority_reason'] = reason
    row_dict['days_open'] = days_open
    row_dict['target_days'] = target_days
    row_dict['is_overdue'] = is_overdue
    row_dict['overdue_days'] = overdue_days
    row_dict['overdue_label'] = overdue_label
    return row_dict


def sanitize_post_privacy(post_dict, current_user=None, conn=None):
    """
    Public Map & Feed Privacy:
    Do not expose a resident's exact home address or precise private complaint location on the public Activity Map or public feeds.
    Only the post author, verified community representatives of that community, and municipal authorities can view exact_location and unrounded coordinates.
    For all public feeds, maps, and search results, location is sanitized to an approximate civic location and coordinates are rounded to 3 decimal places.
    """
    res = dict(post_dict)
    pub_loc = res.get('public_location') or res.get('location') or ''
    locality = res.get('locality') or 'Sector 12'
    city = res.get('city') or 'Noida'

    if not pub_loc:
        pub_loc = f"{locality}, {city}"

    res['location'] = pub_loc
    res['public_location'] = pub_loc

    # Only the post author can view exact_location and unrounded coordinates.
    is_privileged = bool(current_user and current_user.get('id') == res.get('author_id'))

    if not is_privileged:
        res['exact_location'] = None
        for coord_key in ('lat', 'lng'):
            if res.get(coord_key) is not None:
                try:
                    res[coord_key] = round(float(res[coord_key]), 3)
                except (TypeError, ValueError):
                    res[coord_key] = None

    return res


def log_activity(conn, tracking_id, activity_type, description, timestamp=None):
    """Appends an event to the activity history audit log."""
    p = db_layer.ph()
    ts = timestamp or datetime.now().isoformat(timespec='minutes')
    conn.execute(f'''
        INSERT INTO complaint_activities(tracking_id, activity_type, description, created_at)
        VALUES({p},{p},{p},{p})
        ON CONFLICT DO NOTHING
    ''', (tracking_id.upper(), activity_type, description, ts))


def init_schema():
    conn = db()
    p = db_layer.ph()
    pk = 'INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY' if db_layer.is_postgres() else 'INTEGER PRIMARY KEY AUTOINCREMENT'
    real_t = 'DOUBLE PRECISION' if db_layer.is_postgres() else 'REAL'
    ddl_statements = [
        f'''CREATE TABLE IF NOT EXISTS users (
            id {pk},
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'Resident',
            community_id INTEGER DEFAULT NULL,
            avatar TEXT DEFAULT '',
            last_login_at TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )''',
        f'''CREATE TABLE IF NOT EXISTS communities (
            id {pk},
            name TEXT NOT NULL,
            location TEXT NOT NULL,
            locality TEXT NOT NULL,
            city TEXT NOT NULL,
            lat {real_t} DEFAULT 28.5355,
            lng {real_t} DEFAULT 77.3910,
            description TEXT DEFAULT '',
            member_count INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        )''',
        f'''CREATE TABLE IF NOT EXISTS user_communities (
            id {pk},
            user_id INTEGER NOT NULL,
            community_id INTEGER NOT NULL,
            role TEXT NOT NULL DEFAULT 'Member',
            joined_at TEXT NOT NULL,
            UNIQUE(user_id, community_id)
        )''',
        f'''CREATE TABLE IF NOT EXISTS posts (
            id {pk},
            tracking_id TEXT UNIQUE NOT NULL,
            type TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            category TEXT NOT NULL,
            locality TEXT DEFAULT 'Sector 12',
            city TEXT DEFAULT 'Noida',
            location TEXT NOT NULL,
            lat {real_t} DEFAULT 28.5355,
            lng {real_t} DEFAULT 77.3910,
            community_id INTEGER DEFAULT 1,
            author_id INTEGER,
            author_name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Submitted',
            support_count INTEGER DEFAULT 1,
            permission_status TEXT DEFAULT 'None',
            before_image TEXT DEFAULT '',
            after_image TEXT DEFAULT '',
            verification_status TEXT DEFAULT 'Pending',
            created_at TEXT NOT NULL,
            target_days INTEGER DEFAULT 3
        )''',
        f'''CREATE TABLE IF NOT EXISTS post_support (
            id {pk},
            post_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(post_id, user_id)
        )''',
        f'''CREATE TABLE IF NOT EXISTS post_images (
            id {pk},
            post_id INTEGER NOT NULL,
            image_url TEXT NOT NULL,
            storage_key TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )''',
        f'''CREATE TABLE IF NOT EXISTS initiatives (
            id {pk},
            post_id INTEGER,
            community_id INTEGER DEFAULT 1,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            category TEXT NOT NULL,
            locality TEXT DEFAULT 'Sector 12',
            city TEXT DEFAULT 'Noida',
            location TEXT NOT NULL,
            lat {real_t} DEFAULT 28.5355,
            lng {real_t} DEFAULT 77.3910,
            date_time TEXT NOT NULL,
            volunteers_needed INTEGER DEFAULT 10,
            volunteers_joined INTEGER DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'Scheduled',
            image_url TEXT DEFAULT '',
            completion_proof TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )''',
        f'''CREATE TABLE IF NOT EXISTS initiative_volunteers (
            id {pk},
            initiative_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            hours_logged {real_t} DEFAULT 0,
            joined_at TEXT NOT NULL,
            UNIQUE(initiative_id, user_id)
        )''',
        f'''CREATE TABLE IF NOT EXISTS comments (
            id {pk},
            post_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            user_name TEXT NOT NULL,
            user_role TEXT NOT NULL DEFAULT 'Resident',
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )''',
        f'''CREATE TABLE IF NOT EXISTS complaint_activities (
            id {pk},
            tracking_id TEXT NOT NULL,
            activity_type TEXT NOT NULL,
            description TEXT NOT NULL,
            created_at TEXT NOT NULL
        )''',
        f'''CREATE TABLE IF NOT EXISTS community_discussions (
            id {pk},
            community_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            user_name TEXT NOT NULL,
            topic TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            upvotes INTEGER DEFAULT 0
        )''',
        f'''CREATE TABLE IF NOT EXISTS discussion_replies (
            id {pk},
            discussion_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            user_name TEXT NOT NULL,
            user_role TEXT NOT NULL DEFAULT 'Resident',
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )''',
        f'''CREATE TABLE IF NOT EXISTS discussion_upvotes (
            id {pk},
            discussion_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(discussion_id, user_id)
        )''',
        f'''CREATE TABLE IF NOT EXISTS appointments (
            id {pk},
            reference_id TEXT UNIQUE NOT NULL,
            department TEXT NOT NULL,
            date TEXT NOT NULL,
            time TEXT NOT NULL,
            purpose TEXT,
            created_at TEXT NOT NULL
        )''',
        f'''CREATE TABLE IF NOT EXISTS payments (
            id {pk},
            receipt_id TEXT UNIQUE NOT NULL,
            service TEXT NOT NULL,
            reference_no TEXT NOT NULL,
            amount {real_t} NOT NULL,
            created_at TEXT NOT NULL
        )''',
        'CREATE INDEX IF NOT EXISTS idx_posts_community ON posts(community_id)',
        'CREATE INDEX IF NOT EXISTS idx_posts_tracking ON posts(tracking_id)',
        'CREATE INDEX IF NOT EXISTS idx_inits_community ON initiatives(community_id)',
        'CREATE INDEX IF NOT EXISTS idx_user_comms_user ON user_communities(user_id)',
        'CREATE INDEX IF NOT EXISTS idx_user_comms_comm ON user_communities(community_id)',
        'CREATE INDEX IF NOT EXISTS idx_post_support_post ON post_support(post_id)',
        'CREATE INDEX IF NOT EXISTS idx_post_images_post ON post_images(post_id)',
    ]
    db_layer.execute_ddl_statements(conn, ddl_statements)

    # Safe auto-migration for existing columns
    def ensure_column(table, col, col_type):
        try:
            if not db_layer.table_has_column(conn, table, col):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                conn.commit()
        except Exception:
            conn.rollback()

    ensure_column('users', 'last_login_at', "TEXT DEFAULT ''")
    ensure_column('user_communities', 'role', "TEXT NOT NULL DEFAULT 'Member'")

    ensure_column('posts', 'locality', "TEXT DEFAULT 'Sector 12'")
    ensure_column('posts', 'city', "TEXT DEFAULT 'Noida'")
    ensure_column('posts', 'location', "TEXT DEFAULT ''")
    ensure_column('posts', 'public_location', "TEXT DEFAULT ''")
    ensure_column('posts', 'exact_location', "TEXT DEFAULT ''")
    ensure_column('posts', 'lat', f"{real_t} DEFAULT 28.5355")
    ensure_column('posts', 'lng', f"{real_t} DEFAULT 77.3910")
    ensure_column('posts', 'permission_status', "TEXT DEFAULT 'None'")
    ensure_column('posts', 'verification_status', "TEXT DEFAULT 'Pending'")
    ensure_column('posts', 'before_image', "TEXT DEFAULT ''")
    ensure_column('posts', 'after_image', "TEXT DEFAULT ''")

    ensure_column('communities', 'locality', "TEXT DEFAULT 'Sector 12'")
    ensure_column('communities', 'city', "TEXT DEFAULT 'Noida'")
    ensure_column('communities', 'lat', f"{real_t} DEFAULT 28.5355")
    ensure_column('communities', 'lng', f"{real_t} DEFAULT 77.3910")
    ensure_column('communities', 'status', "TEXT DEFAULT 'Approved'")
    ensure_column('communities', 'creator_id', "INTEGER DEFAULT 1")
    ensure_column('communities', 'reason', "TEXT DEFAULT ''")
    ensure_column('communities', 'deletion_scheduled_at', "TEXT DEFAULT ''")

    ensure_column('initiatives', 'locality', "TEXT DEFAULT 'Sector 12'")
    ensure_column('initiatives', 'city', "TEXT DEFAULT 'Noida'")
    ensure_column('initiatives', 'lat', f"{real_t} DEFAULT 28.5355")
    ensure_column('initiatives', 'lng', f"{real_t} DEFAULT 77.3910")

    ensure_column('community_discussions', 'user_name', "TEXT DEFAULT ''")
    ensure_column('community_discussions', 'upvotes', "INTEGER DEFAULT 0")

    # Remove exact legacy seed duplicates, then prevent them from returning on restart.
    conn.execute('''
        DELETE FROM complaint_activities
        WHERE id NOT IN (
            SELECT MIN(id) FROM complaint_activities
            GROUP BY tracking_id, activity_type, description, created_at
        )
    ''')
    conn.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS uq_complaint_activity_event
        ON complaint_activities(tracking_id, activity_type, description, created_at)
    ''')

    conn.commit()
    conn.close()


init_db = init_schema


# ==============================================================================
# Authentication & User Management Routes
# ==============================================================================

@app.route('/')
def index():
    return render_template('index.html')


@app.get('/api/auth/me')
def auth_me():
    user = get_current_user()
    if not user:
        return jsonify({'user': None, 'csrf_token': get_or_create_csrf_token()})

    p = db_layer.ph()
    conn = db()
    user_comms = conn.execute(f'''
        SELECT c.id, c.name, c.locality, c.city, c.member_count, c.status, c.deletion_scheduled_at, uc.role as membership_role
        FROM user_communities uc
        JOIN communities c ON uc.community_id = c.id
        WHERE uc.user_id={p} AND c.status NOT IN ('Rejected', 'Archived')
        ORDER BY CASE WHEN c.id={p} THEN 0 ELSE 1 END ASC, c.name ASC
    ''', (user['id'], user['community_id'])).fetchall()

    user['communities'] = [c['id'] for c in user_comms]
    user['joined_communities'] = [normalize_community_dict(c) for c in user_comms]
    conn.close()

    return jsonify({'user': user, 'csrf_token': get_or_create_csrf_token()})


@app.post('/api/auth/register')
def auth_register():
    client_ip = request.remote_addr or 'unknown'
    if not check_rate_limit(f'register:{client_ip}', limit=15, window_seconds=300):
        return jsonify({'error': 'Too many registration attempts. Please try again later.'}), 429

    data, err_resp = parse_json_object()
    if err_resp:
        return err_resp
    name = str(data.get('name', '')).strip()
    email = str(data.get('email', '')).strip().lower()
    password = str(data.get('password', ''))
    role = 'Resident'
    raw_cid = data.get('community_id')
    community_id = None
    if raw_cid not in (None, '', 0, '0'):
        try:
            community_id = int(raw_cid)
        except (TypeError, ValueError):
            return jsonify({'error': 'Please select a valid community.'}), 400

    if not name or not email or not password:
        return jsonify({'error': 'Name, email and password are required.'}), 400
    if not EMAIL_RE.match(email):
        return jsonify({'error': 'Please enter a valid email address.'}), 400
    if len(password) < 8:
        return jsonify({'error': 'Password must be at least 8 characters long.'}), 400

    p = db_layer.ph()
    conn = db()
    if community_id is not None:
        community = conn.execute(f"SELECT id FROM communities WHERE id={p} AND status NOT IN ('Rejected', 'Archived')", (community_id,)).fetchone()
        if not community:
            conn.close()
            return jsonify({'error': 'Selected community was not found.'}), 400
    existing = conn.execute(f'SELECT id FROM users WHERE email={p}', (email,)).fetchone()
    if existing:
        conn.close()
        return jsonify({'error': 'An account with this email already exists.'}), 400

    pwd_hash = generate_password_hash(password)
    now_iso = datetime.now().isoformat(timespec='minutes')

    new_id = db_layer.insert_returning_id(conn, f'''
        INSERT INTO users(name, email, password_hash, role, community_id, last_login_at, created_at)
        VALUES({p},{p},{p},{p},{p},{p},{p}) RETURNING id
    ''', (name, email, pwd_hash, role, community_id, now_iso, now_iso))

    joined_communities = []
    if community_id is not None:
        conn.execute(f'INSERT INTO user_communities(user_id, community_id, joined_at) VALUES({p},{p},{p}) ON CONFLICT DO NOTHING', (new_id, community_id, now_iso))
        conn.execute(f'''
            UPDATE communities SET member_count=(
                SELECT COUNT(*) FROM user_communities WHERE community_id={p}
            ) WHERE id={p}
        ''', (community_id, community_id))
        joined_communities = [community_id]
    conn.commit()
    conn.close()

    session.clear()
    session['user_id'] = new_id
    csrf_tok = get_or_create_csrf_token()
    return jsonify({
        'message': 'Registration successful',
        'csrf_token': csrf_tok,
        'user': {'id': new_id, 'name': name, 'email': email, 'role': role, 'community_id': community_id, 'communities': joined_communities}
    }), 201


@app.post('/api/auth/login')
def auth_login():
    client_ip = request.remote_addr or 'unknown'
    if not check_rate_limit(f'login:{client_ip}', limit=20, window_seconds=300):
        return jsonify({'error': 'Too many sign-in attempts. Please try again later.'}), 429

    data, err_resp = parse_json_object()
    if err_resp:
        return err_resp
    email = str(data.get('email', '')).strip().lower()
    password = str(data.get('password', ''))

    if not email or not password:
        return jsonify({'error': 'Email and password are required.'}), 400

    p = db_layer.ph()
    conn = db()
    user = conn.execute(f'SELECT * FROM users WHERE email={p}', (email,)).fetchone()
    if not user or not check_password_hash(user['password_hash'], password):
        conn.close()
        return jsonify({'error': 'Invalid email address or password.'}), 401

    now_iso = datetime.now().isoformat(timespec='minutes')
    conn.execute(f'UPDATE users SET last_login_at={p} WHERE id={p}', (now_iso, user['id']))
    conn.commit()

    user_comms = conn.execute(f'SELECT community_id FROM user_communities WHERE user_id={p}', (user['id'],)).fetchall()
    comm_ids = [c['community_id'] for c in user_comms]
    conn.close()

    session.clear()
    session['user_id'] = user['id']
    csrf_tok = get_or_create_csrf_token()
    return jsonify({
        'message': 'Sign in successful',
        'csrf_token': csrf_tok,
        'user': {
            'id': user['id'],
            'name': user['name'],
            'email': user['email'],
            'role': 'Resident',
            'community_id': user['community_id'],
            'avatar': user['avatar'],
            'communities': comm_ids
        }
    })


@app.post('/api/auth/logout')
def auth_logout():
    session.clear()
    return jsonify({'message': 'Logged out successfully'})


# ==============================================================================
# Maps & Location Search Configuration API (Server-side Google Places Proxy)
# ==============================================================================

@app.get('/api/config/maps')
def maps_config():
    return jsonify({
        'google_places_enabled': bool(GOOGLE_MAPS_API_KEY),
        'country_code': 'in',
    })


@app.get('/api/places/autocomplete')
def places_autocomplete():
    client_ip = request.remote_addr or 'unknown'
    if not check_rate_limit(f'places_ac:{client_ip}', limit=30, window_seconds=300):
        return jsonify({'provider': 'google', 'error': 'Too many location search requests. Please try again shortly.'}), 429
    if not GOOGLE_MAPS_API_KEY:
        return jsonify({'provider': 'none', 'suggestions': []}), 503
    q = str(request.args.get('q', '')).strip()
    if len(q) < 3:
        return jsonify({'provider': 'google', 'suggestions': []})
    payload = json.dumps({
        'input': q,
        'includedRegionCodes': ['in'],
        'languageCode': 'en',
    }).encode('utf-8')
    req = urllib.request.Request(
        'https://places.googleapis.com/v1/places:autocomplete',
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'X-Goog-Api-Key': GOOGLE_MAPS_API_KEY,
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except (urllib.error.URLError, TimeoutError, ValueError):
        return jsonify({'provider': 'google', 'error': 'Google Places lookup failed.'}), 502

    suggestions = []
    for item in (data.get('suggestions') or [])[:8]:
        pred = item.get('placePrediction') or {}
        place_id = pred.get('placeId')
        text_obj = pred.get('text') or {}
        label = text_obj.get('text') or ''
        if place_id and label:
            suggestions.append({
                'place_id': place_id,
                'display_name': label,
                'provider': 'google',
            })
    return jsonify({'provider': 'google', 'suggestions': suggestions})


@app.get('/api/places/details')
def places_details():
    client_ip = request.remote_addr or 'unknown'
    if not check_rate_limit(f'places_det:{client_ip}', limit=30, window_seconds=300):
        return jsonify({'error': 'Too many location detail requests. Please try again shortly.'}), 429
    if not GOOGLE_MAPS_API_KEY:
        return jsonify({'error': 'Google Places is not configured.'}), 503
    place_id = str(request.args.get('place_id', '')).strip()
    if not place_id or not re.match(r'^[A-Za-z0-9_-]{10,200}$', place_id):
        return jsonify({'error': 'Invalid place_id.'}), 400
    url = f'https://places.googleapis.com/v1/places/{place_id}'
    req = urllib.request.Request(
        url,
        headers={
            'X-Goog-Api-Key': GOOGLE_MAPS_API_KEY,
            'X-Goog-FieldMask': 'id,displayName,formattedAddress,location,addressComponents',
        },
        method='GET',
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except (urllib.error.URLError, TimeoutError, ValueError):
        return jsonify({'error': 'Google Place details lookup failed.'}), 502

    loc = data.get('location') or {}
    lat = loc.get('latitude')
    lng = loc.get('longitude')
    if not is_valid_coord_pair(lat, lng):
        return jsonify({'error': 'Place coordinates unavailable.'}), 404
    locality = ''
    city = ''
    for comp in data.get('addressComponents') or []:
        types = comp.get('types') or []
        if not locality and ('sublocality_level_1' in types or 'sublocality' in types or 'neighborhood' in types):
            locality = comp.get('longText') or comp.get('shortText') or ''
        if not city and ('locality' in types or 'administrative_area_level_2' in types):
            city = comp.get('longText') or comp.get('shortText') or ''
    display = (data.get('displayName') or {}).get('text') or ''
    formatted = data.get('formattedAddress') or display
    short_label = display if display and display.lower() not in formatted.lower()[:len(display)+2] else formatted.split(',')[0:3]
    if isinstance(short_label, list):
        label = ', '.join(x.strip() for x in short_label if x.strip())
    else:
        label = f"{display}, {formatted.split(',')[0].strip()}" if formatted else display
    return jsonify({
        'display_name': label or formatted,
        'formatted_address': formatted,
        'locality': locality,
        'city': city,
        'lat': round(float(lat), 5),
        'lng': round(float(lng), 5),
        'provider': 'google',
    })


# ==============================================================================
# Communities API (Direct WhatsApp-style Discovery, Creation, Joining & Leaving)
# ==============================================================================

@app.get('/api/communities')
def list_communities():
    conn = db()
    rows = conn.execute('''
        SELECT c.*, u.name AS creator_name
        FROM communities c
        LEFT JOIN users u ON c.creator_id = u.id
        WHERE c.status NOT IN ('Rejected', 'Archived')
        ORDER BY c.id ASC
    ''').fetchall()
    conn.close()
    return jsonify([normalize_community_dict(r) for r in rows])


@app.get('/api/communities/similar')
def find_similar_communities():
    """Suggest existing active communities matching name, locality, city, or proximity before creating a new one."""
    name = str(request.args.get('name', '')).strip().lower()
    locality = str(request.args.get('locality', '')).strip().lower()
    city = str(request.args.get('city', '')).strip().lower()
    try:
        q_lat, q_lng = parse_optional_coords(request.args.get('lat'), request.args.get('lng'))
    except ValueError:
        q_lat, q_lng = None, None

    stop_words = {'the', 'and', 'for', 'of', 'in', 'community', 'society', 'residents', 'group', 'association', 'welfare', 'rwa'}
    name_tokens = {t for t in re.split(r'[^a-z0-9]+', name) if len(t) >= 2 and t not in stop_words}

    conn = db()
    rows = conn.execute('''
        SELECT c.*, u.name AS creator_name
        FROM communities c
        LEFT JOIN users u ON c.creator_id = u.id
        WHERE c.status NOT IN ('Rejected', 'Archived')
        ORDER BY c.id ASC
    ''').fetchall()
    conn.close()

    matches = []
    for r in rows:
        c = normalize_community_dict(r)
        c_name = (c.get('name') or '').lower()
        c_loc = (c.get('locality') or '').lower()
        c_city = (c.get('city') or '').lower()
        c_tokens = {t for t in re.split(r'[^a-z0-9]+', c_name) if len(t) >= 2 and t not in stop_words}

        score = 0
        reasons = []
        if name and c_name and (name in c_name or c_name in name):
            score += 4
            reasons.append('Similar name')
        else:
            overlap = name_tokens & c_tokens
            if overlap:
                score += 2 * len(overlap)
                reasons.append('Similar name')

        if locality and c_loc and (locality in c_loc or c_loc in locality):
            score += 2
            reasons.append('Same locality')
        if city and c_city and (city == c_city or city in c_city or c_city in city):
            score += 1
            reasons.append('Same city')

        dist_km = None
        if q_lat is not None and q_lng is not None and is_valid_coord_pair(c.get('lat'), c.get('lng')):
            dist_km = round(haversine_km(q_lat, q_lng, float(c['lat']), float(c['lng'])), 2)
            c['distance_km'] = dist_km
            if dist_km <= 5.0:
                score += 2
                reasons.append(f'{dist_km} km away')

        if score >= 2:
            c['match_score'] = score
            c['match_reasons'] = reasons
            matches.append(c)

    matches.sort(key=lambda item: (-item['match_score'], item.get('distance_km') if item.get('distance_km') is not None else 999999, item['id']))
    return jsonify(matches[:5])


@app.post('/api/communities')
def create_community():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in to create a community.'}), 401

    data, err_resp = parse_json_object()
    if err_resp:
        return err_resp
    name = str(data.get('name', '')).strip()
    locality = str(data.get('locality', '')).strip()
    city = str(data.get('city', '')).strip()
    desc = str(data.get('description', '')).strip()
    reason = str(data.get('reason', '')).strip()
    try:
        lat, lng = parse_optional_coords(data.get('lat'), data.get('lng'))
    except ValueError as err:
        return jsonify({'error': str(err)}), 400

    if not name or not locality or not city:
        return jsonify({'error': 'Community name, locality, and city are required.'}), 400
    if len(name) > 120 or len(locality) > 120 or len(city) > 120 or len(desc) > 1000:
        return jsonify({'error': 'Submitted community text exceeds the allowed length.'}), 400

    p = db_layer.ph()
    conn = db()
    now_iso = datetime.now().isoformat(timespec='minutes')
    location_str = f"{locality}, {city}"
    cid = db_layer.insert_returning_id(conn, f'''
        INSERT INTO communities(name, location, locality, city, lat, lng, description, reason, creator_id, member_count, created_at, status)
        VALUES({p},{p},{p},{p},{p},{p},{p},{p},{p},1,{p},'Approved') RETURNING id
    ''', (name, location_str, locality, city, lat, lng, desc, reason, user['id'], now_iso))

    # Automatically add creator to user_communities as first member
    conn.execute(f'INSERT INTO user_communities(user_id, community_id, joined_at) VALUES({p},{p},{p}) ON CONFLICT DO NOTHING', (user['id'], cid, now_iso))
    if not user.get('community_id'):
        conn.execute(f'UPDATE users SET community_id={p} WHERE id={p}', (cid, user['id']))
    conn.commit()
    conn.close()

    return jsonify({
        'message': f'{name} is now active and you have joined as its first member.',
        'id': cid,
        'status': 'Active'
    }), 201


@app.post('/api/communities/<int:cid>/approve')
def approve_community(cid):
    return jsonify({'error': 'Community approval workflow has been removed. Communities are now active immediately.'}), 404


@app.post('/api/communities/<int:cid>/reject')
def reject_community(cid):
    return jsonify({'error': 'Community approval workflow has been removed.'}), 404


@app.post('/api/communities/join')
def join_community():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in to join a community.'}), 401

    data, err_resp = parse_json_object()
    if err_resp:
        return err_resp
    try:
        cid = int(data.get('community_id'))
    except (TypeError, ValueError):
        return jsonify({'error': 'Invalid community.'}), 400

    p = db_layer.ph()
    conn = db()
    comm = conn.execute(f"SELECT * FROM communities WHERE id={p} AND status NOT IN ('Rejected', 'Archived')", (cid,)).fetchone()
    if not comm:
        conn.close()
        return jsonify({'error': 'Community not found.'}), 404

    del_dt = parse_scheduled_utc(comm['deletion_scheduled_at'] if 'deletion_scheduled_at' in comm.keys() else '')
    if int(comm['member_count'] or 0) == 0 and del_dt and del_dt <= utc_now():
        cnt_row = conn.execute(f'SELECT COUNT(DISTINCT user_id) as cnt FROM user_communities WHERE community_id={p}', (cid,)).fetchone()
        if (cnt_row['cnt'] if cnt_row else 0) == 0:
            archive_community_safely(conn, cid)
            conn.commit()
            conn.close()
            return jsonify({'error': 'This community expired after its 24-hour grace period and has been archived.'}), 410

    now_iso = datetime.now().isoformat(timespec='minutes')
    conn.execute(f'INSERT INTO user_communities(user_id, community_id, joined_at) VALUES({p},{p},{p}) ON CONFLICT DO NOTHING', (user['id'], cid, now_iso))
    conn.execute(f'UPDATE users SET community_id={p} WHERE id={p}', (cid, user['id']))

    # Recalculate member count and cancel any scheduled deletion on rejoin.
    count_row = conn.execute(f'SELECT COUNT(DISTINCT user_id) as cnt FROM user_communities WHERE community_id={p}', (cid,)).fetchone()
    member_count = count_row['cnt'] if count_row else 0
    was_scheduled = bool((comm['deletion_scheduled_at'] or '').strip()) if 'deletion_scheduled_at' in comm.keys() else False
    conn.execute(f"UPDATE communities SET member_count={p}, deletion_scheduled_at='', status='Approved' WHERE id={p}", (member_count, cid))
    conn.commit()

    user_comms = conn.execute(f'SELECT community_id FROM user_communities WHERE user_id={p}', (user['id'],)).fetchall()
    comm_ids = [c['community_id'] for c in user_comms]
    conn.close()

    msg = f'Successfully joined {comm["name"]}! Scheduled deletion has been cancelled and the community is active again.' if was_scheduled else f'Successfully joined {comm["name"]}!'
    return jsonify({
        'message': msg,
        'community_id': cid,
        'communities': comm_ids,
        'member_count': member_count,
        'deletion_cancelled': was_scheduled,
    })


@app.post('/api/communities/switch')
def switch_community():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in.'}), 401
    data, err_resp = parse_json_object()
    if err_resp:
        return err_resp
    try:
        cid = int(data.get('community_id'))
    except (TypeError, ValueError):
        return jsonify({'error': 'Invalid community.'}), 400

    p = db_layer.ph()
    conn = db()
    membership = conn.execute(f'''
        SELECT c.id FROM user_communities uc
        JOIN communities c ON c.id=uc.community_id
        WHERE uc.user_id={p} AND uc.community_id={p} AND c.status NOT IN ('Rejected', 'Archived')
    ''', (user['id'], cid)).fetchone()
    if not membership:
        conn.close()
        return jsonify({'error': 'Join this community before switching to it.'}), 403
    conn.execute(f'UPDATE users SET community_id={p} WHERE id={p}', (cid, user['id']))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Active community updated', 'community_id': cid})


@app.delete('/api/communities/<int:cid>/leave')
def leave_community(cid):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in.'}), 401
    p = db_layer.ph()
    conn = db()
    cur = conn.execute(f'DELETE FROM user_communities WHERE user_id={p} AND community_id={p}', (user['id'], cid))
    if not cur.rowcount:
        conn.close()
        return jsonify({'error': 'You are not a member of this community.'}), 404
    count_row = conn.execute(f'SELECT COUNT(DISTINCT user_id) as cnt FROM user_communities WHERE community_id={p}', (cid,)).fetchone()
    member_count = count_row['cnt'] if count_row else 0
    deletion_scheduled_at = ''
    if member_count == 0:
        deletion_scheduled_at = (utc_now() + timedelta(hours=24)).isoformat(timespec='seconds')
        conn.execute(f'UPDATE communities SET member_count=0, deletion_scheduled_at={p} WHERE id={p}', (deletion_scheduled_at, cid))
    else:
        conn.execute(f"UPDATE communities SET member_count={p}, deletion_scheduled_at='' WHERE id={p}", (member_count, cid))
    remaining = conn.execute(f'SELECT community_id FROM user_communities WHERE user_id={p} ORDER BY id ASC', (user['id'],)).fetchall()
    comm_ids = [r['community_id'] for r in remaining]
    new_active = user['community_id']
    if new_active == cid:
        new_active = comm_ids[0] if comm_ids else None
        conn.execute(f'UPDATE users SET community_id={p} WHERE id={p}', (new_active, user['id']))
    conn.commit()
    conn.close()
    msg = (
        'Left community. Because no members remain, it is scheduled for archival/deletion after 24 hours unless someone rejoins.'
        if deletion_scheduled_at else 'Left community'
    )
    return jsonify({
        'message': msg,
        'community_id': new_active,
        'communities': comm_ids,
        'member_count': member_count,
        'deletion_scheduled_at': deletion_scheduled_at,
    })


@app.delete('/api/communities/<int:cid>')
def delete_empty_community(cid):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in.'}), 401
    p = db_layer.ph()
    conn = db()
    comm = conn.execute(f"SELECT * FROM communities WHERE id={p} AND status NOT IN ('Rejected', 'Archived')", (cid,)).fetchone()
    if not comm:
        conn.close()
        return jsonify({'error': 'Community not found.'}), 404
    count_row = conn.execute(f'SELECT COUNT(DISTINCT user_id) as cnt FROM user_communities WHERE community_id={p}', (cid,)).fetchone()
    member_count = count_row['cnt'] if count_row else 0
    if member_count > 0:
        conn.close()
        return jsonify({'error': 'Cannot delete a community that still has members.'}), 409
    scheduled_dt = parse_scheduled_utc(comm['deletion_scheduled_at'] if 'deletion_scheduled_at' in comm.keys() else '')
    if not scheduled_dt:
        new_sched = (utc_now() + timedelta(hours=24)).isoformat(timespec='seconds')
        conn.execute(f'UPDATE communities SET member_count=0, deletion_scheduled_at={p} WHERE id={p}', (new_sched, cid))
        conn.commit()
        conn.close()
        return jsonify({'error': f'This empty community has entered its 24-hour recovery grace period until {new_sched}. Deletion is only allowed after the grace period expires.', 'deletion_scheduled_at': new_sched}), 409
    if scheduled_dt > utc_now():
        conn.close()
        return jsonify({'error': f'Cannot delete during the 24-hour recovery grace period. Deletion is available after {comm["deletion_scheduled_at"]}.', 'deletion_scheduled_at': comm['deletion_scheduled_at']}), 409
    archive_community_safely(conn, cid)
    conn.commit()
    conn.close()
    return jsonify({'message': 'Empty community archived. Historical posts and initiatives preserve their original community attribution.', 'id': cid})


# ==============================================================================
# Structured Community Discussions API
# ==============================================================================

@app.get('/api/communities/<int:cid>/discussions')
def get_discussions(cid):
    p = db_layer.ph()
    conn = db()
    community = conn.execute(f"SELECT id FROM communities WHERE id={p} AND status NOT IN ('Rejected', 'Archived')", (cid,)).fetchone()
    if not community:
        conn.close()
        return jsonify({'error': 'Community not found.'}), 404
    rows = conn.execute(f'''
        SELECT d.*, u.name as user_name, 'Resident' as user_role,
               (SELECT COUNT(*) FROM discussion_replies r WHERE r.discussion_id = d.id) as reply_count
        FROM community_discussions d
        JOIN users u ON d.user_id = u.id
        WHERE d.community_id={p}
        ORDER BY d.id DESC
    ''', (cid,)).fetchall()

    discussions = []
    for r in rows:
        d = dict(r)
        replies = conn.execute(f'''
            SELECT * FROM discussion_replies
            WHERE discussion_id={p}
            ORDER BY id ASC
        ''', (d['id'],)).fetchall()
        d['replies'] = [dict(rep) for rep in replies]
        discussions.append(d)
    conn.close()
    return jsonify(discussions)


@app.post('/api/communities/<int:cid>/discussions')
def create_discussion(cid):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in to start a discussion.'}), 401
    data, err_resp = parse_json_object()
    if err_resp:
        return err_resp
    topic = str(data.get('topic', '')).strip()
    content = str(data.get('content', '')).strip()

    if not topic or not content:
        return jsonify({'error': 'Topic title and discussion content are required.'}), 400
    if len(topic) > 200 or len(content) > 5000:
        return jsonify({'error': 'Discussion topic must be at most 200 characters and content at most 5,000 characters.'}), 400

    p = db_layer.ph()
    conn = db()
    community = conn.execute(f"SELECT * FROM communities WHERE id={p} AND status NOT IN ('Rejected', 'Archived')", (cid,)).fetchone()
    if not is_community_active_for_writes(community):
        conn.close()
        return jsonify({'error': 'This community is not active for new discussions.'}), 409
    if not is_community_member(conn, user['id'], cid):
        conn.close()
        return jsonify({'error': 'Join this community before starting a discussion.'}), 403
    now_iso = datetime.now().isoformat(timespec='minutes')
    new_id = db_layer.insert_returning_id(conn, f'''
        INSERT INTO community_discussions(community_id, user_id, user_name, topic, content, created_at, upvotes)
        VALUES({p},{p},{p},{p},{p},{p},0) RETURNING id
    ''', (cid, user['id'], user['name'], topic, content, now_iso))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Discussion topic created', 'id': new_id}), 201


@app.post('/api/discussions/<int:did>/replies')
def add_discussion_reply(did):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in to reply.'}), 401
    data, err_resp = parse_json_object()
    if err_resp:
        return err_resp
    content = str(data.get('content', '')).strip()

    if not content:
        return jsonify({'error': 'Reply cannot be empty.'}), 400
    if len(content) > 2000:
        return jsonify({'error': 'Reply must be at most 2,000 characters.'}), 400

    p = db_layer.ph()
    conn = db()
    discussion = conn.execute(f'SELECT community_id FROM community_discussions WHERE id={p}', (did,)).fetchone()
    if not discussion:
        conn.close()
        return jsonify({'error': 'Discussion not found.'}), 404
    if not is_community_member(conn, user['id'], discussion['community_id']):
        conn.close()
        return jsonify({'error': 'Join this community before replying.'}), 403
    now_iso = datetime.now().isoformat(timespec='minutes')
    new_id = db_layer.insert_returning_id(conn, f'''
        INSERT INTO discussion_replies(discussion_id, user_id, user_name, user_role, content, created_at)
        VALUES({p},{p},{p},{p},{p},{p}) RETURNING id
    ''', (did, user['id'], user['name'], user['role'], content, now_iso))
    conn.commit()
    conn.close()
    return jsonify({
        'message': 'Reply added',
        'id': new_id,
        'user_name': user['name'],
        'user_role': user['role'],
        'content': content,
        'created_at': now_iso
    }), 201


@app.post('/api/discussions/<int:did>/upvote')
def upvote_discussion(did):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in to support a discussion.'}), 401
    p = db_layer.ph()
    conn = db()
    discussion = conn.execute(f'SELECT community_id FROM community_discussions WHERE id={p}', (did,)).fetchone()
    if not discussion:
        conn.close()
        return jsonify({'error': 'Discussion not found.'}), 404
    if not is_community_member(conn, user['id'], discussion['community_id']):
        conn.close()
        return jsonify({'error': 'Join this community before supporting a discussion.'}), 403
    try:
        conn.execute(
            f'INSERT INTO discussion_upvotes(discussion_id,user_id,created_at) VALUES({p},{p},{p})',
            (did, user['id'], datetime.now().isoformat(timespec='minutes'))
        )
    except db_layer.get_integrity_error_types():
        conn.rollback()
        conn.close()
        return jsonify({'error': 'You have already supported this discussion.'}), 409
    conn.execute(f'UPDATE community_discussions SET upvotes = upvotes + 1 WHERE id={p}', (did,))
    conn.commit()
    row = conn.execute(f'SELECT upvotes FROM community_discussions WHERE id={p}', (did,)).fetchone()
    conn.close()
    return jsonify({'upvotes': row['upvotes'] if row else 1})


@app.delete('/api/discussions/<int:did>')
def delete_discussion(did):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required.'}), 401
    p = db_layer.ph()
    conn = db()
    disc = conn.execute(f'SELECT * FROM community_discussions WHERE id={p}', (did,)).fetchone()
    if not disc:
        conn.close()
        return jsonify({'error': 'Discussion not found'}), 404
    if disc['user_id'] != user['id']:
        conn.close()
        return jsonify({'error': 'Only the author can delete this discussion.'}), 403
    conn.execute(f'DELETE FROM discussion_replies WHERE discussion_id={p}', (did,))
    conn.execute(f'DELETE FROM discussion_upvotes WHERE discussion_id={p}', (did,))
    conn.execute(f'DELETE FROM community_discussions WHERE id={p}', (did,))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Discussion deleted'})


# ==============================================================================
# Posts (Civic Issues, Community Proposals & Updates) API
# ==============================================================================

@app.get('/api/posts')
def get_posts():
    p = db_layer.ph()
    post_type = (request.args.get('type') or '').strip().upper()
    scope = (request.args.get('scope') or 'following').strip().lower()
    category = (request.args.get('category') or '').strip()
    status_filter = (request.args.get('status') or '').strip()
    search_q = (request.args.get('query') or request.args.get('city') or '').strip().lower()
    sort_by = (request.args.get('sort') or 'newest').strip().lower()
    try:
        community_id = parse_optional_int_arg('community_id')
        q_lat, q_lng = parse_optional_coords(request.args.get('lat'), request.args.get('lng'))
    except ValueError as err:
        return jsonify({'error': str(err)}), 400
    radius_raw = (request.args.get('radius_km') or '').strip()
    radius_km = None
    if radius_raw:
        try:
            radius_km = float(radius_raw)
            if not (math.isfinite(radius_km) and radius_km > 0):
                raise ValueError()
        except ValueError:
            return jsonify({'error': 'Invalid radius_km parameter.'}), 400

    conn = db()
    query = f"SELECT p.*, {POST_COMM_NAME_SQL} FROM posts p LEFT JOIN communities c ON p.community_id = c.id WHERE 1=1"
    params = []

    if post_type and post_type != 'ALL':
        query += f' AND p.type={p}'
        params.append(post_type)

    if category and category.upper() != 'ALL':
        query += f' AND p.category={p}'
        params.append(category)

    if status_filter and status_filter.upper() != 'ALL':
        query += f' AND p.status={p}'
        params.append(status_filter)

    if community_id is not None:
        query += f' AND p.community_id={p}'
        params.append(community_id)
    elif scope == 'public':
        query += ' AND p.community_id IS NULL'
    elif scope == 'all':
        query += " AND (p.community_id IS NULL OR c.status != 'Rejected')"
    else:
        user = get_current_user()
        if user and user_has_any_community(conn, user['id']):
            query += f' AND (p.community_id IS NULL OR p.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p}))'
            params.append(user['id'])
        else:
            query += " AND (p.community_id IS NULL OR c.status != 'Rejected')"

    query += ' ORDER BY p.id DESC'
    rows = conn.execute(query, params).fetchall()

    current_user = get_current_user()
    results = []
    for r in rows:
        item = sanitize_post_privacy(calculate_priority_and_sla(dict(r)), current_user, conn=conn)
        if search_q:
            haystack = ' '.join(str(item.get(k) or '') for k in ('title', 'description', 'public_location', 'location', 'locality', 'city', 'community_name')).lower()
            if search_q not in haystack:
                continue
        if q_lat is not None and q_lng is not None and is_valid_coord_pair(item.get('lat'), item.get('lng')):
            item['distance_km'] = round(haversine_km(q_lat, q_lng, float(item['lat']), float(item['lng'])), 2)
        else:
            item['distance_km'] = None
        if radius_km is not None and (item['distance_km'] is None or item['distance_km'] > radius_km):
            continue
        results.append(item)
    attach_post_images(conn, results)
    conn.close()

    if sort_by == 'closest' and q_lat is not None and q_lng is not None:
        results.sort(key=lambda item: (item['distance_km'] is None, item['distance_km'] if item['distance_km'] is not None else 0, -item['id']))
    elif sort_by == 'most_supported':
        results.sort(key=lambda item: (-int(item.get('support_count') or 0), -item['id']))

    return jsonify(results)


@app.get('/api/posts/<tracking_id>')
def get_single_post(tracking_id):
    p = db_layer.ph()
    conn = db()
    row = conn.execute(
        f"SELECT p.*, {POST_COMM_NAME_SQL} FROM posts p LEFT JOIN communities c ON p.community_id = c.id WHERE p.tracking_id={p}",
        (tracking_id.upper(),),
    ).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'Post not found'}), 404

    current_user = get_current_user()
    data = sanitize_post_privacy(calculate_priority_and_sla(dict(row)), current_user, conn=conn)

    # Activity history audit stream
    act_rows = conn.execute(f'SELECT * FROM complaint_activities WHERE tracking_id={p} ORDER BY id ASC', (tracking_id.upper(),)).fetchall()
    data['activity_history'] = [dict(a) for a in act_rows]

    # Comments
    c_rows = conn.execute(f'SELECT * FROM comments WHERE post_id={p} ORDER BY id ASC', (data['id'],)).fetchall()
    data['comments'] = [dict(c) for c in c_rows]
    attach_post_images(conn, [data])

    conn.close()
    return jsonify(data)


@app.post('/api/posts')
def create_post():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required. Please sign in to raise an issue or proposal.'}), 401

    author_name = user['name']
    author_id = user['id']

    is_multipart = bool(request.content_type and request.content_type.startswith('multipart/form-data'))
    if is_multipart:
        data = request.form
        raw_files = [f for f in request.files.getlist('images') if f and (f.filename or f.mimetype)]
    else:
        data, err_resp = parse_json_object()
        if err_resp:
            return err_resp
        raw_files = []

    post_type = str(data.get('type', 'ISSUE')).upper()
    title = str(data.get('title', '')).strip()
    description = str(data.get('description', '')).strip()
    category = str(data.get('category', 'General')).strip()
    public_location = str(data.get('public_location') or data.get('location', '')).strip()
    exact_location = str(data.get('exact_location', '')).strip()
    locality = str(data.get('locality', '')).strip()
    city = str(data.get('city', '')).strip()
    try:
        lat, lng = parse_optional_coords(data.get('lat'), data.get('lng'))
    except ValueError as err:
        return jsonify({'error': str(err)}), 400
    raw_cid = data.get('community_id')
    if raw_cid in (None, '', 0, '0'):
        community_id = None
    else:
        try:
            community_id = int(raw_cid)
        except (TypeError, ValueError):
            return jsonify({'error': 'Invalid community.'}), 400
    try:
        before_image = validate_image_ref(data.get('before_image', ''))
    except ValueError as err:
        return jsonify({'error': str(err)}), 400

    if post_type not in ('ISSUE', 'PROPOSAL'):
        return jsonify({'error': 'Residents can create civic issues or community improvement proposals only.'}), 400

    if not title or not description or not (public_location or exact_location):
        return jsonify({'error': 'Title, description and location are required.'}), 400
    if len(title) > 200 or len(description) > 5000 or len(public_location) > 300 or len(exact_location) > 500:
        return jsonify({'error': 'Submitted civic text exceeds the allowed length.'}), 400

    # Validate all attached image files server-side BEFORE uploading anything or writing to DB.
    validated_files = []
    if raw_files:
        if post_type != 'ISSUE':
            return jsonify({'error': 'Image attachments are supported on civic issues only.'}), 400
        if len(raw_files) > MAX_ISSUE_IMAGES:
            return jsonify({'error': f'You can attach at most {MAX_ISSUE_IMAGES} images per issue.'}), 400
        for fobj in raw_files:
            raw_bytes = fobj.read(MAX_ISSUE_IMAGE_BYTES + 1)
            if not raw_bytes:
                return jsonify({'error': 'Uploaded image file is empty.'}), 400
            if len(raw_bytes) > MAX_ISSUE_IMAGE_BYTES:
                return jsonify({'error': 'Each image must be 5 MB or smaller.'}), 400
            detected_mime = detect_image_mime(raw_bytes)
            if detected_mime not in ALLOWED_IMAGE_MIMES:
                return jsonify({'error': 'Only valid JPEG, PNG, and WebP images are allowed.'}), 400
            validated_files.append((raw_bytes, detected_mime))
        if not is_cloudinary_configured():
            return jsonify({'error': 'Image uploads are not configured on this server. Set CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, and CLOUDINARY_API_SECRET, or submit the issue without images.'}), 503

    if not public_location:
        public_location = ', '.join([x for x in (locality, city) if x])

    tracking_id = 'SCP-' + str(uuid.uuid4().int)[-6:]
    now_iso = datetime.now().isoformat(timespec='minutes')
    initial_status = 'Open' if post_type == 'ISSUE' else 'Proposed'
    target_days = CATEGORY_SLA_DAYS.get(category, DEFAULT_SLA_DAYS)

    p = db_layer.ph()
    conn = db()
    if community_id is not None:
        community = conn.execute(f"SELECT * FROM communities WHERE id={p} AND status NOT IN ('Rejected', 'Archived')", (community_id,)).fetchone()
        if not is_community_active_for_writes(community) or not is_community_member(conn, user['id'], community_id):
            conn.close()
            return jsonify({'error': 'Join an active community before posting inside it, or select General Public.'}), 403

    uploaded_assets = []
    try:
        for raw_bytes, detected_mime in validated_files:
            public_id = f'issue_{uuid.uuid4().hex}'
            asset = upload_image_to_cloudinary(raw_bytes, detected_mime, public_id)
            asset['mime_type'] = detected_mime
            asset['file_size'] = len(raw_bytes)
            uploaded_assets.append(asset)
    except Exception:
        for asset in uploaded_assets:
            delete_cloudinary_asset(asset.get('storage_key'))
        conn.close()
        return jsonify({'error': 'Image upload failed. Please try again or submit without images.'}), 502

    try:
        primary_before = before_image or (uploaded_assets[0]['image_url'] if uploaded_assets else '')
        new_id = db_layer.insert_returning_id(conn, f'''
            INSERT INTO posts(tracking_id, type, title, description, category, locality, city, location, public_location, exact_location, lat, lng, community_id, author_id, author_name, status, support_count, permission_status, before_image, created_at, target_days)
            VALUES({p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},1,'None',{p},{p},{p}) RETURNING id
        ''', (tracking_id, post_type, title, description, category, locality, city, public_location, public_location, exact_location, lat, lng, community_id, author_id, author_name, initial_status, primary_before, now_iso, target_days))

        for asset in uploaded_assets:
            conn.execute(f'''
                INSERT INTO post_images(post_id, image_url, storage_key, mime_type, file_size, created_at)
                VALUES({p},{p},{p},{p},{p},{p})
            ''', (new_id, asset['image_url'], asset['storage_key'], asset['mime_type'], asset['file_size'], now_iso))

        # Automatically register author's support
        conn.execute(f'INSERT INTO post_support(post_id, user_id, created_at) VALUES({p},{p},{p}) ON CONFLICT DO NOTHING', (new_id, author_id, now_iso))

        log_activity(conn, tracking_id, f"{post_type.capitalize()} Created", f"{post_type.capitalize()} submitted by {author_name}.", now_iso)
        if uploaded_assets:
            log_activity(conn, tracking_id, 'Before Evidence Attached', f'{len(uploaded_assets)} photo(s) attached with initial report.', now_iso)
        elif before_image:
            log_activity(conn, tracking_id, 'Before Evidence Attached', 'Photographic evidence attached with initial report.', now_iso)

        conn.commit()
    except Exception:
        conn.rollback()
        for asset in uploaded_assets:
            delete_cloudinary_asset(asset.get('storage_key'))
        conn.close()
        return jsonify({'error': 'Could not save the issue. Uploaded images have been cleaned up.'}), 500

    conn.close()
    return jsonify({
        'tracking_id': tracking_id,
        'id': new_id,
        'status': initial_status,
        'type': post_type,
        'images': [{
            'image_url': a['image_url'],
            'mime_type': a['mime_type'],
            'file_size': a['file_size'],
        } for a in uploaded_assets],
    }), 201


@app.put('/api/posts/<tracking_id>')
def update_post(tracking_id):
    return jsonify({'error': 'Authority and Representative triage workflow is not available.'}), 404


@app.post('/api/posts/<tracking_id>/support')
def support_post(tracking_id):
    """Marks 'I'm Affected' on issues or 'Support' on proposals."""
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required. Please sign in to vote or support.'}), 401

    user_id = user['id']

    p = db_layer.ph()
    conn = db()
    row = conn.execute(f'SELECT * FROM posts WHERE tracking_id={p}', (tracking_id.upper(),)).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'Post not found'}), 404
    if row['community_id'] is not None and not is_community_member(conn, user_id, row['community_id']):
        conn.close()
        return jsonify({'error': 'Join this community before supporting its civic posts.'}), 403

    # Record support vote
    try:
        conn.execute(f'INSERT INTO post_support(post_id, user_id, created_at) VALUES({p},{p},{p})',
                     (row['id'], user_id, datetime.now().isoformat(timespec='minutes')))
        conn.execute(f'UPDATE posts SET support_count = support_count + 1 WHERE id={p}', (row['id'],))
        conn.commit()
    except db_layer.get_integrity_error_types():
        conn.rollback()
        conn.close()
        return jsonify({'error': 'You have already supported or confirmed affected on this issue.'}), 409

    updated_row = conn.execute(f'SELECT * FROM posts WHERE id={p}', (row['id'],)).fetchone()
    sup_count = updated_row['support_count']

    if sup_count in (5, 10, 25, 50):
        log_activity(conn, tracking_id, 'Community Milestone', f'Issue endorsed by {sup_count} residents; priority escalated.', datetime.now().isoformat(timespec='minutes'))
        conn.commit()

    conn.close()
    return jsonify(calculate_priority_and_sla(dict(updated_row)))


@app.post('/api/posts/<tracking_id>/verify')
def verify_post(tracking_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required. Please sign in to verify resolution.'}), 401

    data, err_resp = parse_json_object()
    if err_resp:
        return err_resp
    verification = data.get('verification')  # 'resolved' or 'still_exists'

    if verification not in ('resolved', 'still_exists'):
        return jsonify({'error': 'Invalid verification choice'}), 400

    p = db_layer.ph()
    conn = db()
    cur_row = conn.execute(f'SELECT * FROM posts WHERE tracking_id={p}', (tracking_id.upper(),)).fetchone()
    if not cur_row:
        conn.close()
        return jsonify({'error': 'Post not found'}), 404
    if cur_row['type'] != 'ISSUE' or cur_row['author_id'] != user['id']:
        conn.close()
        return jsonify({'error': 'Only the resident who raised this issue can verify its resolution.'}), 403
    if cur_row['status'] != 'Resolved':
        conn.close()
        return jsonify({'error': 'This issue has not been marked resolved yet.'}), 409

    now_iso = datetime.now().isoformat(timespec='minutes')
    if verification == 'resolved':
        new_status = 'Closed'
        new_v_stat = 'Verified'
        log_activity(conn, tracking_id, 'Citizen Verified', f'Citizen {user["name"]} confirmed resolution; ticket officially closed.', now_iso)
    else:
        new_status = 'Reopened'
        new_v_stat = 'Reopened'
        log_activity(conn, tracking_id, 'Reopened by Citizen', f'Citizen {user["name"]} reported issue still persists; escalated to High priority.', now_iso)

    conn.execute(f'UPDATE posts SET status={p}, verification_status={p} WHERE tracking_id={p}', (new_status, new_v_stat, tracking_id.upper()))
    conn.commit()
    updated = conn.execute(f'SELECT * FROM posts WHERE tracking_id={p}', (tracking_id.upper(),)).fetchone()
    conn.close()
    return jsonify(calculate_priority_and_sla(dict(updated)))


@app.post('/api/posts/<tracking_id>/schedule-initiative')
def schedule_initiative_from_proposal(tracking_id):
    return jsonify({'error': 'Direct initiative creation is now available to all residents via POST /api/initiatives.'}), 404


# ==============================================================================
# Society-Wide Civic Initiatives & Volunteering API
# ==============================================================================

@app.get('/api/initiatives')
def list_initiatives():
    p = db_layer.ph()
    category = (request.args.get('category') or '').strip()
    search_q = (request.args.get('query') or request.args.get('city') or '').strip().lower()
    sort_by = (request.args.get('sort') or 'newest').strip().lower()
    try:
        community_id = parse_optional_int_arg('community_id')
        q_lat, q_lng = parse_optional_coords(request.args.get('lat'), request.args.get('lng'))
    except ValueError as err:
        return jsonify({'error': str(err)}), 400
    radius_raw = (request.args.get('radius_km') or '').strip()
    radius_km = None
    if radius_raw:
        try:
            radius_km = float(radius_raw)
            if not (math.isfinite(radius_km) and radius_km > 0):
                raise ValueError()
        except ValueError:
            return jsonify({'error': 'Invalid radius_km parameter.'}), 400

    conn = db()
    # Initiatives are society-wide by default: never restricted to the user's followed communities.
    query = f"SELECT i.*, {INIT_COMM_NAME_SQL} FROM initiatives i LEFT JOIN communities c ON i.community_id = c.id WHERE 1=1"
    params = []

    if community_id is not None:
        query += f' AND i.community_id={p}'
        params.append(community_id)

    if category and category.upper() != 'ALL':
        query += f' AND i.category={p}'
        params.append(category)

    query += ' ORDER BY i.id DESC'
    rows = conn.execute(query, params).fetchall()
    conn.close()

    results = []
    for r in rows:
        item = dict(r)
        if search_q:
            haystack = ' '.join(str(item.get(k) or '') for k in ('title', 'description', 'location', 'locality', 'city', 'community_name', 'category')).lower()
            if search_q not in haystack:
                continue
        if q_lat is not None and q_lng is not None and is_valid_coord_pair(item.get('lat'), item.get('lng')):
            item['distance_km'] = round(haversine_km(q_lat, q_lng, float(item['lat']), float(item['lng'])), 2)
        else:
            item['distance_km'] = None
        if radius_km is not None and (item['distance_km'] is None or item['distance_km'] > radius_km):
            continue
        results.append(item)

    if sort_by == 'closest' and q_lat is not None and q_lng is not None:
        results.sort(key=lambda item: (item['distance_km'] is None, item['distance_km'] if item['distance_km'] is not None else 0, -item['id']))

    return jsonify(results)


@app.post('/api/initiatives')
def create_initiative():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in to create a civic initiative.'}), 401

    data, err_resp = parse_json_object()
    if err_resp:
        return err_resp
    title = str(data.get('title', '')).strip()
    description = str(data.get('description', '')).strip()
    category = str(data.get('category', 'General')).strip() or 'General'
    location = str(data.get('location') or data.get('public_location', '')).strip()
    locality = str(data.get('locality', '')).strip()
    city = str(data.get('city', '')).strip()
    date_time = str(data.get('date_time', '')).strip()
    tracking_id = str(data.get('tracking_id', '')).strip().upper()
    raw_cid = data.get('community_id')
    if raw_cid in (None, '', 0, '0'):
        community_id = None
    else:
        try:
            community_id = int(raw_cid)
        except (TypeError, ValueError):
            return jsonify({'error': 'Invalid community.'}), 400
    try:
        lat, lng = parse_optional_coords(data.get('lat'), data.get('lng'))
    except ValueError as err:
        return jsonify({'error': str(err)}), 400
    try:
        volunteers_needed = int(data.get('volunteers_needed', 10))
    except (TypeError, ValueError):
        return jsonify({'error': 'Volunteers needed must be a number.'}), 400
    try:
        image_url = validate_image_ref(data.get('image_url', ''))
    except ValueError as err:
        return jsonify({'error': str(err)}), 400

    if not date_time or volunteers_needed < 1:
        return jsonify({'error': 'Date/time and a positive volunteer target are required.'}), 400

    p = db_layer.ph()
    now_iso = datetime.now().isoformat(timespec='minutes')
    conn = db()
    post_id = None
    if tracking_id:
        post = conn.execute(f'SELECT * FROM posts WHERE tracking_id={p}', (tracking_id,)).fetchone()
        if post:
            if post['community_id'] is not None and not is_community_member(conn, user['id'], post['community_id']):
                conn.close()
                return jsonify({'error': 'Join that community before linking an initiative to its post.'}), 403
            post_id = post['id']
            if not title:
                title = post['title']
            if not description:
                description = post['description']
            if not location:
                location = post['public_location'] or post['location']
            if not locality:
                locality = post['locality'] or ''
            if not city:
                city = post['city'] or ''
            if community_id is None:
                community_id = post['community_id']
            if lat is None and lng is None and is_valid_coord_pair(post['lat'], post['lng']):
                lat, lng = float(post['lat']), float(post['lng'])

    if not title or not description or not location:
        conn.close()
        return jsonify({'error': 'Title, description, and location are required.'}), 400
    if community_id is not None:
        comm = conn.execute(f"SELECT * FROM communities WHERE id={p} AND status NOT IN ('Rejected', 'Archived')", (community_id,)).fetchone()
        if not is_community_active_for_writes(comm):
            conn.close()
            return jsonify({'error': 'Selected community is not active.'}), 404

    init_id = db_layer.insert_returning_id(conn, f'''
        INSERT INTO initiatives(post_id, community_id, title, description, category, locality, city, location, lat, lng, date_time, volunteers_needed, volunteers_joined, status, image_url, created_at)
        VALUES({p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},0,'Scheduled',{p},{p}) RETURNING id
    ''', (post_id, community_id, title, description, category, locality, city, location, lat, lng, date_time, volunteers_needed, image_url, now_iso))

    if tracking_id and post_id:
        log_activity(conn, tracking_id, 'Initiative Scheduled', f'{user["name"]} organized a society-wide civic initiative.', now_iso)
    conn.commit()
    conn.close()
    return jsonify({'message': 'Initiative created and published society-wide.', 'id': init_id}), 201


@app.post('/api/initiatives/<int:init_id>/join')
def join_initiative(init_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required. Please sign in to join as a volunteer.'}), 401

    p = db_layer.ph()
    conn = db()
    row = conn.execute(f'SELECT * FROM initiatives WHERE id={p}', (init_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'Initiative not found'}), 404
    if row['status'] not in ('Scheduled', 'Ongoing'):
        conn.close()
        return jsonify({'error': 'This initiative is not accepting volunteers.'}), 409
    if row['volunteers_joined'] >= row['volunteers_needed']:
        conn.close()
        return jsonify({'error': 'This initiative has reached its volunteer target.'}), 409

    now_iso = datetime.now().isoformat(timespec='minutes')
    try:
        conn.execute(f'INSERT INTO initiative_volunteers(initiative_id, user_id, hours_logged, joined_at) VALUES({p},{p},{p},{p})',
                     (init_id, user['id'], 0.0, now_iso))
        conn.execute(f'UPDATE initiatives SET volunteers_joined = volunteers_joined + 1 WHERE id={p}', (init_id,))
        conn.commit()
    except db_layer.get_integrity_error_types():
        conn.rollback()
        conn.close()
        return jsonify({'error': 'You have already joined as a volunteer for this initiative.'}), 409

    updated = conn.execute(f'SELECT * FROM initiatives WHERE id={p}', (init_id,)).fetchone()
    conn.close()
    return jsonify({'message': 'Volunteer joined successfully', 'initiative': dict(updated)})


@app.put('/api/initiatives/<int:init_id>/complete')
def complete_initiative(init_id):
    return jsonify({'error': 'Initiative completion triage is not active in the simplified workflow.'}), 404


# ==============================================================================
# Comments on Posts API
# ==============================================================================

@app.get('/api/posts/<int:post_id>/comments')
def get_comments(post_id):
    p = db_layer.ph()
    conn = db()
    rows = conn.execute(f'SELECT * FROM comments WHERE post_id={p} ORDER BY id ASC', (post_id,)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.post('/api/posts/<int:post_id>/comments')
def add_comment(post_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required. Please sign in to comment.'}), 401

    data, err_resp = parse_json_object()
    if err_resp:
        return err_resp
    content = str(data.get('content', '')).strip()

    if not content:
        return jsonify({'error': 'Comment content cannot be empty.'}), 400
    if len(content) > 2000:
        return jsonify({'error': 'Comment must be at most 2,000 characters.'}), 400

    user_name = user['name']
    user_role = user['role']
    user_id = user['id']
    now_iso = datetime.now().isoformat(timespec='minutes')

    p = db_layer.ph()
    conn = db()
    post = conn.execute(f'SELECT community_id FROM posts WHERE id={p}', (post_id,)).fetchone()
    if not post:
        conn.close()
        return jsonify({'error': 'Post not found.'}), 404
    if post['community_id'] is not None and not is_community_member(conn, user_id, post['community_id']):
        conn.close()
        return jsonify({'error': 'Join this community before commenting.'}), 403
    new_id = db_layer.insert_returning_id(conn, f'''
        INSERT INTO comments(post_id, user_id, user_name, user_role, content, created_at)
        VALUES({p},{p},{p},{p},{p},{p}) RETURNING id
    ''', (post_id, user_id, user_name, user_role, content, now_iso))
    conn.commit()
    conn.close()

    return jsonify({
        'id': new_id,
        'post_id': post_id,
        'user_name': user_name,
        'user_role': user_role,
        'content': content,
        'created_at': now_iso
    }), 201


# ==============================================================================
# Real Searchable Civic Activity Map API
# ==============================================================================

@app.get('/api/map-items')
def get_map_items():
    """Aggregates geo-located civic issues, society-wide initiatives, and active communities for the interactive map."""
    query_str = (request.args.get('query') or '').strip().lower()
    scope = (request.args.get('scope') or 'all').strip().lower()

    p = db_layer.ph()
    conn = db()
    user = get_current_user()
    posts_query = f"SELECT p.*, {POST_COMM_NAME_SQL} FROM posts p LEFT JOIN communities c ON c.id=p.community_id WHERE 1=1"
    inits_query = f"SELECT i.*, {INIT_COMM_NAME_SQL} FROM initiatives i LEFT JOIN communities c ON c.id=i.community_id WHERE i.status IN ('Scheduled', 'Ongoing')"
    posts_params = []

    if scope == 'public':
        posts_query += ' AND p.community_id IS NULL'
    elif scope == 'following' and user and user_has_any_community(conn, user['id']):
        posts_query += f' AND (p.community_id IS NULL OR p.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p}))'
        posts_params.append(user['id'])
    else:
        posts_query += " AND (p.community_id IS NULL OR c.status != 'Rejected')"

    posts = conn.execute(posts_query + ' ORDER BY p.id DESC', posts_params).fetchall()
    # Initiatives remain society-wide on the map.
    initiatives = conn.execute(inits_query + ' ORDER BY i.id DESC').fetchall()
    communities = conn.execute("SELECT * FROM communities WHERE status NOT IN ('Rejected', 'Archived') AND (deletion_scheduled_at IS NULL OR deletion_scheduled_at='') ORDER BY id ASC").fetchall()
    user_id = user['id'] if user else None

    joined_initiatives = set()
    if user_id:
        joined_rows = conn.execute(f'SELECT initiative_id FROM initiative_volunteers WHERE user_id={p}', (user_id,)).fetchall()
        joined_initiatives = set([r['initiative_id'] for r in joined_rows])

    conn.close()

    items = []

    # 1. Active Communities (Navy pins) — skip invalid/missing coordinates
    for c in communities:
        if not is_valid_coord_pair(c['lat'], c['lng']):
            continue
        if query_str:
            match = (query_str in (c['name'] or '').lower() or
                     query_str in (c['locality'] or '').lower() or
                     query_str in (c['city'] or '').lower())
            if not match:
                continue

        items.append({
            'id': f"comm-{c['id']}",
            'db_id': c['id'],
            'type': 'COMMUNITY',
            'title': c['name'],
            'category': 'Community Hub',
            'location': f"{c['locality']}, {c['city']}",
            'locality': c['locality'],
            'city': c['city'],
            'lat': round(float(c['lat']), 3),
            'lng': round(float(c['lng']), 3),
            'member_count': c['member_count'],
            'status': 'Active',
            'pin_color': '#1e3a8a'
        })

    # 2. Scheduled Initiatives (Green pins) — society-wide, skip invalid/missing coordinates
    for init in initiatives:
        if not is_valid_coord_pair(init['lat'], init['lng']):
            continue
        if query_str:
            match = (query_str in (init['title'] or '').lower() or
                     query_str in (init['location'] or '').lower() or
                     query_str in (init['locality'] or '').lower() or
                     query_str in (init['city'] or '').lower() or
                     query_str in (init['community_name'] or '').lower())
            if not match:
                continue

        items.append({
            'id': f"init-{init['id']}",
            'db_id': init['id'],
            'type': 'INITIATIVE',
            'title': init['title'],
            'category': init['category'],
            'community_name': init['community_name'],
            'location': init['location'],
            'locality': init['locality'] or '',
            'city': init['city'] or '',
            'lat': round(float(init['lat']), 3),
            'lng': round(float(init['lng']), 3),
            'date_time': init['date_time'],
            'volunteers_joined': init['volunteers_joined'],
            'volunteers_needed': init['volunteers_needed'],
            'status': init['status'],
            'community_id': init['community_id'],
            'image_url': init['image_url'],
            'pin_color': '#10b981',
            'user_joined': init['id'] in joined_initiatives
        })

    # 3. Issues (Red pins)
    for post in posts:
        pub_loc = (post['public_location'] if 'public_location' in post.keys() and post['public_location'] else post['location']) or ', '.join([x for x in (post['locality'], post['city']) if x])
        if query_str:
            match = (query_str in (post['title'] or '').lower() or
                     query_str in (pub_loc).lower() or
                     query_str in (post['locality'] or '').lower() or
                     query_str in (post['city'] or '').lower() or
                     query_str in (post['community_name'] or '').lower())
            if not match:
                continue

        if post['type'] == 'PROPOSAL':
            continue
        if not is_valid_coord_pair(post['lat'], post['lng']):
            continue
        p_lat = float(post['lat'])
        p_lng = float(post['lng'])
        items.append({
            'id': post['tracking_id'],
            'db_id': post['id'],
            'tracking_id': post['tracking_id'],
            'type': post['type'],
            'title': post['title'],
            'category': post['category'],
            'community_name': post['community_name'],
            'location': pub_loc,
            'locality': post['locality'] or '',
            'city': post['city'] or '',
            'lat': round(p_lat, 3),
            'lng': round(p_lng, 3),
            'status': post['status'],
            'support_count': post['support_count'],
            'author_name': post['author_name'],
            'created_at': post['created_at'],
            'community_id': post['community_id'],
            'pin_color': '#ef4444'
        })

    return jsonify(items)


# ==============================================================================
# Recent Activities / Community Updates Feed API
# ==============================================================================

@app.get('/api/activities/recent')
def get_recent_activities():
    p = db_layer.ph()
    conn = db()
    user = get_current_user()
    query = f'''
        SELECT a.*, {POST_COMM_NAME_SQL}
        FROM complaint_activities a
        JOIN posts p ON a.tracking_id = p.tracking_id
        LEFT JOIN communities c ON p.community_id = c.id
        WHERE 1=1
    '''
    params = []

    if user and user_has_any_community(conn, user['id']):
        query += f' AND (p.community_id IS NULL OR p.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p}))'
        params.append(user['id'])
    else:
        query += " AND (p.community_id IS NULL OR c.status != 'Rejected')"

    query += ' ORDER BY a.id DESC LIMIT 6'
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


# ==============================================================================
# Dashboard KPIs & User Impact API
# ==============================================================================

@app.get('/api/stats')
def get_stats():
    p = db_layer.ph()
    try:
        community_id = parse_optional_int_arg('community_id')
    except ValueError:
        return jsonify({'error': 'Invalid community_id parameter.'}), 400
    conn = db()
    user = get_current_user()

    posts_query = 'SELECT p.* FROM posts p LEFT JOIN communities c ON p.community_id = c.id WHERE 1=1'
    # Initiatives are society-wide unless filtered to a specific community.
    inits_query = 'SELECT i.* FROM initiatives i LEFT JOIN communities c ON i.community_id = c.id WHERE 1=1'
    posts_params = []
    inits_params = []

    if community_id is not None:
        posts_query += f' AND p.community_id={p}'
        inits_query += f' AND i.community_id={p}'
        posts_params.append(community_id)
        inits_params.append(community_id)
    else:
        if user and user_has_any_community(conn, user['id']):
            posts_query += f' AND (p.community_id IS NULL OR p.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p}))'
            posts_params.append(user['id'])
        else:
            posts_query += " AND (p.community_id IS NULL OR c.status NOT IN ('Rejected', 'Archived'))"

    posts = [calculate_priority_and_sla(dict(r)) for r in conn.execute(posts_query, posts_params).fetchall()]
    inits = conn.execute(inits_query, inits_params).fetchall()
    conn.close()

    active_issues = sum(1 for post in posts if post['type'] == 'ISSUE' and post['status'] not in ('Closed', 'Resolved'))
    active_inits = sum(1 for i in inits if i['status'] in ('Scheduled', 'Ongoing'))
    pending_perms = sum(1 for post in posts if post['status'] in ('Needs Review', 'Under Review', 'Open', 'Proposed'))

    return jsonify({
        'active_issues': active_issues,
        'active_initiatives': active_inits,
        'pending_permissions': pending_perms,
        'total_posts': len(posts),
        'overdue_issues': sum(1 for post in posts if post.get('is_overdue'))
    })


@app.get('/api/user/impact')
def get_user_impact():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required. Please sign in to view your impact.'}), 401

    user_id = user['id']
    p = db_layer.ph()
    conn = db()
    v_rows = conn.execute(f'''
        SELECT iv.id, iv.initiative_id, iv.user_id, iv.joined_at, i.title, i.category, i.date_time, i.location
        FROM initiative_volunteers iv
        JOIN initiatives i ON iv.initiative_id = i.id
        WHERE iv.user_id={p}
    ''', (user_id,)).fetchall()

    supported_rows = conn.execute(f'''
        SELECT p.* FROM post_support ps
        JOIN posts p ON ps.post_id = p.id
        WHERE ps.user_id={p} AND p.type='ISSUE'
    ''', (user_id,)).fetchall()

    created_rows = conn.execute(f'SELECT * FROM posts WHERE author_id={p}', (user_id,)).fetchall()
    conn.close()

    total_actions = len(v_rows) + len(supported_rows) + len(created_rows)
    if total_actions >= 5:
        impact_level = 'Community Champion'
    elif total_actions > 0:
        impact_level = 'Active Contributor'
    else:
        impact_level = 'New Member'
    return jsonify({
        'initiatives_joined': len(v_rows),
        'issues_supported': len(supported_rows),
        'posts_created': len(created_rows),
        'volunteered_initiatives': [dict(r) for r in v_rows],
        'impact_level': impact_level
    })


# ==============================================================================
# Preserved Secondary Services (Appointments & Payments)
# ==============================================================================

@app.post('/api/appointments')
def create_appointment():
    return jsonify({'error': 'Municipal appointment booking is coming soon and is currently disabled.'}), 501


@app.post('/api/payments')
def create_payment():
    return jsonify({'error': 'Municipal service payments are coming soon and are currently disabled.'}), 501


@app.cli.command('init-db')
def init_db_command():
    """Initialize database schema without inserting demo data."""
    init_schema()
    print('Database schema initialized.')


@app.cli.command('seed-demo')
def seed_demo_command():
    """Seed local demo data (blocked in production unless FORCE_DEMO_SEED=1)."""
    is_prod = (
        os.environ.get('FLASK_ENV') == 'production'
        or os.environ.get('ENV') == 'production'
        or os.environ.get('RENDER') == 'true'
    )
    if is_prod and os.environ.get('FORCE_DEMO_SEED') != '1':
        raise SystemExit('Refusing to seed demo data in production. Set FORCE_DEMO_SEED=1 to override.')
    init_schema()
    import seed as demo_seed
    demo_seed.seed_demo_data()
    print('Demo data seeded.')


@app.cli.command('cleanup-empty-communities')
def cleanup_empty_communities_command():
    """Archive empty communities whose 24-hour deletion grace period has expired."""
    now_utc = utc_now()
    p = db_layer.ph()
    conn = db()
    try:
        rows = conn.execute('''
            SELECT id, name, deletion_scheduled_at FROM communities
            WHERE status NOT IN ('Rejected', 'Archived')
              AND member_count = 0
              AND deletion_scheduled_at IS NOT NULL
              AND deletion_scheduled_at != ''
        ''').fetchall()
        archived = 0
        for row in rows:
            scheduled_dt = parse_scheduled_utc(row['deletion_scheduled_at'])
            if not scheduled_dt or scheduled_dt > now_utc:
                continue
            cnt = conn.execute(f'SELECT COUNT(DISTINCT user_id) as cnt FROM user_communities WHERE community_id={p}', (row['id'],)).fetchone()
            if (cnt['cnt'] if cnt else 0) == 0:
                archive_community_safely(conn, row['id'])
                archived += 1
        conn.commit()
        print(f'Archived {archived} expired empty community(ies).')
    finally:
        conn.close()


init_schema()

if __name__ == '__main__':
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1', host='127.0.0.1', port=8000)
