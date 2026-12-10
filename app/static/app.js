/* QueueLess Enterprise Platform Frontend Controller */
const state = {
  token: localStorage.getItem('queless_token') || '',
  user: null,
  currentView: 'dashboard',
  businesses: [],
  categories: [],
  activeBusinessId: null,
  branches: [],
  services: [],
  queues: [],
  tokens: [],
  plans: [],
  activeSubscription: null,
  mlModel: null,
  dailyMetrics: [],
  searchQuery: '',
  selectedTrackTokenId: null,
  eventSource: null,
};

const qs = (sel) => document.querySelector(sel);
const qsa = (sel) => Array.from(document.querySelectorAll(sel));

function escapeHtml(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function statusBadgeHtml(status) {
  const safe = escapeHtml(status || 'waiting');
  return `<span class="token-status-badge ${safe}">${safe.replace('_', ' ')}</span>`;
}

function renderQrSvg(payloadText) {
  // Deterministic 21x21 QR-style matrix SVG for offline check-in pass rendering
  const size = 21;
  let hash = 2166136261;
  for (let i = 0; i < payloadText.length; i++) {
    hash ^= payloadText.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  const cells = [];
  const inFinder = (r, c) =>
    (r < 7 && c < 7) || (r < 7 && c >= size - 7) || (r >= size - 7 && c < 7);
  for (let r = 0; r < size; r++) {
    for (let c = 0; c < size; c++) {
      let filled = false;
      if (inFinder(r, c)) {
        const lr = r >= size - 7 ? r - (size - 7) : r;
        const lc = c >= size - 7 ? c - (size - 7) : c;
        filled = lr === 0 || lr === 6 || lc === 0 || lc === 6 || (lr >= 2 && lr <= 4 && lc >= 2 && lc <= 4);
      } else {
        const bit = ((hash >>> ((r * 5 + c * 3) % 24)) ^ (r * 31 + c * 17)) & 1;
        filled = bit === 1;
      }
      if (filled) {
        cells.push(`<rect x="${c * 4}" y="${r * 4}" width="4" height="4" fill="#0f1115"/>`);
      }
    }
  }
  return `<svg width="84" height="84" viewBox="0 0 84 84" aria-label="Check-in QR Code">${cells.join('')}</svg>`;
}

let toastTimer = null;
function showToast(msg, isError = false) {
  const el = qs('#toast');
  if (toastTimer) clearTimeout(toastTimer);
  el.textContent = msg;
  el.className = `toast${isError ? ' error' : ''}`;
  toastTimer = setTimeout(() => el.classList.add('hidden'), 3400);
}

function confirmAction(title, message) {
  return new Promise((resolve) => {
    const modal = qs('#confirmModal');
    qs('#confirmModalTitle').textContent = title;
    qs('#confirmModalMsg').textContent = message;
    modal.classList.remove('hidden');

    const cleanup = (result) => {
      modal.classList.add('hidden');
      qs('#confirmOkBtn').onclick = null;
      qs('#confirmCancelBtn').onclick = null;
      modal.onclick = null;
      resolve(result);
    };
    qs('#confirmOkBtn').onclick = () => cleanup(true);
    qs('#confirmCancelBtn').onclick = () => cleanup(false);
    modal.onclick = (e) => {
      if (e.target === modal) cleanup(false);
    };
  });
}

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (state.token) {
    headers['Authorization'] = `Bearer ${state.token}`;
  }
  if (opts.body && !(opts.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
  }
  const resp = await fetch(path, {
    ...opts,
    headers,
    body: opts.body && !(opts.body instanceof FormData) ? JSON.stringify(opts.body) : opts.body,
  });
  if (resp.status === 204) return null;
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `Request failed (${resp.status})`);
  }
  return data;
}

async function loginWith(email, password) {
  const res = await api('/api/v1/auth/login', {
    method: 'POST',
    body: { email, password },
  });
  state.token = res.access_token;
  state.user = res.user;
  localStorage.setItem('queless_token', state.token);
  updateHeaderUser();
  applyRoleNavigation();
}

function updateHeaderUser() {
  const name = state.user ? state.user.full_name : 'Guest';
  const role = state.user?.role?.name || 'guest';
  const initials = name
    .split(' ')
    .map((p) => p[0])
    .join('')
    .slice(0, 2)
    .toUpperCase();
  qs('#avatarInitials').textContent = initials || 'QL';
  if (qs('#avatarName')) qs('#avatarName').textContent = name;
  qs('#avatarRoleLabel').textContent = role.replace('_', ' ');
}

function applyRoleNavigation() {
  const role = state.user?.role?.name || 'customer';
  qsa('[data-roles]').forEach((el) => {
    const allowed = el.getAttribute('data-roles').split(',');
    el.classList.toggle('hidden', !allowed.includes(role));
  });
}

let sseRefreshTimer = null;
function connectRealtimeStream() {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  const pill = qs('#liveStreamPill');
  const txt = qs('#liveStreamText');
  try {
    const es = new EventSource('/api/v1/queues/stream');
    state.eventSource = es;

    const handleLiveUpdate = () => {
      if (sseRefreshTimer) clearTimeout(sseRefreshTimer);
      sseRefreshTimer = setTimeout(async () => {
        if (!state.activeBusinessId) return;
        await loadActiveBusinessContext();
        if (['dashboard', 'live-queue', 'book-track'].includes(state.currentView)) {
          renderCurrentView();
        }
      }, 250);
    };

    es.addEventListener('connected', () => {
      pill?.classList.remove('offline');
      if (txt) txt.textContent = 'LIVE';
    });
    es.addEventListener('token_created', handleLiveUpdate);
    es.addEventListener('token_updated', handleLiveUpdate);
    es.addEventListener('queue_updated', handleLiveUpdate);
    es.onerror = () => {
      pill?.classList.add('offline');
      if (txt) txt.textContent = 'OFFLINE';
    };
  } catch {
    pill?.classList.add('offline');
  }
}

async function bootstrap() {
  try {
    if (!state.token) {
      await loginWith('owner@careplus.io', 'OwnerPass123!');
    } else {
      try {
        state.user = await api('/api/v1/auth/me');
        updateHeaderUser();
        applyRoleNavigation();
      } catch {
        await loginWith('owner@careplus.io', 'OwnerPass123!');
      }
    }
  } catch (err) {
    console.warn('Auto-login skipped:', err.message);
  }
  await refreshGlobalData();
  initSidebarToggle();
  bindGlobalEvents();
  connectRealtimeStream();
  const initialHash = location.hash.replace('#', '') || 'dashboard';
  navigateTo(initialHash);
}

async function refreshGlobalData() {
  try {
    const [bizRes, cats, plans, mlModel] = await Promise.all([
      api('/api/v1/businesses?limit=50'),
      api('/api/v1/businesses/categories'),
      api('/api/v1/billing/plans'),
      api('/api/v1/ml/model').catch(() => null),
    ]);
    state.businesses = bizRes.items || [];
    state.categories = cats || [];
    state.plans = plans || [];
    state.mlModel = mlModel;

    if (!state.activeBusinessId && state.businesses.length) {
      state.activeBusinessId = state.businesses[0].id;
    }

    const bizSel = qs('#globalBusinessSelect');
    bizSel.innerHTML = state.businesses
      .map((b) => `<option value="${b.id}" ${b.id === state.activeBusinessId ? 'selected' : ''}>${escapeHtml(b.name)}</option>`)
      .join('');

    if (state.activeBusinessId) {
      await loadActiveBusinessContext();
    }
  } catch (e) {
    showToast(e.message, true);
  }
}

async function loadActiveBusinessContext() {
  const bizId = state.activeBusinessId;
  if (!bizId) return;

  // Single aggregated request replaces N+1 branch/queue/token waterfall
  const summary = await api(`/api/v1/businesses/${bizId}/dashboard-summary`);
  state.branches = summary.branches || [];
  state.services = summary.services || [];
  state.activeSubscription = summary.subscription || null;
  state.queues = summary.queues || [];
  state.tokens = summary.tokens || [];
  state.dailyMetrics = summary.daily_metrics || [];

  const bizObj = summary.business || state.businesses.find((b) => b.id === bizId);
  qs('#sidebarBizName').textContent = bizObj ? bizObj.name : 'Workspace';
  qs('#sidebarPlanName').textContent = state.activeSubscription?.plan?.name || 'Free Basic';

  const waitingCount = state.tokens.filter((t) => t.status === 'waiting' || t.status === 'called').length;
  qs('#navWaitingBadge').textContent = waitingCount;

  const displayLink = qs('#lobbyDisplayLink');
  const topbarDisplay = qs('#topbarDisplayBtn');
  if (state.branches.length) {
    const href = `/display/${state.branches[0].id}`;
    if (displayLink) displayLink.href = href;
    if (topbarDisplay) topbarDisplay.href = href;
  }
}

function initSidebarToggle() {
  const shell = qs('#appShell');
  if (localStorage.getItem('queless_sidebar_collapsed') !== '0') {
    shell.classList.add('sidebar-collapsed');
  }
  qs('#sidebarToggleBtn').addEventListener('click', () => {
    shell.classList.toggle('sidebar-collapsed');
    localStorage.setItem('queless_sidebar_collapsed', shell.classList.contains('sidebar-collapsed') ? '1' : '0');
  });
  qs('#mobileMenuBtn').addEventListener('click', () => {
    shell.classList.toggle('mobile-open');
  });
  qs('#sidebarBackdrop')?.addEventListener('click', () => {
    shell.classList.remove('mobile-open');
  });
}

function bindGlobalEvents() {
  qsa('[data-nav]').forEach((el) => {
    el.addEventListener('click', (ev) => {
      const target = el.getAttribute('data-nav');
      if (target) {
        ev.preventDefault();
        navigateTo(target);
        qs('#appShell').classList.remove('mobile-open');
      }
    });
  });

  qs('#globalBusinessSelect').addEventListener('change', async (e) => {
    state.activeBusinessId = Number(e.target.value);
    await loadActiveBusinessContext();
    renderCurrentView();
  });

  qs('#quickBookBtn').addEventListener('click', () => navigateTo('book-track'));

  let searchTimer = null;
  qs('#globalSearchInput').addEventListener('input', (e) => {
    state.searchQuery = e.target.value.trim().toLowerCase();
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => renderCurrentView(), 180);
  });

  // Keyboard shortcut on Live Queue Board: Alt+N calls next token on first open queue
  document.addEventListener('keydown', async (e) => {
    if (state.currentView !== 'live-queue') return;
    if (e.altKey && e.key.toLowerCase() === 'n') {
      const openQ = state.queues.find((q) => q.status === 'open');
      if (!openQ) return;
      e.preventDefault();
      try {
        const res = await api(`/api/v1/queues/${openQ.id}/call-next`, {
          method: 'POST',
          body: { notes: 'Called via keyboard shortcut' },
        });
        showToast(`Called token ${res.token_code}!`);
        await loadActiveBusinessContext();
        renderCurrentView();
      } catch (err) {
        showToast(err.message, true);
      }
    }
  });
}

const VIEW_TITLES = {
  dashboard: 'Dashboard',
  'live-queue': 'Live Queue Board',
  'book-track': 'Book & Track Token',
  'walk-in': 'Walk-In Kiosk',
  businesses: 'Businesses & Branches',
  services: 'Services & Catalog',
  staff: 'Staff & Shifts',
  schedules: 'Hours & Counters',
  plans: 'Subscription Plans',
  billing: 'Invoices & Payments',
  analytics: 'Multi-Branch Analytics',
  'ml-predictor': 'ML Wait-Time Engine',
  feedback: 'Feedback & Reviews',
  notifications: 'Notifications',
  schema: 'Schema Explorer',
  auth: 'Account & Settings',
};

function navigateTo(view) {
  state.currentView = view;
  location.hash = view;
  qsa('.nav-item').forEach((n) => n.classList.toggle('active', n.getAttribute('data-nav') === view));
  if (qs('#greetingHeading')) {
    qs('#greetingHeading').textContent = VIEW_TITLES[view] || 'Dashboard';
  }
  renderCurrentView();
}

function renderCurrentView() {
  const c = qs('#viewContainer');
  switch (state.currentView) {
    case 'dashboard':
      return renderDashboard(c);
    case 'live-queue':
      return renderLiveQueueBoard(c);
    case 'book-track':
      return renderBookAndTrack(c);
    case 'walk-in':
      return renderWalkInKiosk(c);
    case 'businesses':
      return renderBusinessesAndBranches(c);
    case 'services':
      return renderServicesView(c);
    case 'staff':
      return renderStaffView(c);
    case 'schedules':
      return renderSchedulesAndCounters(c);
    case 'plans':
      return renderSubscriptionPlans(c);
    case 'billing':
      return renderBillingAndInvoices(c);
    case 'analytics':
      return renderMultiBranchAnalytics(c);
    case 'ml-predictor':
      return renderMLPredictor(c);
    case 'feedback':
      return renderFeedbackView(c);
    case 'notifications':
      return renderNotificationsView(c);
    case 'schema':
      return renderSchemaExplorer(c);
    case 'auth':
      return renderAuthAndAccount(c);
    default:
      return renderDashboard(c);
  }
}

/* ---------------- DASHBOARD (MIDNIGHT GLASS + LAVENDER GLOW) ---------------- */
function _buildSmoothPath(xs, ys) {
  if (!xs.length) return '';
  if (xs.length === 1) return `M${xs[0].toFixed(1)},${ys[0].toFixed(1)}`;
  let d = `M${xs[0].toFixed(1)},${ys[0].toFixed(1)}`;
  for (let i = 0; i < xs.length - 1; i++) {
    const cx = ((xs[i] + xs[i + 1]) / 2).toFixed(1);
    d += ` C${cx},${ys[i].toFixed(1)} ${cx},${ys[i + 1].toFixed(1)} ${xs[i + 1].toFixed(1)},${ys[i + 1].toFixed(1)}`;
  }
  return d;
}

function renderDashboard(c) {
  const totalTokens = state.tokens.length;
  const waiting = state.tokens.filter((t) => t.status === 'waiting' || t.status === 'called');
  const serving = state.tokens.filter((t) => t.status === 'serving');
  const completed = state.tokens.filter((t) => t.status === 'completed');
  const activeQueues = state.queues.filter((q) => q.status === 'open').length;
  const completionPct = totalTokens ? Math.round((completed.length / totalTokens) * 100) : 0;
  const efficiencyDisplay = totalTokens ? ((completed.length / totalTokens) * 100).toFixed(2) : '0.00';
  const avgWait = totalTokens
    ? Math.round(state.tokens.reduce((acc, t) => acc + t.estimated_wait_mins, 0) / totalTokens)
    : 0;

  const visibleTokens = state.tokens
    .filter((t) => !state.searchQuery || t.token_code.toLowerCase().includes(state.searchQuery) || t.customer_name.toLowerCase().includes(state.searchQuery))
    .slice(0, 5);

  // Build glowing lavender spline chart from real 7-day DB metrics
  const metrics = state.dailyMetrics || [];
  let chartHtml = '<div class="empty-state">No 7-day historical metrics recorded yet for this branch.</div>';
  if (metrics.length) {
    const maxVal = Math.max(...metrics.map((m) => m.total_tokens), 10);
    const xs = metrics.map((_, i) => 44 + (i * 532) / Math.max(metrics.length - 1, 1));
    const yTotal = metrics.map((m) => 176 - (m.total_tokens / maxVal) * 126);
    const yComp = metrics.map((m) => 176 - (m.completed_tokens / maxVal) * 126);
    const totalPath = _buildSmoothPath(xs, yTotal);
    const compPath = _buildSmoothPath(xs, yComp);
    const areaPath = `${totalPath} L${xs[xs.length - 1].toFixed(1)},184 L${xs[0].toFixed(1)},184 Z`;
    const peakIdx = metrics.reduce((best, cur, i, arr) => (cur.total_tokens > arr[best].total_tokens ? i : best), 0);
    const peakX = xs[peakIdx];
    const peakY = yTotal[peakIdx];
    const gridTicks = [0, 0.33, 0.66, 1].map((r) => ({
      y: (176 - r * 126).toFixed(1),
      label: Math.round(maxVal * r),
    }));

    chartHtml = `
      <svg viewBox="0 0 600 212" width="100%" height="212" aria-label="Queue Flow Overview Chart">
        <defs>
          <linearGradient id="lavArea" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#c4b5fd" stop-opacity="0.34"/>
            <stop offset="65%" stop-color="#8b5cf6" stop-opacity="0.09"/>
            <stop offset="100%" stop-color="#8b5cf6" stop-opacity="0"/>
          </linearGradient>
          <pattern id="barHatch" width="5" height="200" patternUnits="userSpaceOnUse">
            <line x1="0" y1="0" x2="0" y2="200" stroke="rgba(196,181,253,0.16)" stroke-width="1"/>
          </pattern>
          <filter id="lavGlow" x="-20%" y="-20%" width="140%" height="140%">
            <feGaussianBlur stdDeviation="3.5" result="blur"/>
            <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
          </filter>
        </defs>
        ${gridTicks
          .map(
            (g) => `
          <line x1="38" y1="${g.y}" x2="584" y2="${g.y}" stroke="rgba(255,255,255,0.05)" stroke-width="1"/>
          <text x="28" y="${Number(g.y) + 3}" text-anchor="end" fill="#5d6078" font-size="10">${g.label}</text>
        `
          )
          .join('')}
        <path d="${areaPath}" fill="url(#lavArea)"/>
        <path d="${areaPath}" fill="url(#barHatch)"/>
        <path d="${compPath}" fill="none" stroke="rgba(196,181,253,0.45)" stroke-width="1.5" stroke-dasharray="3 4"/>
        <path d="${totalPath}" fill="none" stroke="#c4b5fd" stroke-width="2.6" filter="url(#lavGlow)"/>
        <line x1="${peakX.toFixed(1)}" y1="22" x2="${peakX.toFixed(1)}" y2="184" stroke="rgba(196,181,253,0.38)" stroke-width="1.2"/>
        <circle cx="${peakX.toFixed(1)}" cy="${peakY.toFixed(1)}" r="5" fill="#0b0b12" stroke="#c4b5fd" stroke-width="2.5"/>
        <rect x="${Math.min(Math.max(peakX - 42, 42), 500).toFixed(1)}" y="${Math.max(6, peakY - 46).toFixed(1)}" width="84" height="34" rx="10" fill="#181826" stroke="rgba(196,181,253,0.28)"/>
        <text x="${(Math.min(Math.max(peakX - 42, 42), 500) + 42).toFixed(1)}" y="${Math.max(21, peakY - 31).toFixed(1)}" text-anchor="middle" fill="#f5f5fa" font-size="10.5" font-weight="700">${escapeHtml(String(metrics[peakIdx].metric_date).slice(-5))}</text>
        <text x="${(Math.min(Math.max(peakX - 42, 42), 500) + 42).toFixed(1)}" y="${Math.max(33, peakY - 19).toFixed(1)}" text-anchor="middle" fill="#a78bfa" font-size="9.5" font-weight="600">${metrics[peakIdx].total_tokens} tokens</text>
        <g fill="#5d6078" font-size="10" text-anchor="middle">
          ${xs.map((x, i) => `<text x="${x.toFixed(1)}" y="202">${escapeHtml(String(metrics[i].metric_date).slice(-5))}</text>`).join('')}
        </g>
      </svg>
    `;
  }

  // Semi-circular glowing gauge arc math (180 deg)
  const gaugeArcLen = 251.2;
  const gaugeFill = (gaugeArcLen * Math.min(Math.max(completionPct, 0), 100)) / 100;

  c.innerHTML = `
    <div class="dash-layout">
      <!-- LEFT MAIN COLUMN -->
      <div class="dash-left">
        <!-- Hero Spline Chart Card -->
        <section class="card">
          <div class="card-header">
            <div>
              <span class="card-title">Queue Flow Overview</span>
              <span class="card-subtitle" style="margin-left:10px;">Avg wait ${avgWait} mins · ${activeQueues} active queues</span>
            </div>
            <button class="filter-pill" data-jump="analytics">
              <span>Analytics</span>
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/></svg>
            </button>
          </div>
          ${chartHtml}
        </section>

        <!-- Bottom Split Row: Recent Queue Tokens + Active Throughput KPI -->
        <div class="dash-bottom-split">
          <section class="card">
            <div class="card-header">
              <span class="card-title">Recent Queue Tokens</span>
              <div class="action-row">
                <button class="filter-pill" data-jump="live-queue">Live Board</button>
                <button class="filter-pill" data-jump="book-track">+ New</button>
              </div>
            </div>
            <div class="table-wrap">
              <table class="data-table">
                <thead>
                  <tr><th>Customer</th><th>Status</th><th>Est. Wait</th><th>Actions</th></tr>
                </thead>
                <tbody>
                  ${visibleTokens
                    .map(
                      (t) => `
                    <tr>
                      <td>
                        <div style="font-weight:600;">${escapeHtml(t.customer_name)}</div>
                        <div class="card-subtitle" style="font-size:0.71rem;">${escapeHtml(t.token_code)}</div>
                      </td>
                      <td>${statusBadgeHtml(t.status)}</td>
                      <td><strong>${t.estimated_wait_mins} min</strong></td>
                      <td class="action-row">
                        <button class="btn-xs dark" data-track-token="${t.id}">Track</button>
                        ${t.status === 'waiting' || t.status === 'called' ? `<button class="btn-xs" data-serve-token="${t.id}">Serve</button>` : ''}
                        ${t.status === 'called' || t.status === 'serving' ? `<button class="btn-xs" data-complete-token="${t.id}">Done</button>` : ''}
                      </td>
                    </tr>
                  `
                    )
                    .join('') || '<tr><td colspan="4"><div class="empty-state">No tokens issued yet today.</div></td></tr>'}
                </tbody>
              </table>
            </div>
          </section>

          <section class="card-dark" style="display:flex;flex-direction:column;justify-content:space-between;">
            <div class="card-header">
              <div style="display:flex;align-items:center;gap:10px;">
                <span class="kpi-icon-badge">Q</span>
                <span class="card-title">Active Queue Load</span>
              </div>
              <button class="btn-xs" data-jump="live-queue">···</button>
            </div>
            <div style="margin:6px 0;">
              <div class="hero-num">${totalTokens} <span style="font-size:0.95rem;font-weight:500;color:var(--text-secondary);">tokens</span></div>
              <div class="kpi-trend">
                <span class="kpi-trend-dot">↑</span>
                <span>${activeQueues} open queue(s) · ${state.branches.length} branch(es)</span>
              </div>
            </div>
            <div class="mini-tiles">
              <div class="mini-tile">
                <div class="mini-tile-num">${waiting.length}</div>
                <div class="mini-tile-label">Waiting</div>
              </div>
              <div class="mini-tile">
                <div class="mini-tile-num">${serving.length}</div>
                <div class="mini-tile-label">Serving</div>
              </div>
              <div class="mini-tile">
                <div class="mini-tile-num">${completed.length}</div>
                <div class="mini-tile-label">Done</div>
              </div>
            </div>
          </section>
        </div>
      </div>

      <!-- RIGHT TALL OPERATIONS COLUMN -->
      <section class="card" style="display:flex;flex-direction:column;">
        <div class="card-header">
          <span class="card-title">Operations &amp; Feed</span>
          <button class="btn-xs" data-jump="ml-predictor">ML →</button>
        </div>

        <!-- Glowing Semi-Circular Efficiency Gauge -->
        <div class="gauge-box">
          <div class="gauge-top-row">
            <span class="card-subtitle" style="font-weight:600;color:var(--text-primary);">SLA</span>
            <button class="icon-btn" style="width:28px;height:28px;border-radius:8px;" data-jump="ml-predictor" title="Open ML Wait Predictor">→</button>
          </div>
          <div class="gauge-value">${efficiencyDisplay}%</div>
          <div class="gauge-label">Completion Efficiency · ${escapeHtml(state.mlModel ? state.mlModel.version : 'ML Ready')}</div>
          <svg viewBox="0 0 220 112" width="100%" height="112" aria-label="Efficiency Gauge">
            <defs>
              <linearGradient id="gaugeStroke" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stop-color="#d946ef"/>
                <stop offset="55%" stop-color="#c4b5fd"/>
                <stop offset="100%" stop-color="#6366f1"/>
              </linearGradient>
              <radialGradient id="gaugeBeam" cx="50%" cy="100%" r="72%">
                <stop offset="0%" stop-color="#c4b5fd" stop-opacity="0.45"/>
                <stop offset="55%" stop-color="#8b5cf6" stop-opacity="0.14"/>
                <stop offset="100%" stop-color="#8b5cf6" stop-opacity="0"/>
              </radialGradient>
            </defs>
            <path d="M 30 104 A 80 80 0 0 1 190 104 L 110 104 Z" fill="url(#gaugeBeam)"/>
            <path d="M 30 104 A 80 80 0 0 1 190 104" fill="none" stroke="rgba(255,255,255,0.1)" stroke-width="8" stroke-linecap="round"/>
            <path d="M 30 104 A 80 80 0 0 1 190 104" fill="none" stroke="url(#gaugeStroke)" stroke-width="8" stroke-linecap="round"
              stroke-dasharray="${gaugeFill.toFixed(1)} ${gaugeArcLen}"/>
          </svg>
        </div>

        <!-- Live Token Feed -->
        <div class="feed-date-label">Today's Live Feed</div>
        <div class="feed-list">
          ${visibleTokens
            .slice(0, 4)
            .map(
              (t) => `
            <div class="feed-row" data-track-token="${t.id}">
              <div class="feed-left">
                <div class="feed-icon">${escapeHtml(t.token_code.split('-')[0] || 'Q')}</div>
                <div style="min-width:0;">
                  <div class="feed-title">${escapeHtml(t.customer_name)}</div>
                  <div class="feed-sub">${escapeHtml(t.token_code)} · ${escapeHtml(t.booking_channel)}</div>
                </div>
              </div>
              <div class="feed-right">
                <div class="feed-metric">~${t.estimated_wait_mins} min</div>
                <div class="feed-time">${escapeHtml(t.status.replace('_', ' '))}</div>
              </div>
            </div>
          `
            )
            .join('') || '<div class="empty-state">No live activity yet. Book a token to begin.</div>'}
        </div>

        <div style="margin-top:auto;padding-top:14px;">
          <button class="full-btn" data-jump="book-track">+ Book New Queue Token</button>
        </div>
      </section>
    </div>
  `;

  qsa('[data-jump]').forEach((b) => b.addEventListener('click', () => navigateTo(b.getAttribute('data-jump'))));
  qsa('[data-track-token]').forEach((b) =>
    b.addEventListener('click', () => {
      state.selectedTrackTokenId = Number(b.getAttribute('data-track-token'));
      navigateTo('book-track');
    })
  );
  qsa('[data-serve-token]').forEach((b) =>
    b.addEventListener('click', async () => {
      try {
        await api(`/api/v1/queues/tokens/${b.getAttribute('data-serve-token')}/serve`, { method: 'POST' });
        showToast('Token marked as serving');
        await loadActiveBusinessContext();
        renderCurrentView();
      } catch (err) {
        showToast(err.message, true);
      }
    })
  );
  qsa('[data-complete-token]').forEach((b) =>
    b.addEventListener('click', async () => {
      try {
        await api(`/api/v1/queues/tokens/${b.getAttribute('data-complete-token')}/complete`, { method: 'POST' });
        showToast('Token completed');
        await loadActiveBusinessContext();
        renderCurrentView();
      } catch (err) {
        showToast(err.message, true);
      }
    })
  );
}

/* ---------------- LIVE QUEUE BOARD (STAFF DASHBOARD) ---------------- */
function renderLiveQueueBoard(c) {
  const filteredTokens = state.tokens.filter(
    (t) =>
      !state.searchQuery ||
      t.token_code.toLowerCase().includes(state.searchQuery) ||
      t.customer_name.toLowerCase().includes(state.searchQuery) ||
      t.status.toLowerCase().includes(state.searchQuery)
  );
  c.innerHTML = `
    <div class="view-grid-2" style="margin-bottom:18px;">
      <section class="card">
        <div class="card-header"><span class="card-title">Open Daily Queue</span></div>
        <form id="openQueueForm" class="form-grid">
          <div class="form-field">
            <label>Branch</label>
            <select name="branch_id" required>
              ${state.branches.map((b) => `<option value="${b.id}">${escapeHtml(b.name)}</option>`).join('')}
            </select>
          </div>
          <div class="form-field">
            <label>Service</label>
            <select name="service_id" required>
              ${state.services.map((s) => `<option value="${s.id}">${escapeHtml(s.name)}</option>`).join('')}
            </select>
          </div>
          <div class="form-field">
            <label>Queue Prefix (A-Z)</label>
            <input name="prefix" value="A" maxlength="4" required />
          </div>
          <div class="form-field">
            <label>Max Capacity</label>
            <input type="number" name="max_capacity" value="150" min="5" max="2000" required />
          </div>
          <div class="form-field full">
            <button type="submit" class="btn-primary-pill">Open Today's Queue</button>
          </div>
        </form>
      </section>

      <section class="card-dark">
        <div class="card-header">
          <span class="card-title">Active Queues (${state.queues.length})</span>
          <span class="kbd-hint" style="color:#a4acb9;">Shortcut: <kbd>Alt</kbd>+<kbd>N</kbd> Call Next</span>
        </div>
        ${state.queues
          .map(
            (q) => `
          <div style="display:flex;justify-content:space-between;align-items:center;padding:10px 0;border-bottom:1px solid #252932;">
            <div>
              <strong>Queue #${q.id} (${escapeHtml(q.prefix)})</strong>
              <div class="card-subtitle">Serving #${q.current_serving_number} · Issued ${q.last_issued_number}/${q.max_capacity} · ${escapeHtml(q.status)}</div>
            </div>
            <div class="action-row">
              <button class="btn-xs" data-call-next="${q.id}">Call Next</button>
              <button class="btn-xs" data-toggle-q="${q.id}" data-q-status="${q.status === 'open' ? 'paused' : 'open'}">${q.status === 'open' ? 'Pause' : 'Resume'}</button>
            </div>
          </div>
        `
          )
          .join('') || '<p class="card-subtitle">No queues open yet.</p>'}
      </section>
    </div>

    <section class="card">
      <div class="card-header"><span class="card-title">All Queue Tokens (${filteredTokens.length})</span></div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>Code</th><th>Customer</th><th>Channel</th><th>Priority</th><th>Est. Wait</th><th>Status</th><th>Staff Actions</th></tr>
          </thead>
          <tbody>
            ${filteredTokens
              .map(
                (t) => `
              <tr>
                <td><strong>${escapeHtml(t.token_code)}</strong></td>
                <td>${escapeHtml(t.customer_name)}</td>
                <td>${escapeHtml(t.booking_channel)}</td>
                <td>P${t.priority}</td>
                <td>${t.estimated_wait_mins} min</td>
                <td>${statusBadgeHtml(t.status)}</td>
                <td class="action-row">
                  ${t.status === 'waiting' || t.status === 'called' ? `<button class="btn-xs dark" data-tok-action="serve" data-id="${t.id}">Serve</button>` : ''}
                  ${t.status === 'called' || t.status === 'serving' ? `<button class="btn-xs dark" data-tok-action="complete" data-id="${t.id}">Complete</button>` : ''}
                  ${t.status === 'waiting' || t.status === 'called' ? `<button class="btn-xs" data-tok-action="no-show" data-id="${t.id}" data-code="${escapeHtml(t.token_code)}">No-Show</button>` : ''}
                  ${t.status === 'waiting' || t.status === 'called' ? `<button class="btn-xs" data-tok-action="cancel" data-id="${t.id}" data-code="${escapeHtml(t.token_code)}">Cancel</button>` : ''}
                </td>
              </tr>
            `
              )
              .join('') || '<tr><td colspan="7"><div class="empty-state">No matching tokens found.</div></td></tr>'}
          </tbody>
        </table>
      </div>
    </section>
  `;

  qs('#openQueueForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/v1/queues', {
        method: 'POST',
        body: {
          branch_id: Number(fd.get('branch_id')),
          service_id: Number(fd.get('service_id')),
          queue_date: new Date().toISOString().slice(0, 10),
          prefix: String(fd.get('prefix')).toUpperCase(),
          max_capacity: Number(fd.get('max_capacity')),
        },
      });
      showToast('Queue opened successfully');
      await loadActiveBusinessContext();
      renderCurrentView();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  qsa('[data-call-next]').forEach((b) =>
    b.addEventListener('click', async () => {
      try {
        const res = await api(`/api/v1/queues/${b.getAttribute('data-call-next')}/call-next`, {
          method: 'POST',
          body: { notes: 'Called from Staff Board' },
        });
        showToast(`Called token ${res.token_code}!`);
        await loadActiveBusinessContext();
        renderCurrentView();
      } catch (err) {
        showToast(err.message, true);
      }
    })
  );

  qsa('[data-toggle-q]').forEach((b) =>
    b.addEventListener('click', async () => {
      const nextStatus = b.getAttribute('data-q-status');
      if (nextStatus === 'paused') {
        const ok = await confirmAction('Pause Queue?', 'New online bookings will be temporarily blocked while this queue is paused.');
        if (!ok) return;
      }
      try {
        await api(`/api/v1/queues/${b.getAttribute('data-toggle-q')}/status`, {
          method: 'PATCH',
          body: { status: nextStatus, reason: 'Staff toggle' },
        });
        showToast('Queue status updated');
        await loadActiveBusinessContext();
        renderCurrentView();
      } catch (err) {
        showToast(err.message, true);
      }
    })
  );

  qsa('[data-tok-action]').forEach((b) =>
    b.addEventListener('click', async () => {
      const action = b.getAttribute('data-tok-action');
      const code = b.getAttribute('data-code') || 'this token';
      if (action === 'cancel' || action === 'no-show') {
        const ok = await confirmAction(
          action === 'cancel' ? `Cancel ${code}?` : `Mark ${code} as No-Show?`,
          'This will remove the customer from the active waiting line.'
        );
        if (!ok) return;
      }
      try {
        await api(`/api/v1/queues/tokens/${b.getAttribute('data-id')}/${action}`, {
          method: 'POST',
        });
        showToast('Token updated');
        await loadActiveBusinessContext();
        renderCurrentView();
      } catch (err) {
        showToast(err.message, true);
      }
    })
  );
}

/* ---------------- CUSTOMER BOOKING & LIVE TRACKER ---------------- */
function renderBookAndTrack(c) {
  const initialId = state.selectedTrackTokenId || (state.tokens.length ? state.tokens[0].id : null);
  c.innerHTML = `
    <div class="view-grid-2">
      <section class="card">
        <div class="card-header"><span class="card-title">Book Online Queue Token</span></div>
        <form id="bookTokenForm" class="form-grid">
          <div class="form-field full">
            <label>Select Open Queue</label>
            <select name="queue_id" required>
              ${state.queues.filter((q) => q.status === 'open').map((q) => `<option value="${q.id}">Queue #${q.id} (${escapeHtml(q.prefix)}) · Issued ${q.last_issued_number}</option>`).join('')}
            </select>
          </div>
          <div class="form-field">
            <label>Customer Name</label>
            <input name="customer_name" placeholder="Bilal Ahmed" required />
          </div>
          <div class="form-field">
            <label>Phone Number</label>
            <input name="customer_phone" placeholder="+92-300-1234567" />
          </div>
          <div class="form-field">
            <label>Priority</label>
            <select name="priority">
              <option value="1">1 — Standard</option>
              <option value="2">2 — Priority</option>
              <option value="3">3 — Urgent / Senior</option>
            </select>
          </div>
          <div class="form-field">
            <label>Notes</label>
            <input name="notes" placeholder="Optional visit note" />
          </div>
          <div class="form-field full">
            <button type="submit" class="btn-primary-pill">Generate Queue Token</button>
          </div>
        </form>
      </section>

      <section class="card-dark">
        <div class="card-header"><span class="card-title">Live Customer Position Tracker</span></div>
        <div class="form-grid" style="margin-bottom:14px;">
          <div class="form-field full">
            <label style="color:#a4acb9;">Select Token to Track</label>
            <select id="trackSelect">
              ${state.tokens.map((t) => `<option value="${t.id}" ${t.id === initialId ? 'selected' : ''}>${escapeHtml(t.token_code)} — ${escapeHtml(t.customer_name)} (${escapeHtml(t.status)})</option>`).join('')}
            </select>
          </div>
        </div>
        <div id="trackResultBox" class="card">
          <p class="card-subtitle">Select or book a token to view live queue position &amp; ML wait estimate.</p>
        </div>
      </section>
    </div>
  `;

  async function loadTrack(id) {
    if (!id) return;
    state.selectedTrackTokenId = Number(id);
    try {
      const tr = await api(`/api/v1/queues/tokens/${id}/track`);
      const qrPayload = `${window.location.origin}/api/v1/queues/tokens/${tr.token_id}/check-in?code=${tr.token_code}`;
      qs('#trackResultBox').innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <strong style="font-size:1.35rem;">${escapeHtml(tr.token_code)}</strong>
          ${statusBadgeHtml(tr.token_status)}
        </div>
        <div class="qr-ticket-wrap">
          <div style="display:flex;flex-direction:column;gap:5px;font-size:0.86rem;">
            <p><strong>Currently Serving:</strong> #${tr.current_serving_number}</p>
            <p><strong>People Ahead:</strong> ${tr.tokens_ahead}</p>
            <p><strong>ML Predicted Wait:</strong> ${tr.ml_predicted_wait_mins} mins</p>
            ${tr.counter_name ? `<p><strong>Counter:</strong> ${escapeHtml(tr.counter_name)}</p>` : ''}
            <div class="action-row" style="margin-top:8px;">
              <button class="btn-xs dark" id="qrCheckInBtn">Confirm QR Check-In</button>
            </div>
          </div>
          <div class="qr-box">
            ${renderQrSvg(qrPayload)}
            <span style="font-size:0.68rem;color:#68707d;font-weight:700;">SCAN AT KIOSK</span>
          </div>
        </div>
      `;
      qs('#qrCheckInBtn')?.addEventListener('click', async () => {
        try {
          await api(`/api/v1/queues/tokens/${id}/check-in`, { method: 'POST', body: { check_in_method: 'qr_scan' } });
          showToast('Customer checked in via QR!');
        } catch (err) {
          showToast(err.message, true);
        }
      });
    } catch (err) {
      qs('#trackResultBox').innerHTML = `<p>${escapeHtml(err.message)}</p>`;
    }
  }

  qs('#trackSelect')?.addEventListener('change', (e) => loadTrack(e.target.value));
  if (initialId) loadTrack(initialId);

  qs('#bookTokenForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const created = await api('/api/v1/queues/tokens/book', {
        method: 'POST',
        body: {
          queue_id: Number(fd.get('queue_id')),
          customer_name: fd.get('customer_name'),
          customer_phone: fd.get('customer_phone') || null,
          priority: Number(fd.get('priority')),
          notes: fd.get('notes') || null,
        },
      });
      state.selectedTrackTokenId = created.id;
      showToast(`Token ${created.token_code} booked! Est wait ${created.estimated_wait_mins}m`);
      await loadActiveBusinessContext();
      renderCurrentView();
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

/* ---------------- WALK-IN KIOSK ---------------- */
function renderWalkInKiosk(c) {
  c.innerHTML = `
    <section class="card" style="max-width:620px;">
      <div class="card-header"><span class="card-title">Reception / Kiosk Walk-In Token</span></div>
      <form id="walkInForm" class="form-grid">
        <div class="form-field full">
          <label>Open Queue</label>
          <select name="queue_id" required>
            ${state.queues.filter((q) => q.status === 'open').map((q) => `<option value="${q.id}">Queue #${q.id} (${q.prefix})</option>`).join('')}
          </select>
        </div>
        <div class="form-field">
          <label>Visitor Name</label>
          <input name="customer_name" required placeholder="Walk-in Customer" />
        </div>
        <div class="form-field">
          <label>Phone</label>
          <input name="customer_phone" placeholder="+92-300-5556677" />
        </div>
        <div class="form-field">
          <label>Kiosk ID</label>
          <input name="kiosk_identifier" value="KIOSK-LOBBY-01" />
        </div>
        <div class="form-field" style="justify-content:flex-end;">
          <label><input type="checkbox" name="is_senior_or_urgent" /> Senior / Urgent Priority</label>
        </div>
        <div class="form-field full">
          <button type="submit" class="btn-primary-pill">Print / Issue Walk-In Token</button>
        </div>
      </form>
    </section>
  `;
  qs('#walkInForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const tok = await api('/api/v1/queues/tokens/walk-in', {
        method: 'POST',
        body: {
          queue_id: Number(fd.get('queue_id')),
          customer_name: fd.get('customer_name'),
          customer_phone: fd.get('customer_phone') || null,
          kiosk_identifier: fd.get('kiosk_identifier'),
          is_senior_or_urgent: fd.get('is_senior_or_urgent') === 'on',
        },
      });
      showToast(`Issued walk-in token ${tok.token_code}`);
      await loadActiveBusinessContext();
      navigateTo('live-queue');
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

/* ---------------- BUSINESSES & BRANCHES ---------------- */
function renderBusinessesAndBranches(c) {
  c.innerHTML = `
    <div class="view-grid-2" style="margin-bottom:18px;">
      <section class="card">
        <div class="card-header"><span class="card-title">Register New Business</span></div>
        <form id="createBizForm" class="form-grid">
          <div class="form-field"><label>Business Name</label><input name="name" required placeholder="Apex Diagnostics" /></div>
          <div class="form-field"><label>Slug</label><input name="slug" required placeholder="apex-diagnostics" /></div>
          <div class="form-field">
            <label>Category</label>
            <select name="category_id">
              ${state.categories.map((cat) => `<option value="${cat.id}">${cat.name}</option>`).join('')}
            </select>
          </div>
          <div class="form-field"><label>Email</label><input type="email" name="email" required placeholder="info@apex.io" /></div>
          <div class="form-field"><label>Phone</label><input name="phone" required placeholder="+92-42-35001122" /></div>
          <div class="form-field"><label>Website</label><input name="website" placeholder="https://apex.example.com" /></div>
          <div class="form-field full"><button class="btn-primary-pill" type="submit">Register Business</button></div>
        </form>
      </section>

      <section class="card">
        <div class="card-header"><span class="card-title">Add Physical Branch</span></div>
        <form id="createBranchForm" class="form-grid">
          <div class="form-field"><label>Branch Name</label><input name="name" required placeholder="Johar Town Branch" /></div>
          <div class="form-field"><label>Branch Code</label><input name="code" required placeholder="JT-02" /></div>
          <div class="form-field full"><label>Address</label><input name="address_line" required placeholder="12-A Block H2, Johar Town" /></div>
          <div class="form-field"><label>City</label><input name="city" required value="Lahore" /></div>
          <div class="form-field"><label>Phone</label><input name="phone" required placeholder="+92-42-35009988" /></div>
          <div class="form-field full"><button class="btn-primary-pill" type="submit">Add Branch (Plan Quota Checked)</button></div>
        </form>
      </section>
    </div>

    <section class="card">
      <div class="card-header"><span class="card-title">Active Branches (${state.branches.length})</span></div>
      <table class="data-table">
        <thead><tr><th>Code</th><th>Branch Name</th><th>City</th><th>Address</th><th>Phone</th></tr></thead>
        <tbody>
          ${state.branches.map((b) => `<tr><td><strong>${b.code}</strong></td><td>${b.name}</td><td>${b.city}</td><td>${b.address_line}</td><td>${b.phone}</td></tr>`).join('')}
        </tbody>
      </table>
    </section>
  `;

  qs('#createBizForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const created = await api('/api/v1/businesses', {
        method: 'POST',
        body: {
          name: fd.get('name'),
          slug: fd.get('slug'),
          category_id: Number(fd.get('category_id')),
          email: fd.get('email'),
          phone: fd.get('phone'),
          website: fd.get('website') || null,
        },
      });
      state.activeBusinessId = created.id;
      showToast(`Registered ${created.name}`);
      await refreshGlobalData();
      renderCurrentView();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  qs('#createBranchForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api(`/api/v1/businesses/${state.activeBusinessId}/branches`, {
        method: 'POST',
        body: {
          name: fd.get('name'),
          code: String(fd.get('code')).toUpperCase(),
          address_line: fd.get('address_line'),
          city: fd.get('city'),
          phone: fd.get('phone'),
        },
      });
      showToast('Branch added!');
      await loadActiveBusinessContext();
      renderCurrentView();
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

/* ---------------- SERVICES & CATALOG ---------------- */
async function renderServicesView(c) {
  const svcCats = await api(`/api/v1/operations/businesses/${state.activeBusinessId}/service-categories`);
  c.innerHTML = `
    <div class="view-grid-2" style="margin-bottom:18px;">
      <section class="card">
        <div class="card-header"><span class="card-title">Add Service Category</span></div>
        <form id="svcCatForm" class="form-grid">
          <div class="form-field full"><label>Category Name</label><input name="name" required placeholder="Diagnostics" /></div>
          <div class="form-field full"><label>Description</label><input name="description" placeholder="Lab tests and imaging" /></div>
          <div class="form-field full"><button class="btn-primary-pill" type="submit">Create Category</button></div>
        </form>
      </section>
      <section class="card">
        <div class="card-header"><span class="card-title">Add Bookable Service</span></div>
        <form id="svcForm" class="form-grid">
          <div class="form-field">
            <label>Category</label>
            <select name="category_id" required>
              ${svcCats.map((sc) => `<option value="${sc.id}">${sc.name}</option>`).join('')}
            </select>
          </div>
          <div class="form-field"><label>Code</label><input name="code" required placeholder="LAB-CBC" /></div>
          <div class="form-field"><label>Name</label><input name="name" required placeholder="Complete Blood Count" /></div>
          <div class="form-field"><label>Duration (mins)</label><input type="number" name="avg_duration_mins" value="15" min="5" max="240" /></div>
          <div class="form-field"><label>Price (USD)</label><input type="number" step="0.01" name="price" value="25.00" /></div>
          <div class="form-field">
            <label>Auto-Enable at Branch</label>
            <select name="branch_id">${state.branches.map((b) => `<option value="${b.id}">${b.name}</option>`).join('')}</select>
          </div>
          <div class="form-field full"><button class="btn-primary-pill" type="submit">Save Service</button></div>
        </form>
      </section>
    </div>

    <section class="card">
      <div class="card-header"><span class="card-title">Service Catalog (${state.services.length})</span></div>
      <table class="data-table">
        <thead><tr><th>Code</th><th>Service</th><th>Duration</th><th>Buffer</th><th>Price</th></tr></thead>
        <tbody>
          ${state.services.map((s) => `<tr><td><strong>${s.code}</strong></td><td>${s.name}</td><td>${s.avg_duration_mins}m</td><td>${s.buffer_mins}m</td><td>$${s.price}</td></tr>`).join('')}
        </tbody>
      </table>
    </section>
  `;

  qs('#svcCatForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api(`/api/v1/operations/businesses/${state.activeBusinessId}/service-categories`, {
        method: 'POST',
        body: { name: fd.get('name'), description: fd.get('description') || null },
      });
      showToast('Service category created');
      renderCurrentView();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  qs('#svcForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const svc = await api(`/api/v1/operations/businesses/${state.activeBusinessId}/services`, {
        method: 'POST',
        body: {
          category_id: Number(fd.get('category_id')),
          name: fd.get('name'),
          code: String(fd.get('code')).toUpperCase(),
          avg_duration_mins: Number(fd.get('avg_duration_mins')),
          buffer_mins: 5,
          price: Number(fd.get('price')),
        },
      });
      const brId = fd.get('branch_id');
      if (brId) {
        await api(`/api/v1/operations/branches/${brId}/services`, {
          method: 'POST',
          body: { service_id: svc.id, is_available: true },
        });
      }
      showToast('Service created & linked to branch');
      await loadActiveBusinessContext();
      renderCurrentView();
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

/* ---------------- STAFF & SHIFTS ---------------- */
async function renderStaffView(c) {
  const staffList = await api(`/api/v1/operations/businesses/${state.activeBusinessId}/staff`);
  c.innerHTML = `
    <div class="view-grid-2">
      <section class="card">
        <div class="card-header"><span class="card-title">Staff Directory (${staffList.length})</span></div>
        <table class="data-table">
          <thead><tr><th>Emp Code</th><th>Title</th><th>Status</th></tr></thead>
          <tbody>
            ${staffList.map((s) => `<tr><td><strong>${s.employee_code}</strong></td><td>${s.job_title}</td><td>${s.is_available ? 'Available' : 'Off Duty'}</td></tr>`).join('')}
          </tbody>
        </table>
      </section>
      <section class="card">
        <div class="card-header"><span class="card-title">Schedule Staff Shift</span></div>
        <form id="shiftForm" class="form-grid">
          <div class="form-field">
            <label>Staff Member</label>
            <select name="staff_id">${staffList.map((s) => `<option value="${s.id}">${s.employee_code} — ${s.job_title}</option>`).join('')}</select>
          </div>
          <div class="form-field">
            <label>Branch</label>
            <select name="branch_id">${state.branches.map((b) => `<option value="${b.id}">${b.name}</option>`).join('')}</select>
          </div>
          <div class="form-field"><label>Date</label><input type="date" name="shift_date" value="${new Date().toISOString().slice(0, 10)}" required /></div>
          <div class="form-field"><label>Start</label><input type="time" name="start_time" value="09:00" required /></div>
          <div class="form-field"><label>End</label><input type="time" name="end_time" value="17:00" required /></div>
          <div class="form-field full"><button type="submit" class="btn-primary-pill">Save Shift</button></div>
        </form>
      </section>
    </div>
  `;
  qs('#shiftForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api(`/api/v1/operations/staff/${fd.get('staff_id')}/shifts`, {
        method: 'POST',
        body: {
          branch_id: Number(fd.get('branch_id')),
          shift_date: fd.get('shift_date'),
          start_time: fd.get('start_time') + ':00',
          end_time: fd.get('end_time') + ':00',
        },
      });
      showToast('Shift scheduled');
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

/* ---------------- HOURS & COUNTERS ---------------- */
async function renderSchedulesAndCounters(c) {
  const brId = state.branches[0]?.id;
  const [hours, counters] = brId
    ? await Promise.all([
        api(`/api/v1/businesses/branches/${brId}/working-hours`),
        api(`/api/v1/businesses/branches/${brId}/counters`),
      ])
    : [[], []];
  const dayNames = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

  c.innerHTML = `
    <div class="view-grid-2">
      <section class="card">
        <div class="card-header"><span class="card-title">Branch Working Hours (${state.branches[0]?.name || ''})</span></div>
        <table class="data-table">
          <thead><tr><th>Day</th><th>Open</th><th>Close</th><th>Status</th></tr></thead>
          <tbody>
            ${hours.map((h) => `<tr><td>${dayNames[h.day_of_week]}</td><td>${h.open_time}</td><td>${h.close_time}</td><td>${h.is_closed ? 'Closed' : 'Open'}</td></tr>`).join('')}
          </tbody>
        </table>
      </section>

      <section class="card">
        <div class="card-header"><span class="card-title">Service Counters / Rooms</span></div>
        <form id="counterForm" class="form-grid" style="margin-bottom:16px;">
          <div class="form-field"><label>Counter Name</label><input name="name" required placeholder="Desk 2" /></div>
          <div class="form-field"><label>Code</label><input name="counter_code" required placeholder="DSK-02" /></div>
          <div class="form-field full"><button class="btn-primary-pill" type="submit">Add Counter</button></div>
        </form>
        <table class="data-table">
          <thead><tr><th>Code</th><th>Name</th><th>Active</th></tr></thead>
          <tbody>
            ${counters.map((ct) => `<tr><td><strong>${ct.counter_code}</strong></td><td>${ct.name}</td><td>${ct.is_active ? 'Yes' : 'No'}</td></tr>`).join('')}
          </tbody>
        </table>
      </section>
    </div>
  `;

  qs('#counterForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api(`/api/v1/businesses/branches/${brId}/counters`, {
        method: 'POST',
        body: { name: fd.get('name'), counter_code: String(fd.get('counter_code')).toUpperCase() },
      });
      showToast('Counter created');
      renderCurrentView();
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

/* ---------------- SUBSCRIPTION PLANS ---------------- */
function renderSubscriptionPlans(c) {
  const currentCode = state.activeSubscription?.plan?.code;
  c.innerHTML = `
    <div style="margin-bottom:16px;" class="card">
      <div class="card-header">
        <span class="card-title">Monthly SaaS Plans — Coupon Support (Try <code>LAUNCH20</code>)</span>
        <input id="couponInput" class="pill-select" placeholder="Promo coupon (e.g. LAUNCH20)" value="LAUNCH20"/>
      </div>
    </div>
    <div class="view-grid-3">
      ${state.plans
        .map(
          (p) => `
        <section class="${p.code === currentCode ? 'card-dark' : 'card'}">
          <div class="card-header">
            <span class="card-title">${p.name}</span>
            <strong>$${p.monthly_price}/mo</strong>
          </div>
          <p class="card-subtitle" style="margin-bottom:14px;">${p.description || ''}</p>
          <ul class="overview-list" style="margin-bottom:18px; ${p.code === currentCode ? 'color:#d1d5db;' : ''}">
            <li>Up to ${p.max_branches} branch(es)</li>
            <li>Up to ${p.max_staff} staff members</li>
            <li>${p.max_daily_tokens} daily tokens</li>
            <li>Analytics: ${p.analytics_enabled ? 'Included' : 'Locked'}</li>
          </ul>
          <button class="${p.code === currentCode ? 'btn-secondary-pill' : 'full-btn'}" data-subscribe-plan="${p.code}">
            ${p.code === currentCode ? 'Current Active Plan' : `Switch to ${p.name}`}
          </button>
        </section>
      `
        )
        .join('')}
    </div>
  `;

  qsa('[data-subscribe-plan]').forEach((b) =>
    b.addEventListener('click', async () => {
      try {
        await api(`/api/v1/billing/businesses/${state.activeBusinessId}/subscribe`, {
          method: 'POST',
          body: {
            plan_code: b.getAttribute('data-subscribe-plan'),
            coupon_code: qs('#couponInput').value.trim() || null,
            auto_renew: true,
          },
        });
        showToast('Subscription updated & invoice issued!');
        await loadActiveBusinessContext();
        renderCurrentView();
      } catch (err) {
        showToast(err.message, true);
      }
    })
  );
}

/* ---------------- BILLING & INVOICES ---------------- */
async function renderBillingAndInvoices(c) {
  let invoices = [];
  try {
    invoices = await api(`/api/v1/billing/businesses/${state.activeBusinessId}/invoices`);
  } catch (err) {
    c.innerHTML = `<section class="card"><p>${err.message}</p></section>`;
    return;
  }
  c.innerHTML = `
    <section class="card">
      <div class="card-header"><span class="card-title">Subscription Invoices (${invoices.length})</span></div>
      <table class="data-table">
        <thead><tr><th>Invoice #</th><th>Due</th><th>Discount</th><th>Paid</th><th>Status</th><th>Action</th></tr></thead>
        <tbody>
          ${invoices
            .map(
              (inv) => `
            <tr>
              <td><strong>${inv.invoice_number}</strong></td>
              <td>$${inv.amount_due}</td>
              <td>$${inv.discount_amount}</td>
              <td>$${inv.amount_paid}</td>
              <td>${inv.status}</td>
              <td>${inv.status !== 'paid' ? `<button class="btn-xs dark" data-pay-inv="${inv.id}">Pay Now</button>` : 'Settled'}</td>
            </tr>
          `
            )
            .join('') || '<tr><td colspan="6">No invoices generated yet.</td></tr>'}
        </tbody>
      </table>
    </section>
  `;
  qsa('[data-pay-inv]').forEach((b) =>
    b.addEventListener('click', async () => {
      try {
        await api(`/api/v1/billing/invoices/${b.getAttribute('data-pay-inv')}/pay`, { method: 'POST', body: {} });
        showToast('Invoice paid!');
        renderCurrentView();
      } catch (err) {
        showToast(err.message, true);
      }
    })
  );
}

/* ---------------- MULTI-BRANCH ANALYTICS ---------------- */
async function renderMultiBranchAnalytics(c) {
  try {
    const data = await api(`/api/v1/analytics/businesses/${state.activeBusinessId}/multi-branch`);
    const maxBrTokens = Math.max(...data.branches.map((b) => b.total_tokens), 1);
    const totComp = data.branches.reduce((a, b) => a + b.completed_tokens, 0);
    const totWait = data.branches.reduce((a, b) => a + b.waiting_tokens, 0);
    const totServ = data.branches.reduce((a, b) => a + b.serving_tokens, 0);
    const totAll = Math.max(totComp + totWait + totServ, 1);
    const compDash = (226 * totComp) / totAll;
    const waitDash = (226 * totWait) / totAll;

    c.innerHTML = `
      <div class="view-grid-3" style="margin-bottom:18px;">
        <div class="card-dark"><div class="card-subtitle">Total Branches</div><div class="hero-num" style="margin-top:8px;">${data.total_branches}</div></div>
        <div class="card"><div class="card-subtitle">Total Tokens</div><div class="hero-num" style="margin-top:8px;">${data.total_tokens_across_branches}</div></div>
        <div class="card"><div class="card-subtitle">Overall Avg Wait</div><div class="hero-num" style="margin-top:8px;">${data.overall_avg_wait_mins}m</div></div>
      </div>

      <div class="view-grid-2" style="margin-bottom:18px;">
        <section class="card">
          <div class="card-header"><span class="card-title">Branch Volume Bar Chart</span><span class="card-subtitle">Tokens per branch</span></div>
          <svg viewBox="0 0 360 150" width="100%" height="150">
            <line x1="20" y1="120" x2="340" y2="120" stroke="#e5e7eb"/>
            ${data.branches
              .map((b, i) => {
                const bw = 42;
                const x = 44 + i * 95;
                const h = Math.max(12, (b.total_tokens / maxBrTokens) * 85);
                return `
                  <rect x="${x}" y="${120 - h}" width="${bw}" height="${h}" rx="8" fill="#111318"/>
                  <text x="${x + bw / 2}" y="${113 - h}" text-anchor="middle" font-size="10" font-weight="700" fill="#111318">${b.total_tokens}</text>
                  <text x="${x + bw / 2}" y="137" text-anchor="middle" font-size="9.5" fill="#68707d">${b.branch_name.slice(0, 11)}</text>
                `;
              })
              .join('')}
          </svg>
        </section>

        <section class="card">
          <div class="card-header"><span class="card-title">Status Distribution Donut</span><span class="card-subtitle">${totAll} active/served</span></div>
          <div class="radial-wrap">
            <ul class="overview-list">
              <li>Completed: ${totComp}</li>
              <li>Waiting / Called: ${totWait}</li>
              <li>Serving Now: ${totServ}</li>
            </ul>
            <svg width="104" height="104" viewBox="0 0 90 90">
              <circle cx="45" cy="45" r="36" fill="none" stroke="#e5e7eb" stroke-width="10"/>
              <circle cx="45" cy="45" r="36" fill="none" stroke="#111318" stroke-width="10"
                stroke-dasharray="${compDash} ${226 - compDash}" transform="rotate(-90 45 45)"/>
              <circle cx="45" cy="45" r="36" fill="none" stroke="#68707d" stroke-width="10"
                stroke-dasharray="${waitDash} ${226 - waitDash}" stroke-dashoffset="${-compDash}" transform="rotate(-90 45 45)"/>
              <text x="45" y="49" text-anchor="middle" font-size="13" font-weight="800" fill="#111318">${Math.round((totComp / totAll) * 100)}%</text>
            </svg>
          </div>
        </section>
      </div>

      <section class="card">
        <div class="card-header"><span class="card-title">Branch Breakdown</span></div>
        <table class="data-table">
          <thead><tr><th>Branch</th><th>Total</th><th>Waiting</th><th>Serving</th><th>Completed</th><th>No-Show</th><th>Avg Wait</th><th>Rating</th></tr></thead>
          <tbody>
            ${data.branches.map((b) => `<tr><td><strong>${b.branch_name}</strong></td><td>${b.total_tokens}</td><td>${b.waiting_tokens}</td><td>${b.serving_tokens}</td><td>${b.completed_tokens}</td><td>${b.no_show_tokens}</td><td>${b.avg_estimated_wait_mins}m</td><td>${b.avg_rating ?? '—'}</td></tr>`).join('')}
          </tbody>
        </table>
      </section>
    `;
  } catch (err) {
    c.innerHTML = `
      <section class="card-dark">
        <div class="card-header"><span class="card-title">Premium Multi-Branch Analytics</span></div>
        <p class="card-subtitle" style="margin-bottom:16px;">${err.message}</p>
        <button class="btn-secondary-pill" id="upgradeForAnalyticsBtn">Upgrade Subscription Plan</button>
      </section>
    `;
    qs('#upgradeForAnalyticsBtn').addEventListener('click', () => navigateTo('plans'));
  }
}

/* ---------------- ML WAIT-TIME PREDICTOR ---------------- */
function renderMLPredictor(c) {
  c.innerHTML = `
    <div class="view-grid-2">
      <section class="card">
        <div class="card-header"><span class="card-title">ML Wait-Time Inference (RandomForestRegressor)</span></div>
        <form id="mlForm" class="form-grid">
          <div class="form-field"><label>People Ahead in Queue</label><input type="number" name="queue_length_ahead" value="7" min="0" max="500" /></div>
          <div class="form-field"><label>Active Counters</label><input type="number" name="active_counters" value="2" min="1" max="50" /></div>
          <div class="form-field"><label>Avg Service Duration (mins)</label><input type="number" step="0.5" name="avg_service_duration_mins" value="15" min="2" max="240" /></div>
          <div class="form-field"><label>Hour of Day (0-23)</label><input type="number" name="hour_of_day" value="11" min="0" max="23" /></div>
          <div class="form-field"><label>Day of Week (0=Mon..6=Sun)</label><input type="number" name="day_of_week" value="2" min="0" max="6" /></div>
          <div class="form-field" style="justify-content:flex-end;"><label><input type="checkbox" name="is_holiday_eve" /> Holiday Eve Rush</label></div>
          <div class="form-field full"><button type="submit" class="btn-primary-pill">Run Wait-Time Prediction</button></div>
        </form>
      </section>

      <section class="card-dark">
        <div class="card-header"><span class="card-title">Prediction Output</span></div>
        <div id="mlOutputBox">
          <p class="card-subtitle">Active Model: ${state.mlModel ? `${state.mlModel.algorithm} (${state.mlModel.version}) · R² ${state.mlModel.r2_score}` : 'Ready'}</p>
          <p style="margin-top:14px;color:#d1d5db;">Submit queue parameters on the left to execute live synchronous scikit-learn inference.</p>
        </div>
      </section>
    </div>
  `;

  qs('#mlForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const pred = await api('/api/v1/ml/predict-wait-time', {
        method: 'POST',
        body: {
          queue_length_ahead: Number(fd.get('queue_length_ahead')),
          active_counters: Number(fd.get('active_counters')),
          avg_service_duration_mins: Number(fd.get('avg_service_duration_mins')),
          hour_of_day: Number(fd.get('hour_of_day')),
          day_of_week: Number(fd.get('day_of_week')),
          is_holiday_eve: fd.get('is_holiday_eve') === 'on',
        },
      });
      qs('#mlOutputBox').innerHTML = `
        <div class="hero-num">${pred.predicted_wait_mins} <span style="font-size:1rem;font-weight:500;">mins</span></div>
        <p class="card-subtitle" style="margin-top:8px;">Confidence Interval: ${pred.confidence_interval_mins[0]} – ${pred.confidence_interval_mins[1]} mins</p>
        <p class="card-subtitle" style="margin-top:6px;">Model: ${pred.algorithm} (${pred.model_version})</p>
      `;
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

/* ---------------- FEEDBACK & NOTIFICATIONS ---------------- */
function renderFeedbackView(c) {
  const completedTokens = state.tokens.filter((t) => t.status === 'completed');
  c.innerHTML = `
    <section class="card" style="max-width:600px;">
      <div class="card-header"><span class="card-title">Submit Post-Service Feedback</span></div>
      <form id="fbForm" class="form-grid">
        <div class="form-field full">
          <label>Completed Token</label>
          <select name="token_id" required>
            ${completedTokens.map((t) => `<option value="${t.id}">${t.token_code} — ${t.customer_name}</option>`).join('') || '<option value="">No completed tokens yet</option>'}
          </select>
        </div>
        <div class="form-field"><label>Overall Rating (1-5)</label><input type="number" name="rating" min="1" max="5" value="5" /></div>
        <div class="form-field"><label>Wait Satisfaction (1-5)</label><input type="number" name="wait_satisfaction" min="1" max="5" value="5" /></div>
        <div class="form-field full"><label>Comment</label><textarea name="comment" rows="3" placeholder="Fast and seamless check-in!"></textarea></div>
        <div class="form-field full"><button type="submit" class="btn-primary-pill">Submit Feedback</button></div>
      </form>
    </section>
  `;
  qs('#fbForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const tid = fd.get('token_id');
    if (!tid) return showToast('Complete a token first before submitting feedback', true);
    try {
      await api(`/api/v1/tokens/${tid}/feedback`, {
        method: 'POST',
        body: {
          rating: Number(fd.get('rating')),
          wait_satisfaction: Number(fd.get('wait_satisfaction')),
          comment: fd.get('comment') || null,
        },
      });
      showToast('Feedback recorded!');
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

async function renderNotificationsView(c) {
  let notifs = [];
  try {
    notifs = await api('/api/v1/notifications/me');
  } catch {
    notifs = [];
  }
  c.innerHTML = `
    <section class="card">
      <div class="card-header"><span class="card-title">Async Dispatched Notifications (${notifs.length})</span></div>
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Channel</th><th>Recipient</th><th>Message</th><th>Status</th></tr></thead>
          <tbody>
            ${notifs.map((n) => `<tr><td>${escapeHtml(n.channel)}</td><td>${escapeHtml(n.recipient)}</td><td>${escapeHtml(n.message)}</td><td>${statusBadgeHtml(n.status)}</td></tr>`).join('') || '<tr><td colspan="4"><div class="empty-state">No notifications for current user yet.</div></td></tr>'}
          </tbody>
        </table>
      </div>
    </section>
  `;
}

/* ---------------- DATABASE SCHEMA EXPLORER ---------------- */
async function renderSchemaExplorer(c) {
  const info = await api('/api/v1/system/schema');
  c.innerHTML = `
    <section class="card" style="margin-bottom:18px;">
      <div class="card-header">
        <span class="card-title">Relational Database Schema Explorer (${info.table_count} Connected Tables)</span>
        <span class="token-code-pill">SQLAlchemy 2.0 ORM</span>
      </div>
      <div class="schema-grid">
        ${info.tables
          .map(
            (t) => `
          <div class="schema-card">
            <div style="font-weight:700;font-size:0.84rem;margin-bottom:4px;">${escapeHtml(t.name)}</div>
            <div class="card-subtitle">${t.columns} columns · ${t.foreign_keys} FK links</div>
          </div>
        `
          )
          .join('')}
      </div>
    </section>
  `;
}

/* ---------------- ACCOUNT & PERSONA SWITCHER ---------------- */
function renderAuthAndAccount(c) {
  c.innerHTML = `
    <div class="view-grid-2" style="margin-bottom:18px;">
      <section class="card-dark">
        <div class="card-header">
          <span class="card-title">Active Session &amp; Demo Personas</span>
          <button id="logoutBtn" class="btn-xs" type="button">Sign Out</button>
        </div>
        <p class="card-subtitle" style="margin-bottom:14px;">
          Signed in as <strong>${escapeHtml(state.user ? `${state.user.full_name} (${state.user.role?.name})` : 'Guest')}</strong>.
          Switch roles to preview role-tailored navigation and RBAC permissions.
        </p>
        <div class="action-row">
          <button class="btn-secondary-pill" data-demo="owner@careplus.io|OwnerPass123!">Business Owner</button>
          <button class="btn-secondary-pill" data-demo="staff@careplus.io|StaffPass123!">Branch Staff</button>
          <button class="btn-secondary-pill" data-demo="customer@example.com|CustomerPass123!">Customer</button>
          <button class="btn-secondary-pill" data-demo="admin@queless.io|AdminPass123!">Super Admin</button>
        </div>
      </section>

      <section class="card">
        <div class="card-header"><span class="card-title">Sign In</span></div>
        <form id="customLoginForm" class="form-grid">
          <div class="form-field full"><label>Email</label><input type="email" name="email" required /></div>
          <div class="form-field full"><label>Password</label><input type="password" name="password" required /></div>
          <div class="form-field full"><button type="submit" class="btn-primary-pill">Sign In</button></div>
        </form>
      </section>
    </div>

    <section class="card" style="max-width:620px;">
      <div class="card-header"><span class="card-title">Create New Account</span></div>
      <form id="registerForm" class="form-grid">
        <div class="form-field"><label>Full Name</label><input name="full_name" required placeholder="Ayesha Khan" /></div>
        <div class="form-field"><label>Email</label><input type="email" name="email" required placeholder="ayesha@example.com" /></div>
        <div class="form-field"><label>Phone</label><input name="phone" placeholder="+92-300-1234567" /></div>
        <div class="form-field">
          <label>Account Role</label>
          <select name="role_name">
            <option value="customer">Customer</option>
            <option value="business_owner">Business Owner</option>
          </select>
        </div>
        <div class="form-field full"><label>Password (min 8 chars)</label><input type="password" name="password" minlength="8" required /></div>
        <div class="form-field full"><button type="submit" class="btn-primary-pill">Create Account &amp; Sign In</button></div>
      </form>
    </section>
  `;
  qs('#logoutBtn')?.addEventListener('click', async () => {
    try {
      await api('/api/v1/auth/logout', { method: 'POST' });
    } catch {
      // Ignore if already expired
    }
    state.token = '';
    state.user = null;
    localStorage.removeItem('queless_token');
    updateHeaderUser();
    applyRoleNavigation();
    showToast('Signed out and revoked active sessions');
    renderCurrentView();
  });
  qsa('[data-demo]').forEach((b) =>
    b.addEventListener('click', async () => {
      const [em, pw] = b.getAttribute('data-demo').split('|');
      try {
        await loginWith(em, pw);
        showToast(`Switched to ${em}`);
        await refreshGlobalData();
        navigateTo('dashboard');
      } catch (err) {
        showToast(err.message, true);
      }
    })
  );
  qs('#customLoginForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await loginWith(fd.get('email'), fd.get('password'));
      showToast('Signed in!');
      await refreshGlobalData();
      navigateTo('dashboard');
    } catch (err) {
      showToast(err.message, true);
    }
  });
  qs('#registerForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const email = String(fd.get('email'));
    const password = String(fd.get('password'));
    try {
      await api('/api/v1/auth/register', {
        method: 'POST',
        body: {
          full_name: fd.get('full_name'),
          email,
          phone: fd.get('phone') || null,
          password,
          role_name: fd.get('role_name'),
        },
      });
      await loginWith(email, password);
      showToast('Account created and signed in!');
      await refreshGlobalData();
      navigateTo('dashboard');
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

bootstrap();
