const h = React.createElement;
const { useEffect, useState, useRef } = React;

// ==============================================================================
// Global Map Handlers
// ==============================================================================
window.escapeHtml = (str) => String(str || '').replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#039;");

window.generatePopupHtml = (item) => {
  const safeTitle = window.escapeHtml(item.title);
  const safeLoc = window.escapeHtml(item.location);
  const safeType = window.escapeHtml(item.type);
  
  let html = `<div style="font-family: inherit; font-size: 14px; min-width: 180px;">
    <strong style="font-size: 15px; display: block; margin-bottom: 4px;">${safeTitle}</strong>
    <p style="margin: 0 0 4px; color: #64748b;">${safeLoc}</p>
    <p style="margin: 0 0 12px; font-size: 12px; color: #64748b; text-transform: capitalize;">${safeType}</p>
  `;

  if (item.type === 'INITIATIVE') {
    if (item.user_joined) {
      html += `<button disabled style="background:#e5ece7; color:#1f2937; padding: 6px 12px; border: none; border-radius: 4px; font-weight: 600; width: 100%;">Joined</button>`;
    } else {
      html += `<button onclick="window.joinInitiativeFromMap(${item.db_id})" style="background:#10b981; color:white; padding: 6px 12px; border: none; border-radius: 4px; font-weight: 600; cursor: pointer; width: 100%;">Join Initiative</button>`;
    }
  } else if (item.type === 'ISSUE') {
    html += `<button onclick="window.location.hash='#/issues';" style="background:#ef4444; color:white; padding: 6px 12px; border: none; border-radius: 4px; font-weight: 600; cursor: pointer; width: 100%;">View Details</button>`;
  } else if (item.type === 'COMMUNITY') {
    html += `<button onclick="window.location.hash='#/community'" style="background:#1e3a8a; color:white; padding: 6px 12px; border: none; border-radius: 4px; font-weight: 600; cursor: pointer; width: 100%;">View Community</button>`;
  }
  html += `</div>`;
  return html;
};

window.showToast = (msg, error = false) => {
  const t = document.createElement('div');
  t.textContent = msg;
  Object.assign(t.style, {
    position: 'fixed', bottom: '20px', left: '50%', transform: 'translateX(-50%)',
    backgroundColor: error ? '#b91c1c' : '#15803d', color: 'white',
    padding: '12px 24px', borderRadius: '8px', zIndex: '10000',
    fontFamily: 'system-ui, sans-serif', fontSize: '14px',
    boxShadow: '0 4px 12px rgba(0,0,0,0.15)', transition: 'opacity 0.3s'
  });
  document.body.appendChild(t);
  setTimeout(() => { t.style.opacity = '0'; setTimeout(() => t.remove(), 300); }, 3000);
};

window.csrfToken = '';
window.csrfHeaders = (extra = {}) => {
  const headers = Object.assign({}, extra);
  if (window.csrfToken) headers['X-CSRF-Token'] = window.csrfToken;
  return headers;
};

window.joinInitiativeFromMap = async (id) => {
  if (!window.currentUser) {
    window.showToast("Please sign in to join initiatives.", true);
    return;
  }
  try {
    const res = await fetch(`/api/initiatives/${id}/join`, { method: 'POST', headers: window.csrfHeaders() });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Failed to join');
    window.showToast("You successfully joined the initiative!");
    window.dispatchEvent(new Event('refresh-all-data'));
    window.dispatchEvent(new Event('refresh-map'));
  } catch (err) {
    window.showToast(err.message, true);
  }
};

// ==============================================================================
// Routing Map & Navigation Helpers
// ==============================================================================
const routes = {
  dashboard: '#/',
  home: '#/',
  community: '#/community',
  issues: '#/issues',
  'issues-proposals': '#/issues',
  initiatives: '#/initiatives',
  'activity-map': '#/activity-map',
  volunteer: '#/initiatives',
  'my-activity': '#/my-activity',
  permissions: '#/permissions',
  representative: '#/permissions',
  authority: '#/authority',
  services: '#/services',
  appointments: '#/services',
  payments: '#/services'
};

const go = (name) => {
  location.hash = routes[name] || '#/';
};

function useRoute() {
  const [route, setRoute] = useState(location.hash || '#/');
  useEffect(() => {
    const update = () => setRoute(location.hash || '#/');
    window.addEventListener('hashchange', update);
    return () => window.removeEventListener('hashchange', update);
  }, []);
  return route;
}

// Inline SVG Icons Helper
function Icon({ name, size = 18, className = '' }) {
  const icons = {
    dashboard: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M4 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2v-2zM14 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2v-2z' })),
    community: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M17 20h5v-2a3 3 0 00-5.356-1.857M17 20H7m10 0v-2c0-.656-.126-1.283-.356-1.857M7 20H2v-2a3 3 0 015.356-1.857M7 20v-2c0-.656.126-1.283.356-1.857m0 0a5.002 5.002 0 019.288 0M15 7a3 3 0 11-6 0 3 3 0 016 0zm6 3a2 2 0 11-4 0 2 2 0 014 0zM7 10a2 2 0 11-4 0 2 2 0 014 0z' })),
    issues: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z' })),
    chat: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z' })),
    map: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M9 20l-5.447-2.724A1 1 0 013 16.382V5.618a1 1 0 011.447-.894L9 7m0 13l6-3m-6 3V7m6 10l4.553 2.276A1 1 0 0021 18.382V7.618a1 1 0 00-.553-.894L15 4m0 13V4m0 0L9 7' })),
    initiatives: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M5 3v4M3 5h4M6 17v4m-2-2h4m5-16l2.286 6.857L21 12l-5.714 2.143L13 21l-2.286-6.857L5 12l5.714-2.143L13 3z' })),
    volunteer: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M4.318 6.318a4.5 4.5 0 000 6.364L12 20.364l7.682-7.682a4.5 4.5 0 00-6.364-6.364L12 7.636l-1.318-1.318a4.5 4.5 0 00-6.364 0z' })),
    impact: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M13 10V3L4 14h7v7l9-11h-7z' })),
    government: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M19 21V5a2 2 0 00-2-2H7a2 2 0 00-2 2v16m14 0h2m-2 0h-5m-9 0H3m2 0h5M9 7h1m-1 4h1m4-4h1m-1 4h1m-5 10v-5a1 1 0 011-1h2a1 1 0 011 1v5m-4 0h4' })),
    permission: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z' })),
    plus: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2.5, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M12 4v16m8-8H4' })),
    bell: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9' })),
    search: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z' })),
    pin: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z' }),
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M15 11a3 3 0 11-6 0 3 3 0 016 0z' })),
    clock: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z' })),
    users: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M12 4.354a4 4 0 110 5.292M15 21H3v-1a6 6 0 0112 0v1zm0 0h6v-1a6 6 0 00-9-5.197M13 7a4 4 0 11-8 0 4 4 0 018 0z' })),
    camera: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M3 9a2 2 0 012-2h.93a2 2 0 001.664-.89l.812-1.22A2 2 0 0110.07 4h3.86a2 2 0 011.664.89l.812 1.22A2 2 0 0018.07 7H19a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2V9z M15 13a3 3 0 11-6 0 3 3 0 016 0z' })),
    check: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2.5, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M5 13l4 4L19 7' })),
    thumbsUp: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M14 10h4.764a2 2 0 011.789 2.894l-3.5 7A2 2 0 0115.263 21h-4.017c-.163 0-.326-.02-.485-.06L7 20m7-10V5a2 2 0 00-2-2h-.095c-.5 0-.905.405-.905.905 0 .714-.211 1.412-.608 2.006L7 11v9m7-10h-2M7 20H5a2 2 0 01-2-2v-6a2 2 0 012-2h2.5' })),
    chevron: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M19 9l-7 7-7-7' })),
    user: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z' })),
    settings: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z' }),
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M15 12a3 3 0 11-6 0 3 3 0 016 0z' })),
    help: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M8.228 9c.549-1.165 2.03-2 3.772-2 2.21 0 4 1.343 4 3 0 1.4-1.278 2.575-3.006 2.907-.542.104-.994.54-.994 1.093m0 3h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z' })),
    logout: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M17 16l4-4m0 0l-4-4m4 4H7m6 4v1a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3h4a3 3 0 013 3v1' }))
  };
  return icons[name] || null;
}

// User Context Hook
function useUser() {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  
  async function refresh() {
    try {
      const res = await fetch('/api/auth/me');
      const data = await res.json();
      if (data.csrf_token) window.csrfToken = data.csrf_token;
      setUser(data.user);
      window.currentUser = data.user;
    } catch (e) {
      setUser(null);
      window.currentUser = null;
    } finally {
      setLoading(false);
    }
  }

  async function logout() {
    try {
      await fetch('/api/auth/logout', { method: 'POST', headers: window.csrfHeaders() });
      setUser(null);
      window.currentUser = null;
      window.dispatchEvent(new Event('refresh-all-data'));
    } catch (e) {}
  }

  useEffect(() => { refresh(); }, []);
  return { user, setUser, loading, refresh, logout };
}

// ==============================================================================
// App Root Component
// ==============================================================================
function App() {
  const route = useRoute();
  const { user, setUser, logout, refresh } = useUser();
  
  const [showProfileMenu, setShowProfileMenu] = useState(false);
  const [showRaiseModal, setShowRaiseModal] = useState(false);
  const [raiseDefaultType, setRaiseDefaultType] = useState('ISSUE');
  const [showAuthModal, setShowAuthModal] = useState(false);
  const [authDefaultRegister, setAuthDefaultRegister] = useState(false);
  
  const [showProfileModal, setShowProfileModal] = useState(false);
  const [showSettingsModal, setShowSettingsModal] = useState(false);
  const [showHelpModal, setShowHelpModal] = useState(false);

  const [communities, setCommunities] = useState([]);
  const [currentCommunity, setCurrentCommunity] = useState(null);

  const loadCommunities = async () => {
    try {
      const res = await fetch('/api/communities');
      const data = await res.json();
      if (data && data.length) {
        setCommunities(data);
        const activeId = user ? user.community_id : null;
        const found = activeId ? data.find(c => c.id === activeId) : null;
        setCurrentCommunity(found || null);
      } else {
        setCommunities([]);
        setCurrentCommunity(null);
      }
    } catch(e) {}
  };

  useEffect(() => {
    loadCommunities();
    const handleRefresh = () => {
      refresh();
      loadCommunities();
    };
    window.addEventListener('refresh-all-data', handleRefresh);
    return () => window.removeEventListener('refresh-all-data', handleRefresh);
  }, [user]);

  const requireAuth = (callback) => {
    if (!user) {
      setShowAuthModal(true);
      return;
    }
    callback();
  };

  const handleSwitchCommunity = async (cid) => {
    if (!user) {
      const found = communities.find(c => c.id === cid);
      if (found) setCurrentCommunity(found);
      return;
    }
    try {
      await fetch('/api/communities/switch', {
        method: 'POST',
        headers: window.csrfHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ community_id: cid })
      });
      await refresh();
      await loadCommunities();
      window.dispatchEvent(new Event('refresh-posts'));
    } catch(e) {}
  };

  // Close profile menu when clicking outside
  useEffect(() => {
    const handleClickOutside = (e) => {
      if (!e.target.closest('.sidebar-user-card')) {
        setShowProfileMenu(false);
      }
    };
    document.addEventListener('click', handleClickOutside);
    return () => document.removeEventListener('click', handleClickOutside);
  }, []);

  // Sidebar Layout
  const renderSidebar = () => {
    return h('aside', { className: 'sidebar' },
      h('div', { className: 'sidebar-brand', onClick: () => go('dashboard') },
        h('div', { className: 'brand-icon-box' }, h(Icon, { name: 'initiatives', size: 20 })),
        h('div', { className: 'brand-titles' },
          h('span', { className: 'brand-name' }, 'CivicConnect'),
          h('span', { className: 'brand-tagline' }, 'Stronger Communities, Better Cities')
        )
      ),
      h('nav', { className: 'sidebar-nav' },
        // Home Section
        h('div', { className: 'sidebar-section-title' }, 'Home'),
        h('button', { className: 'sidebar-nav-item ' + (route === '#/' || route.startsWith('#/dashboard') ? 'active' : ''), onClick: () => go('dashboard') },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'dashboard', size: 18 })),
          'Dashboard'
        ),

        // Community Section
        h('div', { className: 'sidebar-section-title' }, 'Community'),
        h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/community') ? 'active' : ''), onClick: () => go('community') },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'community', size: 18 })),
          'Community Hub'
        ),

        // Civic Issues Section
        h('div', { className: 'sidebar-section-title' }, 'Civic Issues'),
        h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/issues') ? 'active' : ''), onClick: () => go('issues') },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'issues', size: 18 })),
          'Civic Issues'
        ),

        // Take Action Section
        h('div', { className: 'sidebar-section-title' }, 'Take Action'),
        h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/initiatives') ? 'active' : ''), onClick: () => go('initiatives') },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'initiatives', size: 18 })),
          'Civic Initiatives'
        ),
        h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/activity-map') ? 'active' : ''), onClick: () => go('activity-map') },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'map', size: 18 })),
          'Activity Map'
        ),
        h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/my-activity') ? 'active' : ''), onClick: () => requireAuth(() => go('my-activity')) },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'impact', size: 18 })),
          'My Participation'
        ),

        // Governance & Services Section
        h('div', { className: 'sidebar-section-title' }, 'Governance & Services'),
        (user && (user.role === 'Representative' || user.role === 'Authority')) && h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/permissions') ? 'active' : ''), onClick: () => go('permissions') },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'permission', size: 18 })),
          'Permissions Portal'
        ),
        (user && (user.role === 'Authority' || user.role === 'Admin')) && h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/authority') ? 'active' : ''), onClick: () => go('authority') },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'government', size: 18 })),
          'Authority Triage'
        ),
        h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/services') ? 'active' : ''), onClick: () => go('services') },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'clock', size: 18 })),
          'Municipal Services'
        )
      ),

      // User Profile / Account Area at Bottom of Sidebar
      h('div', { className: 'sidebar-footer sidebar-user-card', style: { position: 'relative' } },
        user ? h('div', { 
          className: 'user-profile-badge sidebar-user-inner', 
          onClick: () => setShowProfileMenu(!showProfileMenu), 
          style: { cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 10px', borderRadius: '8px', background: showProfileMenu ? 'var(--sidebar-hover)' : 'transparent', transition: 'background 0.2s' } 
        },
          h('div', { style: { display: 'flex', alignItems: 'center', gap: '10px' } },
            h('div', { 
              className: 'user-avatar-initials', 
              style: { 
                width: '38px', 
                height: '38px', 
                borderRadius: '50%', 
                background: user.role === 'Authority' ? '#1e3a8a' : (user.role === 'Representative' ? '#047857' : '#0f766e'), 
                color: 'white', 
                display: 'flex', 
                alignItems: 'center', 
                justifyContent: 'center', 
                fontWeight: 'bold', 
                fontSize: '14px',
                boxShadow: '0 2px 4px rgba(0,0,0,0.2)'
              } 
            }, user.name ? user.name.split(' ').map(n => n[0]).join('').substring(0, 2).toUpperCase() : 'U'),
            h('div', { className: 'user-details', style: { display: 'flex', flexDirection: 'column' } },
              h('span', { className: 'user-name', style: { color: 'white', fontWeight: '600', fontSize: '13.5px' } }, user.name),
              h('span', { className: 'user-role-badge', style: { fontSize: '11px', color: 'var(--sidebar-text)' } }, user.role)
            )
          ),
          h(Icon, { name: 'chevron', size: 14, className: 'sidebar-chevron' })
        ) : h('div', { style: { display: 'flex', flexDirection: 'column', gap: '8px' } },
          h('span', { style: { fontSize: '12px', color: 'var(--sidebar-text)', textAlign: 'center' } }, 'Browsing as Guest Visitor'),
          h('button', {
            type: 'button',
            className: 'btn-auth-signin',
            style: { color: 'white', borderColor: 'var(--sidebar-border)', backgroundColor: 'var(--sidebar-hover)', textAlign: 'center', padding: '7px 12px', fontSize: '13px', borderRadius: '6px' },
            onClick: () => { setAuthDefaultRegister(false); setShowAuthModal(true); }
          }, 'Sign In'),
          h('button', {
            type: 'button',
            className: 'btn-auth-register',
            style: { color: 'white', borderColor: 'var(--sidebar-border)', backgroundColor: 'var(--civic-green)', textAlign: 'center', padding: '7px 12px', fontSize: '13px', borderRadius: '6px' },
            onClick: () => { setAuthDefaultRegister(true); setShowAuthModal(true); }
          }, 'Create Account')
        ),

        // Popover Account Menu
        showProfileMenu && user && h('div', { 
          style: { 
            position: 'absolute', 
            bottom: '105%', 
            left: '8px', 
            width: '230px', 
            background: 'white', 
            border: '1px solid #e2e8f0', 
            borderRadius: '10px', 
            boxShadow: '0 10px 25px -5px rgba(0, 0, 0, 0.2), 0 8px 10px -6px rgba(0, 0, 0, 0.1)', 
            zIndex: 1000, 
            padding: '6px',
            animation: 'fadeIn 0.15s ease-out'
          } 
        },
          h('div', { style: { padding: '8px 12px 6px', borderBottom: '1px solid #f1f5f9' } },
            h('div', { style: { fontWeight: '700', fontSize: '13px', color: 'var(--slate-900)' } }, user.name),
            h('div', { style: { fontSize: '11px', color: 'var(--slate-500)' } }, user.email)
          ),
          h('button', { 
            style: { display: 'flex', alignItems: 'center', gap: '8px', width: '100%', textAlign: 'left', padding: '8px 12px', border: 'none', background: 'none', cursor: 'pointer', fontSize: '13px', color: 'var(--slate-700)', borderRadius: '6px' }, 
            onClick: () => { setShowProfileMenu(false); setShowProfileModal(true); } 
          }, h(Icon, { name: 'user', size: 15 }), 'My Profile'),
          h('button', { 
            style: { display: 'flex', alignItems: 'center', gap: '8px', width: '100%', textAlign: 'left', padding: '8px 12px', border: 'none', background: 'none', cursor: 'pointer', fontSize: '13px', color: 'var(--slate-700)', borderRadius: '6px' }, 
            onClick: () => { setShowProfileMenu(false); go('community'); } 
          }, h(Icon, { name: 'community', size: 15 }), 'My Communities'),
          h('button', { 
            style: { display: 'flex', alignItems: 'center', gap: '8px', width: '100%', textAlign: 'left', padding: '8px 12px', border: 'none', background: 'none', cursor: 'pointer', fontSize: '13px', color: 'var(--slate-700)', borderRadius: '6px' }, 
            onClick: () => { setShowProfileMenu(false); go('my-activity'); } 
          }, h(Icon, { name: 'impact', size: 15 }), 'My Participation'),
          h('button', { 
            style: { display: 'flex', alignItems: 'center', gap: '8px', width: '100%', textAlign: 'left', padding: '8px 12px', border: 'none', background: 'none', cursor: 'pointer', fontSize: '13px', color: 'var(--slate-700)', borderRadius: '6px' }, 
            onClick: () => { setShowProfileMenu(false); setShowSettingsModal(true); } 
          }, h(Icon, { name: 'settings', size: 15 }), 'Settings'),
          h('button', { 
            style: { display: 'flex', alignItems: 'center', gap: '8px', width: '100%', textAlign: 'left', padding: '8px 12px', border: 'none', background: 'none', cursor: 'pointer', fontSize: '13px', color: 'var(--slate-700)', borderRadius: '6px' }, 
            onClick: () => { setShowProfileMenu(false); setShowHelpModal(true); } 
          }, h(Icon, { name: 'help', size: 15 }), 'Help & Support'),
          h('div', { style: { height: '1px', background: '#f1f5f9', margin: '4px 0' } }),
          h('button', { 
            style: { display: 'flex', alignItems: 'center', gap: '8px', width: '100%', textAlign: 'left', padding: '8px 12px', border: 'none', background: 'none', cursor: 'pointer', fontSize: '13px', color: '#dc2626', borderRadius: '6px' }, 
            onClick: () => { setShowProfileMenu(false); logout(); } 
          }, h(Icon, { name: 'logout', size: 15 }), 'Sign Out')
        )
      )
    );
  };

  // Topbar Layout
  const renderTopbar = () => {
    return h('header', { className: 'topbar' },
      h('div', { className: 'topbar-left' },
        h('div', { 
          className: 'community-selector-btn', 
          onClick: () => go('community'),
          style: { cursor: 'pointer' },
          title: 'Click to open Community Hub'
        },
          h('div', { className: 'community-pin-icon' }, h(Icon, { name: 'pin', size: 14 })),
          h('div', { className: 'community-info', style: { display: 'flex', flexDirection: 'column' } },
            h('span', { className: 'community-name-label' }, currentCommunity ? currentCommunity.name : 'Public Discovery'),
            h('span', { className: 'community-sub-label' }, currentCommunity ? [currentCommunity.locality, currentCommunity.city].filter(Boolean).join(', ') : 'Click to join or create a community')
          )
        )
      ),
      h('div', { className: 'topbar-right', style: { display: 'flex', gap: '10px', alignItems: 'center' } },
        !user ? h('div', { style: { display: 'flex', gap: '8px' } },
          h('button', { type: 'button', className: 'btn-auth-signin', onClick: () => { setAuthDefaultRegister(false); setShowAuthModal(true); } }, 'Sign In'),
          h('button', { type: 'button', className: 'btn-auth-register', onClick: () => { setAuthDefaultRegister(true); setShowAuthModal(true); } }, 'Register')
        ) : h('div', { style: { display: 'flex', gap: '8px' } },
          h('button', {
            type: 'button',
            className: 'btn-primary-raise',
            style: { backgroundColor: '#dc2626', display: 'inline-flex', alignItems: 'center', gap: '6px' },
            onClick: () => requireAuth(() => { setRaiseDefaultType('ISSUE'); setShowRaiseModal(true); })
          },
            h(Icon, { name: 'plus', size: 15 }),
            'Raise Civic Issue'
          ),
          h('button', {
            type: 'button',
            className: 'btn-primary-raise',
            style: { backgroundColor: '#2563eb', display: 'inline-flex', alignItems: 'center', gap: '6px' },
            onClick: () => requireAuth(() => { setRaiseDefaultType('PROPOSAL'); setShowRaiseModal(true); })
          },
            h(Icon, { name: 'initiatives', size: 15 }),
            'Suggest Improvement'
          )
        )
      )
    );
  };

  // Mobile Bottom Navigation Bar
  const renderMobileBar = () => {
    return h('nav', { className: 'mobile-bar' },
      h('button', { className: 'mobile-nav-item ' + (route === '#/' ? 'active' : ''), onClick: () => go('dashboard') },
        h(Icon, { name: 'dashboard', size: 18 }),
        h('span', null, 'Home')
      ),
      h('button', { className: 'mobile-nav-item ' + (route.startsWith('#/community') ? 'active' : ''), onClick: () => go('community') },
        h(Icon, { name: 'community', size: 18 }),
        h('span', null, 'Community')
      ),
      h('button', { className: 'mobile-nav-item ' + (route.startsWith('#/issues') ? 'active' : ''), onClick: () => go('issues') },
        h(Icon, { name: 'issues', size: 18 }),
        h('span', null, 'Issues')
      ),
      h('button', { className: 'mobile-nav-item ' + (route.startsWith('#/activity-map') ? 'active' : ''), onClick: () => go('activity-map') },
        h(Icon, { name: 'map', size: 18 }),
        h('span', null, 'Map')
      ),
      h('button', { className: 'mobile-nav-item ' + (route.startsWith('#/my-activity') ? 'active' : ''), onClick: () => requireAuth(() => go('my-activity')) },
        h(Icon, { name: 'impact', size: 18 }),
        h('span', null, 'Impact')
      )
    );
  };

  return h('div', { className: 'app-shell' },
    renderSidebar(),
    h('div', { className: 'main-wrapper' },
      renderTopbar(),
      h('main', { className: 'page-container' },
        route.startsWith('#/community') ? h(CommunityHub, { user, currentCommunity, onSwitchCommunity: handleSwitchCommunity, requireAuth, onOpenRaise: (type) => requireAuth(() => { setRaiseDefaultType(type || 'ISSUE'); setShowRaiseModal(true); }) }) :
        route.startsWith('#/issues') ? h(IssuesPage, { user, currentCommunity, requireAuth, onOpenRaise: (type) => requireAuth(() => { setRaiseDefaultType(type || 'ISSUE'); setShowRaiseModal(true); }) }) :
        route.startsWith('#/initiatives') ? h(InitiativesPage, { user, currentCommunity, requireAuth, onOpenRaise: (type) => requireAuth(() => { setRaiseDefaultType(type || 'PROPOSAL'); setShowRaiseModal(true); }) }) :
        route.startsWith('#/activity-map') ? h(ActivityMapPage, { user, requireAuth, onOpenRaise: (type) => requireAuth(() => { setRaiseDefaultType(type || 'ISSUE'); setShowRaiseModal(true); }) }) :
        route.startsWith('#/my-activity') ? h(MyParticipationPage, { user, requireAuth }) :
        route.startsWith('#/permissions') ? h(RepresentativePortal, { user }) :
        route.startsWith('#/authority') ? h(AuthorityPortal, { user }) :
        route.startsWith('#/services') ? h(SecondaryServices, { user }) :
        h(Dashboard, { 
          user, 
          currentCommunity, 
          onSwitchCommunity: handleSwitchCommunity,
          requireAuth, 
          onOpenRaise: (type) => requireAuth(() => { setRaiseDefaultType(type || 'ISSUE'); setShowRaiseModal(true); }) 
        })
      ),
      renderMobileBar()
    ),
    
    // Modals
    showRaiseModal && h(RaiseModal, { 
      user, 
      communities,
      currentCommunity,
      initialType: raiseDefaultType, 
      onClose: () => setShowRaiseModal(false), 
      onSuccess: () => { 
        setShowRaiseModal(false); 
        window.dispatchEvent(new Event('refresh-posts')); 
        window.dispatchEvent(new Event('refresh-all-data')); 
      } 
    }),
    showAuthModal && h(AuthModal, { 
      defaultRegister: authDefaultRegister, 
      onClose: () => setShowAuthModal(false), 
      onAuthSuccess: (u) => { 
        setUser(u); 
        setShowAuthModal(false); 
        window.dispatchEvent(new Event('refresh-all-data')); 
      },
    }),
    showProfileModal && h(ProfileModal, { user, communities, onClose: () => setShowProfileModal(false), onSwitchCommunity: handleSwitchCommunity }),
    showSettingsModal && h(SettingsModal, { user, onClose: () => setShowSettingsModal(false) }),
    showHelpModal && h(HelpModal, { onClose: () => setShowHelpModal(false) })
  );
}

// ==============================================================================
// Dashboard (restored after the page component section was accidentally removed)
// ==============================================================================
function Dashboard({ user, currentCommunity, requireAuth, onOpenRaise }) {
  const [stats, setStats] = useState({ active_issues: 0, active_initiatives: 0, pending_permissions: 0, volunteering_hours: 0 });
  const [posts, setPosts] = useState([]);
  const [initiatives, setInitiatives] = useState([]);
  const [activities, setActivities] = useState([]);

  async function loadDashboard() {
    try {
      const [statsRes, postsRes, initiativesRes, activitiesRes] = await Promise.all([
        fetch('/api/stats'),
        fetch('/api/posts'),
        fetch('/api/initiatives'),
        fetch('/api/activities/recent')
      ]);
      if (!statsRes.ok || !postsRes.ok || !initiativesRes.ok || !activitiesRes.ok) {
        throw new Error('Dashboard data request failed');
      }
      const [statsData, postsData, initiativesData, activitiesData] = await Promise.all([
        statsRes.json(), postsRes.json(), initiativesRes.json(), activitiesRes.json()
      ]);
      setStats(statsData);
      setPosts(postsData.slice(0, 5));
      setInitiatives(initiativesData.slice(0, 3));
      setActivities(activitiesData.slice(0, 4));
    } catch (error) {
      setStats({ active_issues: 0, active_initiatives: 0, pending_permissions: 0, volunteering_hours: 0 });
      setPosts([]);
      setInitiatives([]);
      setActivities([]);
    }
  }

  useEffect(() => {
    loadDashboard();
    window.addEventListener('refresh-posts', loadDashboard);
    window.addEventListener('refresh-all-data', loadDashboard);
    return () => {
      window.removeEventListener('refresh-posts', loadDashboard);
      window.removeEventListener('refresh-all-data', loadDashboard);
    };
  }, [user && user.id]);

  const kpis = [
    ['issues', 'green', stats.active_issues, 'Active Issues', 'Open civic reports'],
    ['initiatives', 'blue', stats.active_initiatives, 'Active Initiatives', 'Scheduled or ongoing'],
    ['permission', 'amber', stats.pending_permissions, 'Permissions', 'Awaiting review'],
    ['volunteer', 'darkgreen', stats.volunteering_hours, 'Volunteering Hours', 'Recorded participation']
  ];

  const hasNoCommunity = user && (!user.communities || user.communities.length === 0);

  return h(React.Fragment, null,
    h('section', { className: 'greeting-section' },
      h('h1', { className: 'greeting-title' }, user ? `Hello, ${user.name.split(' ')[0]}!` : 'Welcome to CivicConnect'),
      h('p', { className: 'greeting-sub' }, "Let's build a cleaner, greener and better community together.")
    ),
    hasNoCommunity && h('section', { className: 'dash-card', style: { marginBottom: '20px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '16px', flexWrap: 'wrap' } },
      h('div', null,
        h('h2', { className: 'dash-card-title', style: { marginBottom: '4px' } }, 'Explore & Join a Community Anytime'),
        h('p', { className: 'post-item-sub', style: { margin: 0 } }, 'You can browse public civic activity freely. Join an existing community or request a new one when you are ready to post issues, vote, or join discussions.')
      ),
      h('button', { type: 'button', className: 'btn-auth-register', onClick: () => go('community') }, 'Browse Communities')
    ),
    h('div', { className: 'kpi-grid' },
      kpis.map(([iconName, color, value, label, sub]) => h('div', { className: 'kpi-card', key: label },
        h('div', { className: `kpi-icon-circle ${color}` }, h(Icon, { name: iconName, size: 21 })),
        h('div', null,
          h('div', { className: 'kpi-num' }, value),
          h('div', { className: 'kpi-label' }, label),
          h('div', { className: 'kpi-sub' }, sub)
        )
      ))
    ),
    h('div', { className: 'dashboard-main-grid' },
      h('div', { className: 'dash-left-col' },
        h('section', { className: 'dash-card' },
          h('div', { className: 'dash-card-header' },
            h('h2', { className: 'dash-card-title' }, 'Recent Issues & Proposals'),
            h('button', { className: 'dash-card-link', onClick: () => go('issues') }, 'View / Track Issues')
          ),
          h('div', { className: 'filter-chip-bar' },
            h('button', { className: 'filter-chip active', onClick: () => go('issues') }, 'All'),
            h('button', { className: 'filter-chip', onClick: () => onOpenRaise('ISSUE') }, 'Raise Civic Issue'),
            h('button', { className: 'filter-chip', onClick: () => onOpenRaise('PROPOSAL') }, 'Suggest Community Improvement')
          ),
          h('div', { className: 'post-list' }, posts.length ? posts.map(post => h('div', {
            className: 'post-list-item', key: post.id, onClick: () => go('issues')
          },
            h('div', { className: 'post-item-left' },
              h('div', { className: 'post-thumb-circle' }, h(Icon, { name: post.type === 'ISSUE' ? 'issues' : 'initiatives', size: 17 })),
              h('div', { className: 'post-item-info' },
                h('div', { className: 'post-item-title-row' },
                  h('p', { className: 'post-item-title' }, post.title),
                  h('span', { className: `badge ${post.type.toLowerCase()}` }, post.type === 'ISSUE' ? 'Issue' : post.type === 'PROPOSAL' ? 'Proposal' : 'Update')
                ),
                h('p', { className: 'post-item-sub' }, `${post.community_name} • By ${post.author_name} • ${post.support_count} ${post.type === 'ISSUE' ? 'people affected' : 'supporters'}`)
              )
            ),
            h('div', { className: 'post-item-right' },
              h('span', { className: `badge status-${String(post.status).toLowerCase().replaceAll(' ', '-')}` }, post.status)
            )
          )) : h('div', { className: 'empty-state-card' }, h('p', { className: 'empty-state-desc' }, 'No civic posts in your communities yet.')))
        ),
        h('section', { className: 'dash-card' },
          h('div', { className: 'dash-card-header' },
            h('h2', { className: 'dash-card-title' }, 'Civic Activity Map'),
            h('button', { className: 'dash-card-link', onClick: () => go('activity-map') }, 'View Full Map')
          ),
          h(DashboardMap, { communityId: null })
        )
      ),
      h('div', { className: 'dash-right-col' },
        h('section', { className: 'dash-card' },
          h('div', { className: 'dash-card-header' }, h('h2', { className: 'dash-card-title' }, 'Community Updates')),
          activities.length ? activities.map((activity, index) => h('div', { className: 'update-item', key: activity.id },
            h('div', { className: `update-icon-box ${['green', 'amber', 'blue'][index % 3]}` }, h(Icon, { name: 'check', size: 15 })),
            h('div', null,
              h('p', { className: 'update-text' }, activity.description),
              h('div', { className: 'update-time' }, `${activity.community_name} • ${activity.created_at}`)
            )
          )) : h('p', { className: 'post-item-sub' }, 'No recent updates.')
        ),
        h('section', { className: 'impact-widget-card' },
          h('div', { className: 'impact-badge-art' }, '🏅'),
          h('h2', { className: 'impact-title' }, 'Your Impact'),
          h('p', { className: 'impact-sub' }, user ? 'Your verified participation is recorded from civic activity.' : 'Sign in to see your participation and volunteering impact.'),
          h('button', { className: 'btn-impact-leaderboard', onClick: () => requireAuth(() => go('my-activity')) }, 'View My Participation')
        ),
        h('section', { className: 'dash-card' },
          h('div', { className: 'dash-card-header' },
            h('h2', { className: 'dash-card-title' }, 'Upcoming Initiatives'),
            h('button', { className: 'dash-card-link', onClick: () => go('initiatives') }, 'View All')
          ),
          initiatives.length ? initiatives.map(init => h('div', { className: 'event-item', key: init.id },
            h('div', { className: 'event-date-box' }, 'CIVIC'),
            h('div', { className: 'event-info' },
              h('p', { className: 'event-title' }, init.title),
              h('p', { className: 'event-time' }, `${init.community_name} • ${init.date_time}`)
            )
          )) : h('p', { className: 'post-item-sub' }, 'No upcoming initiatives scheduled yet.')
        )
      )
    ),
    h('section', { className: 'dash-card' },
      h('div', { className: 'dash-card-header' },
        h('h2', { className: 'dash-card-title' }, 'Active Initiatives Near You'),
        h('button', { className: 'dash-card-link', onClick: () => go('initiatives') }, 'View All')
      ),
      h('div', { className: 'initiatives-row-grid' },
        initiatives.map(init => h('article', { className: 'initiative-card', key: init.id },
          init.image_url ? h('img', { className: 'initiative-img', src: init.image_url, alt: '' }) : null,
          h('div', { className: 'initiative-card-body' },
            h('div', null,
              h('h3', { className: 'initiative-title' }, init.title),
              h('div', { className: 'initiative-loc' }, init.location),
              h('div', { className: 'initiative-time' }, init.date_time)
            ),
            h('button', { className: 'btn-join-initiative', onClick: () => requireAuth(() => go('initiatives')) }, 'View Initiative')
          )
        )),
        h('button', { className: 'propose-cta-card', onClick: () => onOpenRaise('PROPOSAL') },
          h('div', { className: 'propose-plus-icon' }, h(Icon, { name: 'plus', size: 22 })),
          h('div', { className: 'propose-cta-title' }, 'Suggest Community Improvement'),
          h('div', { className: 'propose-cta-sub' }, 'Have an idea to improve your community?')
        )
      )
    )
  );
}

function DashboardMap({ communityId }) {
  const mapElementRef = useRef(null);
  const mapRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    async function renderMap() {
      if (!window.L || !mapElementRef.current) return;
      const res = await fetch('/api/map-items');
      if (!res.ok) return;
      const allItems = await res.json();
      if (cancelled || !mapElementRef.current) return;
      const items = communityId ? allItems.filter(item => !item.community_id || item.community_id === communityId) : allItems;
      if (mapRef.current) mapRef.current.remove();
      const center = items.length ? [items[0].lat, items[0].lng] : [28.5355, 77.3910];
      const map = window.L.map(mapElementRef.current, { zoomControl: true, attributionControl: true }).setView(center, 12);
      mapRef.current = map;
      window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '&copy; OpenStreetMap contributors', maxZoom: 19
      }).addTo(map);
      items.filter(item => Number.isFinite(item.lat) && Number.isFinite(item.lng)).slice(0, 30).forEach(item => {
        window.L.marker([item.lat, item.lng]).addTo(map).bindPopup(window.generatePopupHtml(item));
      });
      setTimeout(() => map.invalidateSize(), 0);
    }
    renderMap().catch(() => {});
    const refreshHandler = () => renderMap().catch(() => {});
    window.addEventListener('refresh-all-data', refreshHandler);
    window.addEventListener('refresh-map', refreshHandler);
    return () => {
      window.removeEventListener('refresh-all-data', refreshHandler);
      window.removeEventListener('refresh-map', refreshHandler);
      cancelled = true;
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
      }
    };
  }, [communityId]);

  return h('div', { className: 'map-widget-container' }, h('div', { ref: mapElementRef, className: 'leaflet-map-canvas', 'aria-label': 'Civic activity map' }));
}

async function apiRequest(url, options = {}) {
  const opts = Object.assign({}, options);
  const method = (opts.method || 'GET').toUpperCase();
  if (method !== 'GET' && method !== 'HEAD') {
    opts.headers = window.csrfHeaders(opts.headers || {});
  }
  const response = await fetch(url, opts);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  if (data && data.csrf_token) window.csrfToken = data.csrf_token;
  return data;
}

function ModalFrame({ title, onClose, children }) {
  useEffect(() => {
    const handleEsc = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', handleEsc);
    return () => window.removeEventListener('keydown', handleEsc);
  }, [onClose]);
  
  return h('div', { className: 'modal-backdrop', onMouseDown: e => { if (e.target === e.currentTarget) onClose(); } },
    h('div', { className: 'modal-sheet', role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
      h('div', { className: 'modal-header' },
        h('h2', { className: 'modal-title' }, title),
        h('button', { type: 'button', className: 'btn-close-modal', onClick: onClose, 'aria-label': 'Close' }, '×')
      ), children
    )
  );
}

function Field({ label, name, value, onChange, type = 'text', required = false, children, placeholder = '' }) {
  const props = { name, value, onChange, required, placeholder, className: type === 'textarea' ? 'form-textarea' : 'form-input' };
  return h('label', { className: 'form-field' },
    h('span', { className: 'form-label' }, label),
    type === 'textarea' ? h('textarea', Object.assign({ rows: 4 }, props)) :
      type === 'select' ? h('select', Object.assign({}, props, { className: 'form-select' }), children) :
      h('input', Object.assign({ type }, props))
  );
}

function Notice({ message, error }) {
  return message ? h('p', { style: { color: error ? '#b91c1c' : '#15803d', fontSize: '13px', margin: '10px 0' }, role: error ? 'alert' : 'status' }, message) : null;
}

function AuthModal({ defaultRegister, onClose, onAuthSuccess }) {
  const [registering, setRegistering] = useState(defaultRegister);
  const [form, setForm] = useState({ name: '', email: '', password: '' });
  const [notice, setNotice] = useState('');
  const change = e => setForm(Object.assign({}, form, { [e.target.name]: e.target.value }));
  async function submit(e) {
    e.preventDefault(); setNotice('');
    try {
      const endpoint = registering ? '/api/auth/register' : '/api/auth/login';
      const payload = registering ? form : { email: form.email, password: form.password };
      const data = await apiRequest(endpoint, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      onAuthSuccess(data.user);
    } catch (err) { setNotice(err.message); }
  }
  return h(ModalFrame, { title: registering ? 'Create Resident Account' : 'Sign In', onClose },
    h('form', { onSubmit: submit },
      registering && h(Field, { label: 'Full name', name: 'name', value: form.name, onChange: change, required: true }),
      h(Field, { label: 'Email', name: 'email', type: 'email', value: form.email, onChange: change, required: true }),
      h(Field, { label: 'Password', name: 'password', type: 'password', value: form.password, onChange: change, required: true, placeholder: registering ? 'At least 8 characters' : '' }),
      registering && h('p', { className: 'post-item-sub' }, 'You can explore CivicConnect right away and join or create a community anytime.'),
      h(Notice, { message: notice, error: true }),
      h('button', { className: 'btn-primary-raise', type: 'submit' }, registering ? 'Register' : 'Sign In'),
      h('button', { className: 'dash-card-link', type: 'button', style: { marginTop: '14px', display: 'block' }, onClick: () => { setRegistering(!registering); setNotice(''); } }, registering ? 'Already have an account? Sign in' : 'Need an account? Register')
    )
  );
}

function RaiseModal({ user, communities, currentCommunity, initialType, onClose, onSuccess }) {
  const joinedCommunities = (communities || []).filter(c => user && user.communities && user.communities.includes(c.id));
  const [form, setForm] = useState({ 
    type: initialType, 
    community_id: currentCommunity ? currentCommunity.id : (joinedCommunities[0] ? joinedCommunities[0].id : ''),
    title: '', 
    description: '', 
    category: 'General', 
    locality: currentCommunity ? currentCommunity.locality : '', 
    city: currentCommunity ? currentCommunity.city : '', 
    public_location: '', 
    exact_location: '' 
  });
  const [notice, setNotice] = useState('');
  const change = e => setForm(Object.assign({}, form, { [e.target.name]: e.target.value }));
  if (joinedCommunities.length === 0) {
    return h(ModalFrame, { title: 'Community Membership Needed', onClose },
      h('p', { style: { marginBottom: '12px' } }, 'Raising a civic issue or improvement proposal requires joining an approved community so your submission reaches its local representatives and authorities.'),
      h('button', { type: 'button', className: 'btn-primary-raise', onClick: () => { onClose(); go('community'); } }, 'Explore & Join a Community')
    );
  }
  async function submit(e) {
    e.preventDefault(); setNotice('');
    try {
      const selectedComm = joinedCommunities.find(c => c.id == form.community_id);
      if (!selectedComm) throw new Error("Please select a valid community.");
      await apiRequest('/api/posts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.assign({}, form, { community_id: selectedComm.id, lat: selectedComm.lat, lng: selectedComm.lng })) });
      onSuccess();
    } catch (err) { setNotice(err.message); }
  }
  return h(ModalFrame, { title: form.type === 'ISSUE' ? 'Raise Civic Issue' : 'Suggest Community Improvement', onClose },
    h('form', { onSubmit: submit },
      h(Field, { label: 'Community', name: 'community_id', type: 'select', value: form.community_id, onChange: change, required: true },
        joinedCommunities.map(c => h('option', { key: c.id, value: String(c.id) }, c.name))
      ),
      h(Field, { label: 'Submission type', name: 'type', type: 'select', value: form.type, onChange: change }, h('option', { value: 'ISSUE' }, 'Civic Issue'), h('option', { value: 'PROPOSAL' }, 'Community Improvement')),
      h(Field, { label: 'Title', name: 'title', value: form.title, onChange: change, required: true }),
      h(Field, { label: 'Description', name: 'description', type: 'textarea', value: form.description, onChange: change, required: true }),
      h(Field, { label: 'Category', name: 'category', type: 'select', value: form.category, onChange: change }, ['General','Roads','Water','Sanitation','Electricity','Environment','Parks'].map(v => h('option', { key: v }, v))),
      h(Field, { label: 'Public landmark / approximate location', name: 'public_location', value: form.public_location, onChange: change, required: true, placeholder: 'Example: Near Central Park, Sector 12' }),
      h(Field, { label: 'Locality', name: 'locality', value: form.locality, onChange: change, required: true }),
      h(Field, { label: 'City', name: 'city', value: form.city, onChange: change, required: true }),
      h(Field, { label: 'Exact inspection detail (kept private)', name: 'exact_location', value: form.exact_location, onChange: change }),
      h('p', { className: 'post-item-sub' }, 'No GPS permission is requested. Public views receive only the approximate civic location.'),
      h(Notice, { message: notice, error: true }),
      h('button', { className: 'btn-primary-raise', type: 'submit' }, 'Submit')
    )
  );
}

function CommunityHub({ user, currentCommunity, onSwitchCommunity, requireAuth }) {
  const [communities, setCommunities] = useState([]);
  const [discussions, setDiscussions] = useState([]);
  const [topic, setTopic] = useState('');
  const [content, setContent] = useState('');
  const [replyDrafts, setReplyDrafts] = useState({});
  const [showCreate, setShowCreate] = useState(false);
  const [requestForm, setRequestForm] = useState({ name: '', locality: '', city: '', description: '', reason: '' });
  const [notice, setNotice] = useState('');
  const joined = new Set((user && user.communities) || []);
  const activeCommId = currentCommunity ? currentCommunity.id : null;
  async function load() {
    try {
      const cs = await apiRequest('/api/communities');
      setCommunities(cs);
      const discComm = currentCommunity || cs.find(c => c.status === 'Approved');
      if (discComm) {
        setDiscussions(await apiRequest(`/api/communities/${discComm.id}/discussions`));
      } else {
        setDiscussions([]);
      }
    } catch (e) { setNotice(e.message); }
  }
  useEffect(() => { load(); }, [activeCommId, user && user.id]);
  async function join(id) { try { await apiRequest('/api/communities/join', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({community_id:id}) }); setNotice('Community joined. Your other memberships were preserved.'); window.dispatchEvent(new Event('refresh-all-data')); await load(); } catch(e) { setNotice(e.message); } }
  async function leave(id) { try { await apiRequest(`/api/communities/${id}/leave`, { method: 'DELETE' }); setNotice('Left community.'); window.dispatchEvent(new Event('refresh-all-data')); await load(); } catch(e) { setNotice(e.message); } }
  async function createDiscussion(e) { e.preventDefault(); if (!activeCommId) return; try { await apiRequest(`/api/communities/${activeCommId}/discussions`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({topic,content}) }); setTopic(''); setContent(''); await load(); } catch(err) { setNotice(err.message); } }
  async function reply(id) { try { await apiRequest(`/api/discussions/${id}/replies`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({content:replyDrafts[id] || ''}) }); setReplyDrafts(Object.assign({}, replyDrafts, {[id]:''})); await load(); } catch(err) { setNotice(err.message); } }
  async function submitCommunity(e) { e.preventDefault(); try { const result = await apiRequest('/api/communities', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.assign({}, requestForm,{lat:currentCommunity ? currentCommunity.lat : 28.5355,lng:currentCommunity ? currentCommunity.lng : 77.3910}))}); setNotice(`${result.message} Status: ${result.status}.`); setShowCreate(false); window.dispatchEvent(new Event('refresh-all-data')); await load(); } catch(err) { setNotice(err.message); } }
  const communityCard = (c, canJoin) => h('article',{className:'dash-card',key:c.id},
    h('h3',{className:'initiative-title'},c.name), h('p',{className:'initiative-loc'},`${c.locality}, ${c.city}`), h('span',{className:`badge ${c.status === 'Approved' ? 'proposal' : 'update'}`},c.status), h('p',{className:'post-item-sub'},`${c.member_count} joined members`),
    joined.has(c.id) && c.status === 'Approved' ? h('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap' } },
      h('button',{className:'btn-join-initiative',disabled:c.id===activeCommId,onClick:()=>onSwitchCommunity(c.id)},c.id===activeCommId?'Current Community':'Switch Community'),
      h('button',{className:'btn-auth-signin',onClick:()=>leave(c.id)},'Leave')
    ) : canJoin ? h('button',{className:'btn-join-initiative',onClick:()=>requireAuth(()=>join(c.id))},'Join Community') : null
  );
  return h(React.Fragment, null,
    h('section', { className:'greeting-section' }, h('h1',{className:'greeting-title'},'Community Hub'), h('p',{className:'greeting-sub'},'Join approved communities, choose your active community, or request a new community.')),
    h(Notice,{message:notice,error:/error|not|only|before|required/i.test(notice)}),
    h('section',{className:'dash-card'}, h('div',{className:'dash-card-header'},h('h2',{className:'dash-card-title'},'My Communities'), user && user.role === 'Resident' && h('button',{className:'dash-card-link',onClick:()=>setShowCreate(true)},'Create Community')),
      h('div',{className:'area-results-grid'}, communities.filter(c => joined.has(c.id)).map(c => communityCard(c, false))),
      user && !communities.some(c => joined.has(c.id)) && h('p',{className:'post-item-sub'},'You have not joined any communities yet.'),
      !user && h('p',{className:'post-item-sub'},'Sign in to see your joined communities.')
    ),
    h('section',{className:'dash-card',style:{marginTop:'24px'}}, h('div',{className:'dash-card-header'},h('h2',{className:'dash-card-title'},'Discover Approved Communities')),
      communities.some(c => c.status === 'Approved' && !joined.has(c.id))
        ? h('div',{className:'area-results-grid'}, communities.filter(c => c.status === 'Approved' && !joined.has(c.id)).map(c => communityCard(c, true)))
        : h('p',{className:'post-item-sub'},'No other approved communities available right now.')
    ),
    h('section',{className:'dash-card',style:{marginTop:'24px'}}, h('div',{className:'dash-card-header'},h('h2',{className:'dash-card-title'},`Discussions${currentCommunity ? ' — ' + currentCommunity.name : ''}`)),
      user && activeCommId && joined.has(activeCommId) && h('form',{onSubmit:createDiscussion}, h(Field,{label:'Topic',name:'topic',value:topic,onChange:e=>setTopic(e.target.value),required:true}), h(Field,{label:'Discussion detail',name:'content',type:'textarea',value:content,onChange:e=>setContent(e.target.value),required:true}), h('button',{className:'btn-primary-raise',type:'submit'},'Start Topic')),
      discussions.length ? h('div',{className:'comments-container'}, discussions.map(d => h('article',{className:'comment-bubble',key:d.id},
        h('div',{className:'comment-author-row'},h('span',{className:'comment-author-name'},d.user_name),h('span',{className:'badge proposal'},d.user_role || 'Resident'),h('span',{className:'update-time'},d.created_at)),
        h('h3',{className:'initiative-title'},d.topic),h('p',{className:'comment-body'},d.content),h('p',{className:'post-item-sub'},`${d.upvotes} supports • ${d.reply_count} replies`),
        (d.replies||[]).map(r=>h('div',{className:'comment-bubble',key:r.id,style:{marginLeft:'20px'}},h('div',{className:'comment-author-row'},h('span',{className:'comment-author-name'},r.user_name),h('span',{className:'update-time'},r.created_at)),h('p',{className:'comment-body'},r.content))),
        user && activeCommId && joined.has(activeCommId) && h('div',{className:'comment-input-row'},h('input',{className:'form-input',placeholder:'Write a structured reply',value:replyDrafts[d.id]||'',onChange:e=>setReplyDrafts(Object.assign({},replyDrafts,{[d.id]:e.target.value}))}),h('button',{className:'btn-auth-register',onClick:()=>reply(d.id)},'Reply'))
      ))) : h('p',{className:'post-item-sub'},'No community discussions yet.')
    ),
    showCreate && h(ModalFrame,{title:'Request a New Community',onClose:()=>setShowCreate(false)},h('form',{onSubmit:submitCommunity},['name','locality','city','description','reason'].map(key=>h(Field,{key,label:key[0].toUpperCase()+key.slice(1),name:key,type:key==='description'||key==='reason'?'textarea':'text',value:requestForm[key],required:['name','locality','city'].includes(key),onChange:e=>setRequestForm(Object.assign({},requestForm,{[key]:e.target.value}))})),h('button',{className:'btn-primary-raise',type:'submit'},'Submit for Authority Review')))
  );
}

function IssuesPage({ user, currentCommunity, requireAuth, onOpenRaise }) {
  const [posts,setPosts]=useState([]), [selected,setSelected]=useState(null), [filter,setFilter]=useState('ALL'), [comment,setComment]=useState(''), [notice,setNotice]=useState('');
  async function load(){try{const q=filter==='ALL'?'':`?type=${filter}`;setPosts(await apiRequest(`/api/posts${q}`));}catch(e){setNotice(e.message)}}
  useEffect(()=>{
    load();
    window.addEventListener('refresh-posts',load);
    const handleOpen = (e) => openPost(e.detail);
    window.addEventListener('open-issue', handleOpen);
    return()=>{
      window.removeEventListener('refresh-posts',load);
      window.removeEventListener('open-issue', handleOpen);
    }
  },[user && user.id,filter]);
  async function openPost(id){try{setSelected(await apiRequest(`/api/posts/${id}`))}catch(e){setNotice(e.message)}}
  async function support(id){try{await apiRequest(`/api/posts/${id}/support`,{method:'POST'});await load();if(selected)await openPost(id)}catch(e){setNotice(e.message)}}
  async function addComment(e){e.preventDefault();try{await apiRequest(`/api/posts/${selected.id}/comments`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({content:comment})});setComment('');await openPost(selected.tracking_id)}catch(err){setNotice(err.message)}}
  async function verify(choice){try{await apiRequest(`/api/posts/${selected.tracking_id}/verify`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({verification:choice})});await openPost(selected.tracking_id);await load()}catch(err){setNotice(err.message)}}
  return h(React.Fragment,null,h('section',{className:'greeting-section'},h('h1',{className:'greeting-title'},'Civic Issues & Improvements'),h('p',{className:'greeting-sub'},'Raise an issue, suggest a community improvement, or view and track existing work.')),
    h('div',{className:'filter-chip-bar'},['ALL','ISSUE','PROPOSAL'].map(v=>h('button',{key:v,className:`filter-chip ${filter===v?'active':''}`,onClick:()=>setFilter(v)},v==='ALL'?'View / Track Issues':v==='ISSUE'?'Civic Issues':'Community Improvements')),h('button',{className:'btn-primary-raise',onClick:()=>onOpenRaise('ISSUE')},'Raise Civic Issue'),h('button',{className:'btn-primary-raise',style:{background:'#2563eb'},onClick:()=>onOpenRaise('PROPOSAL')},'Suggest Community Improvement')),
    h(Notice,{message:notice,error:true}),h('section',{className:'dash-card'},h('div',{className:'post-list'},posts.map(p=>h('article',{className:'post-list-item',key:p.id,onClick:()=>openPost(p.tracking_id)},h('div',{className:'post-item-info'},h('div',{className:'post-item-title-row'},h('h3',{className:'post-item-title'},p.title),h('span',{className:`badge ${p.type.toLowerCase()}`},p.type)),h('p',{className:'post-item-sub'},`${p.community_name} • ${p.tracking_id} • ${p.public_location} • ${p.author_name}`)),h('div',{className:'post-item-right'},h('span',{className:'supporter-count-pill'},`${p.support_count} supports`),h('span',{className:'badge update'},p.status)))))),
    selected&&h(ModalFrame,{title:`${selected.tracking_id} — ${selected.title}`,onClose:()=>setSelected(null)},h('p',null,selected.description),h('p',{className:'post-item-sub'},`${selected.community_name} • ${selected.public_location} • ${selected.status} • ${selected.overdue_label}`),h('button',{className:'btn-auth-register',onClick:()=>requireAuth(()=>support(selected.tracking_id))},selected.type==='ISSUE'?"I'm Affected":'Support Proposal'),user&&selected.author_id===user.id&&selected.status==='Resolved'&&h('div',{className:'comment-input-row'},h('button',{className:'btn-auth-register',onClick:()=>verify('resolved')},'Confirm Resolved'),h('button',{className:'btn-auth-signin',onClick:()=>verify('still_exists')},'Issue Still Exists')),h('div',{className:'comments-container'},(selected.comments||[]).map(c=>h('div',{className:'comment-bubble',key:c.id},h('div',{className:'comment-author-row'},h('span',{className:'comment-author-name'},c.user_name),h('span',{className:'update-time'},c.created_at)),h('p',{className:'comment-body'},c.content))),user&&h('form',{className:'comment-input-row',onSubmit:addComment},h('input',{className:'form-input',value:comment,onChange:e=>setComment(e.target.value),placeholder:'Add a discussion comment'}),h('button',{className:'btn-auth-register',type:'submit'},'Post'))))
  );
}

function InitiativesPage({ user, currentCommunity, requireAuth, onOpenRaise }) {
  const [items,setItems]=useState([]),[notice,setNotice]=useState('');
  async function load(){try{setItems(await apiRequest('/api/initiatives'))}catch(e){setNotice(e.message)}} useEffect(()=>{load()},[user && user.id]);
  async function join(id){try{await apiRequest(`/api/initiatives/${id}/join`,{method:'POST'});setNotice('You joined this initiative.');await load()}catch(e){setNotice(e.message)}}
  return h(React.Fragment,null,h('section',{className:'greeting-section'},h('h1',{className:'greeting-title'},'Civic Initiatives'),h('p',{className:'greeting-sub'},'Approved and scheduled community proposals open for volunteering.')),h(Notice,{message:notice,error:/already|not|reached/i.test(notice)}),h('div',{className:'initiatives-row-grid'},items.map(i=>h('article',{className:'initiative-card',key:i.id},i.image_url&&h('img',{className:'initiative-img',src:i.image_url,alt:''}),h('div',{className:'initiative-card-body'},h('div',null,h('h2',{className:'initiative-title'},i.title),h('p',{className:'initiative-loc'},`${i.community_name} • ${i.location}`),h('p',{className:'initiative-time'},i.date_time),h('p',{className:'post-item-sub'},`${i.volunteers_joined} joined • ${i.volunteers_needed} needed`)),h('button',{className:'btn-join-initiative',onClick:()=>requireAuth(()=>join(i.id))},'Volunteer')))),h('button',{className:'propose-cta-card',onClick:()=>onOpenRaise('PROPOSAL')},h('div',{className:'propose-plus-icon'},h(Icon,{name:'plus'})),h('div',{className:'propose-cta-title'},'Suggest Community Improvement'),h('div',{className:'propose-cta-sub'},'Proposals follow review and permission before appearing here.'))));
}

function ActivityMapPage() {
  const [query,setQuery]=useState(''),[items,setItems]=useState([]),[notice,setNotice]=useState(''); const el=useRef(null),map=useRef(null);
  async function search(e){if(e)e.preventDefault();try{setItems(await apiRequest(`/api/map-items?query=${encodeURIComponent(query)}`));setNotice('')}catch(err){setNotice(err.message)}} 
  useEffect(()=>{
    search();
    const refreshHandler = () => search();
    window.addEventListener('refresh-all-data', refreshHandler);
    window.addEventListener('refresh-map', refreshHandler);
    return () => {
      window.removeEventListener('refresh-all-data', refreshHandler);
      window.removeEventListener('refresh-map', refreshHandler);
    };
  },[query]);
  useEffect(()=>{if(!window.L||!el.current)return;if(map.current)map.current.remove();const center=items[0]?[items[0].lat,items[0].lng]:[28.5355,77.3910];map.current=window.L.map(el.current).setView(center,items.length?12:10);window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'&copy; OpenStreetMap contributors'}).addTo(map.current);items.forEach(i=>window.L.marker([i.lat,i.lng]).addTo(map.current).bindPopup(window.generatePopupHtml(i)));return()=>{if(map.current){map.current.remove();map.current=null}}},[items]);
  return h(React.Fragment,null,h('section',{className:'greeting-section'},h('h1',{className:'greeting-title'},'Civic Activity Map'),h('p',{className:'greeting-sub'},'Search an area, locality, or city manually. CivicConnect never requests GPS access.')),h('form',{className:'map-search-toolbar',onSubmit:search},h('div',{className:'map-search-input-wrap'},h('input',{className:'map-search-input',value:query,onChange:e=>setQuery(e.target.value),placeholder:'Search locality, city, community, issue or initiative'})),h('button',{className:'btn-search-area',type:'submit'},'Search Area')),h(Notice,{message:notice,error:true}),h('div',{className:'leaflet-map-wrapper'},h('div',{className:'leaflet-map-canvas',ref:el,'aria-label':'Leaflet map of approved public civic data'})),h('p',{className:'post-item-sub'},`${items.length} privacy-safe public map items. Only approved communities and scheduled initiatives are shown; issue locations are approximate public landmarks.`));
}

function MyParticipationPage({ user }) { const [data,setData]=useState(null),[notice,setNotice]=useState('');useEffect(()=>{apiRequest('/api/user/impact').then(setData).catch(e=>setNotice(e.message))},[user&&user.id]);return h(React.Fragment,null,h('section',{className:'greeting-section'},h('h1',{className:'greeting-title'},'My Participation'),h('p',{className:'greeting-sub'},'Your activity, calculated from SQLite records.')),h(Notice,{message:notice,error:true}),data&&h('div',{className:'kpi-grid'},[['volunteer',data.volunteering_hours,'Hours'],['initiatives',data.initiatives_joined,'Initiatives Joined'],['issues',data.issues_supported,'Issues Supported'],['plus',data.posts_created,'Posts Created']].map(x=>h('div',{className:'kpi-card',key:x[2]},h('div',{className:'kpi-icon-circle green'},h(Icon,{name:x[0]})),h('div',null,h('div',{className:'kpi-num'},x[1]),h('div',{className:'kpi-label'},x[2]))))),data&&h('section',{className:'dash-card'},h('h2',{className:'dash-card-title'},data.impact_level),data.volunteered_initiatives.map(i=>h('div',{className:'event-item',key:i.initiative_id},h('div',{className:'event-info'},h('p',{className:'event-title'},i.title),h('p',{className:'event-time'},`${i.hours_logged} hours • ${i.location}`)))))); }

function RepresentativePortal({ user }) {
  const [posts,setPosts]=useState([]),[notice,setNotice]=useState('');
  const [scheduleTarget,setScheduleTarget]=useState(null);
  const [scheduleForm,setScheduleForm]=useState({date_time:'',volunteers_needed:'20'});
  async function load(){try{if(!user||!user.community_id){setPosts([]);return;}setPosts(await apiRequest(`/api/posts?community_id=${user.community_id}`))}catch(e){setNotice(e.message)}}
  useEffect(()=>{if(user&&user.role==='Representative')load()},[user&&user.id]);
  async function update(id,status){try{await apiRequest(`/api/posts/${id}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({status})});await load()}catch(e){setNotice(e.message)}}
  async function schedule(e){
    e.preventDefault();
    try{
      await apiRequest(`/api/posts/${scheduleTarget}/schedule-initiative`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({date_time:scheduleForm.date_time,volunteers_needed:Number(scheduleForm.volunteers_needed)})});
      setScheduleTarget(null);setScheduleForm({date_time:'',volunteers_needed:'20'});await load();
    }catch(e){setNotice(e.message)}
  }
  if(!user||user.role!=='Representative')return h('div',{className:'empty-state-card'},h('h1',{className:'empty-state-title'},'Representative access required'));
  return h(React.Fragment,null,
    h('h1',{className:'greeting-title'},'Representative Review'),h(Notice,{message:notice,error:true}),
    h('section',{className:'dash-card'},posts.filter(p=>p.type!=='UPDATE').map(p=>h('div',{className:'post-list-item',key:p.id},h('div',{className:'post-item-info'},h('p',{className:'post-item-title'},p.title),h('p',{className:'post-item-sub'},`${p.type} • ${p.status} • Permission: ${p.permission_status}`)),p.type==='ISSUE'&&p.status==='Needs Review'?h('button',{className:'btn-auth-register',onClick:()=>update(p.tracking_id,'Forwarded to Authority')},'Forward to Authority'):p.type==='PROPOSAL'&&['Under Review','Community Review'].includes(p.status)&&p.permission_status!=='Approved'&&p.permission_status!=='Rejected'?h('button',{className:'btn-auth-register',onClick:()=>update(p.tracking_id,'Permission Requested')},'Request Permission'):p.type==='PROPOSAL'&&p.status==='Approved'&&p.permission_status==='Approved'?h('button',{className:'btn-auth-register',onClick:()=>setScheduleTarget(p.tracking_id)},'Schedule Initiative'):null))),
    scheduleTarget&&h(ModalFrame,{title:'Schedule Approved Initiative',onClose:()=>setScheduleTarget(null)},h('form',{onSubmit:schedule},h(Field,{label:'Date and time',name:'date_time',value:scheduleForm.date_time,onChange:e=>setScheduleForm(Object.assign({},scheduleForm,{date_time:e.target.value})),required:true,placeholder:'Example: Sat, 12 Sep • 8:00 AM'}),h(Field,{label:'Volunteers needed',name:'volunteers_needed',type:'number',value:scheduleForm.volunteers_needed,onChange:e=>setScheduleForm(Object.assign({},scheduleForm,{volunteers_needed:e.target.value})),required:true}),h('button',{className:'btn-primary-raise',type:'submit'},'Schedule Initiative')))
  );
}

function AuthorityPortal({ user }) {
  const [communities,setCommunities]=useState([]),[posts,setPosts]=useState([]),[notice,setNotice]=useState('');
  const [proofTarget,setProofTarget]=useState(null),[proof,setProof]=useState('');
  async function load(){try{const [c,p]=await Promise.all([apiRequest('/api/communities'),apiRequest('/api/posts')]);setCommunities(c);setPosts(p)}catch(e){setNotice(e.message)}}
  useEffect(()=>{if(user&&user.role==='Authority')load()},[user&&user.id]);
  async function decideCommunity(id,decision){try{await apiRequest(`/api/communities/${id}/${decision}`,{method:'POST'});await load()}catch(e){setNotice(e.message)}}
  async function update(id,status,afterImage=''){
    const payload={status};
    if(status==='Resolved'&&!afterImage){setProofTarget(id);return;}
    if(afterImage)payload.after_image=afterImage;
    try{await apiRequest(`/api/posts/${id}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});setProofTarget(null);setProof('');await load()}catch(e){setNotice(e.message)}
  }
  const nextIssueStatus={"Forwarded to Authority":'Assigned',Reopened:'Assigned',Assigned:'In Progress','In Progress':'Resolved'};
  if(!user||user.role!=='Authority')return h('div',{className:'empty-state-card'},h('h1',{className:'empty-state-title'},'Authority access required'));
  return h(React.Fragment,null,
    h('h1',{className:'greeting-title'},'Authority Triage'),h(Notice,{message:notice,error:true}),
    h('section',{className:'dash-card'},h('h2',{className:'dash-card-title'},'Pending Community Requests'),communities.filter(c=>c.status==='Pending').map(c=>h('div',{className:'post-list-item',key:c.id},h('div',null,h('p',{className:'post-item-title'},c.name),h('p',{className:'post-item-sub'},`${c.locality}, ${c.city} • ${c.reason}`)),h('div',{className:'post-item-right'},h('button',{className:'btn-auth-register',onClick:()=>decideCommunity(c.id,'approve')},'Approve'),h('button',{className:'btn-auth-signin',onClick:()=>decideCommunity(c.id,'reject')},'Reject')))),!communities.some(c=>c.status==='Pending')&&h('p',{className:'post-item-sub'},'No pending requests.')),
    h('section',{className:'dash-card',style:{marginTop:'24px'}},h('h2',{className:'dash-card-title'},'Civic Review Queue'),posts.filter(p=>nextIssueStatus[p.status]||p.permission_status==='Requested').map(p=>h('div',{className:'post-list-item',key:p.id},h('div',null,h('p',{className:'post-item-title'},p.title),h('p',{className:'post-item-sub'},`${p.type} • ${p.status}`)),p.type==='ISSUE'?h('button',{className:'btn-auth-register',onClick:()=>update(p.tracking_id,nextIssueStatus[p.status])},nextIssueStatus[p.status]):h('div',{className:'post-item-right'},h('button',{className:'btn-auth-register',onClick:()=>update(p.tracking_id,'Approved')},'Approve Permission'),h('button',{className:'btn-auth-signin',onClick:()=>update(p.tracking_id,'Rejected')},'Reject'))))),
    proofTarget&&h(ModalFrame,{title:'Add Resolution Proof',onClose:()=>{setProofTarget(null);setProof('')}},h('form',{onSubmit:e=>{e.preventDefault();update(proofTarget,'Resolved',proof)}},h(Field,{label:'Evidence URL or reference',name:'proof',value:proof,onChange:e=>setProof(e.target.value),required:true,placeholder:'Public evidence URL or work-order reference'}),h('button',{className:'btn-primary-raise',type:'submit'},'Mark Resolved')))
  );
}

function SecondaryServices() {
  const [notice,setNotice]=useState('');
  async function submitForm(e, url, label) {
    e.preventDefault();
    const form = e.currentTarget;
    try {
      const data=await apiRequest(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(new FormData(form)))});
      setNotice(`${label}: ${data.reference_id || data.receipt_id}`);
      form.reset();
    } catch(err) { setNotice(err.message); }
  }
  return h(React.Fragment,null,
    h('h1',{className:'greeting-title'},'Municipal Services'),
    h('p',{className:'greeting-sub'},'Prototype appointment and payment services.'),
    h(Notice,{message:notice,error:false}),
    h('div',{className:'dashboard-main-grid',style:{marginTop:'24px'}},
      h('section',{className:'dash-card'},h('h2',{className:'dash-card-title'},'Book an Appointment'),h('form',{onSubmit:e=>submitForm(e,'/api/appointments','Appointment created')},h(Field,{label:'Department',name:'department',value:undefined,onChange:()=>{},required:true}),h(Field,{label:'Date',name:'date',type:'date',value:undefined,onChange:()=>{},required:true}),h(Field,{label:'Time',name:'time',type:'time',value:undefined,onChange:()=>{},required:true}),h(Field,{label:'Purpose',name:'purpose',value:undefined,onChange:()=>{}}),h('button',{className:'btn-primary-raise',type:'submit'},'Book Appointment'))),
      h('section',{className:'dash-card'},h('h2',{className:'dash-card-title'},'Record a Service Payment'),h('form',{onSubmit:e=>submitForm(e,'/api/payments','Receipt created')},h(Field,{label:'Service',name:'service',value:undefined,onChange:()=>{},required:true}),h(Field,{label:'Reference number',name:'reference_no',value:undefined,onChange:()=>{},required:true}),h(Field,{label:'Amount',name:'amount',type:'number',value:undefined,onChange:()=>{},required:true}),h('button',{className:'btn-primary-raise',type:'submit'},'Create Receipt')))
    )
  );
}

function ProfileModal({ user, communities, onClose, onSwitchCommunity }) { const joined=(user.joined_communities||communities.filter(c=>(user.communities||[]).includes(c.id)));return h(ModalFrame,{title:'My Profile',onClose},h('h3',{className:'initiative-title'},user.name),h('p',{className:'post-item-sub'},`${user.email} • ${user.role}`),h('h3',{className:'dash-card-title',style:{marginTop:'22px'}},'My Communities'),joined.map(c=>h('div',{className:'post-list-item',key:c.id},h('div',null,h('p',{className:'post-item-title'},c.name),h('p',{className:'post-item-sub'},`${c.locality}, ${c.city} • ${c.status}`)),c.status==='Approved'&&h('button',{className:'btn-auth-register',disabled:c.id===user.community_id,onClick:()=>onSwitchCommunity(c.id)},c.id===user.community_id?'Current':'Switch')))); }
function SettingsModal({ user, onClose }) { return h(ModalFrame,{title:'Settings',onClose},h('p',null,'Account role and current community are controlled by your authenticated account.'),h('p',{className:'post-item-sub'},`Signed in as ${user.email}. Browser location access is not used.`)); }
function HelpModal({ onClose }) { return h(ModalFrame,{title:'Help / Support',onClose},h('p',null,'Use Civic Issues to raise or track a report, Community Hub for memberships and topic discussions, and Civic Initiatives to volunteer.'),h('p',{className:'post-item-sub'},'For urgent danger, contact the appropriate local emergency service; this prototype is not an emergency dispatch system.')); }

// Mount Root React App
const rootEl = document.getElementById('root');
if (rootEl) {
  if (ReactDOM.createRoot) {
    ReactDOM.createRoot(rootEl).render(h(App));
  } else {
    ReactDOM.render(h(App), rootEl);
  }
}
