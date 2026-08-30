from flask import Flask, render_template, request, jsonify, session
import sqlite3, os, uuid
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'civic-connect-super-secret-key-2026')
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
)
DB_PATH = os.path.join(os.path.dirname(__file__), 'civic.db')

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
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_current_user():
    """Helper to retrieve the authenticated user from session."""
    user_id = session.get('user_id')
    if not user_id:
        return None
    conn = db()
    user = conn.execute('SELECT id, name, email, role, community_id, avatar FROM users WHERE id=?', (user_id,)).fetchone()
    conn.close()
    if not user:
        session.clear()
        return None
    return dict(user)


def is_community_member(conn, user_id, community_id):
    return conn.execute(
        'SELECT 1 FROM user_communities WHERE user_id=? AND community_id=?',
        (user_id, community_id)
    ).fetchone() is not None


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
    ts = timestamp or datetime.now().isoformat(timespec='minutes')
    conn.execute('''
        INSERT OR IGNORE INTO complaint_activities(tracking_id, activity_type, description, created_at)
        VALUES(?,?,?,?)
    ''', (tracking_id.upper(), activity_type, description, ts))


def init_db():
    conn = db()
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'Resident', -- 'Resident', 'Representative', 'Authority'
        community_id INTEGER DEFAULT 1,
        avatar TEXT DEFAULT '',
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS communities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        location TEXT NOT NULL,
        locality TEXT NOT NULL,
        city TEXT NOT NULL,
        lat REAL DEFAULT 28.5355,
        lng REAL DEFAULT 77.3910,
        description TEXT DEFAULT '',
        member_count INTEGER DEFAULT 1,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS user_communities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        community_id INTEGER NOT NULL,
        joined_at TEXT NOT NULL,
        UNIQUE(user_id, community_id)
    );

    CREATE TABLE IF NOT EXISTS posts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tracking_id TEXT UNIQUE NOT NULL,
        type TEXT NOT NULL, -- 'ISSUE', 'PROPOSAL', 'INITIATIVE', 'UPDATE'
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        category TEXT NOT NULL,
        locality TEXT DEFAULT 'Sector 12',
        city TEXT DEFAULT 'Noida',
        location TEXT NOT NULL,
        lat REAL DEFAULT 28.5355,
        lng REAL DEFAULT 77.3910,
        community_id INTEGER DEFAULT 1,
        author_id INTEGER,
        author_name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'Submitted', 
        support_count INTEGER DEFAULT 1,
        permission_status TEXT DEFAULT 'None', -- 'None', 'Requested', 'Approved', 'Rejected'
        before_image TEXT DEFAULT '',
        after_image TEXT DEFAULT '',
        verification_status TEXT DEFAULT 'Pending',
        created_at TEXT NOT NULL,
        target_days INTEGER DEFAULT 3
    );

    CREATE TABLE IF NOT EXISTS post_support (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        post_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(post_id, user_id)
    );

    CREATE TABLE IF NOT EXISTS initiatives (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        post_id INTEGER,
        community_id INTEGER DEFAULT 1,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        category TEXT NOT NULL,
        locality TEXT DEFAULT 'Sector 12',
        city TEXT DEFAULT 'Noida',
        location TEXT NOT NULL,
        lat REAL DEFAULT 28.5355,
        lng REAL DEFAULT 77.3910,
        date_time TEXT NOT NULL,
        volunteers_needed INTEGER DEFAULT 10,
        volunteers_joined INTEGER DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'Scheduled', -- 'Scheduled', 'Ongoing', 'Completed', 'Cancelled'
        image_url TEXT DEFAULT '',
        completion_proof TEXT DEFAULT '',
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS initiative_volunteers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        initiative_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        hours_logged REAL DEFAULT 0,
        joined_at TEXT NOT NULL,
        UNIQUE(initiative_id, user_id)
    );

    CREATE TABLE IF NOT EXISTS comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        post_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        user_name TEXT NOT NULL,
        user_role TEXT NOT NULL DEFAULT 'Resident',
        content TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS complaint_activities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tracking_id TEXT NOT NULL,
        activity_type TEXT NOT NULL,
        description TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    
    CREATE TABLE IF NOT EXISTS community_discussions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        community_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        user_name TEXT NOT NULL,
        topic TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT NOT NULL,
        upvotes INTEGER DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS discussion_replies (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        discussion_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        user_name TEXT NOT NULL,
        user_role TEXT NOT NULL DEFAULT 'Resident',
        content TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS discussion_upvotes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        discussion_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(discussion_id, user_id)
    );

    CREATE TABLE IF NOT EXISTS appointments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        reference_id TEXT UNIQUE NOT NULL,
        department TEXT NOT NULL,
        date TEXT NOT NULL,
        time TEXT NOT NULL,
        purpose TEXT,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        receipt_id TEXT UNIQUE NOT NULL,
        service TEXT NOT NULL,
        reference_no TEXT NOT NULL,
        amount REAL NOT NULL,
        created_at TEXT NOT NULL
    );
    ''')

    # Performance Indexes
    conn.executescript('''
    CREATE INDEX IF NOT EXISTS idx_posts_community ON posts(community_id);
    CREATE INDEX IF NOT EXISTS idx_posts_tracking ON posts(tracking_id);
    CREATE INDEX IF NOT EXISTS idx_inits_community ON initiatives(community_id);
    CREATE INDEX IF NOT EXISTS idx_user_comms_user ON user_communities(user_id);
    CREATE INDEX IF NOT EXISTS idx_user_comms_comm ON user_communities(community_id);
    CREATE INDEX IF NOT EXISTS idx_post_support_post ON post_support(post_id);
    ''')

    # Safe auto-migration for existing SQLite columns
    def ensure_column(table, col, col_type):
        try:
            cols = [r['name'] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
            if col not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
        except Exception:
            pass

    ensure_column('posts', 'locality', "TEXT DEFAULT 'Sector 12'")
    ensure_column('posts', 'city', "TEXT DEFAULT 'Noida'")
    ensure_column('posts', 'location', "TEXT DEFAULT ''")
    ensure_column('posts', 'public_location', "TEXT DEFAULT ''")
    ensure_column('posts', 'exact_location', "TEXT DEFAULT ''")
    ensure_column('posts', 'lat', "REAL DEFAULT 28.5355")
    ensure_column('posts', 'lng', "REAL DEFAULT 77.3910")
    ensure_column('posts', 'permission_status', "TEXT DEFAULT 'None'")
    ensure_column('posts', 'verification_status', "TEXT DEFAULT 'Pending'")
    ensure_column('posts', 'before_image', "TEXT DEFAULT ''")
    ensure_column('posts', 'after_image', "TEXT DEFAULT ''")

    ensure_column('communities', 'locality', "TEXT DEFAULT 'Sector 12'")
    ensure_column('communities', 'city', "TEXT DEFAULT 'Noida'")
    ensure_column('communities', 'lat', "REAL DEFAULT 28.5355")
    ensure_column('communities', 'lng', "REAL DEFAULT 77.3910")
    ensure_column('communities', 'status', "TEXT DEFAULT 'Approved'")
    ensure_column('communities', 'creator_id', "INTEGER DEFAULT 1")
    ensure_column('communities', 'reason', "TEXT DEFAULT ''")

    ensure_column('initiatives', 'locality', "TEXT DEFAULT 'Sector 12'")
    ensure_column('initiatives', 'city', "TEXT DEFAULT 'Noida'")
    ensure_column('initiatives', 'lat', "REAL DEFAULT 28.5355")
    ensure_column('initiatives', 'lng', "REAL DEFAULT 77.3910")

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

    # Seed initial data across NCR localities
    now_iso = datetime.now().isoformat(timespec='minutes')

    # 1. Communities across NCR localities
    communities = [
        (1, 'Green Park Society', 'Sector 12, Noida', 'Sector 12', 'Noida', 28.5355, 77.3910, 'Active residential welfare association with 450+ families.', 'RWA Welfare Association', 1, 450, now_iso, 'Approved'),
        (2, 'Sunrise Heights', 'Sector 62, Noida', 'Sector 62', 'Noida', 28.6280, 77.3649, 'High-rise gated society focused on green energy and waste management.', 'High-rise welfare group', 4, 320, now_iso, 'Approved'),
        (3, 'Gaur City Community', 'Indirapuram, Ghaziabad', 'Indirapuram', 'Ghaziabad', 28.6415, 77.3712, 'Vibrant township active in cleanliness and road safety drives.', 'Township civic community', 5, 620, now_iso, 'Approved'),
        (4, 'Gulmohar Enclave', 'Raj Nagar Extension, Ghaziabad', 'Raj Nagar Extension', 'Ghaziabad', 28.6940, 77.4320, 'Civic community dedicated to park revival and clean water advocacy.', 'Neighborhood civic society', 1, 580, now_iso, 'Approved')
    ]
    for c in communities:
        conn.execute('INSERT OR IGNORE INTO communities(id, name, location, locality, city, lat, lng, description, reason, creator_id, member_count, created_at, status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)', c)

    # 2. Demo Users (Resident, Representative, Authority) with password 'password123'
    demo_users = [
        (1, 'Naman Verma', 'naman@civic.org', generate_password_hash('password123'), 'Resident', 1, '', now_iso),
        (2, 'Priya Sharma', 'priya@civic.org', generate_password_hash('password123'), 'Representative', 1, '', now_iso),
        (3, 'Rajesh Kumar', 'inspector@civic.org', generate_password_hash('password123'), 'Authority', 1, '', now_iso),
        (4, 'Arjun Mehta', 'arjun@civic.org', generate_password_hash('password123'), 'Resident', 2, '', now_iso),
        (5, 'Sneha Iyer', 'sneha@civic.org', generate_password_hash('password123'), 'Resident', 3, '', now_iso)
    ]
    for u in demo_users:
        conn.execute('INSERT OR IGNORE INTO users(id, name, email, password_hash, role, community_id, avatar, created_at) VALUES(?,?,?,?,?,?,?,?)', u)

    # 3. Seed user_communities (Multiple Community Memberships)
    seed_user_communities = [
        (1, 1, now_iso), # Naman in Green Park Society
        (1, 2, now_iso), # Naman in Sunrise Heights
        (2, 1, now_iso), # Priya in Green Park Society
        (3, 1, now_iso), # Rajesh in Green Park Society
        (4, 2, now_iso), # Arjun in Sunrise Heights
        (5, 3, now_iso), # Sneha in Gaur City Community
    ]
    for uc in seed_user_communities:
        conn.execute('INSERT OR IGNORE INTO user_communities(user_id, community_id, joined_at) VALUES(?,?,?)', uc)

    # 4. Seed Posts (Issues, Proposals, Updates) with Public General Civic Location + Confidential Exact Inspection Location
    seed_posts = [
        (1, 'SCP-1042', 'ISSUE', 'Streetlight not working near Gate 3', 'Streetlight flickering and completely dark at night near pedestrian walkway gate 3.', 'Electricity', 'Sector 12', 'Noida', 'Near Gate 3, Sector 12', 'Near Gate 3, Sector 12', 'Adjacent to Substation Box 4B, Lane 2, Sector 12', 28.5360, 77.3915, 1, 2, 'Priya Sharma', 'Needs Review', 23, 'None', '', '', 'Pending', now_iso, 2),
        (2, 'SCP-1038', 'PROPOSAL', 'Plant 50 flowering trees in community park', 'Proposal to add 50 indigenous flowering trees along the perimeter jogging track for shade.', 'Environment', 'Sector 12', 'Noida', 'Community Central Park, Sector 12', 'Community Central Park, Sector 12', 'East Jogging Track, Central Park', 28.5350, 77.3905, 1, 4, 'Arjun Mehta', 'Under Review', 38, 'Approved', '', '', 'Pending', now_iso, 7),
        (3, 'SCP-1029', 'ISSUE', 'Garbage not collected since 3 days', 'Municipal waste dumpster overflowing outside wholesale market lane causing foul odor.', 'Sanitation', 'Sector 12', 'Noida', 'Block B Market Lane, Sector 12', 'Block B Market Lane, Sector 12', 'Behind Shop 14 Dumpster, Sector 12', 28.5372, 77.3930, 1, 1, 'Naman Verma', 'In Progress', 17, 'None', '', '', 'Pending', now_iso, 2),
        (4, 'SCP-1015', 'PROPOSAL', 'Diwali Clean-up & Anti-Litter Drive', 'Organize post-festival neighborhood clean-up and distribute reusable cloth bags.', 'Sanitation', 'Indirapuram', 'Ghaziabad', 'Main Central Avenue, Indirapuram', 'Main Central Avenue, Indirapuram', 'Community Grounds, Indirapuram', 28.6418, 77.3720, 3, 5, 'Sneha Iyer', 'Approved', 42, 'Approved', '', '', 'Pending', now_iso, 3),
        (5, 'SCP-1008', 'UPDATE', 'Park benches proposal approved by Municipal RWA', 'Municipal authority approved placement of 8 recycled timber benches in Central Park.', 'Parks', 'Sector 12', 'Noida', 'Central Community Park, Sector 12', 'Central Community Park, Sector 12', 'Central Park Gazebo, Sector 12', 28.5352, 77.3908, 1, 2, 'Priya Sharma', 'Completed', 54, 'Approved', '', '', 'Verified', now_iso, 4),
        (6, 'SCP-1055', 'ISSUE', 'Open Pothole on Sector 62 Main Road', 'Dangerous pothole near the metro station exit causing traffic slowdowns and bike falls.', 'Roads', 'Sector 62', 'Noida', 'Near Metro Pillar 42, Sector 62', 'Near Metro Pillar 42, Sector 62', 'Main Road 20m from Metro Gate 1, Sector 62', 28.6290, 77.3655, 2, 4, 'Arjun Mehta', 'Needs Review', 19, 'None', '', '', 'Pending', now_iso, 5),
        (7, 'SCP-1060', 'ISSUE', 'Water logging in Gulmohar Enclave main entrance', 'Rainwater accumulation due to choked roadside drainage system.', 'Water', 'Raj Nagar Extension', 'Ghaziabad', 'Main Entrance Gate, Gulmohar Enclave', 'Main Entrance Gate, Gulmohar Enclave', 'Culvert line next to Security Cabin, Gulmohar Enclave', 28.6942, 77.4325, 4, 1, 'Naman Verma', 'Needs Review', 15, 'None', '', '', 'Pending', now_iso, 3)
    ]
    for p in seed_posts:
        cur = conn.execute('''
            INSERT OR IGNORE INTO posts(id, tracking_id, type, title, description, category, locality, city, location, public_location, exact_location, lat, lng, community_id, author_id, author_name, status, support_count, permission_status, before_image, after_image, verification_status, created_at, target_days)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ''', p)
        if cur.rowcount:
            log_activity(conn, p[1], f"{p[2].capitalize()} Created", f"{p[2].capitalize()} raised by {p[15]}.", now_iso)

    # 5. Seed Initiatives
    seed_initiatives = [
        (1, 2, 1, 'Tree Plantation Drive', 'Join us this Sunday to plant 50 native trees across the Sector 12 community park. Saplings and tools provided.', 'Environment', 'Sector 12', 'Noida', 'Community Central Park, Sector 12', 28.5350, 77.3905, 'Sun, 25 Aug • 8:00 AM', 25, 14, 'Scheduled', 'https://images.unsplash.com/photo-1542601906990-b4d3fb778b09?w=600&auto=format&fit=crop', '', now_iso),
        (2, 4, 3, 'Indirapuram Clean-up Drive', 'Neighborhood sanitation and plastic waste segregation drive along Indirapuram Main Market.', 'Sanitation', 'Indirapuram', 'Ghaziabad', 'Indirapuram Central Market', 28.6418, 77.3720, 'Sat, 24 Aug • 7:00 AM', 20, 18, 'Scheduled', 'https://images.unsplash.com/photo-1618477461853-cf6ed80faba5?w=600&auto=format&fit=crop', '', now_iso),
        (3, None, 1, 'E-waste & Recycling Collection', 'Bring obsolete electronics, batteries, and appliances for safe certified recycling at the clubhouse.', 'Environment', 'Sector 12', 'Noida', 'Near Club House, Sector 12', 28.5345, 77.3895, 'Sun, 25 Aug • 10:00 AM', 10, 8, 'Scheduled', 'https://images.unsplash.com/photo-1532996122724-e3c354a0b15b?w=600&auto=format&fit=crop', '', now_iso),
        (4, None, 2, 'Sector 62 Solar Energy Workshop', 'Learn about residential rooftop solar subsidies and net metering benefits for apartments.', 'Environment', 'Sector 62', 'Noida', 'Sunrise Heights Community Hall', 28.6285, 77.3650, 'Sat, 31 Aug • 4:00 PM', 30, 12, 'Scheduled', 'https://images.unsplash.com/photo-1509391365360-2e959784a276?w=600&auto=format&fit=crop', '', now_iso),
        (5, None, 4, 'Raj Nagar Park Revival Drive', 'Community clean-up and landscaping drive for Gulmohar Enclave Central Park.', 'Environment', 'Raj Nagar Extension', 'Ghaziabad', 'Gulmohar Enclave Park', 28.6940, 77.4320, 'Sun, 01 Sep • 7:30 AM', 25, 10, 'Scheduled', 'https://images.unsplash.com/photo-1542601906990-b4d3fb778b09?w=600&auto=format&fit=crop', '', now_iso)
    ]
    for init in seed_initiatives:
        conn.execute('''
            INSERT OR IGNORE INTO initiatives(id, post_id, community_id, title, description, category, locality, city, location, lat, lng, date_time, volunteers_needed, volunteers_joined, status, image_url, completion_proof, created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ''', init)

    # 6. Seed Volunteer records
    conn.execute('INSERT OR IGNORE INTO initiative_volunteers(initiative_id, user_id, hours_logged, joined_at) VALUES(1, 1, 4.0, ?)', (now_iso,))
    conn.execute('INSERT OR IGNORE INTO initiative_volunteers(initiative_id, user_id, hours_logged, joined_at) VALUES(2, 1, 3.5, ?)', (now_iso,))

    # 7. Seed Comments on Posts
    seed_comments = [
        (1, 1, 1, 'Naman Verma', 'Resident', 'This streetlight has been dark since Tuesday. Walking home after 8 PM is risky for senior citizens.', now_iso),
        (2, 1, 2, 'Priya Sharma', 'Representative', 'Noted. I will inspect the junction box today and escalate this to the electricity department.', now_iso),
        (3, 2, 5, 'Sneha Iyer', 'Resident', 'Count me in for tree plantation! I can bring 5 extra garden spades.', now_iso)
    ]
    for comm in seed_comments:
        conn.execute('INSERT OR IGNORE INTO comments(id, post_id, user_id, user_name, user_role, content, created_at) VALUES(?,?,?,?,?,?,?)', comm)

    # 8. Seed Post Support
    conn.execute('INSERT OR IGNORE INTO post_support(post_id, user_id, created_at) VALUES(1, 1, ?)', (now_iso,))
    conn.execute('INSERT OR IGNORE INTO post_support(post_id, user_id, created_at) VALUES(2, 1, ?)', (now_iso,))

    # 9. Seed Community Discussions & Replies
    conn.execute('''
        INSERT OR IGNORE INTO community_discussions(id, community_id, user_id, user_name, topic, content, created_at, upvotes)
        VALUES(1, 1, 2, 'Priya Sharma', 'Should we organise a cleanliness & tree plantation drive this Sunday?',
               'Looking for neighborhood volunteers to help clean up the market lane and plant 20 indigenous saplings in Central Park. Gloves and tools will be provided.', ?, 12)
    ''', (now_iso,))
    conn.execute('''
        INSERT OR IGNORE INTO discussion_replies(id, discussion_id, user_id, user_name, user_role, content, created_at)
        VALUES(1, 1, 1, 'Naman Verma', 'Resident', 'Count me in! I can coordinate with the society maintenance team for water disposal bins.', ?)
    ''', (now_iso,))
    conn.execute('''
        INSERT OR IGNORE INTO discussion_replies(id, discussion_id, user_id, user_name, user_role, content, created_at)
        VALUES(2, 1, 5, 'Sneha Iyer', 'Resident', 'I can bring 5 extra garden spades and assist with sapling placement.', ?)
    ''', (now_iso,))

    conn.execute('''
        UPDATE communities
        SET member_count=(SELECT COUNT(*) FROM user_communities uc WHERE uc.community_id=communities.id)
    ''')
    conn.execute('''
        UPDATE posts
        SET support_count=(SELECT COUNT(*) FROM post_support ps WHERE ps.post_id=posts.id)
    ''')
    conn.execute('''
        UPDATE initiatives
        SET volunteers_joined=(SELECT COUNT(*) FROM initiative_volunteers iv WHERE iv.initiative_id=initiatives.id)
    ''')
    conn.execute('''
        UPDATE community_discussions
        SET upvotes=(SELECT COUNT(*) FROM discussion_upvotes du WHERE du.discussion_id=community_discussions.id)
    ''')
    conn.commit()
    conn.close()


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
        return jsonify({'user': None})
    
    conn = db()
    user_comms = conn.execute('''
        SELECT c.id, c.name, c.locality, c.city, c.member_count, c.status
        FROM user_communities uc
        JOIN communities c ON uc.community_id = c.id
        WHERE uc.user_id=?
        ORDER BY (c.id=?) DESC, c.name ASC
    ''', (user['id'], user['community_id'])).fetchall()
    
    user['communities'] = [c['id'] for c in user_comms]
    user['joined_communities'] = [dict(c) for c in user_comms]
    conn.close()
    
    return jsonify({'user': user})


@app.post('/api/auth/register')
def auth_register():
    data = request.get_json(force=True)
    name = str(data.get('name', '')).strip()
    email = str(data.get('email', '')).strip().lower()
    password = str(data.get('password', ''))
    role = 'Resident'
    try:
        community_id = int(data.get('community_id', 1))
    except (TypeError, ValueError):
        return jsonify({'error': 'Please select a valid community.'}), 400

    if not name or not email or not password:
        return jsonify({'error': 'Name, email and password are required.'}), 400

    conn = db()
    community = conn.execute('SELECT id FROM communities WHERE id=? AND status="Approved"', (community_id,)).fetchone()
    if not community:
        conn.close()
        return jsonify({'error': 'Please select an approved community.'}), 400
    existing = conn.execute('SELECT id FROM users WHERE email=?', (email,)).fetchone()
    if existing:
        conn.close()
        return jsonify({'error': 'An account with this email already exists.'}), 400

    pwd_hash = generate_password_hash(password)
    now_iso = datetime.now().isoformat(timespec='minutes')

    cur = conn.execute('''
        INSERT INTO users(name, email, password_hash, role, community_id, created_at)
        VALUES(?,?,?,?,?,?)
    ''', (name, email, pwd_hash, role, community_id, now_iso))
    new_id = cur.lastrowid

    # Automatically add to user_communities
    conn.execute('INSERT OR IGNORE INTO user_communities(user_id, community_id, joined_at) VALUES(?,?,?)', (new_id, community_id, now_iso))
    conn.execute('''
        UPDATE communities SET member_count=(
            SELECT COUNT(*) FROM user_communities WHERE community_id=?
        ) WHERE id=?
    ''', (community_id, community_id))
    conn.commit()
    conn.close()

    session.clear()
    session['user_id'] = new_id
    return jsonify({
        'message': 'Registration successful',
        'user': {'id': new_id, 'name': name, 'email': email, 'role': role, 'community_id': community_id, 'communities': [community_id]}
    }), 201


@app.post('/api/auth/login')
def auth_login():
    data = request.get_json(force=True)
    email = str(data.get('email', '')).strip().lower()
    password = str(data.get('password', ''))

    if not email or not password:
        return jsonify({'error': 'Email and password are required.'}), 400

    conn = db()
    user = conn.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
    if not user or not check_password_hash(user['password_hash'], password):
        conn.close()
        return jsonify({'error': 'Invalid email address or password.'}), 401

    user_comms = conn.execute('SELECT community_id FROM user_communities WHERE user_id=?', (user['id'],)).fetchall()
    comm_ids = [c['community_id'] for c in user_comms]
    conn.close()

    session.clear()
    session['user_id'] = user['id']
    return jsonify({
        'message': 'Sign in successful',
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
    conn = db()
    if user and user.get('role') in ('Authority', 'Admin'):
        rows = conn.execute('SELECT * FROM communities ORDER BY id ASC').fetchall()
    elif user:
        rows = conn.execute('SELECT * FROM communities WHERE status="Approved" OR creator_id=? ORDER BY id ASC', (user['id'],)).fetchall()
    else:
        rows = conn.execute('SELECT * FROM communities WHERE status="Approved" ORDER BY id ASC').fetchall()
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

    conn = db()
    now_iso = datetime.now().isoformat(timespec='minutes')
    location_str = f"{locality}, {city}"
    cur = conn.execute('''
        INSERT INTO communities(name, location, locality, city, lat, lng, description, reason, creator_id, member_count, created_at, status)
        VALUES(?,?,?,?,?,?,?,?,?,1,?,'Pending')
    ''', (name, location_str, locality, city, lat, lng, desc, reason, user['id'], now_iso))
    cid = cur.lastrowid
    
    # Automatically add creator to user_communities
    conn.execute('INSERT OR IGNORE INTO user_communities(user_id, community_id, joined_at) VALUES(?,?,?)', (user['id'], cid, now_iso))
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
    conn = db()
    cur = conn.execute('UPDATE communities SET status="Approved" WHERE id=? AND status="Pending"', (cid,))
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
    conn = db()
    cur = conn.execute('UPDATE communities SET status="Rejected" WHERE id=? AND status="Pending"', (cid,))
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

    conn = db()
    comm = conn.execute('SELECT * FROM communities WHERE id=?', (cid,)).fetchone()
    if not comm or comm['status'] != 'Approved':
        conn.close()
        return jsonify({'error': 'Only approved communities can be joined.'}), 404

    now_iso = datetime.now().isoformat(timespec='minutes')
    conn.execute('INSERT OR IGNORE INTO user_communities(user_id, community_id, joined_at) VALUES(?,?,?)', (user['id'], cid, now_iso))
    conn.execute('UPDATE users SET community_id=? WHERE id=?', (cid, user['id']))
    
    # Recalculate member count
    count_row = conn.execute('SELECT COUNT(DISTINCT user_id) as cnt FROM user_communities WHERE community_id=?', (cid,)).fetchone()
    member_count = count_row['cnt'] if count_row else 0
    conn.execute('UPDATE communities SET member_count=? WHERE id=?', (member_count, cid))
    conn.commit()
    
    user_comms = conn.execute('SELECT community_id FROM user_communities WHERE user_id=?', (user['id'],)).fetchall()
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
    
    conn = db()
    membership = conn.execute('''
        SELECT c.id FROM user_communities uc
        JOIN communities c ON c.id=uc.community_id
        WHERE uc.user_id=? AND uc.community_id=? AND c.status="Approved"
    ''', (user['id'], cid)).fetchone()
    if not membership:
        conn.close()
        return jsonify({'error': 'Join this approved community before switching to it.'}), 403
    conn.execute('UPDATE users SET community_id=? WHERE id=?', (cid, user['id']))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Active community updated', 'community_id': cid})


# ==============================================================================
# Structured Community Discussions API
# ==============================================================================

@app.get('/api/communities/<int:cid>/discussions')
def get_discussions(cid):
    conn = db()
    community = conn.execute('SELECT id FROM communities WHERE id=? AND status="Approved"', (cid,)).fetchone()
    if not community:
        conn.close()
        return jsonify({'error': 'Approved community not found.'}), 404
    rows = conn.execute('''
        SELECT d.*, u.name as user_name, u.role as user_role,
               (SELECT COUNT(*) FROM discussion_replies r WHERE r.discussion_id = d.id) as reply_count
        FROM community_discussions d 
        JOIN users u ON d.user_id = u.id 
        WHERE d.community_id=? 
        ORDER BY d.id DESC
    ''', (cid,)).fetchall()
    
    discussions = []
    for r in rows:
        d = dict(r)
        replies = conn.execute('''
            SELECT * FROM discussion_replies 
            WHERE discussion_id=? 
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
        
    conn = db()
    community = conn.execute('SELECT status FROM communities WHERE id=?', (cid,)).fetchone()
    if not community or community['status'] != 'Approved':
        conn.close()
        return jsonify({'error': 'Approved community not found.'}), 404
    if not is_community_member(conn, user['id'], cid):
        conn.close()
        return jsonify({'error': 'Join this community before starting a discussion.'}), 403
    now_iso = datetime.now().isoformat(timespec='minutes')
    cur = conn.execute('''
        INSERT INTO community_discussions(community_id, user_id, user_name, topic, content, created_at, upvotes)
        VALUES(?,?,?,?,?,?,0)
    ''', (cid, user['id'], user['name'], topic, content, now_iso))
    conn.commit()
    new_id = cur.lastrowid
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
        
    conn = db()
    discussion = conn.execute('SELECT community_id FROM community_discussions WHERE id=?', (did,)).fetchone()
    if not discussion:
        conn.close()
        return jsonify({'error': 'Discussion not found.'}), 404
    if not is_community_member(conn, user['id'], discussion['community_id']):
        conn.close()
        return jsonify({'error': 'Join this community before replying.'}), 403
    now_iso = datetime.now().isoformat(timespec='minutes')
    cur = conn.execute('''
        INSERT INTO discussion_replies(discussion_id, user_id, user_name, user_role, content, created_at)
        VALUES(?,?,?,?,?,?)
    ''', (did, user['id'], user['name'], user['role'], content, now_iso))
    conn.commit()
    new_id = cur.lastrowid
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
    conn = db()
    discussion = conn.execute('SELECT community_id FROM community_discussions WHERE id=?', (did,)).fetchone()
    if not discussion:
        conn.close()
        return jsonify({'error': 'Discussion not found.'}), 404
    if not is_community_member(conn, user['id'], discussion['community_id']):
        conn.close()
        return jsonify({'error': 'Join this community before supporting a discussion.'}), 403
    try:
        conn.execute(
            'INSERT INTO discussion_upvotes(discussion_id,user_id,created_at) VALUES(?,?,?)',
            (did, user['id'], datetime.now().isoformat(timespec='minutes'))
        )
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({'error': 'You have already supported this discussion.'}), 409
    conn.execute('UPDATE community_discussions SET upvotes = upvotes + 1 WHERE id=?', (did,))
    conn.commit()
    row = conn.execute('SELECT upvotes FROM community_discussions WHERE id=?', (did,))
    row = row.fetchone()
    conn.close()
    return jsonify({'upvotes': row['upvotes'] if row else 1})


@app.delete('/api/discussions/<int:did>')
def delete_discussion(did):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required.'}), 401
    conn = db()
    disc = conn.execute('SELECT * FROM community_discussions WHERE id=?', (did,)).fetchone()
    if not disc:
        conn.close()
        return jsonify({'error': 'Discussion not found'}), 404
    if disc['user_id'] != user['id'] and user.get('role') not in ('Representative', 'Authority', 'Admin'):
        conn.close()
        return jsonify({'error': 'Unauthorized to delete this discussion.'}), 403
    conn.execute('DELETE FROM discussion_replies WHERE discussion_id=?', (did,))
    conn.execute('DELETE FROM discussion_upvotes WHERE discussion_id=?', (did,))
    conn.execute('DELETE FROM community_discussions WHERE id=?', (did,))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Discussion deleted'})


# ==============================================================================
# Posts (Civic Issues, Community Proposals & Updates) API
# ==============================================================================

@app.get('/api/posts')
def get_posts():
    conn = db()
    post_type = request.args.get('type')
    community_id = request.args.get('community_id')

    query = 'SELECT p.*, c.name as community_name FROM posts p JOIN communities c ON p.community_id = c.id WHERE 1=1'
    params = []

    if post_type and post_type != 'ALL':
        query += ' AND p.type=?'
        params.append(post_type.upper())
        
    if community_id:
        query += ' AND p.community_id=?'
        params.append(int(community_id))
    else:
        user = get_current_user()
        if user and user.get('role') not in ('Authority', 'Admin'):
            query += ' AND p.community_id IN (SELECT community_id FROM user_communities WHERE user_id=?)'
            params.append(user['id'])
        elif not user:
            query += ' AND c.status="Approved"'

    query += ' ORDER BY p.id DESC'
    rows = conn.execute(query, params).fetchall()
    conn.close()

    current_user = get_current_user()
    results = [sanitize_post_privacy(calculate_priority_and_sla(dict(r)), current_user) for r in rows]
    return jsonify(results)


@app.get('/api/posts/<tracking_id>')
def get_single_post(tracking_id):
    conn = db()
    row = conn.execute('SELECT * FROM posts WHERE tracking_id=?', (tracking_id.upper(),)).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'Post not found'}), 404

    current_user = get_current_user()
    data = sanitize_post_privacy(calculate_priority_and_sla(dict(row)), current_user)

    # Activity history audit stream
    act_rows = conn.execute('SELECT * FROM complaint_activities WHERE tracking_id=? ORDER BY id ASC', (tracking_id.upper(),)).fetchall()
    data['activity_history'] = [dict(a) for a in act_rows]

    # Comments
    c_rows = conn.execute('SELECT * FROM comments WHERE post_id=? ORDER BY id ASC', (data['id'],)).fetchall()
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
    before_image = str(data.get('before_image', '')).strip()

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

    conn = db()
    community = conn.execute('SELECT status FROM communities WHERE id=?', (community_id,)).fetchone()
    if not community or community['status'] != 'Approved' or not is_community_member(conn, user['id'], community_id):
        conn.close()
        return jsonify({'error': 'Join an approved community before posting there.'}), 403
    cur = conn.execute('''
        INSERT INTO posts(tracking_id, type, title, description, category, locality, city, location, public_location, exact_location, lat, lng, community_id, author_id, author_name, status, support_count, permission_status, before_image, created_at, target_days)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,'None',?,?,?)
    ''', (tracking_id, post_type, title, description, category, locality, city, public_location, public_location, exact_location, lat, lng, community_id, author_id, author_name, initial_status, before_image, now_iso, target_days))

    new_id = cur.lastrowid
    # Automatically register author's support
    conn.execute('INSERT OR IGNORE INTO post_support(post_id, user_id, created_at) VALUES(?,?,?)', (new_id, author_id, now_iso))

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

    conn = db()
    cur_row = conn.execute('SELECT * FROM posts WHERE tracking_id=?', (tracking_id.upper(),)).fetchone()
    if not cur_row:
        conn.close()
        return jsonify({'error': 'Post not found'}), 404

    old_status = cur_row['status']
    new_status = status if status else old_status
    new_after = after_image if after_image is not None else cur_row['after_image']
    new_perm = permission_status if permission_status else cur_row['permission_status']

    if new_status == 'Resolved' and not str(new_after or '').strip():
        conn.close()
        return jsonify({'error': 'Resolution proof is required before marking an issue resolved.'}), 400

    role = user.get('role')
    if role not in ('Representative', 'Authority'):
        conn.close()
        return jsonify({'error': 'Only representatives or civic authorities can review civic posts.'}), 403

    if role == 'Representative':
        if not is_community_member(conn, user['id'], cur_row['community_id']):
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

    conn.execute('''
        UPDATE posts SET status=?, after_image=?, permission_status=?, verification_status=? WHERE tracking_id=?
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
    updated = conn.execute('SELECT * FROM posts WHERE tracking_id=?', (tracking_id.upper(),)).fetchone()
    conn.close()
    return jsonify(calculate_priority_and_sla(dict(updated)))


@app.post('/api/posts/<tracking_id>/support')
def support_post(tracking_id):
    """Marks 'I'm Affected' on issues or 'Support' on proposals."""
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required. Please sign in to vote or support.'}), 401

    user_id = user['id']

    conn = db()
    row = conn.execute('SELECT * FROM posts WHERE tracking_id=?', (tracking_id.upper(),)).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'Post not found'}), 404
    if not is_community_member(conn, user_id, row['community_id']):
        conn.close()
        return jsonify({'error': 'Join this community before supporting its civic posts.'}), 403

    # Record support vote
    try:
        conn.execute('INSERT INTO post_support(post_id, user_id, created_at) VALUES(?,?,?)',
                     (row['id'], user_id, datetime.now().isoformat(timespec='minutes')))
        conn.execute('UPDATE posts SET support_count = support_count + 1 WHERE id=?', (row['id'],))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({'error': 'You have already supported or confirmed affected on this issue.'}), 409

    updated_row = conn.execute('SELECT * FROM posts WHERE id=?', (row['id'],)).fetchone()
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

    conn = db()
    cur_row = conn.execute('SELECT * FROM posts WHERE tracking_id=?', (tracking_id.upper(),)).fetchone()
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

    conn.execute('UPDATE posts SET status=?, verification_status=? WHERE tracking_id=?', (new_status, new_v_stat, tracking_id.upper()))
    conn.commit()
    updated = conn.execute('SELECT * FROM posts WHERE tracking_id=?', (tracking_id.upper(),)).fetchone()
    conn.close()
    return jsonify(calculate_priority_and_sla(dict(updated)))


@app.post('/api/posts/<tracking_id>/schedule-initiative')
def schedule_initiative_from_proposal(tracking_id):
    user = get_current_user()
    if not user or user.get('role') not in ('Representative', 'Authority'):
        return jsonify({'error': 'Only Representatives or Authorities can schedule initiatives.'}), 403
    
    data = request.get_json(force=True) if request.is_json else {}
    conn = db()
    post = conn.execute('SELECT * FROM posts WHERE tracking_id=?', (tracking_id.upper(),)).fetchone()
    if not post:
        conn.close()
        return jsonify({'error': 'Proposal not found'}), 404
    if post['type'] != 'PROPOSAL':
        conn.close()
        return jsonify({'error': 'Only approved proposals can become initiatives.'}), 400
    if post['status'] != 'Approved' or post['permission_status'] != 'Approved':
        conn.close()
        return jsonify({'error': 'The proposal requires representative review and authority permission before scheduling.'}), 409
    if user.get('role') == 'Representative' and not is_community_member(conn, user['id'], post['community_id']):
        conn.close()
        return jsonify({'error': 'You do not represent this community.'}), 403
    existing = conn.execute('SELECT id FROM initiatives WHERE post_id=?', (post['id'],)).fetchone()
    if existing:
        conn.close()
        return jsonify({'error': 'This proposal is already scheduled.', 'initiative_id': existing['id']}), 409
    
    date_time = data.get('date_time') or 'Upcoming Weekend • 8:00 AM'
    volunteers_needed = int(data.get('volunteers_needed', 20))
    image_url = data.get('image_url') or 'https://images.unsplash.com/photo-1542601906990-b4d3fb778b09?w=600&auto=format&fit=crop'
    now_iso = datetime.now().isoformat(timespec='minutes')

    # Insert scheduled initiative
    conn.execute('''
        INSERT INTO initiatives(post_id, community_id, title, description, category, locality, city, location, lat, lng, date_time, volunteers_needed, volunteers_joined, status, image_url, created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0,'Scheduled',?,?)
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
    conn = db()
    community_id = request.args.get('community_id')
    
    query = 'SELECT i.*, c.name as community_name FROM initiatives i JOIN communities c ON i.community_id = c.id WHERE 1=1'
    params = []
    
    if community_id:
        query += ' AND i.community_id=?'
        params.append(int(community_id))
    else:
        user = get_current_user()
        if user and user.get('role') not in ('Authority', 'Admin'):
            query += ' AND i.community_id IN (SELECT community_id FROM user_communities WHERE user_id=?)'
            params.append(user['id'])
        elif not user:
            query += ' AND c.status="Approved"'
            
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
    image_url = str(data.get('image_url', '')).strip()

    if not tracking_id or not date_time or volunteers_needed < 1:
        return jsonify({'error': 'An approved proposal, date/time, and volunteer target are required.'}), 400

    now_iso = datetime.now().isoformat(timespec='minutes')
    conn = db()
    post = conn.execute('''
        SELECT * FROM posts
        WHERE tracking_id=? AND type="PROPOSAL" AND status="Approved" AND permission_status="Approved"
    ''', (tracking_id,)).fetchone()
    if not post:
        conn.close()
        return jsonify({'error': 'Approved proposal with civic permission not found.'}), 409
    if user.get('role') == 'Representative' and not is_community_member(conn, user['id'], post['community_id']):
        conn.close()
        return jsonify({'error': 'You do not represent this community.'}), 403
    existing = conn.execute('SELECT id FROM initiatives WHERE post_id=?', (post['id'],)).fetchone()
    if existing:
        conn.close()
        return jsonify({'error': 'This proposal is already scheduled.', 'initiative_id': existing['id']}), 409
    cur = conn.execute('''
        INSERT INTO initiatives(post_id, community_id, title, description, category, locality, city, location, lat, lng, date_time, volunteers_needed, volunteers_joined, status, image_url, created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0,'Scheduled',?,?)
    ''', (post['id'], post['community_id'], post['title'], post['description'], post['category'], post['locality'], post['city'], post['public_location'] or post['location'], post['lat'], post['lng'], date_time, volunteers_needed, image_url, now_iso))

    init_id = cur.lastrowid
    log_activity(conn, tracking_id, 'Initiative Scheduled', f'{user["name"]} scheduled the approved proposal as a community initiative.', now_iso)
    conn.commit()
    conn.close()
    return jsonify({'message': 'Initiative scheduled successfully', 'id': init_id}), 201


@app.post('/api/initiatives/<int:init_id>/join')
def join_initiative(init_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Authentication required. Please sign in to join as a volunteer.'}), 401

    conn = db()
    row = conn.execute('SELECT * FROM initiatives WHERE id=?', (init_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'Initiative not found'}), 404
    if row['status'] not in ('Scheduled', 'Ongoing'):
        conn.close()
        return jsonify({'error': 'This initiative is not accepting volunteers.'}), 409
    if row['volunteers_joined'] >= row['volunteers_needed']:
        conn.close()
        return jsonify({'error': 'This initiative has reached its volunteer target.'}), 409
    community = conn.execute('SELECT status FROM communities WHERE id=?', (row['community_id'],)).fetchone()
    if not community or community['status'] != 'Approved' or not is_community_member(conn, user['id'], row['community_id']):
        conn.close()
        return jsonify({'error': 'Join this approved community before volunteering.'}), 403

    now_iso = datetime.now().isoformat(timespec='minutes')
    try:
        conn.execute('INSERT INTO initiative_volunteers(initiative_id, user_id, hours_logged, joined_at) VALUES(?,?,?,?)',
                     (init_id, user['id'], 3.0, now_iso))
        conn.execute('UPDATE initiatives SET volunteers_joined = volunteers_joined + 1 WHERE id=?', (init_id,))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({'error': 'You have already joined as a volunteer for this initiative.'}), 409

    updated = conn.execute('SELECT * FROM initiatives WHERE id=?', (init_id,)).fetchone()
    conn.close()
    return jsonify({'message': 'Volunteer joined successfully', 'initiative': dict(updated)})


@app.put('/api/initiatives/<int:init_id>/complete')
def complete_initiative(init_id):
    user = get_current_user()
    if not user or user.get('role') not in ('Representative', 'Authority'):
        return jsonify({'error': 'Unauthorized'}), 403

    data = request.get_json(force=True)
    completion_proof = data.get('completion_proof', '')

    conn = db()
    initiative = conn.execute('SELECT community_id FROM initiatives WHERE id=?', (init_id,)).fetchone()
    if not initiative:
        conn.close()
        return jsonify({'error': 'Initiative not found.'}), 404
    if user.get('role') == 'Representative' and not is_community_member(conn, user['id'], initiative['community_id']):
        conn.close()
        return jsonify({'error': 'You do not represent this community.'}), 403
    conn.execute('UPDATE initiatives SET status="Completed", completion_proof=? WHERE id=?', (completion_proof, init_id))
    conn.commit()
    updated = conn.execute('SELECT * FROM initiatives WHERE id=?', (init_id,)).fetchone()
    conn.close()
    return jsonify(dict(updated))


# ==============================================================================
# Comments on Posts API
# ==============================================================================

@app.get('/api/posts/<int:post_id>/comments')
def get_comments(post_id):
    conn = db()
    rows = conn.execute('SELECT * FROM comments WHERE post_id=? ORDER BY id ASC', (post_id,)).fetchall()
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

    conn = db()
    post = conn.execute('SELECT community_id FROM posts WHERE id=?', (post_id,)).fetchone()
    if not post:
        conn.close()
        return jsonify({'error': 'Post not found.'}), 404
    if not is_community_member(conn, user_id, post['community_id']):
        conn.close()
        return jsonify({'error': 'Join this community before commenting.'}), 403
    cur = conn.execute('''
        INSERT INTO comments(post_id, user_id, user_name, user_role, content, created_at)
        VALUES(?,?,?,?,?,?)
    ''', (post_id, user_id, user_name, user_role, content, now_iso))
    conn.commit()
    new_id = cur.lastrowid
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

    conn = db()
    user = get_current_user()
    posts_query = 'SELECT p.*, c.name as community_name FROM posts p JOIN communities c ON c.id=p.community_id WHERE 1=1'
    inits_query = 'SELECT i.*, c.name as community_name FROM initiatives i JOIN communities c ON c.id=i.community_id WHERE i.status IN ("Scheduled", "Ongoing")'
    params = []

    if user and user.get('role') not in ('Authority', 'Admin'):
        posts_query += ' AND p.community_id IN (SELECT community_id FROM user_communities WHERE user_id=?)'
        inits_query += ' AND i.community_id IN (SELECT community_id FROM user_communities WHERE user_id=?)'
        params.append(user['id'])
    elif not user:
        posts_query += ' AND c.status="Approved"'
        inits_query += ' AND c.status="Approved"'

    posts = conn.execute(posts_query + ' ORDER BY p.id DESC', params).fetchall()
    initiatives = conn.execute(inits_query + ' ORDER BY i.id DESC', params).fetchall()
    communities = conn.execute('SELECT * FROM communities WHERE status="Approved" ORDER BY id ASC').fetchall()
    user_id = user['id'] if user else None
    
    joined_initiatives = set()
    if user_id:
        joined_rows = conn.execute('SELECT initiative_id FROM initiative_volunteers WHERE user_id=?', (user_id,)).fetchall()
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
            'lat': p['lat'],
            'lng': p['lng'],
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
    
    if user and user.get('role') not in ('Authority', 'Admin'):
        query += ' AND p.community_id IN (SELECT community_id FROM user_communities WHERE user_id=?)'
        params.append(user['id'])
    elif not user:
        query += ' AND c.status="Approved"'

    query += ' ORDER BY a.id DESC LIMIT 6'
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


# ==============================================================================
# Dashboard KPIs & User Impact API
# ==============================================================================

@app.get('/api/stats')
def get_stats():
    conn = db()
    community_id = request.args.get('community_id')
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
    
    if community_id:
        posts_query += ' AND p.community_id=?'
        inits_query += ' AND i.community_id=?'
        vol_query += ' AND i.community_id=?'
        params.append(int(community_id))
    else:
        if user and user.get('role') not in ('Authority', 'Admin'):
            posts_query += ' AND p.community_id IN (SELECT community_id FROM user_communities WHERE user_id=?)'
            inits_query += ' AND i.community_id IN (SELECT community_id FROM user_communities WHERE user_id=?)'
            vol_query += ' AND i.community_id IN (SELECT community_id FROM user_communities WHERE user_id=?)'
            params.append(user['id'])
        elif not user:
            posts_query += ' AND c.status="Approved"'
            inits_query += ' AND c.status="Approved"'
            vol_query += ' AND c.status="Approved"'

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

    conn = db()
    v_rows = conn.execute('''
        SELECT iv.*, i.title, i.category, i.date_time, i.location 
        FROM initiative_volunteers iv
        JOIN initiatives i ON iv.initiative_id = i.id
        WHERE iv.user_id=?
    ''', (user_id,)).fetchall()

    supported_rows = conn.execute('''
        SELECT p.* FROM post_support ps
        JOIN posts p ON ps.post_id = p.id
        WHERE ps.user_id=? AND p.type='ISSUE'
    ''', (user_id,)).fetchall()

    created_rows = conn.execute('SELECT * FROM posts WHERE author_id=?', (user_id,)).fetchall()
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
    conn = db()
    conn.execute('INSERT INTO appointments(reference_id,department,date,time,purpose,created_at) VALUES(?,?,?,?,?,?)',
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
    conn = db()
    conn.execute('INSERT INTO payments(receipt_id,service,reference_no,amount,created_at) VALUES(?,?,?,?,?)',
                 (receipt, data.get('service', 'Municipal Service'), data['reference_no'].strip(), amount, datetime.now().isoformat(timespec='minutes')))
    conn.commit()
    conn.close()
    return jsonify({'receipt_id': receipt}), 201


init_db()

if __name__ == '__main__':
    app.run(debug=True, host='127.0.0.1', port=8000)
