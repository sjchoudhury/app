/**
 * sidebar.js — FinRecon Shared Sidebar Component
 * Drop-in: add <script src="/static/sidebar.js"></script> to any page <head>.
 * Automatically hides the page's existing <header>/<nav>, injects sidebar CSS,
 * mounts the sidebar, fetches user info, and handles logout.
 */
(function () {
  'use strict';

  const SIDEBAR_W = '232px';
  const CURRENT = window.location.pathname;

  const NAV_LINKS = [
    { path: '/dashboard',  icon: '▦',  label: 'Dashboard' },
    { path: '/clients',    icon: '⬡',  label: 'Clients',      badge: 'NEW' },
  ];
  const TOOL_LINKS = [
    { path: '/gst',        icon: '◈',  label: 'GST Recon',    accent: 'green' },
    { path: '/bank',       icon: '◉',  label: 'Bank Recon',   accent: 'blue'  },
    { path: '/payment',    icon: '⬡',  label: 'Payment Recon',accent: 'purple'},
  ];
  const BOTTOM_LINKS = [
    { path: '/runs',       icon: '≡',  label: 'Run History' },
    { path: '/profile',    icon: '○',  label: 'Settings' },
  ];

  // ── Inject CSS ────────────────────────────────────────────────────────────
  const CSS = `
  :root {
    --sb-w: ${SIDEBAR_W};
    --sb-bg: #ffffff;
    --sb-border: #dde3ee;
    --sb-t1: #0f172a;
    --sb-t2: #475569;
    --sb-t3: #94a3b8;
    --sb-green: #16a34a;
    --sb-green-l: #dcfce7;
    --sb-blue: #2563eb;
    --sb-blue-l: #dbeafe;
    --sb-purple: #7c3aed;
    --sb-purple-l: #ede9fe;
    --sb-bg-page: #e8edf5;
    --sb-hover: #f1f5f9;
    --sb-active-bg: #f0fdf4;
  }

  /* Hide existing top header/nav so sidebar takes over */
  body > header,
  body > nav,
  .header-inner,
  nav.top-nav {
    display: none !important;
  }

  /* App shell */
  body {
    padding-left: var(--sb-w) !important;
    min-height: 100vh;
  }

  /* The sidebar itself */
  #fr-sidebar {
    position: fixed;
    top: 0; left: 0;
    width: var(--sb-w);
    height: 100vh;
    background: var(--sb-bg);
    border-right: 1px solid var(--sb-border);
    display: flex;
    flex-direction: column;
    z-index: 999;
    overflow: hidden;
    box-shadow: 1px 0 8px rgba(15,23,42,.04);
  }

  /* Logo */
  .sb-logo {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 18px 16px 16px;
    border-bottom: 1px solid var(--sb-border);
    text-decoration: none;
    flex-shrink: 0;
  }
  .sb-logo-mark {
    width: 34px; height: 34px;
    background: linear-gradient(135deg, #16a34a, #14532d);
    color: #fff;
    border-radius: 9px;
    display: flex; align-items: center; justify-content: center;
    font-family: 'JetBrains Mono', monospace;
    font-size: 12px; font-weight: 700;
    flex-shrink: 0;
    box-shadow: 0 2px 8px rgba(22,163,74,.25);
  }
  .sb-logo-text { display: flex; flex-direction: column; gap: 1px; }
  .sb-logo-name {
    font-size: 15px; font-weight: 800;
    color: var(--sb-t1); letter-spacing: -.025em; line-height: 1;
    font-family: 'Inter', sans-serif;
  }
  .sb-logo-sub {
    font-family: 'JetBrains Mono', monospace;
    font-size: 8px; color: var(--sb-t3);
    letter-spacing: .1em; text-transform: uppercase;
  }

  /* Client selector */
  .sb-client-selector {
    margin: 10px 10px 4px;
    background: var(--sb-bg-page);
    border: 1px solid var(--sb-border);
    border-radius: 9px;
    padding: 8px 10px;
    cursor: pointer;
    transition: all .15s;
    text-decoration: none;
    display: block;
  }
  .sb-client-selector:hover { border-color: #c0cfe0; background: #e2e8f0; }
  .sb-client-label {
    font-family: 'JetBrains Mono', monospace;
    font-size: 8px; color: var(--sb-t3);
    letter-spacing: .1em; text-transform: uppercase; margin-bottom: 3px;
  }
  .sb-client-name {
    font-size: 12px; font-weight: 700; color: var(--sb-t1);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .sb-client-count {
    font-family: 'JetBrains Mono', monospace;
    font-size: 9px; color: var(--sb-t3); margin-top: 2px;
  }

  /* Nav sections */
  .sb-nav {
    flex: 1;
    overflow-y: auto;
    padding: 6px 0;
  }
  .sb-nav::-webkit-scrollbar { width: 3px; }
  .sb-nav::-webkit-scrollbar-track { background: transparent; }
  .sb-nav::-webkit-scrollbar-thumb { background: var(--sb-border); border-radius: 2px; }

  .sb-section-label {
    font-family: 'JetBrains Mono', monospace;
    font-size: 8px; font-weight: 600;
    color: var(--sb-t3); letter-spacing: .12em; text-transform: uppercase;
    padding: 8px 16px 4px;
  }

  .sb-link {
    display: flex; align-items: center; gap: 9px;
    padding: 8px 12px 8px 16px;
    margin: 1px 8px;
    border-radius: 8px;
    text-decoration: none;
    color: var(--sb-t2);
    font-size: 13px; font-weight: 500;
    font-family: 'Inter', sans-serif;
    transition: all .15s;
    position: relative;
  }
  .sb-link:hover { background: var(--sb-hover); color: var(--sb-t1); }
  .sb-link.active {
    background: var(--sb-active-bg);
    color: var(--sb-green);
    font-weight: 600;
  }
  .sb-link.active::before {
    content: '';
    position: absolute; left: 0; top: 4px; bottom: 4px;
    width: 3px; border-radius: 0 2px 2px 0;
    background: var(--sb-green);
  }
  .sb-link.active-blue  { background: var(--sb-blue-l);   color: var(--sb-blue);   font-weight: 600; }
  .sb-link.active-blue::before  { background: var(--sb-blue);   }
  .sb-link.active-purple{ background: var(--sb-purple-l); color: var(--sb-purple); font-weight: 600; }
  .sb-link.active-purple::before { background: var(--sb-purple); }

  .sb-link-icon {
    width: 28px; height: 28px;
    display: flex; align-items: center; justify-content: center;
    border-radius: 7px;
    font-size: 14px;
    flex-shrink: 0;
    background: transparent;
    transition: background .15s;
  }
  .sb-link:hover .sb-link-icon   { background: rgba(0,0,0,.04); }
  .sb-link.active .sb-link-icon  { background: rgba(22,163,74,.12); }
  .sb-link.active-blue .sb-link-icon   { background: rgba(37,99,235,.1); }
  .sb-link.active-purple .sb-link-icon { background: rgba(124,58,237,.1); }

  .sb-badge {
    margin-left: auto;
    font-family: 'JetBrains Mono', monospace;
    font-size: 8px; font-weight: 700;
    background: #dcfce7; color: #16a34a;
    border: 1px solid #bbf7d0;
    padding: 2px 5px; border-radius: 4px;
    letter-spacing: .04em;
  }

  .sb-divider {
    height: 1px; background: var(--sb-border);
    margin: 6px 12px;
  }

  /* User footer */
  .sb-footer {
    border-top: 1px solid var(--sb-border);
    padding: 12px;
    flex-shrink: 0;
  }
  .sb-user-row {
    display: flex; align-items: center; gap: 9px;
    padding: 8px 8px;
    border-radius: 9px;
    transition: background .15s;
  }
  .sb-user-row:hover { background: var(--sb-hover); }
  .sb-avatar {
    width: 32px; height: 32px;
    border-radius: 8px;
    background: linear-gradient(135deg, #2563eb, #1d4ed8);
    color: #fff;
    display: flex; align-items: center; justify-content: center;
    font-size: 12px; font-weight: 800;
    flex-shrink: 0;
  }
  .sb-user-info { flex: 1; min-width: 0; }
  .sb-user-name {
    font-size: 12px; font-weight: 700; color: var(--sb-t1);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .sb-user-role {
    font-family: 'JetBrains Mono', monospace;
    font-size: 9px; color: var(--sb-t3); text-transform: uppercase;
    letter-spacing: .06em;
  }

  .sb-logout-btn {
    width: 100%; margin-top: 6px;
    padding: 7px;
    border: 1px solid var(--sb-border);
    border-radius: 8px;
    background: transparent;
    color: var(--sb-t3);
    font-size: 11px; font-weight: 600;
    cursor: pointer;
    transition: all .15s;
    display: flex; align-items: center; justify-content: center; gap: 5px;
    font-family: 'Inter', sans-serif;
  }
  .sb-logout-btn:hover { background: #fee2e2; color: #dc2626; border-color: #fecaca; }

  /* Mobile — collapse sidebar to icon bar */
  @media (max-width: 768px) {
    :root { --sb-w: 56px; }
    .sb-logo-text, .sb-link span.sb-link-label,
    .sb-section-label, .sb-badge, .sb-client-selector .sb-client-name,
    .sb-client-selector .sb-client-count, .sb-client-selector .sb-client-label,
    .sb-user-info, .sb-logout-btn span { display: none !important; }
    .sb-logo { justify-content: center; padding: 14px 0; }
    .sb-link { justify-content: center; padding: 8px 0; margin: 1px 6px; }
    .sb-footer { padding: 8px 6px; }
    .sb-user-row { justify-content: center; }
    .sb-client-selector { padding: 8px; justify-content: center; }
    .sb-logout-btn { padding: 6px 0; }
  }
  `;

  function injectCSS() {
    const style = document.createElement('style');
    style.id = 'fr-sidebar-css';
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  // ── Build sidebar HTML ────────────────────────────────────────────────────
  function isActive(path, accent) {
    const match = CURRENT === path || (path !== '/' && CURRENT.startsWith(path));
    if (!match) return '';
    if (accent === 'blue')   return ' active-blue';
    if (accent === 'purple') return ' active-purple';
    return ' active';
  }

  function linkHTML(links) {
    return links.map(({ path, icon, label, badge, accent }) => `
      <a href="${path}" class="sb-link${isActive(path, accent)}">
        <span class="sb-link-icon">${icon}</span>
        <span class="sb-link-label">${label}</span>
        ${badge ? `<span class="sb-badge">${badge}</span>` : ''}
      </a>`).join('');
  }

  function buildSidebar(user, clientCount) {
    const initial = (user?.name || '?')[0].toUpperCase();
    const roleLabel = (user?.role || '').replace(/_/g, ' ');
    const companyName = user?.company_name || 'My Workspace';
    const plural = clientCount === 1 ? 'client' : 'clients';

    return `
    <div id="fr-sidebar">

      <a href="/dashboard" class="sb-logo">
        <div class="sb-logo-mark">FR</div>
        <div class="sb-logo-text">
          <div class="sb-logo-name">FinRecon</div>
          <div class="sb-logo-sub">Simplify Infotech</div>
        </div>
      </a>

      <a href="/clients" class="sb-client-selector">
        <div class="sb-client-label">Workspace</div>
        <div class="sb-client-name">${_esc(companyName)}</div>
        <div class="sb-client-count">${clientCount} ${plural}</div>
      </a>

      <nav class="sb-nav">
        ${linkHTML(NAV_LINKS)}
        <div class="sb-divider"></div>
        <div class="sb-section-label">Tools</div>
        ${linkHTML(TOOL_LINKS)}
        <div class="sb-divider"></div>
        ${linkHTML(BOTTOM_LINKS)}
      </nav>

      <div class="sb-footer">
        <div class="sb-user-row">
          <div class="sb-avatar">${initial}</div>
          <div class="sb-user-info">
            <div class="sb-user-name">${_esc(user?.name || 'User')}</div>
            <div class="sb-user-role">${roleLabel}</div>
          </div>
        </div>
        <button class="sb-logout-btn" id="sb-logout">
          ⏻ <span>Sign out</span>
        </button>
      </div>

    </div>`;
  }

  function _esc(str) {
    return String(str || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  }

  // ── Mount ─────────────────────────────────────────────────────────────────
  function mount(user, clientCount) {
    let root = document.getElementById('fr-sidebar');
    if (root) root.remove();

    const wrapper = document.createElement('div');
    wrapper.innerHTML = buildSidebar(user, clientCount);
    document.body.insertBefore(wrapper.firstElementChild, document.body.firstChild);

    document.getElementById('sb-logout')?.addEventListener('click', async () => {
      await fetch('/api/auth/logout', { method: 'POST' });
      window.location.href = '/';
    });
  }

  // ─────────────────────────────────────────────────────────────────────────
  // PROGRESS OVERLAY — auto-shown for all recon API calls via fetch intercept
  // ─────────────────────────────────────────────────────────────────────────

  const RECON_URLS = [
    '/api/bank-reconcile',
    '/api/reconcile',
    '/api/payment-reconcile',
  ];

  const STEPS = {
    '/api/bank-reconcile':    ['Reading bank statement', 'Parsing ERP ledger', 'Running match engine', 'AI analysis', 'Building Excel report'],
    '/api/reconcile':         ['Reading purchase register', 'Loading IMS data', 'Matching invoices', 'Vendor risk scoring', 'Building Excel report'],
    '/api/payment-reconcile': ['Reading gateway files', 'Loading Zoho Books data', 'Matching payments', 'Checking FX differences', 'Building Excel report'],
  };

  // Timings (ms) — step advances at these cumulative delays while waiting for server
  const STEP_DELAYS = [800, 2200, 4500, 8000, 14000];

  const PROGRESS_CSS = `
  #fr-progress-overlay {
    position: fixed; inset: 0; z-index: 9999;
    background: rgba(15,23,42,.52);
    backdrop-filter: blur(6px);
    display: flex; align-items: center; justify-content: center;
    opacity: 0; pointer-events: none;
    transition: opacity .25s ease;
  }
  #fr-progress-overlay.visible {
    opacity: 1; pointer-events: all;
  }
  #fr-progress-card {
    background: #ffffff;
    border-radius: 18px;
    box-shadow: 0 24px 64px rgba(15,23,42,.18), 0 2px 8px rgba(15,23,42,.1);
    padding: 32px 36px;
    width: 100%; max-width: 400px;
    animation: prg-in .3s cubic-bezier(.34,1.56,.64,1) both;
  }
  @keyframes prg-in { from{opacity:0;transform:scale(.93) translateY(12px)} to{opacity:1;transform:none} }
  #fr-progress-title {
    font-size: 16px; font-weight: 800; color: #0f172a;
    letter-spacing: -.03em; margin-bottom: 5px;
  }
  #fr-progress-sub {
    font-size: 12px; color: #94a3b8; margin-bottom: 24px;
    font-family: 'JetBrains Mono', monospace;
  }
  .prg-step {
    display: flex; align-items: center; gap: 12px;
    padding: 9px 0;
    border-bottom: 1px solid #f1f5f9;
    transition: all .2s;
  }
  .prg-step:last-child { border-bottom: none; }
  .prg-icon {
    width: 28px; height: 28px; border-radius: 8px; flex-shrink: 0;
    display: flex; align-items: center; justify-content: center;
    font-size: 13px;
    background: #f1f5f9; color: #94a3b8;
    transition: all .3s;
  }
  .prg-step.done   .prg-icon { background: #dcfce7; color: #16a34a; }
  .prg-step.active .prg-icon { background: #dbeafe; color: #2563eb; }
  .prg-step.error  .prg-icon { background: #fee2e2; color: #dc2626; }
  .prg-step-label {
    font-size: 13px; font-weight: 500; color: #94a3b8;
    transition: color .2s;
  }
  .prg-step.done   .prg-step-label { color: #475569; }
  .prg-step.active .prg-step-label { color: #0f172a; font-weight: 600; }
  .prg-step.error  .prg-step-label { color: #dc2626; }
  .prg-spinner {
    width: 14px; height: 14px; margin-left: auto; flex-shrink: 0;
    border: 2px solid #bfdbfe; border-top-color: #2563eb;
    border-radius: 50%; animation: spin .6s linear infinite;
    display: none;
  }
  .prg-step.active .prg-spinner { display: block; }
  @keyframes spin { to{transform:rotate(360deg)} }
  #fr-progress-bar-wrap {
    margin-top: 20px;
    background: #f1f5f9; border-radius: 6px; height: 5px; overflow: hidden;
  }
  #fr-progress-bar {
    height: 100%; border-radius: 6px;
    background: linear-gradient(90deg, #22c55e, #16a34a);
    width: 0%; transition: width .6s ease;
  }
  `;

  let _overlay = null, _timers = [], _stepEls = [];

  function _injectProgressCSS() {
    if (document.getElementById('fr-progress-css')) return;
    const s = document.createElement('style');
    s.id = 'fr-progress-css';
    s.textContent = PROGRESS_CSS;
    document.head.appendChild(s);
  }

  function _buildOverlay(steps) {
    if (!_overlay) {
      _overlay = document.createElement('div');
      _overlay.id = 'fr-progress-overlay';
      document.body.appendChild(_overlay);
    }
    const stepsHTML = steps.map((label, i) => `
      <div class="prg-step" id="prg-step-${i}">
        <div class="prg-icon" id="prg-icon-${i}">○</div>
        <span class="prg-step-label">${label}</span>
        <div class="prg-spinner"></div>
      </div>`).join('');

    _overlay.innerHTML = `<div id="fr-progress-card">
      <div id="fr-progress-title">Processing reconciliation</div>
      <div id="fr-progress-sub">Please wait — do not close this tab</div>
      ${stepsHTML}
      <div id="fr-progress-bar-wrap"><div id="fr-progress-bar"></div></div>
    </div>`;
    _stepEls = steps.map((_, i) => document.getElementById(`prg-step-${i}`));
  }

  function _setStep(i, total) {
    _stepEls.forEach((el, idx) => {
      el.classList.remove('active', 'done');
      const icon = document.getElementById(`prg-icon-${idx}`);
      if (idx < i)      { el.classList.add('done');   icon.textContent = '✓'; }
      else if (idx === i){ el.classList.add('active'); icon.textContent = '●'; }
      else               { icon.textContent = '○'; }
    });
    const bar = document.getElementById('fr-progress-bar');
    if (bar) bar.style.width = `${Math.round((i / (total - 1)) * 85)}%`;
  }

  function _showProgress(url) {
    _injectProgressCSS();
    const key   = Object.keys(STEPS).find(k => url.includes(k)) || '/api/bank-reconcile';
    const steps = STEPS[key];
    _buildOverlay(steps);
    _clearTimers();
    _overlay.classList.add('visible');
    _setStep(0, steps.length);
    STEP_DELAYS.forEach((delay, i) => {
      if (i >= steps.length) return;
      const t = setTimeout(() => _setStep(i, steps.length), delay);
      _timers.push(t);
    });
  }

  function _completeProgress() {
    _clearTimers();
    if (!_overlay) return;
    // Mark all done
    _stepEls.forEach((el, i) => {
      el.classList.remove('active');
      el.classList.add('done');
      const icon = document.getElementById(`prg-icon-${i}`);
      if (icon) icon.textContent = '✓';
    });
    const bar = document.getElementById('fr-progress-bar');
    if (bar) bar.style.width = '100%';
    const title = document.getElementById('fr-progress-title');
    if (title) { title.textContent = 'Done ✓'; title.style.color = '#16a34a'; }
    const sub = document.getElementById('fr-progress-sub');
    if (sub) sub.textContent = 'Reconciliation complete';
    setTimeout(() => {
      if (_overlay) _overlay.classList.remove('visible');
    }, 900);
  }

  function _errorProgress(msg) {
    _clearTimers();
    if (!_overlay) return;
    const active = _stepEls.find(el => el.classList.contains('active'));
    if (active) { active.classList.remove('active'); active.classList.add('error'); }
    const title = document.getElementById('fr-progress-title');
    if (title) { title.textContent = 'Error'; title.style.color = '#dc2626'; }
    const sub = document.getElementById('fr-progress-sub');
    if (sub) sub.textContent = msg || 'Something went wrong';
    setTimeout(() => {
      if (_overlay) _overlay.classList.remove('visible');
    }, 2500);
  }

  function _clearTimers() {
    _timers.forEach(clearTimeout);
    _timers = [];
  }

  // ── Fetch interceptor ─────────────────────────────────────────────────────
  const _origFetch = window.fetch.bind(window);
  window.fetch = async function(input, init) {
    const url = (typeof input === 'string' ? input : input?.url) || '';
    const isRecon = RECON_URLS.some(u => url.includes(u))
                    && (init?.method || 'GET').toUpperCase() === 'POST'
                    && !url.includes('/download');  // don't intercept download calls
    if (isRecon) _showProgress(url);
    try {
      const result = await _origFetch(input, init);
      if (isRecon) {
        if (result.ok) _completeProgress();
        else           _errorProgress(`Server error ${result.status}`);
      }
      return result;
    } catch (err) {
      if (isRecon) _errorProgress(err?.message || 'Network error');
      throw err;
    }
  };

  // Expose for manual control if needed
  window.FinRecon = window.FinRecon || {};
  window.FinRecon.progress = { show: _showProgress, complete: _completeProgress, error: _errorProgress };

  // ── Init ──────────────────────────────────────────────────────────────────
  async function init() {
    injectCSS();

    let user = null;
    let clientCount = 0;

    try {
      const res = await fetch('/api/auth/me');
      if (!res.ok) { window.location.href = '/login'; return; }
      user = await res.json();
    } catch (e) {
      // offline preview — render skeleton
    }

    try {
      const res = await fetch('/api/clients');
      if (res.ok) {
        const data = await res.json();
        clientCount = (data.clients || []).length;
      }
    } catch (_) {}

    mount(user, clientCount);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

// ── BANK PAGE HELPERS (for badge) ─────────────────────────────

window.showCornerBadge = function(name, period){
  const badge = document.getElementById('cornerBadge');
  const nameEl = document.getElementById('cbName');
  const periodEl = document.getElementById('cbPeriod');

  if(!badge || !nameEl || !periodEl) return;

  nameEl.textContent = name || '';
  periodEl.textContent = period || '';

  if(!badge.classList.contains('has-data')){
    badge.classList.add('has-data');
  }
};

window.derivePeriodLabel = function(raw, from, to){
  if(from && to){
    return `${from} → ${to}`;
  }
  return raw || '';
};

})();
