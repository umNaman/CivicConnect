"""
Explicit demo-data seeding for local development and training only.

Never imported or executed automatically at application startup.
"""

from datetime import datetime
from werkzeug.security import generate_password_hash
import db as db_layer


def seed_demo_data(conn=None):
    """Populate sample NCR communities, demo accounts, posts, initiatives, and discussions."""
    own_conn = conn is None
    if own_conn:
        conn = db_layer.get_connection()

    p = db_layer.ph()
    now_iso = datetime.now().isoformat(timespec='minutes')

    communities = [
        (1, 'Green Park Society', 'Sector 12, Noida', 'Sector 12', 'Noida', 28.5355, 77.3910, 'Active residential welfare association with 450+ families.', 'RWA Welfare Association', 1, 450, now_iso, 'Approved'),
        (2, 'Sunrise Heights', 'Sector 62, Noida', 'Sector 62', 'Noida', 28.6280, 77.3649, 'High-rise gated society focused on green energy and waste management.', 'High-rise welfare group', 4, 320, now_iso, 'Approved'),
        (3, 'Gaur City Community', 'Indirapuram, Ghaziabad', 'Indirapuram', 'Ghaziabad', 28.6415, 77.3712, 'Vibrant township active in cleanliness and road safety drives.', 'Township civic community', 5, 620, now_iso, 'Approved'),
        (4, 'Gulmohar Enclave', 'Raj Nagar Extension, Ghaziabad', 'Raj Nagar Extension', 'Ghaziabad', 28.6940, 77.4320, 'Civic community dedicated to park revival and clean water advocacy.', 'Neighborhood civic society', 1, 580, now_iso, 'Approved'),
    ]
    for c in communities:
        conn.execute(
            f'INSERT INTO communities(id, name, location, locality, city, lat, lng, description, reason, creator_id, member_count, created_at, status) '
            f'VALUES({p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p}) ON CONFLICT DO NOTHING',
            c,
        )

    demo_users = [
        (1, 'Naman Verma', 'naman@civic.org', generate_password_hash('password123'), 'Resident', 1, '', now_iso),
        (2, 'Priya Sharma', 'priya@civic.org', generate_password_hash('password123'), 'Representative', 1, '', now_iso),
        (3, 'Rajesh Kumar', 'inspector@civic.org', generate_password_hash('password123'), 'Authority', 1, '', now_iso),
        (4, 'Arjun Mehta', 'arjun@civic.org', generate_password_hash('password123'), 'Resident', 2, '', now_iso),
        (5, 'Sneha Iyer', 'sneha@civic.org', generate_password_hash('password123'), 'Resident', 3, '', now_iso),
    ]
    for u in demo_users:
        conn.execute(
            f'INSERT INTO users(id, name, email, password_hash, role, community_id, avatar, created_at) '
            f'VALUES({p},{p},{p},{p},{p},{p},{p},{p}) ON CONFLICT DO NOTHING',
            u,
        )

    seed_user_communities = [
        (1, 1, 'Member', now_iso),
        (1, 2, 'Member', now_iso),
        (2, 1, 'Representative', now_iso),
        (3, 1, 'Member', now_iso),
        (4, 2, 'Member', now_iso),
        (5, 3, 'Member', now_iso),
    ]
    for uc in seed_user_communities:
        conn.execute(
            f'INSERT INTO user_communities(user_id, community_id, role, joined_at) VALUES({p},{p},{p},{p}) ON CONFLICT DO NOTHING',
            uc,
        )

    seed_posts = [
        (1, 'SCP-1042', 'ISSUE', 'Streetlight not working near Gate 3', 'Streetlight flickering and completely dark at night near pedestrian walkway gate 3.', 'Electricity', 'Sector 12', 'Noida', 'Near Gate 3, Sector 12', 'Near Gate 3, Sector 12', 'Adjacent to Substation Box 4B, Lane 2, Sector 12', 28.5360, 77.3915, 1, 2, 'Priya Sharma', 'Needs Review', 23, 'None', '', '', 'Pending', now_iso, 2),
        (2, 'SCP-1038', 'PROPOSAL', 'Plant 50 flowering trees in community park', 'Proposal to add 50 indigenous flowering trees along the perimeter jogging track for shade.', 'Environment', 'Sector 12', 'Noida', 'Community Central Park, Sector 12', 'Community Central Park, Sector 12', 'East Jogging Track, Central Park', 28.5350, 77.3905, 1, 4, 'Arjun Mehta', 'Under Review', 38, 'Approved', '', '', 'Pending', now_iso, 7),
        (3, 'SCP-1029', 'ISSUE', 'Garbage not collected since 3 days', 'Municipal waste dumpster overflowing outside wholesale market lane causing foul odor.', 'Sanitation', 'Sector 12', 'Noida', 'Block B Market Lane, Sector 12', 'Block B Market Lane, Sector 12', 'Behind Shop 14 Dumpster, Sector 12', 28.5372, 77.3930, 1, 1, 'Naman Verma', 'In Progress', 17, 'None', '', '', 'Pending', now_iso, 2),
        (4, 'SCP-1015', 'PROPOSAL', 'Diwali Clean-up & Anti-Litter Drive', 'Organize post-festival neighborhood clean-up and distribute reusable cloth bags.', 'Sanitation', 'Indirapuram', 'Ghaziabad', 'Main Central Avenue, Indirapuram', 'Main Central Avenue, Indirapuram', 'Community Grounds, Indirapuram', 28.6418, 77.3720, 3, 5, 'Sneha Iyer', 'Approved', 42, 'Approved', '', '', 'Pending', now_iso, 3),
        (5, 'SCP-1008', 'UPDATE', 'Park benches proposal approved by Municipal RWA', 'Municipal authority approved placement of 8 recycled timber benches in Central Park.', 'Parks', 'Sector 12', 'Noida', 'Central Community Park, Sector 12', 'Central Community Park, Sector 12', 'Central Park Gazebo, Sector 12', 28.5352, 77.3908, 1, 2, 'Priya Sharma', 'Completed', 54, 'Approved', '', '', 'Verified', now_iso, 4),
        (6, 'SCP-1055', 'ISSUE', 'Open Pothole on Sector 62 Main Road', 'Dangerous pothole near the metro station exit causing traffic slowdowns and bike falls.', 'Roads', 'Sector 62', 'Noida', 'Near Metro Pillar 42, Sector 62', 'Near Metro Pillar 42, Sector 62', 'Main Road 20m from Metro Gate 1, Sector 62', 28.6290, 77.3655, 2, 4, 'Arjun Mehta', 'Needs Review', 19, 'None', '', '', 'Pending', now_iso, 5),
        (7, 'SCP-1060', 'ISSUE', 'Water logging in Gulmohar Enclave main entrance', 'Rainwater accumulation due to choked roadside drainage system.', 'Water', 'Raj Nagar Extension', 'Ghaziabad', 'Main Entrance Gate, Gulmohar Enclave', 'Main Entrance Gate, Gulmohar Enclave', 'Culvert line next to Security Cabin, Gulmohar Enclave', 28.6942, 77.4325, 4, 1, 'Naman Verma', 'Needs Review', 15, 'None', '', '', 'Pending', now_iso, 3),
    ]
    for post_row in seed_posts:
        cur = conn.execute(
            f'''
            INSERT INTO posts(id, tracking_id, type, title, description, category, locality, city, location, public_location, exact_location, lat, lng, community_id, author_id, author_name, status, support_count, permission_status, before_image, after_image, verification_status, created_at, target_days)
            VALUES({p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p})
            ON CONFLICT DO NOTHING
            ''',
            post_row,
        )
        if cur.rowcount:
            conn.execute(
                f'INSERT INTO complaint_activities(tracking_id, activity_type, description, created_at) VALUES({p},{p},{p},{p}) ON CONFLICT DO NOTHING',
                (post_row[1], f"{post_row[2].capitalize()} Created", f"{post_row[2].capitalize()} raised by {post_row[15]}.", now_iso),
            )

    seed_initiatives = [
        (1, 2, 1, 'Tree Plantation Drive', 'Join us this Sunday to plant 50 native trees across the Sector 12 community park. Saplings and tools provided.', 'Environment', 'Sector 12', 'Noida', 'Community Central Park, Sector 12', 28.5350, 77.3905, 'Sun, 25 Aug • 8:00 AM', 25, 14, 'Scheduled', 'https://images.unsplash.com/photo-1542601906990-b4d3fb778b09?w=600&auto=format&fit=crop', '', now_iso),
        (2, 4, 3, 'Indirapuram Clean-up Drive', 'Neighborhood sanitation and plastic waste segregation drive along Indirapuram Main Market.', 'Sanitation', 'Indirapuram', 'Ghaziabad', 'Indirapuram Central Market', 28.6418, 77.3720, 'Sat, 24 Aug • 7:00 AM', 20, 18, 'Scheduled', 'https://images.unsplash.com/photo-1618477461853-cf6ed80faba5?w=600&auto=format&fit=crop', '', now_iso),
        (3, None, 1, 'E-waste & Recycling Collection', 'Bring obsolete electronics, batteries, and appliances for safe certified recycling at the clubhouse.', 'Environment', 'Sector 12', 'Noida', 'Near Club House, Sector 12', 28.5345, 77.3895, 'Sun, 25 Aug • 10:00 AM', 10, 8, 'Scheduled', 'https://images.unsplash.com/photo-1532996122724-e3c354a0b15b?w=600&auto=format&fit=crop', '', now_iso),
        (4, None, 2, 'Sector 62 Solar Energy Workshop', 'Learn about residential rooftop solar subsidies and net metering benefits for apartments.', 'Environment', 'Sector 62', 'Noida', 'Sunrise Heights Community Hall', 28.6285, 77.3650, 'Sat, 31 Aug • 4:00 PM', 30, 12, 'Scheduled', 'https://images.unsplash.com/photo-1509391365360-2e959784a276?w=600&auto=format&fit=crop', '', now_iso),
        (5, None, 4, 'Raj Nagar Park Revival Drive', 'Community clean-up and landscaping drive for Gulmohar Enclave Central Park.', 'Environment', 'Raj Nagar Extension', 'Ghaziabad', 'Gulmohar Enclave Park', 28.6940, 77.4320, 'Sun, 01 Sep • 7:30 AM', 25, 10, 'Scheduled', 'https://images.unsplash.com/photo-1542601906990-b4d3fb778b09?w=600&auto=format&fit=crop', '', now_iso),
    ]
    for init in seed_initiatives:
        conn.execute(
            f'''
            INSERT INTO initiatives(id, post_id, community_id, title, description, category, locality, city, location, lat, lng, date_time, volunteers_needed, volunteers_joined, status, image_url, completion_proof, created_at)
            VALUES({p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p},{p})
            ON CONFLICT DO NOTHING
            ''',
            init,
        )

    conn.execute(f'INSERT INTO initiative_volunteers(initiative_id, user_id, hours_logged, joined_at) VALUES(1, 1, 4.0, {p}) ON CONFLICT DO NOTHING', (now_iso,))
    conn.execute(f'INSERT INTO initiative_volunteers(initiative_id, user_id, hours_logged, joined_at) VALUES(2, 1, 3.5, {p}) ON CONFLICT DO NOTHING', (now_iso,))

    seed_comments = [
        (1, 1, 1, 'Naman Verma', 'Resident', 'This streetlight has been dark since Tuesday. Walking home after 8 PM is risky for senior citizens.', now_iso),
        (2, 1, 2, 'Priya Sharma', 'Representative', 'Noted. I will inspect the junction box today and escalate this to the electricity department.', now_iso),
        (3, 2, 5, 'Sneha Iyer', 'Resident', 'Count me in for tree plantation! I can bring 5 extra garden spades.', now_iso),
    ]
    for comm in seed_comments:
        conn.execute(f'INSERT INTO comments(id, post_id, user_id, user_name, user_role, content, created_at) VALUES({p},{p},{p},{p},{p},{p},{p}) ON CONFLICT DO NOTHING', comm)

    conn.execute(f'INSERT INTO post_support(post_id, user_id, created_at) VALUES(1, 1, {p}) ON CONFLICT DO NOTHING', (now_iso,))
    conn.execute(f'INSERT INTO post_support(post_id, user_id, created_at) VALUES(2, 1, {p}) ON CONFLICT DO NOTHING', (now_iso,))

    conn.execute(
        f'''
        INSERT INTO community_discussions(id, community_id, user_id, user_name, topic, content, created_at, upvotes)
        VALUES(1, 1, 2, 'Priya Sharma', 'Should we organise a cleanliness & tree plantation drive this Sunday?',
               'Looking for neighborhood volunteers to help clean up the market lane and plant 20 indigenous saplings in Central Park. Gloves and tools will be provided.', {p}, 0)
        ON CONFLICT DO NOTHING
        ''',
        (now_iso,),
    )
    conn.execute(
        f'''
        INSERT INTO discussion_replies(id, discussion_id, user_id, user_name, user_role, content, created_at)
        VALUES(1, 1, 1, 'Naman Verma', 'Resident', 'Count me in! I can coordinate with the society maintenance team for water disposal bins.', {p})
        ON CONFLICT DO NOTHING
        ''',
        (now_iso,),
    )
    conn.execute(
        f'''
        INSERT INTO discussion_replies(id, discussion_id, user_id, user_name, user_role, content, created_at)
        VALUES(2, 1, 5, 'Sneha Iyer', 'Resident', 'I can bring 5 extra garden spades and assist with sapling placement.', {p})
        ON CONFLICT DO NOTHING
        ''',
        (now_iso,),
    )

    conn.execute('UPDATE communities SET member_count=(SELECT COUNT(*) FROM user_communities uc WHERE uc.community_id=communities.id)')
    conn.execute('UPDATE posts SET support_count=(SELECT COUNT(*) FROM post_support ps WHERE ps.post_id=posts.id)')
    conn.execute('UPDATE initiatives SET volunteers_joined=(SELECT COUNT(*) FROM initiative_volunteers iv WHERE iv.initiative_id=initiatives.id)')
    conn.execute('UPDATE community_discussions SET upvotes=(SELECT COUNT(*) FROM discussion_upvotes du WHERE du.discussion_id=community_discussions.id)')

    if db_layer.is_postgres():
        for tbl in ('communities', 'users', 'posts', 'initiatives', 'comments', 'community_discussions', 'discussion_replies'):
            conn.execute(f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), COALESCE((SELECT MAX(id) FROM {tbl}), 1))")

    if own_conn:
        conn.commit()
        db_layer.release_connection(conn)
