const h = React.createElement;
const { useEffect, useState, useRef } = React;

// ==============================================================================
// Global Map Handlers
// ==============================================================================
window.escapeHtml = (str) => String(str || '').replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#039;");

window.isValidCoord = (lat, lng) => {
  if (lat === null || lat === undefined || typeof lat === 'boolean' || String(lat).trim() === '') return false;
  if (lng === null || lng === undefined || typeof lng === 'boolean' || String(lng).trim() === '') return false;
  const nLat = Number(lat);
  const nLng = Number(lng);
  return Number.isFinite(nLat) && Number.isFinite(nLng) && Math.abs(nLat) <= 90 && Math.abs(nLng) <= 180;
};

window.INDIA_BBOX = '68.1,6.5,97.4,35.7';

window.calcDistanceKm = (lat1, lng1, lat2, lng2) => {
  const toRad = (deg) => (deg * Math.PI) / 180;
  const r = 6371;
  const dLat = toRad(lat2 - lat1);
  const dLng = toRad(lng2 - lng1);
  const a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) * Math.sin(dLng / 2);
  return r * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
};

window.normalizeSearchText = (str) => String(str || '').toLowerCase().replace(/\s+/g, ' ').trim();

window.phoneticFold = (token) => String(token || '')
  .toLowerCase()
  .replace(/ph/g, 'f')
  .replace(/ee/g, 'i')
  .replace(/oo/g, 'u')
  .replace(/ck/g, 'k')
  .replace(/w/g, 'v')
  .replace(/([a-z])\1+/g, '$1');

window.levenshteinDistance = (a, b) => {
  const s = String(a || '');
  const t = String(b || '');
  if (s === t) return 0;
  if (!s.length) return t.length;
  if (!t.length) return s.length;
  const prev = new Array(t.length + 1);
  const curr = new Array(t.length + 1);
  for (let j = 0; j <= t.length; j++) prev[j] = j;
  for (let i = 1; i <= s.length; i++) {
    curr[0] = i;
    for (let j = 1; j <= t.length; j++) {
      const cost = s[i - 1] === t[j - 1] ? 0 : 1;
      curr[j] = Math.min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost);
    }
    for (let j = 0; j <= t.length; j++) prev[j] = curr[j];
  }
  return prev[t.length];
};

window.scoreLocationMatch = (query, displayName, primaryName, center, lat, lng) => {
  const qNorm = window.normalizeSearchText(query);
  const dNorm = window.normalizeSearchText(displayName);
  const pNorm = window.normalizeSearchText(primaryName);
  const qTokens = qNorm.split(/[^a-z0-9]+/).filter(t => t.length >= 2);
  const pTokens = pNorm.split(/[^a-z0-9]+/).filter(t => t.length >= 2);
  const dTokens = dNorm.split(/[^a-z0-9]+/).filter(t => t.length >= 2);

  let score = 0;
  if (qNorm && pNorm === qNorm) score += 12;
  else if (qNorm && pNorm.includes(qNorm)) score += 7;
  else if (qNorm && dNorm.includes(qNorm)) score += 4;

  const isFuzzyTokenMatch = (qt, candidate) => {
    if (!qt || !candidate || qt === candidate) return false;
    const minLen = Math.min(qt.length, candidate.length);
    if (minLen < 4) return false;
    const maxDist = minLen >= 7 ? 2 : 1;
    if (Math.abs(qt.length - candidate.length) > maxDist) return false;
    if (window.phoneticFold(qt) === window.phoneticFold(candidate)) return true;
    return window.levenshteinDistance(qt, candidate) <= maxDist;
  };

  for (const tok of qTokens) {
    if (pTokens.includes(tok)) {
      score += 3;
    } else if (dTokens.includes(tok)) {
      score += 2;
    } else if (pNorm.includes(tok)) {
      score += 2;
    } else if (dNorm.includes(tok)) {
      score += 1;
    } else if (pTokens.some(ct => isFuzzyTokenMatch(tok, ct))) {
      score += 1.5;
    } else if (dTokens.some(ct => isFuzzyTokenMatch(tok, ct))) {
      score += 1.0;
    }
  }

  if (center && window.isValidCoord(center.lat, center.lng) && window.isValidCoord(lat, lng)) {
    const distKm = window.calcDistanceKm(Number(center.lat), Number(center.lng), Number(lat), Number(lng));
    if (distKm <= 5) score += 2;
    else if (distKm <= 25) score += 1;
  }
  return score;
};

window.buildPhotonSearchUrl = (query, center) => {
  const q = encodeURIComponent(window.normalizeSearchText(query));
  let url = `https://photon.komoot.io/api/?q=${q}&limit=12&bbox=${window.INDIA_BBOX}`;
  if (center && window.isValidCoord(center.lat, center.lng)) {
    url += `&lat=${encodeURIComponent(Number(center.lat).toFixed(4))}&lon=${encodeURIComponent(Number(center.lng).toFixed(4))}`;
  }
  return url;
};

window.normalizePhotonResults = (geojson, query, center) => {
  if (!geojson || !Array.isArray(geojson.features)) return [];

  const parsed = [];
  for (const feat of geojson.features) {
    if (!feat || !feat.properties || !feat.geometry || !Array.isArray(feat.geometry.coordinates)) continue;
    const props = feat.properties;
    // Strict India-only filter (bbox corners can include neighboring countries).
    if (String(props.countrycode || '').toUpperCase() !== 'IN') continue;
    // GeoJSON coordinate order is [longitude, latitude].
    const rawLng = feat.geometry.coordinates[0];
    const rawLat = feat.geometry.coordinates[1];
    if (!window.isValidCoord(rawLat, rawLng)) continue;
    const lat = Number(Number(rawLat).toFixed(5));
    const lng = Number(Number(rawLng).toFixed(5));

    const locality = String(props.district || props.locality || props.street || '').trim();
    const city = String(props.city || props.county || props.state || '').trim();
    const labelParts = [];
    for (const rawPart of [props.name, props.street, props.district || props.locality, props.city || props.county, props.state, props.postcode]) {
      const part = String(rawPart || '').trim();
      if (!part) continue;
      if (!labelParts.some(existing => existing.toLowerCase() === part.toLowerCase())) {
        labelParts.push(part);
      }
    }
    const displayName = labelParts.join(', ');
    if (!displayName) continue;

    // Deduplicate nearby OSM duplicates with identical normalized name.
    const normName = String(props.name || labelParts[0] || '').trim().toLowerCase();
    const isDup = parsed.some(existing =>
      existing._normName === normName &&
      window.calcDistanceKm(existing.lat, existing.lng, lat, lng) < 0.15
    );
    if (isDup) continue;

    // Relevance score with lightweight typo/phonetic tolerance (never hides valid IN results).
    const score = window.scoreLocationMatch(query, displayName, normName, center, lat, lng);

    parsed.push({
      place_id: `photon-${props.osm_type || 'x'}-${props.osm_id || `${lat}_${lng}`}`,
      display_name: displayName,
      locality,
      city,
      lat,
      lng,
      provider: 'photon',
      _normName: normName,
      _score: score
    });
  }

  parsed.sort((a, b) => b._score - a._score);
  return parsed.slice(0, 8).map(({ _normName, _score, ...clean }) => clean);
};

window.buildExternalMapUrls = (item) => {
  const locText = [item && (item.public_location || item.location), item && item.locality, item && item.city].filter(Boolean).join(', ') || 'Community location';
  const label = (item && item.title) ? `${item.title} (${locText})` : locText;
  if (item && window.isValidCoord(item.lat, item.lng)) {
    const lat = Number(item.lat);
    const lng = Number(item.lng);
    return {
      google: `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(lat + ',' + lng)}`,
      apple: `https://maps.apple.com/?ll=${encodeURIComponent(lat + ',' + lng)}&q=${encodeURIComponent(label)}`
    };
  }
  return {
    google: `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(locText)}`,
    apple: `https://maps.apple.com/?q=${encodeURIComponent(locText)}`
  };
};

window.openIssueFromMap = (trackingId) => {
  window.location.hash = '#/issues';
  setTimeout(() => window.dispatchEvent(new CustomEvent('open-issue', { detail: trackingId })), 60);
};

window.createColoredPinIcon = (color) => {
  if (!window.L || !window.L.divIcon) return undefined;
  const safeColor = window.escapeHtml(color || '#ef4444');
  return window.L.divIcon({
    className: 'civic-map-pin',
    html: `<span style="display:block;width:16px;height:16px;border-radius:50%;background:${safeColor};border:2.5px solid #ffffff;box-shadow:0 2px 6px rgba(15,23,42,0.4);"></span>`,
    iconSize: [16, 16],
    iconAnchor: [8, 8],
    popupAnchor: [0, -8]
  });
};

window.generatePopupHtml = (item) => {
  const safeTitle = window.escapeHtml(item.title);
  const safeLoc = window.escapeHtml(item.location);
  const safeType = window.escapeHtml(item.type);
  const safeCat = window.escapeHtml(item.category || '');
  const safeComm = window.escapeHtml(item.community_name || '');
  const safeStatus = window.escapeHtml(item.status || '');
  const urls = window.buildExternalMapUrls(item);

  let metaLine = safeType;
  if (item.type === 'ISSUE') {
    const parts = [safeCat, safeComm, safeStatus, item.support_count != null ? `${item.support_count} affected` : ''].filter(Boolean);
    metaLine = parts.join(' • ');
  }

  let html = `<div style="font-family: inherit; font-size: 13.5px; min-width: 200px;">
    <strong style="font-size: 14.5px; display: block; margin-bottom: 4px;">${safeTitle}</strong>
    <p style="margin: 0 0 4px; color: #64748b;">${safeLoc}</p>
    <p style="margin: 0 0 10px; font-size: 12px; color: #475569;">${metaLine}</p>
  `;

  if (item.type === 'INITIATIVE') {
    if (item.user_joined) {
      html += `<button disabled style="background:#e5ece7; color:#1f2937; padding: 6px 12px; border: none; border-radius: 4px; font-weight: 600; width: 100%;">Joined</button>`;
    } else {
      html += `<button onclick="window.joinInitiativeFromMap(${item.db_id})" style="background:#10b981; color:white; padding: 6px 12px; border: none; border-radius: 4px; font-weight: 600; cursor: pointer; width: 100%;">Join Initiative</button>`;
    }
  } else if (item.type === 'ISSUE') {
    const safeTid = window.escapeHtml(item.tracking_id || item.id);
    html += `<button onclick="window.openIssueFromMap('${safeTid}')" style="background:#ef4444; color:white; padding: 6px 12px; border: none; border-radius: 4px; font-weight: 600; cursor: pointer; width: 100%; margin-bottom: 6px;">View Issue Details</button>`;
    html += `<div style="display:flex; gap:6px;">
      <a href="${window.escapeHtml(urls.google)}" target="_blank" rel="noopener noreferrer" style="flex:1; text-align:center; padding:5px 6px; border:1px solid #cbd5e1; border-radius:4px; color:#1e293b; text-decoration:none; font-size:11.5px; font-weight:600;">Google Maps</a>
      <a href="${window.escapeHtml(urls.apple)}" target="_blank" rel="noopener noreferrer" style="flex:1; text-align:center; padding:5px 6px; border:1px solid #cbd5e1; border-radius:4px; color:#1e293b; text-decoration:none; font-size:11.5px; font-weight:600;">Apple Maps</a>
    </div>`;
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
  payments: '#/services',
  about: '#/about'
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
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M17 16l4-4m0 0l-4-4m4 4H7m6 4v1a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3h4a3 3 0 013 3v1' })),
    menu: h('svg', { width: size, height: size, fill: 'none', viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 2, className },
      h('path', { strokeLinecap: 'round', strokeLinejoin: 'round', d: 'M4 6h16M4 12h16M4 18h16' }))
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
  const [showMobileDrawer, setShowMobileDrawer] = useState(false);
  const [showRaiseModal, setShowRaiseModal] = useState(false);
  const [raiseDefaultType, setRaiseDefaultType] = useState('ISSUE');
  const [showInitModal, setShowInitModal] = useState(false);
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
        h('img', {
          src: '/static/brand/civicconnect-logo-horizontal-dark.svg',
          alt: 'CivicConnect',
          className: 'brand-logo-img'
        }),
        h('span', { className: 'brand-tagline' }, 'Stronger Communities, Better Cities')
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
        h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/my-activity') ? 'active' : ''), onClick: () => go('my-activity') },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'impact', size: 18 })),
          'My Participation'
        ),

        // Services Section
        h('div', { className: 'sidebar-section-title' }, 'Services'),
        h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/services') ? 'active' : ''), onClick: () => go('services'), style: { justifyContent: 'space-between' } },
          h('span', { style: { display: 'inline-flex', alignItems: 'center', gap: '10px' } },
            h('span', { className: 'nav-icon' }, h(Icon, { name: 'clock', size: 18 })),
            'Municipal Services'
          ),
          h('span', { className: 'badge update', style: { fontSize: '10px', padding: '2px 6px' } }, 'Soon')
        ),
        h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/about') ? 'active' : ''), onClick: () => go('about') },
          h('span', { className: 'nav-icon' }, h(Icon, { name: 'help', size: 18 })),
          'About CivicConnect'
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
                background: '#0f766e',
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
        h('button', {
          type: 'button',
          className: 'mobile-menu-btn',
          'aria-label': 'Open navigation menu',
          onClick: () => setShowMobileDrawer(true)
        }, h(Icon, { name: 'menu', size: 18 })),
        h('img', {
          src: '/static/brand/civicconnect-logo-horizontal.svg',
          alt: 'CivicConnect',
          className: 'mobile-topbar-logo',
          onClick: () => go('dashboard')
        }),
        h('div', { 
          className: 'community-selector-btn', 
          onClick: () => go('community'),
          style: { cursor: 'pointer' },
          title: 'Click to open Community Hub'
        },
          h('div', { className: 'community-pin-icon' }, h(Icon, { name: 'pin', size: 14 })),
          h('div', { className: 'community-info', style: { display: 'flex', flexDirection: 'column', minWidth: 0 } },
            h('span', { className: 'community-name-label' }, currentCommunity ? currentCommunity.name : 'Public Discovery'),
            h('span', { className: 'community-sub-label' }, currentCommunity ? [currentCommunity.locality, currentCommunity.city].filter(Boolean).join(', ') : 'Click to join or create a community')
          )
        )
      ),
      h('div', { className: 'topbar-right', style: { display: 'flex', gap: '10px', alignItems: 'center' } },
        !user ? h('div', { style: { display: 'flex', gap: '8px' } },
          h('button', { type: 'button', className: 'btn-auth-signin', onClick: () => { setAuthDefaultRegister(false); setShowAuthModal(true); } }, 'Sign In'),
          h('button', { type: 'button', className: 'btn-auth-register', onClick: () => { setAuthDefaultRegister(true); setShowAuthModal(true); } }, 'Register')
        ) : h('div', { className: 'topbar-actions', style: { display: 'flex', gap: '8px', flexWrap: 'wrap', justifyContent: 'flex-end' } },
          h('button', {
            type: 'button',
            className: 'btn-primary-raise',
            style: { backgroundColor: '#dc2626', display: 'inline-flex', alignItems: 'center', gap: '4px' },
            onClick: () => requireAuth(() => { setRaiseDefaultType('ISSUE'); setShowRaiseModal(true); })
          },
            h(Icon, { name: 'plus', size: 14 }),
            'Raise Issue'
          ),
          h('button', {
            type: 'button',
            className: 'btn-primary-raise',
            style: { backgroundColor: '#2563eb', display: 'inline-flex', alignItems: 'center', gap: '4px' },
            onClick: () => requireAuth(() => { setRaiseDefaultType('PROPOSAL'); setShowRaiseModal(true); })
          },
            h(Icon, { name: 'initiatives', size: 14 }),
            'Suggest Idea'
          ),
          h('button', {
            type: 'button',
            className: 'btn-primary-raise',
            style: { backgroundColor: '#047857', display: 'inline-flex', alignItems: 'center', gap: '4px' },
            onClick: () => requireAuth(() => setShowInitModal(true))
          },
            h(Icon, { name: 'volunteer', size: 14 }),
            'Start Initiative'
          )
        )
      )
    );
  };

  const renderMobileDrawer = () => {
    if (!showMobileDrawer) return null;
    const navTo = (target) => { setShowMobileDrawer(false); go(target); };
    return h('div', { className: 'mobile-drawer-backdrop', onMouseDown: e => { if (e.target === e.currentTarget) setShowMobileDrawer(false); } },
      h('aside', { className: 'mobile-drawer', role: 'dialog', 'aria-label': 'Mobile navigation menu' },
        h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px', padding: '0 6px', gap: '8px' } },
          h('img', {
            src: '/static/brand/civicconnect-logo-horizontal-dark.svg',
            alt: 'CivicConnect',
            className: 'brand-logo-img mobile-drawer-logo'
          }),
          h('button', { type: 'button', className: 'btn-close-modal', style: { color: 'white' }, 'aria-label': 'Close menu', onClick: () => setShowMobileDrawer(false) }, '×')
        ),
        h('nav', { className: 'sidebar-nav' },
          h('button', { className: 'sidebar-nav-item ' + (route === '#/' ? 'active' : ''), onClick: () => navTo('dashboard') }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'dashboard', size: 18 })), 'Dashboard'),
          h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/community') ? 'active' : ''), onClick: () => navTo('community') }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'community', size: 18 })), 'Community Hub'),
          h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/issues') ? 'active' : ''), onClick: () => navTo('issues') }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'issues', size: 18 })), 'Civic Issues'),
          h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/initiatives') ? 'active' : ''), onClick: () => navTo('initiatives') }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'initiatives', size: 18 })), 'Civic Initiatives'),
          h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/activity-map') ? 'active' : ''), onClick: () => navTo('activity-map') }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'map', size: 18 })), 'Activity Map'),
          h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/my-activity') ? 'active' : ''), onClick: () => navTo('my-activity') }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'impact', size: 18 })), 'My Participation'),
          h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/services') ? 'active' : ''), onClick: () => navTo('services') }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'clock', size: 18 })), 'Municipal Services (Soon)'),
          h('button', { className: 'sidebar-nav-item ' + (route.startsWith('#/about') ? 'active' : ''), onClick: () => navTo('about') }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'help', size: 18 })), 'About CivicConnect')
        ),
        h('div', { style: { marginTop: 'auto', borderTop: '1px solid rgba(255,255,255,0.12)', paddingTop: '12px', display: 'flex', flexDirection: 'column', gap: '6px' } },
          user ? h(React.Fragment, null,
            h('div', { style: { padding: '4px 10px', fontSize: '12.5px', opacity: 0.9 } }, `${user.name} (${user.role})`),
            h('button', { className: 'sidebar-nav-item', onClick: () => { setShowMobileDrawer(false); setShowProfileModal(true); } }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'user', size: 16 })), 'My Profile'),
            h('button', { className: 'sidebar-nav-item', onClick: () => { setShowMobileDrawer(false); setShowSettingsModal(true); } }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'settings', size: 16 })), 'Settings'),
            h('button', { className: 'sidebar-nav-item', onClick: () => { setShowMobileDrawer(false); setShowHelpModal(true); } }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'help', size: 16 })), 'Help & Support'),
            h('button', { className: 'sidebar-nav-item', style: { color: '#fca5a5' }, onClick: () => { setShowMobileDrawer(false); logout(); } }, h('span', { className: 'nav-icon' }, h(Icon, { name: 'logout', size: 16 })), 'Sign Out')
          ) : h(React.Fragment, null,
            h('button', { className: 'btn-auth-signin', onClick: () => { setShowMobileDrawer(false); setAuthDefaultRegister(false); setShowAuthModal(true); } }, 'Sign In'),
            h('button', { className: 'btn-auth-register', onClick: () => { setShowMobileDrawer(false); setAuthDefaultRegister(true); setShowAuthModal(true); } }, 'Create Account')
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
      h('button', { className: 'mobile-nav-item ' + (route.startsWith('#/my-activity') ? 'active' : ''), onClick: () => go('my-activity') },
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
        h('button', {
          type: 'button',
          className: 'mobile-context-line',
          onClick: () => go('community'),
          title: 'Open Community Hub'
        },
          h(Icon, { name: 'pin', size: 13 }),
          h('span', null, currentCommunity ? currentCommunity.name : 'Public Discovery')
        ),
        route.startsWith('#/community') ? h(CommunityHub, { user, currentCommunity, onSwitchCommunity: handleSwitchCommunity, requireAuth, onOpenRaise: (type) => requireAuth(() => { setRaiseDefaultType(type || 'ISSUE'); setShowRaiseModal(true); }) }) :
        route.startsWith('#/issues') ? h(IssuesPage, { user, currentCommunity, requireAuth, onOpenRaise: (type) => requireAuth(() => { setRaiseDefaultType(type || 'ISSUE'); setShowRaiseModal(true); }) }) :
        route.startsWith('#/initiatives') ? h(InitiativesPage, { user, currentCommunity, requireAuth, onOpenStartInitiative: () => requireAuth(() => setShowInitModal(true)) }) :
        route.startsWith('#/activity-map') ? h(ActivityMapPage, { user, requireAuth, onOpenRaise: (type) => requireAuth(() => { setRaiseDefaultType(type || 'ISSUE'); setShowRaiseModal(true); }) }) :
        route.startsWith('#/my-activity') ? h(MyParticipationPage, { user, onOpenAuth: (reg) => { setAuthDefaultRegister(Boolean(reg)); setShowAuthModal(true); } }) :
        route.startsWith('#/services') ? h(SecondaryServices, { user }) :
        route.startsWith('#/about') ? h(AboutPage) :
        h(Dashboard, { 
          user, 
          currentCommunity, 
          onSwitchCommunity: handleSwitchCommunity,
          requireAuth, 
          onOpenRaise: (type) => requireAuth(() => { setRaiseDefaultType(type || 'ISSUE'); setShowRaiseModal(true); }) 
        })
      ),
      renderMobileBar(),
      renderMobileDrawer()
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
    showInitModal && h(StartInitiativeModal, {
      user,
      communities,
      onClose: () => setShowInitModal(false),
      onSuccess: () => {
        setShowInitModal(false);
        window.dispatchEvent(new Event('refresh-initiatives'));
        window.dispatchEvent(new Event('refresh-all-data'));
      }
    }),
    showAuthModal && h(AuthModal, { 
      defaultRegister: authDefaultRegister, 
      onClose: () => setShowAuthModal(false), 
      onAuthSuccess: (u, isNewRegistration) => {
        setUser(u);
        setShowAuthModal(false);
        if (isNewRegistration) go('dashboard');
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
  const [stats, setStats] = useState({ active_issues: 0, active_initiatives: 0, pending_permissions: 0 });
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
      setStats({ active_issues: 0, active_initiatives: 0, pending_permissions: 0 });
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
    ['initiatives', 'blue', stats.active_initiatives, 'Active Initiatives', 'Society-wide & ongoing'],
    ['permission', 'amber', stats.pending_permissions, 'Open Submissions', 'Issues & proposals']
  ];

  const hasNoCommunity = user && (!user.communities || user.communities.length === 0);

  return h(React.Fragment, null,
    h('section', { className: 'greeting-section' },
      h('h1', { className: 'greeting-title' }, user ? `Hello, ${user.name.split(' ')[0]}!` : 'Welcome to CivicConnect'),
      h('p', { className: 'greeting-sub' }, "Let's build a cleaner, greener and better community together.")
    ),
    hasNoCommunity && h('section', { className: 'dash-card', style: { marginBottom: '20px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '16px', flexWrap: 'wrap' } },
      h('div', null,
        h('h2', { className: 'dash-card-title', style: { marginBottom: '4px' } }, 'Explore, Post Issues & Join a Community Anytime'),
        h('p', { className: 'post-item-sub', style: { margin: 0 } }, 'You can raise a general public issue or volunteer for society-wide initiatives right away. Join or create a local community whenever you like.')
      ),
      h('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap' } },
        h('button', { type: 'button', className: 'btn-auth-register', onClick: () => go('community') }, 'Browse Communities')
      )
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
        initiatives.length ? initiatives.map(init => h('article', { className: 'initiative-card', key: init.id },
          init.image_url ? h('img', { className: 'initiative-img', src: init.image_url, alt: '' }) : null,
          h('div', { className: 'initiative-card-body' },
            h('div', null,
              h('h3', { className: 'initiative-title' }, init.title),
              h('div', { className: 'initiative-loc' }, init.location),
              h('div', { className: 'initiative-time' }, init.date_time)
            ),
            h('button', { className: 'btn-join-initiative', onClick: () => go('initiatives') }, 'View Initiative')
          )
        )) : h('p', { className: 'post-item-sub' }, 'No active initiatives yet. Use Start Initiative above to organize one.')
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
      const res = await fetch('/api/map-items?scope=all');
      if (!res.ok) return;
      const allItems = await res.json();
      if (cancelled || !mapElementRef.current) return;
      const items = communityId ? allItems.filter(item => !item.community_id || item.community_id === communityId) : allItems;
      if (mapRef.current) mapRef.current.remove();
      const validItems = items.filter(item => window.isValidCoord(item.lat, item.lng));
      const seenIds = new Set();
      const uniqueItems = validItems.filter(item => { if (seenIds.has(item.id)) return false; seenIds.add(item.id); return true; });
      const center = uniqueItems.length ? [Number(uniqueItems[0].lat), Number(uniqueItems[0].lng)] : [28.5355, 77.3910];
      const map = window.L.map(mapElementRef.current, { zoomControl: true, attributionControl: true }).setView(center, 12);
      mapRef.current = map;
      window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '&copy; OpenStreetMap contributors', maxZoom: 19
      }).addTo(map);
      uniqueItems.slice(0, 30).forEach(item => {
        const icon = window.createColoredPinIcon(item.pin_color);
        const markerOpts = icon ? { icon, title: item.title || 'Map item' } : { title: item.title || 'Map item' };
        window.L.marker([Number(item.lat), Number(item.lng)], markerOpts).addTo(map).bindPopup(window.generatePopupHtml(item));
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
      onAuthSuccess(data.user, registering);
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

function LocationPickerMap({ value, onChange, label = 'Location (optional map pin)', required = false }) {
  const [googleEnabled, setGoogleEnabled] = useState(false);
  const [gpsStatus, setGpsStatus] = useState({ loading: false, message: '', error: false });
  const [suggestions, setSuggestions] = useState([]);
  const [acState, setAcState] = useState({ loading: false, empty: false, error: '', open: false, activeIdx: -1, provider: '' });
  const debounceRef = useRef(null);
  const abortRef = useRef(null);
  const searchSeqRef = useRef(0);
  const mapElRef = useRef(null);
  const mapRef = useRef(null);
  const markerRef = useRef(null);

  useEffect(() => {
    let mounted = true;
    fetch('/api/config/maps')
      .then(r => r.ok ? r.json() : { google_places_enabled: false })
      .then(cfg => { if (mounted) setGoogleEnabled(Boolean(cfg && cfg.google_places_enabled)); })
      .catch(() => {});
    return () => {
      mounted = false;
      if (debounceRef.current) clearTimeout(debounceRef.current);
      if (abortRef.current) abortRef.current.abort();
    };
  }, []);

  useEffect(() => {
    if (!window.L || !mapElRef.current || mapRef.current) return;
    const hasInit = window.isValidCoord(value.lat, value.lng);
    const center = hasInit ? [Number(value.lat), Number(value.lng)] : [28.6139, 77.2090];
    const map = window.L.map(mapElRef.current).setView(center, hasInit ? 15 : 5);
    mapRef.current = map;
    window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors', maxZoom: 19
    }).addTo(map);
    map.on('click', (ev) => {
      const lat = Number(ev.latlng.lat.toFixed(5));
      const lng = Number(ev.latlng.lng.toFixed(5));
      onChange(prev => Object.assign({}, prev, {
        lat,
        lng,
        locationSource: 'map',
        locationLabel: prev.locationLabel || `Pinned location (${lat.toFixed(3)}, ${lng.toFixed(3)})`
      }));
    });
    setTimeout(() => map.invalidateSize(), 60);
    return () => {
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
        markerRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !window.L) return;
    if (window.isValidCoord(value.lat, value.lng)) {
      const pos = [Number(value.lat), Number(value.lng)];
      if (!markerRef.current) {
        const m = window.L.marker(pos, { draggable: true }).addTo(map);
        m.on('dragend', () => {
          const p = m.getLatLng();
          onChange(prev => Object.assign({}, prev, {
            lat: Number(p.lat.toFixed(5)),
            lng: Number(p.lng.toFixed(5)),
            locationSource: 'map'
          }));
        });
        markerRef.current = m;
      } else {
        markerRef.current.setLatLng(pos);
      }
      map.setView(pos, Math.max(map.getZoom(), 14));
    } else if (markerRef.current) {
      map.removeLayer(markerRef.current);
      markerRef.current = null;
    }
  }, [value.lat, value.lng]);

  const handleInput = (e) => {
    const val = e.target.value;
    onChange(prev => Object.assign({}, prev, { locationLabel: val, lat: null, lng: null, locationSource: 'manual' }));
    setGpsStatus({ loading: false, message: '', error: false });
    if (debounceRef.current) clearTimeout(debounceRef.current);
    if (abortRef.current) { abortRef.current.abort(); abortRef.current = null; }
    const reqSeq = ++searchSeqRef.current;
    const trimmed = val.replace(/\s+/g, ' ').trim();
    if (trimmed.length < 3) {
      setSuggestions([]);
      setAcState({ loading: false, empty: false, error: '', open: false, activeIdx: -1, provider: '' });
      return;
    }
    setAcState(s => Object.assign({}, s, { loading: true, empty: false, error: '', open: true }));
    debounceRef.current = setTimeout(async () => {
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        let rows = [];
        let provider = 'photon';
        if (googleEnabled) {
          try {
            const gRes = await fetch(`/api/places/autocomplete?q=${encodeURIComponent(trimmed)}`, { signal: controller.signal });
            if (gRes.ok) {
              const gData = await gRes.json();
              if (gData && Array.isArray(gData.suggestions) && gData.suggestions.length) {
                rows = gData.suggestions;
                provider = 'google';
              }
            }
          } catch (gErr) {
            if (gErr && gErr.name === 'AbortError') throw gErr;
          }
        }
        if (!rows.length) {
          const mapCenter = mapRef.current && mapRef.current.getCenter ? mapRef.current.getCenter() : null;
          try {
            const pUrl = window.buildPhotonSearchUrl(trimmed, mapCenter);
            const pRes = await fetch(pUrl, { signal: controller.signal });
            if (pRes.ok) {
              const pData = await pRes.json();
              rows = window.normalizePhotonResults(pData, trimmed, mapCenter);
              provider = 'photon';
            }
          } catch (pErr) {
            if (pErr && pErr.name === 'AbortError') throw pErr;
          }
        }
        if (!rows.length) {
          const nRes = await fetch(`https://nominatim.openstreetmap.org/search?format=jsonv2&addressdetails=1&countrycodes=in&limit=8&q=${encodeURIComponent(trimmed)}`, { signal: controller.signal });
          if (!nRes.ok) throw new Error('Location lookup unavailable');
          rows = (await nRes.json()) || [];
          provider = 'nominatim';
        }
        if (reqSeq !== searchSeqRef.current) return;
        setSuggestions(rows);
        setAcState({ loading: false, empty: !rows.length, error: '', open: true, activeIdx: -1, provider });
      } catch (err) {
        if (err && err.name === 'AbortError') return;
        if (reqSeq !== searchSeqRef.current) return;
        setSuggestions([]);
        setAcState({ loading: false, empty: false, error: 'Search unavailable — click the map or type a location manually.', open: true, activeIdx: -1, provider: '' });
      }
    }, 350);
  };

  const selectSuggestion = async (item) => {
    setSuggestions([]);
    setAcState({ loading: false, empty: false, error: '', open: false, activeIdx: -1, provider: '' });
    if (item.provider === 'google' && item.place_id) {
      try {
        const res = await fetch(`/api/places/details?place_id=${encodeURIComponent(item.place_id)}`);
        if (!res.ok) throw new Error('Could not load place details');
        const det = await res.json();
        const hasCoords = window.isValidCoord(det.lat, det.lng);
        onChange(prev => Object.assign({}, prev, {
          locationLabel: det.display_name || item.display_name,
          locality: det.locality || prev.locality || '',
          city: det.city || prev.city || '',
          lat: hasCoords ? Number(det.lat) : null,
          lng: hasCoords ? Number(det.lng) : null,
          locationSource: hasCoords ? 'google' : 'manual'
        }));
      } catch (e) {
        onChange(prev => Object.assign({}, prev, { locationLabel: item.display_name, lat: null, lng: null, locationSource: 'manual' }));
      }
      return;
    }
    if (item.provider === 'photon') {
      const hasCoords = window.isValidCoord(item.lat, item.lng);
      onChange(prev => Object.assign({}, prev, {
        locationLabel: item.display_name || prev.locationLabel,
        locality: item.locality || prev.locality || '',
        city: item.city || prev.city || '',
        lat: hasCoords ? Number(item.lat) : null,
        lng: hasCoords ? Number(item.lng) : null,
        locationSource: hasCoords ? 'photon' : 'manual'
      }));
      return;
    }
    const addr = item.address || {};
    const lat = Number(item.lat);
    const lng = Number(item.lon);
    const shortName = item.display_name ? item.display_name.split(',').slice(0, 3).join(',').trim() : '';
    const hasCoords = window.isValidCoord(lat, lng);
    onChange(prev => Object.assign({}, prev, {
      locationLabel: shortName || prev.locationLabel,
      locality: addr.suburb || addr.neighbourhood || addr.road || addr.town || prev.locality || '',
      city: addr.city || addr.state_district || addr.county || addr.state || prev.city || '',
      lat: hasCoords ? Number(lat.toFixed(5)) : null,
      lng: hasCoords ? Number(lng.toFixed(5)) : null,
      locationSource: hasCoords ? 'autocomplete' : 'manual'
    }));
  };

  const handleKeyDown = (e) => {
    if (!acState.open || !suggestions.length) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setAcState(s => Object.assign({}, s, { activeIdx: (s.activeIdx + 1) % suggestions.length }));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setAcState(s => Object.assign({}, s, { activeIdx: s.activeIdx <= 0 ? suggestions.length - 1 : s.activeIdx - 1 }));
    } else if (e.key === 'Enter' && acState.activeIdx >= 0) {
      e.preventDefault();
      selectSuggestion(suggestions[acState.activeIdx]);
    } else if (e.key === 'Escape') {
      setAcState(s => Object.assign({}, s, { open: false, activeIdx: -1 }));
    }
  };

  const useGps = () => {
    if (!navigator.geolocation) {
      setGpsStatus({ loading: false, message: 'Geolocation is not supported in this browser.', error: true });
      return;
    }
    setGpsStatus({ loading: true, message: 'Requesting your current location...', error: false });
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const lat = Number(pos.coords.latitude.toFixed(5));
        const lng = Number(pos.coords.longitude.toFixed(5));
        if (!window.isValidCoord(lat, lng)) {
          setGpsStatus({ loading: false, message: 'Invalid coordinates returned.', error: true });
          return;
        }
        onChange(prev => Object.assign({}, prev, {
          locationLabel: prev.locationLabel || `Near ${lat.toFixed(3)}, ${lng.toFixed(3)}`,
          lat,
          lng,
          locationSource: 'gps'
        }));
        setGpsStatus({ loading: false, message: 'Pin placed at your current location. Drag to refine if needed.', error: false });
      },
      (err) => {
        const msg = err.code === 1
          ? 'Location permission denied. Search or click the map instead.'
          : err.code === 3
          ? 'Location request timed out. Search or click the map instead.'
          : 'Current location unavailable. Search or click the map instead.';
        setGpsStatus({ loading: false, message: msg, error: true });
      },
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
    );
  };

  const clearPin = () => {
    onChange(prev => Object.assign({}, prev, { lat: null, lng: null, locationSource: 'manual' }));
    setGpsStatus({ loading: false, message: '', error: false });
  };

  const hasCoords = window.isValidCoord(value.lat, value.lng);
  return h('div', { style: { marginBottom: '12px' } },
    h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', marginBottom: '6px', flexWrap: 'wrap' } },
      h('span', { className: 'form-label', style: { margin: 0 } }, label),
      h('div', { style: { display: 'flex', gap: '6px', flexWrap: 'wrap' } },
        h('button', { type: 'button', className: 'btn-auth-signin', style: { padding: '4px 10px', fontSize: '12px' }, disabled: gpsStatus.loading, onClick: useGps }, gpsStatus.loading ? 'Locating...' : 'Use Current Location'),
        hasCoords && h('button', { type: 'button', className: 'btn-auth-signin', style: { padding: '4px 10px', fontSize: '12px' }, onClick: clearPin }, 'Clear Pin')
      )
    ),
    gpsStatus.message && h(Notice, { message: gpsStatus.message, error: gpsStatus.error }),
    h('div', { className: 'location-autocomplete-wrap' },
      h('input', {
        type: 'text',
        className: 'form-input',
        value: value.locationLabel || '',
        onChange: handleInput,
        onKeyDown: handleKeyDown,
        required,
        autoComplete: 'off',
        'aria-label': label,
        placeholder: googleEnabled ? 'Search landmark, school, park or address in India...' : 'Search landmark or area in India (or click the map)...'
      }),
      acState.open && h('ul', { className: 'location-suggestions-list', role: 'listbox' },
        acState.loading && h('li', { className: 'location-suggestion-item' }, 'Searching Indian locations...'),
        !acState.loading && acState.error && h('li', { className: 'location-suggestion-item', style: { color: '#b91c1c' } }, acState.error),
        !acState.loading && acState.empty && h('li', { className: 'location-suggestion-item' }, 'No results found — click the map to drop a pin or keep typing manually.'),
        suggestions.map((s, idx) => h('li', { key: s.place_id || idx },
          h('button', {
            type: 'button',
            role: 'option',
            'aria-selected': idx === acState.activeIdx,
            className: 'location-suggestion-item' + (idx === acState.activeIdx ? ' active' : ''),
            onClick: () => selectSuggestion(s)
          }, s.display_name)
        ))
      )
    ),
    h('div', { ref: mapElRef, style: { width: '100%', height: '210px', borderRadius: '10px', border: '1px solid #e2e8f0', marginTop: '8px', zIndex: 1 }, 'aria-label': 'Click map to place or move location pin' }),
    (value.locationLabel || hasCoords) && h('div', { className: 'location-selected-pill', style: { marginTop: '8px' } },
      h(Icon, { name: 'pin', size: 13 }),
      h('span', null, hasCoords
        ? `Selected: ${value.locationLabel || 'Pinned location'} (${Number(value.lat).toFixed(4)}, ${Number(value.lng).toFixed(4)})`
        : `Manual location: ${value.locationLabel} (no map pin attached)`)
    ),
    h('p', { className: 'post-item-sub', style: { marginTop: '4px', marginBottom: 0 } }, 'Click or drag the pin to refine. Typing clears any previously attached pin.')
  );
}

function RaiseModal({ user, communities, currentCommunity, initialType, onClose, onSuccess }) {
  const isProposal = initialType === 'PROPOSAL';
  const joinedCommunities = (communities || []).filter(c => user && user.communities && user.communities.includes(c.id) && c.status === 'Active');
  const [form, setForm] = useState({
    type: isProposal ? 'PROPOSAL' : 'ISSUE',
    community_id: currentCommunity && joinedCommunities.some(c => c.id === currentCommunity.id) ? String(currentCommunity.id) : '',
    title: '',
    description: '',
    category: 'General',
    exact_location: ''
  });
  const [loc, setLoc] = useState({ locationLabel: '', locality: '', city: '', lat: null, lng: null, locationSource: 'manual' });
  const [selectedImages, setSelectedImages] = useState([]);
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState('');
  const selectedImagesRef = useRef([]);
  selectedImagesRef.current = selectedImages;
  useEffect(() => () => {
    selectedImagesRef.current.forEach(item => { try { URL.revokeObjectURL(item.previewUrl); } catch (_) {} });
  }, []);
  const change = e => setForm(Object.assign({}, form, { [e.target.name]: e.target.value }));

  const MAX_ISSUE_IMAGES = 3;
  const MAX_ISSUE_IMAGE_BYTES = 5 * 1024 * 1024;
  const ALLOWED_IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp'];

  function handleImageSelect(e) {
    setNotice('');
    const files = Array.from(e.target.files || []);
    e.target.value = '';
    if (!files.length) return;
    const remaining = MAX_ISSUE_IMAGES - selectedImages.length;
    if (remaining <= 0) {
      setNotice(`You can attach up to ${MAX_ISSUE_IMAGES} photos per issue.`);
      return;
    }
    const next = [];
    for (const file of files) {
      if (next.length >= remaining) {
        setNotice(`Only the first ${remaining} photo(s) were added (max ${MAX_ISSUE_IMAGES} per issue).`);
        break;
      }
      if (!ALLOWED_IMAGE_TYPES.includes(file.type)) {
        setNotice(`"${file.name}" is not a supported image format. Please choose JPEG, PNG, or WebP.`);
        continue;
      }
      if (file.size > MAX_ISSUE_IMAGE_BYTES) {
        setNotice(`"${file.name}" exceeds the 5 MB size limit.`);
        continue;
      }
      next.push({ id: `${Date.now()}-${Math.random().toString(36).slice(2)}`, file, previewUrl: URL.createObjectURL(file) });
    }
    if (next.length) setSelectedImages(prev => prev.concat(next));
  }

  function removeImage(id) {
    setSelectedImages(prev => {
      const target = prev.find(item => item.id === id);
      if (target) { try { URL.revokeObjectURL(target.previewUrl); } catch (_) {} }
      return prev.filter(item => item.id !== id);
    });
  }

  async function submit(e) {
    e.preventDefault(); setNotice('');
    if (submitting) return;
    try {
      const publicLocation = String(loc.locationLabel || '').trim();
      if (!publicLocation) throw new Error('Please search, pin on the map, or enter a location.');
      const hasCoords = window.isValidCoord(loc.lat, loc.lng);
      setSubmitting(true);
      if (!isProposal && selectedImages.length > 0) {
        const fd = new FormData();
        fd.append('type', 'ISSUE');
        if (form.community_id) fd.append('community_id', String(Number(form.community_id)));
        fd.append('title', form.title);
        fd.append('description', form.description);
        fd.append('category', form.category);
        fd.append('public_location', publicLocation);
        fd.append('locality', loc.locality || '');
        fd.append('city', loc.city || '');
        fd.append('exact_location', form.exact_location || '');
        if (hasCoords) {
          fd.append('lat', String(Number(loc.lat)));
          fd.append('lng', String(Number(loc.lng)));
        }
        selectedImages.forEach(item => fd.append('images', item.file));
        const headers = typeof window.csrfHeaders === 'function' ? window.csrfHeaders() : {};
        const res = await fetch('/api/posts', { method: 'POST', headers, body: fd });
        let data = {};
        try { data = await res.json(); } catch (_) {}
        if (!res.ok) throw new Error(data.error || 'Could not publish issue with images.');
      } else {
        await apiRequest('/api/posts', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            type: isProposal ? 'PROPOSAL' : 'ISSUE',
            community_id: form.community_id ? Number(form.community_id) : null,
            title: form.title,
            description: form.description,
            category: form.category,
            public_location: publicLocation,
            locality: loc.locality || '',
            city: loc.city || '',
            exact_location: isProposal ? '' : form.exact_location,
            lat: hasCoords ? Number(loc.lat) : null,
            lng: hasCoords ? Number(loc.lng) : null
          })
        });
      }
      onSuccess();
    } catch (err) {
      setNotice(err.message);
    } finally {
      setSubmitting(false);
    }
  }
  return h(ModalFrame, { title: isProposal ? 'Suggest an Idea' : 'Raise Civic Issue', onClose },
    h('form', { onSubmit: submit },
      h(Field, { label: 'Audience / Community', name: 'community_id', type: 'select', value: form.community_id, onChange: change },
        h('option', { value: '' }, 'General Public (No Community Required)'),
        joinedCommunities.map(c => h('option', { key: c.id, value: String(c.id) }, c.name))
      ),
      h(Field, { label: 'Title', name: 'title', value: form.title, onChange: change, required: true }),
      h(Field, { label: 'Description', name: 'description', type: 'textarea', value: form.description, onChange: change, required: true }),
      h(Field, { label: 'Category', name: 'category', type: 'select', value: form.category, onChange: change }, ['General','Roads','Water','Sanitation','Electricity','Environment','Parks'].map(v => h('option', { key: v }, v))),
      h(LocationPickerMap, { value: loc, onChange: setLoc, label: 'Location (search, pin on map, or enter manually)', required: true }),
      !isProposal && h(Field, { label: 'Private landmark note (optional, visible only to you)', name: 'exact_location', value: form.exact_location, onChange: change }),
      !isProposal && h('div', { className: 'form-group issue-upload-group' },
        h('label', { className: 'form-label', htmlFor: 'issue-images-input' }, 'Photos (optional)'),
        h('input', {
          id: 'issue-images-input',
          type: 'file',
          accept: 'image/jpeg,image/png,image/webp',
          multiple: true,
          disabled: selectedImages.length >= MAX_ISSUE_IMAGES || submitting,
          onChange: handleImageSelect,
          className: 'form-input issue-upload-input'
        }),
        h('p', { className: 'post-item-sub', style: { marginTop: '4px', marginBottom: 0 } }, `Up to ${MAX_ISSUE_IMAGES} images (JPEG, PNG, or WebP, max 5 MB each).`),
        selectedImages.length > 0 && h('div', { className: 'issue-upload-preview-grid' },
          selectedImages.map((item, idx) => h('div', { key: item.id, className: 'issue-upload-thumb' },
            h('img', { src: item.previewUrl, alt: `Selected photo ${idx + 1}` }),
            h('button', {
              type: 'button',
              className: 'issue-upload-remove',
              'aria-label': `Remove photo ${idx + 1}`,
              disabled: submitting,
              onClick: () => removeImage(item.id)
            }, '×')
          ))
        )
      ),
      h(Notice, { message: notice, error: true }),
      h('button', { className: 'btn-primary-raise', type: 'submit', disabled: submitting },
        submitting ? (selectedImages.length > 0 ? 'Uploading...' : 'Submitting...') : (isProposal ? 'Submit Idea' : 'Publish Issue')
      )
    )
  );
}

function StartInitiativeModal({ user, communities, onClose, onSuccess }) {
  const activeCommunities = (communities || []).filter(c => c.status === 'Active');
  const [form, setForm] = useState({
    title: '',
    description: '',
    category: 'Environment',
    date_time: '',
    volunteers_needed: '15',
    community_id: ''
  });
  const [loc, setLoc] = useState({ locationLabel: '', locality: '', city: '', lat: null, lng: null, locationSource: 'manual' });
  const [notice, setNotice] = useState('');
  const change = e => setForm(Object.assign({}, form, { [e.target.name]: e.target.value }));

  async function submit(e) {
    e.preventDefault(); setNotice('');
    try {
      const locationStr = String(loc.locationLabel || '').trim();
      if (!locationStr) throw new Error('Please search, pin on the map, or enter a location.');
      const hasCoords = window.isValidCoord(loc.lat, loc.lng);
      await apiRequest('/api/initiatives', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: form.title,
          description: form.description,
          category: form.category,
          date_time: form.date_time,
          volunteers_needed: Number(form.volunteers_needed) || 10,
          community_id: form.community_id ? Number(form.community_id) : null,
          location: locationStr,
          locality: loc.locality || '',
          city: loc.city || '',
          lat: hasCoords ? Number(loc.lat) : null,
          lng: hasCoords ? Number(loc.lng) : null
        })
      });
      onSuccess();
    } catch (err) { setNotice(err.message); }
  }

  return h(ModalFrame, { title: 'Start a Society-Wide Initiative', onClose },
    h('form', { onSubmit: submit },
      h(Field, { label: 'Title', name: 'title', value: form.title, onChange: change, required: true, placeholder: 'e.g. Weekend Tree Plantation Drive' }),
      h(Field, { label: 'Description', name: 'description', type: 'textarea', value: form.description, onChange: change, required: true }),
      h(Field, { label: 'Category', name: 'category', type: 'select', value: form.category, onChange: change }, ['Environment','Sanitation','Roads','Water','Electricity','Parks','General'].map(v => h('option', { key: v }, v))),
      h(Field, { label: 'Community Association (optional)', name: 'community_id', type: 'select', value: form.community_id, onChange: change },
        h('option', { value: '' }, 'Independent Initiative (Society-Wide)'),
        activeCommunities.map(c => h('option', { key: c.id, value: String(c.id) }, c.name))
      ),
      h(LocationPickerMap, { value: loc, onChange: setLoc, label: 'Initiative Location (click map or search landmark)', required: true }),
      h(Field, { label: 'Date & Time', name: 'date_time', value: form.date_time, onChange: change, required: true, placeholder: 'e.g. Sun, 8:00 AM' }),
      h(Field, { label: 'Volunteers Needed', name: 'volunteers_needed', type: 'number', value: form.volunteers_needed, onChange: change, required: true }),
      h(Notice, { message: notice, error: true }),
      h('button', { className: 'btn-primary-raise', type: 'submit' }, 'Publish Initiative')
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
  const [requestForm, setRequestForm] = useState({ name: '', locality: '', city: '', description: '' });
  const [similarMatches, setSimilarMatches] = useState([]);
  const [checkedSimilar, setCheckedSimilar] = useState(false);
  const [notice, setNotice] = useState('');
  const [discussionFeedback, setDiscussionFeedback] = useState({});
  const joined = new Set((user && user.communities) || []);
  const activeCommId = currentCommunity ? currentCommunity.id : null;
  async function load() {
    try {
      const cs = await apiRequest('/api/communities');
      setCommunities(cs);
      const discComm = currentCommunity || cs[0];
      if (discComm) {
        setDiscussions(await apiRequest(`/api/communities/${discComm.id}/discussions`));
      } else {
        setDiscussions([]);
      }
    } catch (e) { setNotice(e.message); }
  }
  useEffect(() => { load(); }, [activeCommId, user && user.id]);
  async function join(id) { try { await apiRequest('/api/communities/join', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({community_id:id}) }); setNotice('Joined community! You can now post and participate inside it.'); setShowCreate(false); setSimilarMatches([]); setCheckedSimilar(false); window.dispatchEvent(new Event('refresh-all-data')); await load(); } catch(e) { setNotice(e.message); } }
  async function leave(id) { try { const r = await apiRequest(`/api/communities/${id}/leave`, { method: 'DELETE' }); setNotice(r.message || 'Left community.'); window.dispatchEvent(new Event('refresh-all-data')); await load(); } catch(e) { setNotice(e.message); } }
  async function deleteEmpty(id, name) {
    if (!window.confirm(`Archive empty community "${name}"? Its historical posts and initiatives will keep "${name} (Archived)" attribution.`)) return;
    try {
      const r = await apiRequest(`/api/communities/${id}`, { method: 'DELETE' });
      setNotice(r.message || 'Community archived.');
      window.dispatchEvent(new Event('refresh-all-data'));
      await load();
    } catch (e) { setNotice(e.message); }
  }
  async function createDiscussion(e) { e.preventDefault(); if (!activeCommId) return; try { await apiRequest(`/api/communities/${activeCommId}/discussions`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({topic,content}) }); setTopic(''); setContent(''); await load(); } catch(err) { setNotice(err.message); } }
  async function reply(id) { try { await apiRequest(`/api/discussions/${id}/replies`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({content:replyDrafts[id] || ''}) }); setReplyDrafts(Object.assign({}, replyDrafts, {[id]:''})); await load(); } catch(err) { setNotice(err.message); } }
  async function upvoteDiscussion(id) {
    setDiscussionFeedback({});
    try {
      await apiRequest(`/api/discussions/${id}/upvote`, { method:'POST' });
      setDiscussionFeedback({ [id]: { msg: 'Support recorded.', error: false } });
      await load();
    } catch(err) {
      setDiscussionFeedback({ [id]: { msg: err.message, error: true } });
    }
  }
  async function checkSimilarBeforeCreate(e) {
    e.preventDefault();
    setNotice('');
    try {
      const qs = new URLSearchParams({
        name: requestForm.name,
        locality: requestForm.locality,
        city: requestForm.city
      });
      const matches = await apiRequest(`/api/communities/similar?${qs.toString()}`);
      setSimilarMatches(matches || []);
      setCheckedSimilar(true);
      if (!matches || matches.length === 0) {
        await finalizeCreateCommunity();
      }
    } catch (err) {
      setNotice(err.message);
    }
  }
  async function finalizeCreateCommunity() {
    try {
      const result = await apiRequest('/api/communities', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(requestForm)
      });
      setNotice(result.message);
      setShowCreate(false);
      setRequestForm({ name: '', locality: '', city: '', description: '' });
      setSimilarMatches([]);
      setCheckedSimilar(false);
      window.dispatchEvent(new Event('refresh-all-data'));
      await load();
    } catch (err) {
      setNotice(err.message);
    }
  }
  const communityCard = (c, canJoin) => h('article',{className:'dash-card',key:c.id},
    h('h3',{className:'initiative-title'},c.name),
    h('p',{className:'initiative-loc'},`${c.locality}, ${c.city}`),
    h('span',{className:`badge ${c.is_scheduled_for_deletion ? 'update' : 'proposal'}`}, joined.has(c.id) ? 'Joined' : (c.is_scheduled_for_deletion ? 'Scheduled for Deletion (24h)' : 'Active')),
    c.is_scheduled_for_deletion && h('p',{className:'post-item-sub',style:{color:'#b45309',marginTop:'6px'}},`No members left. Scheduled for archival after 24 hours (${c.deletion_scheduled_at}) — rejoin to reactivate.`),
    h('p',{className:'post-item-sub'},`${c.member_count} members${c.creator_name ? ' • Created by ' + c.creator_name : ''}`),
    joined.has(c.id) ? h('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap' } },
      h('button',{className:'btn-join-initiative',disabled:c.id===activeCommId,onClick:()=>onSwitchCommunity(c.id)},c.id===activeCommId?'Current Community':'Switch Community'),
      h('button',{className:'btn-auth-signin',onClick:()=>leave(c.id)},'Leave')
    ) : canJoin ? h('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap' } },
      h('button',{className:'btn-join-initiative',onClick:()=>requireAuth(()=>join(c.id))}, c.is_scheduled_for_deletion ? 'Rejoin & Reactivate' : 'Join Community'),
      c.member_count === 0 && user && h('button',{className:'btn-auth-signin',style:{color:'#dc2626',borderColor:'#fca5a5'},onClick:()=>deleteEmpty(c.id, c.name)},'Archive After 24h')
    ) : null
  );
  return h(React.Fragment, null,
    h('section', { className:'greeting-section' }, h('h1',{className:'greeting-title'},'Community Hub'), h('p',{className:'greeting-sub'},'Discover local communities, join instantly, or create a new group — no approval required.')),
    h(Notice,{message:notice,error:/error|not|only|before|required/i.test(notice)}),
    h('section',{className:'dash-card'}, h('div',{className:'dash-card-header'},h('h2',{className:'dash-card-title'},'My Communities'), user && h('button',{className:'dash-card-link',onClick:()=>{setSimilarMatches([]);setCheckedSimilar(false);setShowCreate(true)}},'Create Community')),
      h('div',{className:'area-results-grid'}, communities.filter(c => joined.has(c.id)).map(c => communityCard(c, false))),
      user && !communities.some(c => joined.has(c.id)) && h('p',{className:'post-item-sub'},'You have not joined any communities yet. You can still post General Public issues or join any community below.'),
      !user && h('p',{className:'post-item-sub'},'Sign in to join or create a community.')
    ),
    h('section',{className:'dash-card',style:{marginTop:'24px'}}, h('div',{className:'dash-card-header'},h('h2',{className:'dash-card-title'},'Discover Communities')),
      communities.some(c => !joined.has(c.id))
        ? h('div',{className:'area-results-grid'}, communities.filter(c => !joined.has(c.id)).map(c => communityCard(c, true)))
        : h('p',{className:'post-item-sub'},'No other communities available yet. Be the first to create one!')
    ),
    h('section',{className:'dash-card',style:{marginTop:'24px'}}, h('div',{className:'dash-card-header'},h('h2',{className:'dash-card-title'},`Discussions${currentCommunity ? ' — ' + currentCommunity.name : ''}`)),
      user && activeCommId && joined.has(activeCommId) && h('form',{onSubmit:createDiscussion}, h(Field,{label:'Topic',name:'topic',value:topic,onChange:e=>setTopic(e.target.value),required:true}), h(Field,{label:'Discussion detail',name:'content',type:'textarea',value:content,onChange:e=>setContent(e.target.value),required:true}), h('button',{className:'btn-primary-raise',type:'submit'},'Start Topic')),
      discussions.length ? h('div',{className:'comments-container'}, discussions.map(d => h('article',{className:'comment-bubble',key:d.id},
        h('div',{className:'comment-author-row'},h('span',{className:'comment-author-name'},d.user_name),h('span',{className:'badge proposal'},'Resident'),h('span',{className:'update-time'},d.created_at)),
        h('h3',{className:'initiative-title'},d.topic),h('p',{className:'comment-body'},d.content),
        h('div',{style:{display:'flex',alignItems:'center',gap:'12px',margin:'6px 0',flexWrap:'wrap'}},
          h('span',{className:'post-item-sub',style:{margin:0}},`${d.upvotes} supports • ${d.reply_count} replies`),
          h('button',{type:'button',className:'btn-auth-signin',style:{padding:'4px 10px',fontSize:'12px',display:'inline-flex',alignItems:'center',gap:'4px'},onClick:()=>requireAuth(()=>upvoteDiscussion(d.id))},h(Icon,{name:'thumbsUp',size:13}),'Support')
        ),
        discussionFeedback[d.id] && h(Notice,{message:discussionFeedback[d.id].msg,error:discussionFeedback[d.id].error}),
        (d.replies||[]).map(r=>h('div',{className:'comment-bubble',key:r.id,style:{marginLeft:'20px'}},h('div',{className:'comment-author-row'},h('span',{className:'comment-author-name'},r.user_name),h('span',{className:'update-time'},r.created_at)),h('p',{className:'comment-body'},r.content))),
        user && activeCommId && joined.has(activeCommId) && h('div',{className:'comment-input-row'},h('input',{className:'form-input',placeholder:'Write a structured reply',value:replyDrafts[d.id]||'',onChange:e=>setReplyDrafts(Object.assign({},replyDrafts,{[d.id]:e.target.value}))}),h('button',{className:'btn-auth-register',onClick:()=>reply(d.id)},'Reply'))
      ))) : h('p',{className:'post-item-sub'},'No community discussions yet.')
    ),
    showCreate && h(ModalFrame,{title:'Create a New Community',onClose:()=>{setShowCreate(false);setSimilarMatches([]);setCheckedSimilar(false)}},
      h('form',{onSubmit:checkSimilarBeforeCreate},
        ['name','locality','city','description'].map(key=>h(Field,{key,label:key==='name'?'Community Name':key==='description'?'Description (optional)':key[0].toUpperCase()+key.slice(1),name:key,type:key==='description'?'textarea':'text',value:requestForm[key],required:['name','locality','city'].includes(key),onChange:e=>{setCheckedSimilar(false);setSimilarMatches([]);setRequestForm(Object.assign({},requestForm,{[key]:e.target.value}))}})),
        checkedSimilar && similarMatches.length > 0 && h('div',{className:'dash-card',style:{marginBottom:'14px',background:'#f8fafc',padding:'12px'}},
          h('p',{style:{fontWeight:600,fontSize:'13px',margin:'0 0 8px'}},'Similar existing communities found:'),
          similarMatches.map(m => h('div',{key:m.id,style:{display:'flex',justifyContent:'space-between',alignItems:'center',gap:'8px',padding:'6px 0',borderTop:'1px solid #e2e8f0',flexWrap:'wrap'}},
            h('div',null,
              h('div',{style:{fontWeight:600,fontSize:'13px'}},m.name),
              h('div',{className:'post-item-sub',style:{margin:0}},`${m.locality}, ${m.city} • ${m.member_count} members • ${(m.match_reasons||[]).join(', ')}`)
            ),
            joined.has(m.id)
              ? h('span',{className:'badge proposal'},'Joined')
              : h('button',{type:'button',className:'btn-auth-register',onClick:()=>join(m.id)},'Join Existing')
          )),
          h('button',{type:'button',className:'btn-primary-raise',style:{marginTop:'10px',width:'100%'},onClick:finalizeCreateCommunity},'Create New Community Anyway')
        ),
        !(checkedSimilar && similarMatches.length > 0) && h('button',{className:'btn-primary-raise',type:'submit'},'Create Community')
      )
    )
  );
}

function IssuesPage({ user, currentCommunity, requireAuth, onOpenRaise }) {
  const [posts,setPosts]=useState([]), [selected,setSelected]=useState(null);
  const [scope,setScope]=useState(user && user.communities && user.communities.length ? 'following' : 'all');
  const [scopeInitialized,setScopeInitialized]=useState(Boolean(user));
  useEffect(()=>{
    if (!scopeInitialized && user) {
      setScope(user.communities && user.communities.length ? 'following' : 'all');
      setScopeInitialized(true);
    }
  }, [user && user.id, user && user.communities && user.communities.length]);
  const [filter,setFilter]=useState('ALL');
  const [category,setCategory]=useState('ALL');
  const [searchQuery,setSearchQuery]=useState('');
  const [sortBy,setSortBy]=useState('newest');
  const [userCoords,setUserCoords]=useState(null);
  const [gpsMsg,setGpsMsg]=useState('');
  const [comment,setComment]=useState(''), [notice,setNotice]=useState(''), [modalNotice,setModalNotice]=useState(''), [lightboxUrl,setLightboxUrl]=useState('');

  useEffect(()=>{
    if(!lightboxUrl) return;
    const onKey = e => { if(e.key === 'Escape') setLightboxUrl(''); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  },[lightboxUrl]);

  async function load(overrides = {}){
    try{
      const activeScope = overrides.scope !== undefined ? overrides.scope : scope;
      const activeType = overrides.filter !== undefined ? overrides.filter : filter;
      const activeCat = overrides.category !== undefined ? overrides.category : category;
      const activeQ = overrides.searchQuery !== undefined ? overrides.searchQuery : searchQuery;
      const activeSort = overrides.sortBy !== undefined ? overrides.sortBy : sortBy;
      const activeCoords = overrides.userCoords !== undefined ? overrides.userCoords : userCoords;
      const params = new URLSearchParams();
      params.set('scope', activeScope);
      if (activeType !== 'ALL') params.set('type', activeType);
      if (activeCat !== 'ALL') params.set('category', activeCat);
      if (activeQ.trim()) params.set('query', activeQ.trim());
      if (activeSort) params.set('sort', activeSort);
      if (activeCoords && window.isValidCoord(activeCoords.lat, activeCoords.lng)) {
        params.set('lat', String(activeCoords.lat));
        params.set('lng', String(activeCoords.lng));
      }
      setPosts(await apiRequest(`/api/posts?${params.toString()}`));
    }catch(e){setNotice(e.message)}
  }
  useEffect(()=>{
    load();
    window.addEventListener('refresh-posts',load);
    const handleOpen = (e) => openPost(e.detail);
    window.addEventListener('open-issue', handleOpen);
    return()=>{
      window.removeEventListener('refresh-posts',load);
      window.removeEventListener('open-issue', handleOpen);
    }
  },[user && user.id, scope, filter, category, sortBy]);
  const sortClosest = () => {
    if (!navigator.geolocation) {
      setGpsMsg('Geolocation is not supported in this browser.');
      return;
    }
    setGpsMsg('Requesting location to sort closest issues...');
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const coords = { lat: Number(pos.coords.latitude.toFixed(4)), lng: Number(pos.coords.longitude.toFixed(4)) };
        setUserCoords(coords);
        setSortBy('closest');
        setGpsMsg('Sorted by distance from your current location.');
        load({ sortBy: 'closest', userCoords: coords });
      },
      () => setGpsMsg('Location permission denied or unavailable. Showing regular order.'),
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
    );
  };
  async function openPost(id){setModalNotice('');try{setSelected(await apiRequest(`/api/posts/${id}`))}catch(e){setNotice(e.message)}}
  async function support(id){setModalNotice('');try{await apiRequest(`/api/posts/${id}/support`,{method:'POST'});await load();if(selected)await openPost(id)}catch(e){setModalNotice(e.message)}}
  async function addComment(e){e.preventDefault();setModalNotice('');try{await apiRequest(`/api/posts/${selected.id}/comments`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({content:comment})});setComment('');await openPost(selected.tracking_id)}catch(err){setModalNotice(err.message)}}
  async function verify(choice){setModalNotice('');try{await apiRequest(`/api/posts/${selected.tracking_id}/verify`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({verification:choice})});await openPost(selected.tracking_id);await load()}catch(err){setModalNotice(err.message)}}
  return h(React.Fragment,null,h('section',{className:'greeting-section'},h('h1',{className:'greeting-title'},'Civic Issues & Improvements'),h('p',{className:'greeting-sub'},'Follow your communities, explore General Public reports, or discover issues across India.')),
    h('div',{className:'filter-chip-bar',style:{marginBottom:'8px'}},
      [['following','My Communities'],['public','General Public'],['all','Discover All']].map(([val,label])=>h('button',{key:val,className:`filter-chip ${scope===val?'active':''}`,onClick:()=>setScope(val)},label))
    ),
    h('div',{className:'filter-chip-bar'},['ALL','ISSUE','PROPOSAL'].map(v=>h('button',{key:v,className:`filter-chip ${filter===v?'active':''}`,onClick:()=>setFilter(v)},v==='ALL'?'All Types':v==='ISSUE'?'Civic Issues':'Improvements')),
      h('select',{className:'form-select',style:{width:'auto',minWidth:'130px'},'aria-label':'Filter by category',value:category,onChange:e=>setCategory(e.target.value)},['ALL','General','Roads','Water','Sanitation','Electricity','Environment','Parks'].map(v=>h('option',{key:v,value:v},v==='ALL'?'All Categories':v))),
      h('button',{className:'btn-auth-signin',type:'button',onClick:sortClosest},'Closest to Me')
    ),
    h('form',{className:'map-search-toolbar',style:{marginBottom:'14px'},onSubmit:e=>{e.preventDefault();load();}},
      h('div',{className:'map-search-input-wrap'},h('input',{className:'map-search-input',value:searchQuery,onChange:e=>setSearchQuery(e.target.value),placeholder:'Filter by city, locality, community or keyword'})),
      h('button',{className:'btn-search-area',type:'submit'},'Apply')
    ),
    gpsMsg && h(Notice,{message:gpsMsg,error:/denied|not supported/i.test(gpsMsg)}),
    h(Notice,{message:notice,error:true}),
    h('section',{className:'dash-card'},
      posts.length ? h('div',{className:'post-list'},posts.map(p=>h('article',{className:'post-list-item',key:p.id,onClick:()=>openPost(p.tracking_id)},
        p.images && p.images.length > 0 && h('div',{className:'issue-card-thumb-wrap'},
          h('img',{src:p.images[0].image_url,alt:`Photo for ${p.title}`,className:'issue-card-thumb',loading:'lazy'}),
          p.images.length > 1 && h('span',{className:'issue-card-thumb-count'},`+${p.images.length - 1}`)
        ),
        h('div',{className:'post-item-info'},h('div',{className:'post-item-title-row'},h('h3',{className:'post-item-title'},p.title),h('span',{className:`badge ${p.type.toLowerCase()}`},p.type)),h('p',{className:'post-item-sub'},`${p.community_name} • ${p.tracking_id} • ${p.public_location}${p.distance_km!=null?' • '+p.distance_km+' km away':''} • ${p.author_name}`)),h('div',{className:'post-item-right'},h('span',{className:'supporter-count-pill'},`${p.support_count} supports`),h('span',{className:'badge update'},p.status)))))
        : h('p',{className:'post-item-sub'},'No issues found for this filter.')
    ),
    selected&&h(ModalFrame,{title:`${selected.tracking_id} — ${selected.title}`,onClose:()=>{setSelected(null);setModalNotice('');setLightboxUrl('')}},h('p',null,selected.description),h('p',{className:'post-item-sub'},`${selected.community_name || 'General Public'} • ${selected.public_location} • ${selected.status} • ${selected.overdue_label}`),
      selected.images && selected.images.length > 0 && h('div',{className:'issue-detail-gallery'},
        selected.images.map((img,idx)=>h('button',{key:img.id||idx,type:'button',className:'issue-detail-gallery-btn',onClick:()=>setLightboxUrl(img.image_url),'aria-label':`Enlarge photo ${idx+1}`},
          h('img',{src:img.image_url,alt:`Issue photo ${idx+1}`,className:'issue-detail-gallery-img',loading:'lazy'})
        ))
      ),
      (()=>{const urls=window.buildExternalMapUrls(selected);return h('div',{className:'external-map-links'},
        h('a',{href:urls.google,target:'_blank',rel:'noopener noreferrer',className:'btn-external-map'},'Open in Google Maps'),
        h('a',{href:urls.apple,target:'_blank',rel:'noopener noreferrer',className:'btn-external-map'},'Open in Apple Maps')
      );})(),
      h(Notice,{message:modalNotice,error:true}),h('button',{className:'btn-auth-register',onClick:()=>requireAuth(()=>support(selected.tracking_id))},selected.type==='ISSUE'?"I'm Affected":'Support Proposal'),user&&selected.author_id===user.id&&selected.status==='Resolved'&&h('div',{className:'comment-input-row'},h('button',{className:'btn-auth-register',onClick:()=>verify('resolved')},'Confirm Resolved'),h('button',{className:'btn-auth-signin',onClick:()=>verify('still_exists')},'Issue Still Exists')),h('div',{className:'comments-container'},(selected.comments||[]).map(c=>h('div',{className:'comment-bubble',key:c.id},h('div',{className:'comment-author-row'},h('span',{className:'comment-author-name'},c.user_name),h('span',{className:'update-time'},c.created_at)),h('p',{className:'comment-body'},c.content))),user&&h('form',{className:'comment-input-row',onSubmit:addComment},h('input',{className:'form-input',value:comment,onChange:e=>setComment(e.target.value),placeholder:'Add a discussion comment'}),h('button',{className:'btn-auth-register',type:'submit'},'Post')))),
    lightboxUrl && h('div',{className:'lightbox-backdrop',role:'dialog','aria-modal':'true','aria-label':'Enlarged issue photo',onClick:()=>setLightboxUrl('')},
      h('div',{className:'lightbox-inner',onClick:e=>e.stopPropagation()},
        h('button',{type:'button',className:'lightbox-close','aria-label':'Close enlarged photo',onClick:()=>setLightboxUrl('')},'×'),
        h('img',{src:lightboxUrl,alt:'Enlarged issue attachment',className:'lightbox-img'})
      )
    )
  );
}

function InitiativesPage({ user, currentCommunity, requireAuth, onOpenStartInitiative }) {
  const [items,setItems]=useState([]),[notice,setNotice]=useState('');
  const [category,setCategory]=useState('ALL'),[searchQuery,setSearchQuery]=useState(''),[sortBy,setSortBy]=useState('newest'),[userCoords,setUserCoords]=useState(null);
  async function load(overrides={}){
    try{
      const activeCat = overrides.category !== undefined ? overrides.category : category;
      const activeQ = overrides.searchQuery !== undefined ? overrides.searchQuery : searchQuery;
      const activeSort = overrides.sortBy !== undefined ? overrides.sortBy : sortBy;
      const activeCoords = overrides.userCoords !== undefined ? overrides.userCoords : userCoords;
      const params = new URLSearchParams();
      if (activeCat !== 'ALL') params.set('category', activeCat);
      if (activeQ.trim()) params.set('query', activeQ.trim());
      if (activeSort) params.set('sort', activeSort);
      if (activeCoords && window.isValidCoord(activeCoords.lat, activeCoords.lng)) {
        params.set('lat', String(activeCoords.lat));
        params.set('lng', String(activeCoords.lng));
      }
      setItems(await apiRequest(`/api/initiatives?${params.toString()}`));
    }catch(e){setNotice(e.message)}
  }
  useEffect(()=>{
    load();
    const refresh = () => load();
    window.addEventListener('refresh-initiatives', refresh);
    return () => window.removeEventListener('refresh-initiatives', refresh);
  },[user && user.id, category, sortBy]);
  const sortClosest = () => {
    if (!navigator.geolocation) { setNotice('Geolocation is not supported in this browser.'); return; }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const coords = { lat: Number(pos.coords.latitude.toFixed(4)), lng: Number(pos.coords.longitude.toFixed(4)) };
        setUserCoords(coords);
        setSortBy('closest');
        setNotice('Sorted by closest initiatives to your location.');
        load({ sortBy: 'closest', userCoords: coords });
      },
      () => setNotice('Location permission denied or unavailable.'),
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
    );
  };
  async function join(id){try{await apiRequest(`/api/initiatives/${id}/join`,{method:'POST'});setNotice('You joined this initiative.');await load()}catch(e){setNotice(e.message)}}
  return h(React.Fragment,null,
    h('section',{className:'greeting-section'},h('h1',{className:'greeting-title'},'Society-Wide Civic Initiatives'),h('p',{className:'greeting-sub'},'Discover and volunteer for initiatives across all communities and independent organizers.')),
    h('div',{className:'filter-chip-bar',style:{marginBottom:'10px'}},
      h('select',{className:'form-select',style:{width:'auto',minWidth:'130px'},'aria-label':'Filter initiatives by category',value:category,onChange:e=>setCategory(e.target.value)},['ALL','Environment','Sanitation','Roads','Water','Electricity','Parks','General'].map(v=>h('option',{key:v,value:v},v==='ALL'?'All Categories':v))),
      h('button',{className:'btn-auth-signin',type:'button',onClick:sortClosest},'Closest to Me')
    ),
    h('form',{className:'map-search-toolbar',style:{marginBottom:'14px'},onSubmit:e=>{e.preventDefault();load();}},
      h('div',{className:'map-search-input-wrap'},h('input',{className:'map-search-input',value:searchQuery,onChange:e=>setSearchQuery(e.target.value),placeholder:'Search initiatives by city, area, community or title'})),
      h('button',{className:'btn-search-area',type:'submit'},'Search')
    ),
    h(Notice,{message:notice,error:/already|not|reached|denied|error|required/i.test(notice)}),
    items.length ? h('div',{className:'initiatives-row-grid'},items.map(i=>h('article',{className:'initiative-card',key:i.id},i.image_url&&h('img',{className:'initiative-img',src:i.image_url,alt:''}),h('div',{className:'initiative-card-body'},h('div',null,h('h2',{className:'initiative-title'},i.title),h('p',{className:'initiative-loc'},`${i.community_name} • ${i.location}${i.distance_km!=null?' • '+i.distance_km+' km away':''}`),h('p',{className:'initiative-time'},i.date_time),h('p',{className:'post-item-sub'},`${i.volunteers_joined} joined • ${i.volunteers_needed} needed`)),h('button',{className:'btn-join-initiative',onClick:()=>requireAuth(()=>join(i.id))},'Volunteer')))))
      : h('div',{className:'empty-state-card'},h('p',{className:'empty-state-desc'},'No initiatives match this filter yet. Use Start Initiative in the top bar to organize one!'))
  );
}

function ActivityMapPage() {
  const [query,setQuery]=useState(''),[scope,setScope]=useState('all'),[items,setItems]=useState([]),[notice,setNotice]=useState(''); const el=useRef(null),map=useRef(null);
  async function search(e, overrideScope){
    if(e)e.preventDefault();
    const s = overrideScope !== undefined ? overrideScope : scope;
    try{setItems(await apiRequest(`/api/map-items?scope=${encodeURIComponent(s)}&query=${encodeURIComponent(query)}`));setNotice('')}catch(err){setNotice(err.message)}
  }
  useEffect(()=>{
    search(null, scope);
    const refreshHandler = () => search(null, scope);
    window.addEventListener('refresh-all-data', refreshHandler);
    window.addEventListener('refresh-map', refreshHandler);
    return () => {
      window.removeEventListener('refresh-all-data', refreshHandler);
      window.removeEventListener('refresh-map', refreshHandler);
    };
  },[scope]);
  useEffect(()=>{if(!window.L||!el.current)return;if(map.current)map.current.remove();const valid=items.filter(i=>window.isValidCoord(i.lat,i.lng));const seen=new Set();const unique=valid.filter(i=>{if(seen.has(i.id))return false;seen.add(i.id);return true;});const center=unique[0]?[Number(unique[0].lat),Number(unique[0].lng)]:[28.5355,77.3910];map.current=window.L.map(el.current).setView(center,unique.length?12:5);window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'&copy; OpenStreetMap contributors'}).addTo(map.current);unique.forEach(i=>{const icon=window.createColoredPinIcon(i.pin_color);const opts=icon?{icon,title:i.title||'Map item'}:{title:i.title||'Map item'};window.L.marker([Number(i.lat),Number(i.lng)],opts).addTo(map.current).bindPopup(window.generatePopupHtml(i));});return()=>{if(map.current){map.current.remove();map.current=null}}},[items]);
  return h(React.Fragment,null,h('section',{className:'greeting-section'},h('h1',{className:'greeting-title'},'Civic Activity Map'),h('p',{className:'greeting-sub'},'Discover community-reported issues and society-wide initiatives across India.')),
    h('div',{className:'filter-chip-bar',style:{marginBottom:'10px'}},[['all','All Public & Initiatives'],['following','My Communities'],['public','General Public']].map(([v,l])=>h('button',{key:v,className:`filter-chip ${scope===v?'active':''}`,onClick:()=>setScope(v)},l))),
    h('form',{className:'map-search-toolbar',onSubmit:search},h('div',{className:'map-search-input-wrap'},h('input',{className:'map-search-input',value:query,onChange:e=>setQuery(e.target.value),placeholder:'Search locality, city, community, issue or initiative'})),h('button',{className:'btn-search-area',type:'submit'},'Search Area')),h(Notice,{message:notice,error:true}),h('div',{className:'leaflet-map-wrapper'},h('div',{className:'leaflet-map-canvas',ref:el,'aria-label':'Leaflet map of civic data'})),h('p',{className:'post-item-sub'},`${items.length} map items shown (only approximate public landmarks are displayed).`));
}

function MyParticipationPage({ user, onOpenAuth }) {
  const [data,setData]=useState(null),[notice,setNotice]=useState('');
  useEffect(()=>{if(!user){setData(null);setNotice('');return;}setData(null);setNotice('');apiRequest('/api/user/impact').then(setData).catch(e=>setNotice(e.message))},[user&&user.id]);
  if (!user) {
    return h(React.Fragment, null,
      h('section',{className:'greeting-section'},h('h1',{className:'greeting-title'},'My Participation'),h('p',{className:'greeting-sub'},'Your recorded civic activity and volunteering hours.')),
      h('section',{className:'empty-state-card'},
        h('h2',{className:'empty-state-title'},'Sign in to view your participation'),
        h('p',{className:'empty-state-desc'},'Track the civic issues you have raised or supported, your volunteering hours, and community initiatives.'),
        h('div',{style:{display:'flex',gap:'10px',justifyContent:'center',marginTop:'14px',flexWrap:'wrap'}},
          h('button',{type:'button',className:'btn-auth-signin',onClick:()=>onOpenAuth(false)},'Sign In'),
          h('button',{type:'button',className:'btn-auth-register',onClick:()=>onOpenAuth(true)},'Create Account')
        )
      )
    );
  }
  const hasActivity = data && (data.initiatives_joined > 0 || data.issues_supported > 0 || data.posts_created > 0);
  return h(React.Fragment,null,h('section',{className:'greeting-section'},h('h1',{className:'greeting-title'},'My Participation'),h('p',{className:'greeting-sub'},'Your recorded civic activity across communities and society-wide initiatives.')),h(Notice,{message:notice,error:true}),data&&h('div',{className:'kpi-grid',style:{gridTemplateColumns:'repeat(auto-fit, minmax(190px, 1fr))'}},[['initiatives',data.initiatives_joined,'Initiatives Joined'],['issues',data.issues_supported,'Issues Supported'],['plus',data.posts_created,'Posts Created']].map(x=>h('div',{className:'kpi-card',key:x[2]},h('div',{className:'kpi-icon-circle green'},h(Icon,{name:x[0]})),h('div',null,h('div',{className:'kpi-num'},x[1]),h('div',{className:'kpi-label'},x[2]))))),data&&h('section',{className:'dash-card'},
    hasActivity ? h(React.Fragment,null,
      h('h2',{className:'dash-card-title'},data.impact_level),
      data.volunteered_initiatives.length ? data.volunteered_initiatives.map(i=>h('div',{className:'event-item',key:i.initiative_id},h('div',{className:'event-info'},h('p',{className:'event-title'},i.title),h('p',{className:'event-time'},`${i.date_time || 'Scheduled'} • ${i.location}`)))) : h('p',{className:'post-item-sub'},'No volunteered initiatives yet.')
    ) : h(React.Fragment,null,
      h('h2',{className:'dash-card-title'},'No Recorded Activity Yet'),
      h('p',{className:'post-item-sub'},'Raise or support a civic issue, or join an initiative to earn your Active Contributor badge.')
    )
  ));
}

function ComingSoonBadge({ label = 'Coming Soon' }) {
  return h('span', { className: 'badge update', style: { fontSize: '11px', fontWeight: 600 } }, label);
}

function AboutPage() {
  const pillars = [
    ['community', 'Communities', 'Join a group for your area or start a new one. No approval wait.'],
    ['issues', 'Civic Issues', 'Post a problem in your area or for the general public, add a map pin if you want, and let others show their support.'],
    ['chat', 'Discussions', 'Talk things over with people in your community and reply to ongoing threads.'],
    ['initiatives', 'Initiatives', 'Start or volunteer for local cleanups, drives, and other activities open to everyone.']
  ];
  return h(React.Fragment, null,
    h('section', { className: 'greeting-section' },
      h('h1', { className: 'greeting-title' }, 'About CivicConnect'),
      h('p', { className: 'greeting-sub' }, 'A simple place for residents to report local issues, talk with neighbours, and organise community work.')
    ),
    h('section', { className: 'dash-card' },
      h('h2', { className: 'dash-card-title', style: { marginBottom: '8px' } }, 'Our Purpose'),
      h('p', { className: 'post-item-sub', style: { margin: 0, fontSize: '14px', lineHeight: 1.65 } }, 'CivicConnect gives people a straightforward way to share local problems, see who else cares about them, and work together to improve their area.')
    ),
    h('section', { style: { marginTop: '20px' } },
      h('h2', { className: 'dash-card-title', style: { margin: '0 0 12px' } }, 'How It Works'),
      h('div', { className: 'area-results-grid', style: { marginTop: 0 } },
        pillars.map(([iconName, title, desc]) => h('article', { className: 'dash-card', key: title },
          h('div', { style: { display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '8px' } },
            h('div', { className: 'kpi-icon-circle green', style: { width: '36px', height: '36px' } }, h(Icon, { name: iconName, size: 18 })),
            h('h3', { className: 'initiative-title', style: { margin: 0 } }, title)
          ),
          h('p', { className: 'post-item-sub', style: { margin: 0, lineHeight: 1.55 } }, desc)
        ))
      )
    ),
    h('section', { className: 'dash-card', style: { marginTop: '20px' } },
      h('h2', { className: 'dash-card-title', style: { marginBottom: '8px' } }, 'Our Approach'),
      h('p', { className: 'post-item-sub', style: { margin: 0, fontSize: '14px', lineHeight: 1.65 } }, 'Everything is built around direct participation. You do not need to join a group to post a general issue or join an initiative. Public feeds and maps show only approximate locations, while private notes stay visible only to the person who wrote them.')
    ),
    h('section', { className: 'dash-card about-disclaimer-card', style: { marginTop: '20px' } },
      h('h2', { className: 'dash-card-title', style: { marginBottom: '8px' } }, 'Independent Platform Disclaimer'),
      h('p', { className: 'post-item-sub', style: { margin: 0, fontSize: '13.5px', lineHeight: 1.6 } }, 'CivicConnect is an independent project, not an official government or municipal website. Posting an issue here does not send it to any government department. For emergencies or urgent safety risks, contact local emergency services directly.')
    ),
    h('p', { className: 'about-creator-credit' }, 'Created by Naman Chona')
  );
}

function SecondaryServices() {
  return h(React.Fragment,null,
    h('div',{style:{display:'flex',alignItems:'center',gap:'10px',flexWrap:'wrap'}},
      h('h1',{className:'greeting-title',style:{margin:0}},'Municipal Services'),
      h(ComingSoonBadge)
    ),
    h('p',{className:'greeting-sub',style:{marginTop:'6px'}},'Municipal department appointment scheduling and payment gateway integrations are not currently available and will launch in a future release.'),
    h('div',{className:'dashboard-main-grid',style:{marginTop:'24px'}},
      h('section',{className:'dash-card',style:{opacity:0.8}},
        h('div',{className:'dash-card-header'},h('h2',{className:'dash-card-title'},'Book an Appointment'),h(ComingSoonBadge)),
        h('p',{className:'post-item-sub',style:{marginBottom:'14px'}},'Direct municipal department calendar integration is coming soon.'),
        h('fieldset',{disabled:true,style:{border:'none',padding:0,margin:0}},
          h(Field,{label:'Department',name:'department',value:'',onChange:()=>{}}),
          h(Field,{label:'Date',name:'date',type:'date',value:'',onChange:()=>{}}),
          h(Field,{label:'Time',name:'time',type:'time',value:'',onChange:()=>{}}),
          h(Field,{label:'Purpose',name:'purpose',value:'',onChange:()=>{}}),
          h('button',{className:'btn-auth-signin',type:'button',disabled:true,style:{cursor:'not-allowed'}},'Coming Soon')
        )
      ),
      h('section',{className:'dash-card',style:{opacity:0.8}},
        h('div',{className:'dash-card-header'},h('h2',{className:'dash-card-title'},'Service Payments'),h(ComingSoonBadge)),
        h('p',{className:'post-item-sub',style:{marginBottom:'14px'}},'Official municipal billing verification and payment gateway integration are coming soon.'),
        h('fieldset',{disabled:true,style:{border:'none',padding:0,margin:0}},
          h(Field,{label:'Service',name:'service',value:'',onChange:()=>{}}),
          h(Field,{label:'Reference number',name:'reference_no',value:'',onChange:()=>{}}),
          h(Field,{label:'Amount',name:'amount',type:'number',value:'',onChange:()=>{}}),
          h('button',{className:'btn-auth-signin',type:'button',disabled:true,style:{cursor:'not-allowed'}},'Coming Soon')
        )
      )
    )
  );
}

function ProfileModal({ user, communities, onClose, onSwitchCommunity }) { const joined=(user.joined_communities||communities.filter(c=>(user.communities||[]).includes(c.id)));return h(ModalFrame,{title:'My Profile',onClose},h('h3',{className:'initiative-title'},user.name),h('p',{className:'post-item-sub'},`${user.email} • Resident`),h('h3',{className:'dash-card-title',style:{marginTop:'22px'}},'My Communities'),joined.length?joined.map(c=>h('div',{className:'post-list-item',key:c.id},h('div',null,h('p',{className:'post-item-title'},c.name),h('p',{className:'post-item-sub'},`${c.locality}, ${c.city} • Active`)),h('button',{className:'btn-auth-register',disabled:c.id===user.community_id,onClick:()=>onSwitchCommunity(c.id)},c.id===user.community_id?'Current':'Switch'))):h('p',{className:'post-item-sub'},'You have not joined any communities yet.')); }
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
