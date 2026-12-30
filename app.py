from dotenv import load_dotenv
load_dotenv(override=False)

from flask import Flask, render_template, request, jsonify, session
import click, os, uuid, re, secrets, time
from collections import defaultdict
from datetime import datetime, timedelta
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


def parse_optional_int_arg(name):
    """Parse an optional integer query parameter, treating null/undefined/empty as None."""
    raw = request.args.get(name)
    if raw is None:
        return None
    cleaned = str(raw).strip()
    if not cleaned or cleaned.lower() in ('null', 'undefined', 'none'):
        return None
    return int(cleaned)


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
    return dict(user)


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
    """Check that a Representative actually holds Representative scope in this community."""
    if not user or user.get('role') != 'Representative':
        return False
    p = db_layer.ph()
    row = conn.execute(
        f'SELECT role FROM user_communities WHERE user_id={p} AND community_id={p}',
        (user['id'], community_id)
    ).fetchone()
    if not row:
        return False
    return row['role'] == 'Representative'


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


def sanitize_post_privacy(post_dict, current_user=None):
    """
    Public Map & Feed Privacy:
    Do not expose a resident's exact home address or precise private complaint location on the public Activity Map or public feeds.
    Only the post author, community representatives, and municipal authorities can view exact_location.
    For all public feeds, maps, and search results, location is sanitized to an approximate civic location / landmark / neighbourhood.
    """
    res = dict(post_dict)
    pub_loc = res.get('public_location') or res.get('location') or ''
    locality = res.get('locality') or 'Sector 12'
    city = res.get('city') or 'Noida'

    if not pub_loc:
        pub_loc = f"{locality}, {city}"

    res['location'] = pub_loc
    res['public_location'] = pub_loc

    # Determine if current viewer is privileged (author, representative, or authority)
    is_privileged = False
    if current_user:
        role = current_user.get('role')
        if role == 'Authority':
            is_privileged = True
        elif role == 'Representative' and current_user.get('community_id') == res.get('community_id'):
            is_privileged = True
        elif current_user.get('id') == res.get('author_id'):
            is_privileged = True

    if not is_privileged:
        res['exact_location'] = None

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
        SELECT c.id, c.name, c.locality, c.city, c.member_count, c.status, uc.role as membership_role
        FROM user_communities uc
        JOIN communities c ON uc.community_id = c.id
        WHERE uc.user_id={p}
        ORDER BY CASE WHEN c.id={p} THEN 0 ELSE 1 END ASC, c.name ASC
    ''', (user['id'], user['community_id'])).fetchall()

    user['communities'] = [c['id'] for c in user_comms]
    user['joined_communities'] = [dict(c) for c in user_comms]
    conn.close()

    return jsonify({'user': user, 'csrf_token': get_or_create_csrf_token()})


@app.post('/api/auth/register')
def auth_register():
    client_ip = request.remote_addr or 'unknown'
    if not check_rate_limit(f'register:{client_ip}', limit=15, window_seconds=300):
        return jsonify({'error': 'Too many registration attempts. Please try again later.'}), 429

    data = request.get_json(force=True)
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
        community = conn.execute(f"SELECT id FROM communities WHERE id={p} AND status='Approved'", (community_id,)).fetchone()
        if not community:
            conn.close()
            return jsonify({'error': 'Please select an approved community.'}), 400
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

    data = request.get_json(force=True)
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
            'role': user['role'],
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
# Communities API (Discovery, Joining, Switching & Creation Workflow)
# ==============================================================================

@app.get('/api/communities')
def list_communities():
    user = get_current_user()
    p = db_layer.ph()
    conn = db()
    if user and user.get('role') in ('Authority', 'Admin'):
        rows = conn.execute('SELECT * FROM communities ORDER BY id ASC').fetchall()
    elif user:
        rows = conn.execute(f"SELECT * FROM communities WHERE status='Approved' OR creator_id={p} ORDER BY id ASC", (user['id'],)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM communities WHERE status='Approved' ORDER BY id ASC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.post('/api/communities')
def create_community():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in to request a new community.'}), 401
    if user.get('role') != 'Resident':
        return jsonify({'error': 'Community creation requests must be submitted by a resident account.'}), 403

    data = request.get_json(force=True)
    name = str(data.get('name', '')).strip()
    locality = str(data.get('locality', '')).strip()
    city = str(data.get('city', '')).strip()
    desc = str(data.get('description', '')).strip()
    reason = str(data.get('reason', '')).strip()
    try:
        lat = float(data.get('lat', 28.5355))
        lng = float(data.get('lng', 77.3910))
    except (TypeError, ValueError):
        return jsonify({'error': 'Invalid map coordinates.'}), 400

    if not name or not locality or not city:
        return jsonify({'error': 'Community name, locality, and city are required.'}), 400

    p = db_layer.ph()
    conn = db()
    now_iso = datetime.now().isoformat(timespec='minutes')
    location_str = f"{locality}, {city}"
    cid = db_layer.insert_returning_id(conn, f'''
        INSERT INTO communities(name, location, locality, city, lat, lng, description, reason, creator_id, member_count, created_at, status)
        VALUES({p},{p},{p},{p},{p},{p},{p},{p},{p},1,{p},'Pending') RETURNING id
    ''', (name, location_str, locality, city, lat, lng, desc, reason, user['id'], now_iso))

    # Automatically add creator to user_communities
    conn.execute(f'INSERT INTO user_communities(user_id, community_id, joined_at) VALUES({p},{p},{p}) ON CONFLICT DO NOTHING', (user['id'], cid, now_iso))
    conn.commit()
    conn.close()

    return jsonify({
        'message': 'Community creation request submitted. It is now awaiting Authority review.',
        'id': cid,
        'status': 'Pending'
    }), 201


@app.post('/api/communities/<int:cid>/approve')
def approve_community(cid):
    user = get_current_user()
    if not user or user.get('role') not in ('Authority', 'Admin'):
        return jsonify({'error': 'Unauthorized. Only Civic Authorities can approve communities.'}), 403
    p = db_layer.ph()
    conn = db()
    cur = conn.execute(f"UPDATE communities SET status='Approved' WHERE id={p} AND status='Pending'", (cid,))
    if not cur.rowcount:
        conn.close()
        return jsonify({'error': 'Pending community request not found.'}), 404
    conn.commit()
    conn.close()
    return jsonify({'message': 'Community approved successfully', 'id': cid, 'status': 'Approved'})


@app.post('/api/communities/<int:cid>/reject')
def reject_community(cid):
    user = get_current_user()
    if not user or user.get('role') not in ('Authority', 'Admin'):
        return jsonify({'error': 'Unauthorized. Only Civic Authorities can reject communities.'}), 403
    p = db_layer.ph()
    conn = db()
    cur = conn.execute(f"UPDATE communities SET status='Rejected' WHERE id={p} AND status='Pending'", (cid,))
    if not cur.rowcount:
        conn.close()
        return jsonify({'error': 'Pending community request not found.'}), 404
    conn.commit()
    conn.close()
    return jsonify({'message': 'Community request rejected', 'id': cid, 'status': 'Rejected'})


@app.post('/api/communities/join')
def join_community():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in to join a community.'}), 401

    data = request.get_json(force=True)
    try:
        cid = int(data.get('community_id'))
    except (TypeError, ValueError):
        return jsonify({'error': 'Invalid community.'}), 400

    p = db_layer.ph()
    conn = db()
    comm = conn.execute(f'SELECT * FROM communities WHERE id={p}', (cid,)).fetchone()
    if not comm or comm['status'] != 'Approved':
        conn.close()
        return jsonify({'error': 'Only approved communities can be joined.'}), 404

    now_iso = datetime.now().isoformat(timespec='minutes')
    conn.execute(f'INSERT INTO user_communities(user_id, community_id, joined_at) VALUES({p},{p},{p}) ON CONFLICT DO NOTHING', (user['id'], cid, now_iso))
    conn.execute(f'UPDATE users SET community_id={p} WHERE id={p}', (cid, user['id']))

    # Recalculate member count
    count_row = conn.execute(f'SELECT COUNT(DISTINCT user_id) as cnt FROM user_communities WHERE community_id={p}', (cid,)).fetchone()
    member_count = count_row['cnt'] if count_row else 0
    conn.execute(f'UPDATE communities SET member_count={p} WHERE id={p}', (member_count, cid))
    conn.commit()

    user_comms = conn.execute(f'SELECT community_id FROM user_communities WHERE user_id={p}', (user['id'],)).fetchall()
    comm_ids = [c['community_id'] for c in user_comms]
    conn.close()

    return jsonify({
        'message': f'Successfully joined {comm["name"]}!',
        'community_id': cid,
        'communities': comm_ids,
        'member_count': member_count
    })


@app.post('/api/communities/switch')
def switch_community():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Please sign in.'}), 401
    data = request.get_json(force=True)
    try:
        cid = int(data.get('community_id'))
    except (TypeError, ValueError):
        return jsonify({'error': 'Invalid community.'}), 400

    p = db_layer.ph()
    conn = db()
    membership = conn.execute(f'''
        SELECT c.id FROM user_communities uc
        JOIN communities c ON c.id=uc.community_id
        WHERE uc.user_id={p} AND uc.community_id={p} AND c.status='Approved'
    ''', (user['id'], cid)).fetchone()
    if not membership:
        conn.close()
        return jsonify({'error': 'Join this approved community before switching to it.'}), 403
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
    conn.execute(f'UPDATE communities SET member_count={p} WHERE id={p}', (member_count, cid))
    remaining = conn.execute(f'SELECT community_id FROM user_communities WHERE user_id={p} ORDER BY id ASC', (user['id'],)).fetchall()
    comm_ids = [r['community_id'] for r in remaining]
    new_active = user['community_id']
    if new_active == cid:
        new_active = comm_ids[0] if comm_ids else None
        conn.execute(f'UPDATE users SET community_id={p} WHERE id={p}', (new_active, user['id']))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Left community', 'community_id': new_active, 'communities': comm_ids, 'member_count': member_count})


# ==============================================================================
# Structured Community Discussions API
# ==============================================================================

@app.get('/api/communities/<int:cid>/discussions')
def get_discussions(cid):
    p = db_layer.ph()
    conn = db()
    community = conn.execute(f"SELECT id FROM communities WHERE id={p} AND status='Approved'", (cid,)).fetchone()
    if not community:
        conn.close()
        return jsonify({'error': 'Approved community not found.'}), 404
    rows = conn.execute(f'''
        SELECT d.*, u.name as user_name, u.role as user_role,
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
    data = request.get_json(force=True)
    topic = str(data.get('topic', '')).strip()
    content = str(data.get('content', '')).strip()

    if not topic or not content:
        return jsonify({'error': 'Topic title and discussion content are required.'}), 400

    p = db_layer.ph()
    conn = db()
    community = conn.execute(f'SELECT status FROM communities WHERE id={p}', (cid,)).fetchone()
    if not community or community['status'] != 'Approved':
        conn.close()
        return jsonify({'error': 'Approved community not found.'}), 404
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
    data = request.get_json(force=True)
    content = str(data.get('content', '')).strip()

    if not content:
        return jsonify({'error': 'Reply cannot be empty.'}), 400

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
    if disc['user_id'] != user['id'] and user.get('role') not in ('Representative', 'Authority', 'Admin'):
        conn.close()
        return jsonify({'error': 'Unauthorized to delete this discussion.'}), 403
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
    post_type = request.args.get('type')
    try:
        community_id = parse_optional_int_arg('community_id')
    except ValueError:
        return jsonify({'error': 'Invalid community_id parameter.'}), 400
    conn = db()

    query = 'SELECT p.*, c.name as community_name FROM posts p JOIN communities c ON p.community_id = c.id WHERE 1=1'
    params = []

    if post_type and post_type != 'ALL':
        query += f' AND p.type={p}'
        params.append(post_type.upper())

    if community_id is not None:
        query += f' AND p.community_id={p}'
        params.append(community_id)
    else:
        user = get_current_user()
        if user and user.get('role') not in ('Authority', 'Admin') and user_has_any_community(conn, user['id']):
            query += f' AND p.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p})'
            params.append(user['id'])
        elif not user or (user.get('role') not in ('Authority', 'Admin')):
            query += " AND c.status='Approved'"

    query += ' ORDER BY p.id DESC'
    rows = conn.execute(query, params).fetchall()
    conn.close()

    current_user = get_current_user()
    results = [sanitize_post_privacy(calculate_priority_and_sla(dict(r)), current_user) for r in rows]
    return jsonify(results)


@app.get('/api/posts/<tracking_id>')
def get_single_post(tracking_id):
    p = db_layer.ph()
    conn = db()
    row = conn.execute(f'SELECT * FROM posts WHERE tracking_id={p}', (tracking_id.upper(),)).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'Post not found'}), 404

    current_user = get_current_user()
    data = sanitize_post_privacy(calculate_priority_and_sla(dict(row)), current_user)

    # Activity history audit stream
    act_rows = conn.execute(f'SELECT * FROM complaint_activities WHERE tracking_id={p} ORDER BY id ASC', (tracking_id.upper(),)).fetchall()
    data['activity_history'] = [dict(a) for a in act_rows]

    # Comments
    c_rows = conn.execute(f'SELECT * FROM comments WHERE post_id={p} ORDER BY id ASC', (data['id'],)).fetchall()
    data['comments'] = [dict(c) for c in c_rows]

    conn.close()
    return jsonify(data)


@app.post('/api/posts')
def create_post():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required. Please sign in to raise an issue or proposal.'}), 401

    author_name = user['name']
    author_id = user['id']

    data = request.get_json(force=True)
    post_type = data.get('type', 'ISSUE').upper()
    title = str(data.get('title', '')).strip()
    description = str(data.get('description', '')).strip()
    category = str(data.get('category', 'General')).strip()
    public_location = str(data.get('public_location') or data.get('location', '')).strip()
    exact_location = str(data.get('exact_location', '')).strip()
    locality = str(data.get('locality', 'Sector 12')).strip()
    city = str(data.get('city', 'Noida')).strip()
    try:
        lat = float(data.get('lat', 28.5355))
        lng = float(data.get('lng', 77.3910))
        community_id = int(data.get('community_id', user.get('community_id', 1)))
    except (TypeError, ValueError):
        return jsonify({'error': 'Invalid community or map coordinates.'}), 400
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

    if not public_location:
        public_location = f"{locality}, {city}"

    tracking_id = 'SCP-' + str(uuid.uuid4().int)[-6:]
    now_iso = datetime.now().isoformat(timespec='minutes')
    initial_status = 'Needs Review' if post_type == 'ISSUE' else ('Under Review' if post_type == 'PROPOSAL' else 'Published')
    target_days = CATEGORY_SLA_DAYS.get(category, DEFAULT_SLA_DAYS)

    p = db_layer.ph()
    conn = db()
    community = conn.execute(f'SELECT status FROM communities WHERE id={p}', (community_id,)).fetchone()
    if not community or community['status'] != 'Approved' or not is_community_member(conn, user['id'], community_id):
        conn.close()
        return jsonify({'error': 'Join an approved community before posting there.'}), 403
    new_id = db_layer.insert_returning_id(conn, f'''
        INSERT INTO posts(tracking_id, type, title, description, category, locality, city, location, public_location, exact_location, lat, lng, community_id, author_id, author_name, status, support_count, permission_status, before_image, created_at, target_days)
        VALUES({p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},1,'None',{p},{p},{p}) RETURNING id
    ''', (tracking_id, post_type, title, description, category, locality, city, public_location, public_location, exact_location, lat, lng, community_id, author_id, author_name, initial_status, before_image, now_iso, target_days))

    # Automatically register author's support
    conn.execute(f'INSERT INTO post_support(post_id, user_id, created_at) VALUES({p},{p},{p}) ON CONFLICT DO NOTHING', (new_id, author_id, now_iso))

    log_activity(conn, tracking_id, f"{post_type.capitalize()} Created", f"{post_type.capitalize()} submitted by {author_name}.", now_iso)
    if before_image:
        log_activity(conn, tracking_id, 'Before Evidence Attached', 'Photographic evidence attached with initial report.', now_iso)

    conn.commit()
    conn.close()

    return jsonify({'tracking_id': tracking_id, 'id': new_id, 'status': initial_status, 'type': post_type}), 201


@app.put('/api/posts/<tracking_id>')
def update_post(tracking_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required.'}), 401

    data = request.get_json(force=True)
    status = data.get('status')
    after_image = data.get('after_image')
    permission_status = data.get('permission_status')

    p = db_layer.ph()
    conn = db()
    cur_row = conn.execute(f'SELECT * FROM posts WHERE tracking_id={p}', (tracking_id.upper(),)).fetchone()
    if not cur_row:
        conn.close()
        return jsonify({'error': 'Post not found'}), 404

    old_status = cur_row['status']
    new_status = status if status else old_status
    if after_image is not None:
        try:
            new_after = validate_image_ref(after_image)
        except ValueError as err:
            return jsonify({'error': str(err)}), 400
    else:
        new_after = cur_row['after_image']
    new_perm = permission_status if permission_status else cur_row['permission_status']

    if new_status == 'Resolved' and not str(new_after or '').strip():
        conn.close()
        return jsonify({'error': 'Resolution proof is required before marking an issue resolved.'}), 400

    role = user.get('role')
    if role not in ('Representative', 'Authority'):
        conn.close()
        return jsonify({'error': 'Only representatives or civic authorities can review civic posts.'}), 403

    if role == 'Representative':
        if not is_community_representative(conn, user, cur_row['community_id']):
            conn.close()
            return jsonify({'error': 'You do not represent this community.'}), 403
        allowed_statuses = {
            'ISSUE': ('Needs Review', 'Forwarded to Authority'),
            'PROPOSAL': ('Under Review', 'Community Review', 'Permission Requested')
        }
        if new_status not in allowed_statuses.get(cur_row['type'], ()):
            conn.close()
            return jsonify({'error': 'Representatives can review and forward items, but cannot grant civic approval.'}), 403
        if cur_row['type'] == 'PROPOSAL' and new_status == 'Permission Requested':
            new_perm = 'Requested'
    else:
        allowed_statuses = {
            'ISSUE': ('Forwarded to Authority', 'Assigned', 'In Progress', 'Resolved'),
            'PROPOSAL': ('Permission Requested', 'Approved', 'Rejected')
        }
        if new_status not in allowed_statuses.get(cur_row['type'], ()):
            conn.close()
            return jsonify({'error': 'Invalid authority status transition.'}), 400
        if cur_row['type'] == 'PROPOSAL':
            if cur_row['permission_status'] != 'Requested' and new_status in ('Approved', 'Rejected'):
                conn.close()
                return jsonify({'error': 'Permission must be requested before an authority decision.'}), 409
            if new_status == 'Approved':
                new_perm = 'Approved'
            elif new_status == 'Rejected':
                new_perm = 'Rejected'

    v_stat = cur_row['verification_status']
    if new_status == 'Resolved' and v_stat != 'Verified':
        v_stat = 'Pending'
    elif new_status == 'Closed':
        v_stat = 'Verified'

    conn.execute(f'''
        UPDATE posts SET status={p}, after_image={p}, permission_status={p}, verification_status={p} WHERE tracking_id={p}
    ''', (new_status, new_after, new_perm, v_stat, tracking_id.upper()))

    now_iso = datetime.now().isoformat(timespec='minutes')
    if new_status != old_status:
        if new_status == 'Forwarded to Authority':
            log_activity(conn, tracking_id, 'Forwarded to Authority', f'Representative {user["name"]} verified and forwarded ticket to Municipal Authority.', now_iso)
        elif new_status == 'Assigned':
            log_activity(conn, tracking_id, 'Assigned to Department', f"{cur_row['category']} Department assigned field inspection team.", now_iso)
        elif new_status == 'In Progress':
            log_activity(conn, tracking_id, 'Work Started', 'Municipal field crew deployed on-site for repair.', now_iso)
        elif new_status == 'Resolved':
            log_activity(conn, tracking_id, 'Marked as Resolved', f'Marked as resolved by authority {user["name"]}.', now_iso)
        elif new_status == 'Approved':
            log_activity(conn, tracking_id, 'Proposal Approved', f'Community proposal approved by {user["name"]}.', now_iso)

    if after_image and after_image != cur_row['after_image']:
        log_activity(conn, tracking_id, 'Resolution Proof Added', 'Field inspector uploaded photographic evidence of completed repair.', now_iso)

    conn.commit()
    updated = conn.execute(f'SELECT * FROM posts WHERE tracking_id={p}', (tracking_id.upper(),)).fetchone()
    conn.close()
    return jsonify(calculate_priority_and_sla(dict(updated)))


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
    if not is_community_member(conn, user_id, row['community_id']):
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

    data = request.get_json(force=True)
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
    user = get_current_user()
    if not user or user.get('role') not in ('Representative', 'Authority'):
        return jsonify({'error': 'Only Representatives or Authorities can schedule initiatives.'}), 403
    
    data = request.get_json(force=True) if request.is_json else {}
    p = db_layer.ph()
    conn = db()
    post = conn.execute(f'SELECT * FROM posts WHERE tracking_id={p}', (tracking_id.upper(),)).fetchone()
    if not post:
        conn.close()
        return jsonify({'error': 'Proposal not found'}), 404
    if post['type'] != 'PROPOSAL':
        conn.close()
        return jsonify({'error': 'Only approved proposals can become initiatives.'}), 400
    if post['status'] != 'Approved' or post['permission_status'] != 'Approved':
        conn.close()
        return jsonify({'error': 'The proposal requires representative review and authority permission before scheduling.'}), 409
    if user.get('role') == 'Representative' and not is_community_representative(conn, user, post['community_id']):
        conn.close()
        return jsonify({'error': 'You do not represent this community.'}), 403
    existing = conn.execute(f'SELECT id FROM initiatives WHERE post_id={p}', (post['id'],)).fetchone()
    if existing:
        conn.close()
        return jsonify({'error': 'This proposal is already scheduled.', 'initiative_id': existing['id']}), 409
    
    date_time = data.get('date_time') or 'Upcoming Weekend • 8:00 AM'
    try:
        volunteers_needed = int(data.get('volunteers_needed', 20))
    except (TypeError, ValueError):
        conn.close()
        return jsonify({'error': 'Volunteers needed must be a positive number.'}), 400
    if volunteers_needed < 1:
        conn.close()
        return jsonify({'error': 'Volunteers needed must be a positive number.'}), 400
    image_url = data.get('image_url') or 'https://images.unsplash.com/photo-1542601906990-b4d3fb778b09?w=600&auto=format&fit=crop'
    now_iso = datetime.now().isoformat(timespec='minutes')

    # Insert scheduled initiative
    conn.execute(f'''
        INSERT INTO initiatives(post_id, community_id, title, description, category, locality, city, location, lat, lng, date_time, volunteers_needed, volunteers_joined, status, image_url, created_at)
        VALUES({p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},0,'Scheduled',{p},{p})
    ''', (post['id'], post['community_id'], post['title'], post['description'], post['category'], post['locality'], post['city'], post['location'], post['lat'], post['lng'], date_time, volunteers_needed, image_url, now_iso))
    
    log_activity(conn, tracking_id.upper(), 'Initiative Scheduled', f'Representative {user["name"]} approved proposal and scheduled community initiative.', now_iso)
    conn.commit()
    conn.close()
    return jsonify({'message': 'Proposal approved and scheduled as community initiative!'})


# ==============================================================================
# Community Initiatives & Volunteering API
# ==============================================================================

@app.get('/api/initiatives')
def list_initiatives():
    p = db_layer.ph()
    try:
        community_id = parse_optional_int_arg('community_id')
    except ValueError:
        return jsonify({'error': 'Invalid community_id parameter.'}), 400
    conn = db()

    query = 'SELECT i.*, c.name as community_name FROM initiatives i JOIN communities c ON i.community_id = c.id WHERE 1=1'
    params = []

    if community_id is not None:
        query += f' AND i.community_id={p}'
        params.append(community_id)
    else:
        user = get_current_user()
        if user and user.get('role') not in ('Authority', 'Admin') and user_has_any_community(conn, user['id']):
            query += f' AND i.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p})'
            params.append(user['id'])
        elif not user or (user.get('role') not in ('Authority', 'Admin')):
            query += " AND c.status='Approved'"

    query += ' ORDER BY i.id DESC'
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.post('/api/initiatives')
def create_initiative():
    user = get_current_user()
    if not user or user.get('role') not in ('Representative', 'Authority'):
        return jsonify({'error': 'Only Community Representatives or Authorities can schedule initiatives.'}), 403

    data = request.get_json(force=True)
    tracking_id = str(data.get('tracking_id', '')).strip().upper()
    date_time = str(data.get('date_time', '')).strip()
    try:
        volunteers_needed = int(data.get('volunteers_needed', 10))
    except (TypeError, ValueError):
        return jsonify({'error': 'Volunteers needed must be a number.'}), 400
    try:
        image_url = validate_image_ref(data.get('image_url', ''))
    except ValueError as err:
        return jsonify({'error': str(err)}), 400

    if not tracking_id or not date_time or volunteers_needed < 1:
        return jsonify({'error': 'An approved proposal, date/time, and volunteer target are required.'}), 400

    p = db_layer.ph()
    now_iso = datetime.now().isoformat(timespec='minutes')
    conn = db()
    post = conn.execute(f'''
        SELECT * FROM posts
        WHERE tracking_id={p} AND type='PROPOSAL' AND status='Approved' AND permission_status='Approved'
    ''', (tracking_id,)).fetchone()
    if not post:
        conn.close()
        return jsonify({'error': 'Approved proposal with civic permission not found.'}), 409
    if user.get('role') == 'Representative' and not is_community_representative(conn, user, post['community_id']):
        conn.close()
        return jsonify({'error': 'You do not represent this community.'}), 403
    existing = conn.execute(f'SELECT id FROM initiatives WHERE post_id={p}', (post['id'],)).fetchone()
    if existing:
        conn.close()
        return jsonify({'error': 'This proposal is already scheduled.', 'initiative_id': existing['id']}), 409
    init_id = db_layer.insert_returning_id(conn, f'''
        INSERT INTO initiatives(post_id, community_id, title, description, category, locality, city, location, lat, lng, date_time, volunteers_needed, volunteers_joined, status, image_url, created_at)
        VALUES({p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},0,'Scheduled',{p},{p}) RETURNING id
    ''', (post['id'], post['community_id'], post['title'], post['description'], post['category'], post['locality'], post['city'], post['public_location'] or post['location'], post['lat'], post['lng'], date_time, volunteers_needed, image_url, now_iso))

    log_activity(conn, tracking_id, 'Initiative Scheduled', f'{user["name"]} scheduled the approved proposal as a community initiative.', now_iso)
    conn.commit()
    conn.close()
    return jsonify({'message': 'Initiative scheduled successfully', 'id': init_id}), 201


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
    community = conn.execute(f'SELECT status FROM communities WHERE id={p}', (row['community_id'],)).fetchone()
    if not community or community['status'] != 'Approved' or not is_community_member(conn, user['id'], row['community_id']):
        conn.close()
        return jsonify({'error': 'Join this approved community before volunteering.'}), 403

    now_iso = datetime.now().isoformat(timespec='minutes')
    try:
        conn.execute(f'INSERT INTO initiative_volunteers(initiative_id, user_id, hours_logged, joined_at) VALUES({p},{p},{p},{p})',
                     (init_id, user['id'], 3.0, now_iso))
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
    user = get_current_user()
    if not user or user.get('role') not in ('Representative', 'Authority'):
        return jsonify({'error': 'Unauthorized'}), 403

    data = request.get_json(force=True)
    try:
        completion_proof = validate_image_ref(data.get('completion_proof', ''))
    except ValueError as err:
        return jsonify({'error': str(err)}), 400

    p = db_layer.ph()
    conn = db()
    initiative = conn.execute(f'SELECT community_id FROM initiatives WHERE id={p}', (init_id,)).fetchone()
    if not initiative:
        conn.close()
        return jsonify({'error': 'Initiative not found.'}), 404
    if user.get('role') == 'Representative' and not is_community_representative(conn, user, initiative['community_id']):
        conn.close()
        return jsonify({'error': 'You do not represent this community.'}), 403
    conn.execute(f"UPDATE initiatives SET status='Completed', completion_proof={p} WHERE id={p}", (completion_proof, init_id))
    conn.commit()
    updated = conn.execute(f'SELECT * FROM initiatives WHERE id={p}', (init_id,)).fetchone()
    conn.close()
    return jsonify(dict(updated))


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

    data = request.get_json(force=True)
    content = str(data.get('content', '')).strip()

    if not content:
        return jsonify({'error': 'Comment content cannot be empty.'}), 400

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
    if not is_community_member(conn, user_id, post['community_id']):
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
    """Aggregates all geo-located civic issues, scheduled initiatives, and approved communities for the interactive map."""
    query_str = (request.args.get('query') or '').strip().lower()

    p = db_layer.ph()
    conn = db()
    user = get_current_user()
    posts_query = 'SELECT p.*, c.name as community_name FROM posts p JOIN communities c ON c.id=p.community_id WHERE 1=1'
    inits_query = "SELECT i.*, c.name as community_name FROM initiatives i JOIN communities c ON c.id=i.community_id WHERE i.status IN ('Scheduled', 'Ongoing')"
    params = []

    if user and user.get('role') not in ('Authority', 'Admin') and user_has_any_community(conn, user['id']):
        posts_query += f' AND p.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p})'
        inits_query += f' AND i.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p})'
        params.append(user['id'])
    elif not user or (user.get('role') not in ('Authority', 'Admin')):
        posts_query += " AND c.status='Approved'"
        inits_query += " AND c.status='Approved'"

    posts = conn.execute(posts_query + ' ORDER BY p.id DESC', params).fetchall()
    initiatives = conn.execute(inits_query + ' ORDER BY i.id DESC', params).fetchall()
    communities = conn.execute("SELECT * FROM communities WHERE status='Approved' ORDER BY id ASC").fetchall()
    user_id = user['id'] if user else None

    joined_initiatives = set()
    if user_id:
        joined_rows = conn.execute(f'SELECT initiative_id FROM initiative_volunteers WHERE user_id={p}', (user_id,)).fetchall()
        joined_initiatives = set([r['initiative_id'] for r in joined_rows])
        
    conn.close()

    items = []


    # 1. Approved Communities (Navy pins)
    for c in communities:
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
            'lat': c['lat'],
            'lng': c['lng'],
            'member_count': c['member_count'],
            'status': 'Approved',
            'pin_color': '#1e3a8a'  # Navy
        })

    # 2. Scheduled Initiatives (Green pins)
    for init in initiatives:
        if query_str:
            match = (query_str in (init['title'] or '').lower() or
                     query_str in (init['location'] or '').lower() or
                     query_str in (init['locality'] if 'locality' in init.keys() else '').lower() or
                     query_str in (init['city'] if 'city' in init.keys() else '').lower())
            if not match:
                continue

        items.append({
            'id': f"init-{init['id']}",
            'db_id': init['id'],
            'type': 'INITIATIVE',
            'title': init['title'],
            'category': init['category'],
            'location': init['location'],
            'locality': init['locality'] if 'locality' in init.keys() else 'Sector 12',
            'city': init['city'] if 'city' in init.keys() else 'Noida',
            'lat': init['lat'],
            'lng': init['lng'],
            'date_time': init['date_time'],
            'volunteers_joined': init['volunteers_joined'],
            'volunteers_needed': init['volunteers_needed'],
            'status': init['status'],
            'community_id': init['community_id'],
            'image_url': init['image_url'],
            'pin_color': '#10b981',  # Green
            'user_joined': init['id'] in joined_initiatives
        })

    # 3. Issues (Red pins)
    for p in posts:
        pub_loc = (p['public_location'] if 'public_location' in p.keys() and p['public_location'] else p['location']) or f"{p['locality']}, {p['city']}"
        if query_str:
            match = (query_str in (p['title'] or '').lower() or
                     query_str in (pub_loc).lower() or
                     query_str in (p['locality'] if 'locality' in p.keys() else '').lower() or
                     query_str in (p['city'] if 'city' in p.keys() else '').lower())
            if not match:
                continue

        if p['type'] == 'PROPOSAL': continue
        is_issue = p['type'] == 'ISSUE'
        items.append({
            'id': p['tracking_id'],
            'db_id': p['id'],
            'tracking_id': p['tracking_id'],
            'type': p['type'],
            'title': p['title'],
            'category': p['category'],
            'location': pub_loc,  # Public approximate civic location / landmark only (never exposes private residential address)
            'locality': p['locality'] if 'locality' in p.keys() else 'Sector 12',
            'city': p['city'] if 'city' in p.keys() else 'Noida',
            'lat': round(float(p['lat']), 3),
            'lng': round(float(p['lng']), 3),
            'status': p['status'],
            'support_count': p['support_count'],
            'author_name': p['author_name'],
            'created_at': p['created_at'],
            'community_id': p['community_id'],
            'pin_color': '#ef4444' if is_issue else '#3b82f6'  # Red for issue, Blue for proposal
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
    query = '''
        SELECT a.*, c.name as community_name
        FROM complaint_activities a
        JOIN posts p ON a.tracking_id = p.tracking_id
        JOIN communities c ON p.community_id = c.id
        WHERE 1=1
    '''
    params = []

    if user and user.get('role') not in ('Authority', 'Admin') and user_has_any_community(conn, user['id']):
        query += f' AND p.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p})'
        params.append(user['id'])
    elif not user or (user.get('role') not in ('Authority', 'Admin')):
        query += " AND c.status='Approved'"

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

    posts_query = 'SELECT p.* FROM posts p JOIN communities c ON p.community_id = c.id WHERE 1=1'
    inits_query = 'SELECT i.* FROM initiatives i JOIN communities c ON i.community_id = c.id WHERE 1=1'
    vol_query = '''
        SELECT SUM(iv.hours_logged) AS total_hours
        FROM initiative_volunteers iv
        JOIN initiatives i ON i.id=iv.initiative_id
        JOIN communities c ON i.community_id = c.id
        WHERE 1=1
    '''
    params = []

    if community_id is not None:
        posts_query += f' AND p.community_id={p}'
        inits_query += f' AND i.community_id={p}'
        vol_query += f' AND i.community_id={p}'
        params.append(community_id)
    else:
        if user and user.get('role') not in ('Authority', 'Admin') and user_has_any_community(conn, user['id']):
            posts_query += f' AND p.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p})'
            inits_query += f' AND i.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p})'
            vol_query += f' AND i.community_id IN (SELECT community_id FROM user_communities WHERE user_id={p})'
            params.append(user['id'])
        elif not user or (user.get('role') not in ('Authority', 'Admin')):
            posts_query += " AND c.status='Approved'"
            inits_query += " AND c.status='Approved'"
            vol_query += " AND c.status='Approved'"

    posts = [calculate_priority_and_sla(dict(r)) for r in conn.execute(posts_query, params).fetchall()]
    inits = conn.execute(inits_query, params).fetchall()
    volunteers = conn.execute(vol_query, params).fetchone()
    conn.close()

    active_issues = sum(1 for p in posts if p['type'] == 'ISSUE' and p['status'] not in ('Closed', 'Resolved'))
    active_inits = sum(1 for i in inits if i['status'] in ('Scheduled', 'Ongoing'))
    pending_perms = sum(1 for p in posts if p.get('permission_status') == 'Requested' or p['status'] in ('Needs Review', 'Under Review'))
    total_volunteering_hours = round(volunteers['total_hours'] or 0.0, 1)

    return jsonify({
        'active_issues': active_issues,
        'active_initiatives': active_inits,
        'pending_permissions': pending_perms,
        'volunteering_hours': total_volunteering_hours,
        'total_posts': len(posts),
        'overdue_issues': sum(1 for p in posts if p.get('is_overdue'))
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
        SELECT iv.*, i.title, i.category, i.date_time, i.location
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

    total_hours = sum(r['hours_logged'] for r in v_rows)
    return jsonify({
        'volunteering_hours': round(total_hours, 1),
        'initiatives_joined': len(v_rows),
        'issues_supported': len(supported_rows),
        'posts_created': len(created_rows),
        'volunteered_initiatives': [dict(r) for r in v_rows],
        'impact_level': 'Community Champion (Top 10%)' if total_hours >= 5 else 'Active Contributor'
    })


# ==============================================================================
# Preserved Secondary Services (Appointments & Payments)
# ==============================================================================

@app.post('/api/appointments')
def create_appointment():
    if not get_current_user():
        return jsonify({'error': 'Authentication required. Please sign in to book an appointment.'}), 401
    data = request.get_json(force=True)
    if not all(str(data.get(k, '')).strip() for k in ('department', 'date', 'time')):
        return jsonify({'error': 'Please select department, date and time'}), 400
    ref = 'APT-' + str(uuid.uuid4().int)[-6:]
    p = db_layer.ph()
    conn = db()
    conn.execute(f'INSERT INTO appointments(reference_id,department,date,time,purpose,created_at) VALUES({p},{p},{p},{p},{p},{p})',
                 (ref, data['department'], data['date'], data['time'], data.get('purpose', ''), datetime.now().isoformat(timespec='minutes')))
    conn.commit()
    conn.close()
    return jsonify({'reference_id': ref}), 201


@app.post('/api/payments')
def create_payment():
    if not get_current_user():
        return jsonify({'error': 'Authentication required. Please sign in to record a service payment.'}), 401
    data = request.get_json(force=True)
    if not str(data.get('reference_no', '')).strip():
        return jsonify({'error': 'Enter a reference number'}), 400
    try:
        amount = float(data.get('amount', 0))
    except Exception:
        return jsonify({'error': 'Enter a valid amount'}), 400
    if amount <= 0:
        return jsonify({'error': 'Amount must be greater than zero'}), 400
    receipt = 'RCPT-' + str(uuid.uuid4().int)[-6:]
    p = db_layer.ph()
    conn = db()
    conn.execute(f'INSERT INTO payments(receipt_id,service,reference_no,amount,created_at) VALUES({p},{p},{p},{p},{p})',
                 (receipt, data.get('service', 'Municipal Service'), data['reference_no'].strip(), amount, datetime.now().isoformat(timespec='minutes')))
    conn.commit()
    conn.close()
    return jsonify({'receipt_id': receipt}), 201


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


@app.cli.command('promote-authority')
@click.argument('email')
def promote_authority_command(email):
    """Safely promote an existing registered account to the Authority role."""
    target_email = str(email or '').strip().lower()
    if not EMAIL_RE.match(target_email):
        raise SystemExit(f'Invalid email address: {email}')
    p = db_layer.ph()
    conn = db()
    try:
        user = conn.execute(f'SELECT id, role FROM users WHERE email={p}', (target_email,)).fetchone()
        if not user:
            raise SystemExit(f'No registered user found with email: {target_email}')
        if user['role'] == 'Authority':
            print(f'{target_email} already has the Authority role.')
            return
        conn.execute(f"UPDATE users SET role='Authority' WHERE id={p}", (user['id'],))
        conn.commit()
        print(f'Promoted {target_email} to Authority.')
    finally:
        conn.close()


init_schema()

if __name__ == '__main__':
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1', host='127.0.0.1', port=8000)
