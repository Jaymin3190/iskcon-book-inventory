const state = { token: localStorage.getItem('tk') || '', user: null, activeTab: 'dashboard', profile: 'marathon', profileLabel: 'Marathon', profileOptions: [], books: [], scCountId: null, cart: [], distributorSales: [], distributorSummary: [], distributorCashReceipts: [], locations: [], posDistributors: [], zones: [], zoneDistributors: [], auditRows: [], stockRows: [], damagedRows: [], payZoneAdmins: [], payPendingRows: [], payPendingPicked: new Set(), invoicePdf: null, dailyZoneDays: 14, salesSummary: null, reportZoneId: null, reportPreset: 'this_month', reportFrom: '', reportTo: '', bankOverview: null };

function esc(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }

function hasRole(role) {
  const user = state.user;
  return Boolean(user && user.role === role);
}

function hasAnyRole(...roles) { return roles.some(hasRole); }

async function api(path, opts = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (state.token) headers['Authorization'] = 'Bearer ' + state.token;
  const res = await fetch(path, { headers, ...opts, body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (res.status === 401 && !opts.public) { logout(); throw new Error('Session expired'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = Array.isArray(data.detail)
      ? data.detail.map(d => `${Array.isArray(d.loc) ? d.loc.join('.') + ': ' : ''}${d.msg}`).join('; ')
      : (data.detail || res.statusText);
    throw new Error(msg);
  }
  return data;
}

function newRequestId() {
  if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
  return `req-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

const submitLocks = new Set();

function beginSubmit(key, buttonId, loadingLabel = 'Saving…') {
  if (submitLocks.has(key)) return false;
  submitLocks.add(key);
  const button = document.getElementById(buttonId);
  if (button) {
    button.dataset.originalHtml = button.innerHTML;
    button.classList.add('is-loading');
    button.disabled = true;
    button.innerHTML = `<span>${esc(loadingLabel)}</span>`;
  }
  return true;
}

function endSubmit(key, buttonId) {
  submitLocks.delete(key);
  const button = document.getElementById(buttonId);
  if (!button) return;
  button.classList.remove('is-loading');
  if (button.dataset.originalHtml !== undefined) {
    button.innerHTML = button.dataset.originalHtml;
    delete button.dataset.originalHtml;
  }
  button.disabled = false;
}

const TABS = [
  { id: 'dashboard', label: 'Dashboard', roles: ['super_admin', 'zone_admin', 'distributor', 'temple'] },
  { id: 'books', label: 'Books', roles: ['super_admin', 'zone_admin', 'temple'] },
  { id: 'stock', label: 'Stock', roles: ['super_admin', 'zone_admin', 'distributor', 'temple'] },
  { id: 'transfers', label: 'Transfers', roles: ['super_admin', 'zone_admin', 'temple'] },
  { id: 'purchases', label: 'Purchases', roles: ['super_admin', 'temple'] },
  { id: 'returns', label: 'Returns', roles: ['super_admin', 'zone_admin', 'temple'] },
  { id: 'pos', label: 'POS Billing', roles: ['super_admin', 'zone_admin', 'distributor', 'temple'] },
  { id: 'payments', label: 'Payment In', roles: ['super_admin', 'zone_admin', 'temple'] },
  { id: 'bank', label: 'Bank Deposits', roles: ['super_admin'] },
  { id: 'reports', label: 'Reports', roles: ['super_admin', 'zone_admin', 'temple'] },
  { id: 'finance', label: 'Profit & Loss', roles: ['super_admin', 'zone_admin', 'temple'] },
  { id: 'audit', label: 'Audit Trail', roles: ['super_admin', 'zone_admin'] },
  { id: 'users', label: 'Users', roles: ['super_admin', 'zone_admin'] },
  { id: 'locations', label: 'Locations', roles: ['super_admin'] },
];

const TAB_GROUPS = [
  { label: 'Overview', tabs: ['dashboard'] },
  { label: 'Catalogue', tabs: ['books', 'stock'] },
  { label: 'Operations', tabs: ['transfers', 'purchases', 'returns', 'pos', 'payments', 'bank'] },
  { label: 'Insights', tabs: ['reports', 'finance', 'audit'] },
  { label: 'Administration', tabs: ['users', 'locations'] },
];

const NAV_ICONS = {
  dashboard: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  books: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>',
  stock: '<path d="M21 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v3"/><path d="M3 8h18v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8z"/><path d="M10 12h4"/>',
  transfers: '<path d="M4 7h13l-3-3"/><path d="M20 17H7l3 3"/>',
  purchases: '<path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M4 21h16"/>',
  returns: '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>',
  pos: '<circle cx="9" cy="20" r="1"/><circle cx="18" cy="20" r="1"/><path d="M2 3h3l2.4 11.2a2 2 0 0 0 2 1.6h7.8a2 2 0 0 0 2-1.6L21 7H6"/>',
  payments: '<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M6 12h.01"/><path d="M18 12h.01"/>',
  bank: '<path d="M3 10h18"/><path d="M5 10v9"/><path d="M9 10v9"/><path d="M15 10v9"/><path d="M19 10v9"/><path d="M3 21h18"/><path d="m12 3 9 5H3l9-5z"/>',
  reports: '<path d="M4 20V10"/><path d="M10 20V4"/><path d="M16 20v-7"/><path d="M22 20H2"/>',
  finance: '<path d="M3 17l6-6 4 4 8-8"/><path d="M17 7h4v4"/>',
  audit: '<path d="M9 2h6a1 1 0 0 1 1 1v2H8V3a1 1 0 0 1 1-1z"/><path d="M8 4H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-2"/><path d="M8 11h8"/><path d="M8 15h8"/><path d="M8 19h5"/>',
  users: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.9"/><path d="M16 3.1a4 4 0 0 1 0 7.8"/>',
  locations: '<path d="M21 10c0 7-9 13-9 13S3 17 3 10a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
};

function navButton(tab) {
  return `<button type="button" data-tab="${tab.id}">
    <span class="nav-icon" aria-hidden="true"><svg viewBox="0 0 24 24" focusable="false">${NAV_ICONS[tab.id] || ''}</svg></span>
    <span class="nav-label">${tab.label}</span>
  </button>`;
}

/* ---- table filters ---- */
// Tables with editable cells opt out: hiding a row while someone is typing in it would lose their place.
const TABLE_FILTER_SKIP = new Set(['cartTable', 'scTable', 'payPendingTable', 'payDetailTable']);
const TABLE_PAGE_SIZE = 10;

function isTableHeaderRow(row) {
  if (row.parentElement && row.parentElement.tagName === 'THEAD') return true;
  return row.cells.length > 0 && [...row.cells].every(cell => cell.tagName === 'TH');
}

function tableFilterRows(table) {
  return [...table.rows].filter(row =>
    (!row.parentElement || row.parentElement.tagName !== 'TFOOT') &&
    !isTableHeaderRow(row) &&
    !row.classList.contains('report-total-row') &&
    !(row.cells.length === 1 && row.cells[0].classList.contains('hint'))
  );
}

function tableFilterBar(table) {
  if (table._tableFilterBar && table._tableFilterBar.isConnected) return table._tableFilterBar;
  const anchor = table.closest('.table-scroll') || table;
  const bar = document.createElement('div');
  bar.className = 'table-filter-bar';
  bar.innerHTML = `
    <svg class="table-filter-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M3 5h18l-7 8v5l-4 2v-7z"/></svg>
    <input type="search" class="table-filter-input" placeholder="Filter this table" aria-label="Filter this table" autocomplete="off">
    <span class="table-filter-count" aria-live="polite"></span>
    <button type="button" class="table-filter-clear" hidden>Clear</button>`;
  anchor.parentNode.insertBefore(bar, anchor);
  const input = bar.querySelector('.table-filter-input');
  input.addEventListener('input', () => applyTableFilter(table, true));
  input.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    e.stopPropagation();
    if (input.value) { input.value = ''; applyTableFilter(table, true); }
  });
  bar.querySelector('.table-filter-clear').addEventListener('click', () => {
    input.value = '';
    applyTableFilter(table, true);
    input.focus();
  });
  table._tableFilterBar = bar;
  return bar;
}

function tablePaginationBar(table) {
  if (table._tablePaginationBar && table._tablePaginationBar.isConnected) return table._tablePaginationBar;
  const anchor = table.closest('.table-scroll') || table;
  const bar = document.createElement('div');
  bar.className = 'table-pagination';
  bar.setAttribute('aria-label', 'Table pagination');
  bar.innerHTML = `
    <span class="table-pagination-count hint" aria-live="polite"></span>
    <div class="table-pagination-actions">
      <button type="button" class="action table-pagination-previous">Previous</button>
      <span class="table-pagination-page hint"></span>
      <button type="button" class="action table-pagination-next">Next</button>
    </div>`;
  anchor.parentNode.insertBefore(bar, anchor.nextSibling);
  bar.querySelector('.table-pagination-previous').addEventListener('click', () => {
    setTablePage(table, table._tablePaginationPage - 1);
  });
  bar.querySelector('.table-pagination-next').addEventListener('click', () => {
    setTablePage(table, table._tablePaginationPage + 1);
  });
  table._tablePaginationBar = bar;
  return bar;
}

function updateTablePagination(table) {
  const rows = tableFilterRows(table);
  const matchingRows = rows.filter(row => row._tableFilterMatch !== false);
  const pageCount = Math.max(1, Math.ceil(matchingRows.length / TABLE_PAGE_SIZE));
  const page = Math.min(Math.max(table._tablePaginationPage || 1, 1), pageCount);
  table._tablePaginationPage = page;
  const firstIndex = (page - 1) * TABLE_PAGE_SIZE;
  const lastIndex = Math.min(firstIndex + TABLE_PAGE_SIZE, matchingRows.length);
  const visibleRows = new Set(matchingRows.slice(firstIndex, lastIndex));
  rows.forEach(row => {
    const matches = row._tableFilterMatch !== false;
    const onPage = visibleRows.has(row);
    row.classList.toggle('table-filter-hidden', !matches);
    row.classList.toggle('table-pagination-hidden', matches && !onPage);
    row.hidden = !matches || !onPage;
  });

  const bar = tablePaginationBar(table);
  bar.hidden = rows.length <= TABLE_PAGE_SIZE;
  bar.querySelector('.table-pagination-count').textContent = matchingRows.length
    ? `Showing ${firstIndex + 1}\u2013${lastIndex} of ${matchingRows.length} rows`
    : 'Showing 0 rows';
  bar.querySelector('.table-pagination-page').textContent = `Page ${page} of ${pageCount}`;
  bar.querySelector('.table-pagination-previous').disabled = page <= 1;
  bar.querySelector('.table-pagination-next').disabled = page >= pageCount;
  updateTableTopScrolls();
}

function setTablePage(table, page) {
  const rows = tableFilterRows(table).filter(row => row._tableFilterMatch !== false);
  const pageCount = Math.max(1, Math.ceil(rows.length / TABLE_PAGE_SIZE));
  table._tablePaginationPage = Math.min(Math.max(Number(page) || 1, 1), pageCount);
  updateTablePagination(table);
  table.dispatchEvent(new Event('tablepagechange'));
}

function showTableRow(row) {
  const table = row.closest('table');
  if (!table) return;
  const index = tableFilterRows(table).indexOf(row);
  if (index < 0) return;
  setTablePage(table, Math.floor(index / TABLE_PAGE_SIZE) + 1);
}

function applyTableFilter(table, resetPage = false) {
  const bar = table._tableFilterBar;
  if (!bar || !bar.isConnected) return;
  const input = bar.querySelector('.table-filter-input');
  const count = bar.querySelector('.table-filter-count');
  const clear = bar.querySelector('.table-filter-clear');
  const query = input.value.trim().toLowerCase();
  const rows = tableFilterRows(table);
  let matches = 0;
  rows.forEach(row => {
    row._tableFilterMatch = !query || row.textContent.toLowerCase().includes(query);
    if (row._tableFilterMatch) matches++;
  });
  bar.hidden = rows.length === 0;
  count.textContent = query ? `${matches} of ${rows.length}` : `${rows.length} ${rows.length === 1 ? 'row' : 'rows'}`;
  clear.hidden = !query;
  if (resetPage) table._tablePaginationPage = 1;
  updateTablePagination(table);
}

function updateTableTopScrolls() {
  document.querySelectorAll('.table-top-scroll').forEach(top => {
    const wrapper = top.nextElementSibling;
    const spacer = top.firstElementChild;
    if (!wrapper || !wrapper.classList.contains('table-scroll') || !spacer) return;
    const overflow = wrapper.scrollWidth > wrapper.clientWidth + 1;
    top.hidden = !overflow;
    wrapper.classList.toggle('has-top-scroll', overflow);
    if (!overflow) return;
    spacer.style.width = `${wrapper.scrollWidth}px`;
    top.scrollLeft = wrapper.scrollLeft;
  });
}

function setupTableTopScrolls(root) {
  root.querySelectorAll('.table-scroll').forEach(wrapper => {
    if (wrapper._topScroll && wrapper._topScroll.isConnected) return;
    const top = document.createElement('div');
    top.className = 'table-top-scroll';
    top.setAttribute('role', 'region');
    top.setAttribute('aria-label', 'Scroll table horizontally');
    const spacer = document.createElement('div');
    spacer.className = 'table-top-scroll-spacer';
    top.appendChild(spacer);
    wrapper.parentNode.insertBefore(top, wrapper);
    wrapper._topScroll = top;

    // Keep the top scrollbar and the table in step in both directions.
    let syncing = false;
    const sync = (source, target) => {
      if (syncing) return;
      syncing = true;
      target.scrollLeft = source.scrollLeft;
      syncing = false;
    };
    top.addEventListener('scroll', () => sync(top, wrapper));
    wrapper.addEventListener('scroll', () => sync(wrapper, top));
  });
  updateTableTopScrolls();
}

function sortCellValue(cell) {
  const raw = (cell?.dataset?.sort ?? cell?.textContent ?? '').trim();
  if (!raw) return { type: 'text', value: '' };
  const numeric = Number(raw.replace(/[₹,\s%]/g, ''));
  if (!Number.isNaN(numeric) && /^[₹\s]*[-+]?[\d,]+(\.\d+)?%?$/.test(raw)) {
    return { type: 'number', value: numeric };
  }
  const parsed = Date.parse(raw);
  if (!Number.isNaN(parsed) && /\d{4}/.test(raw)) {
    return { type: 'date', value: parsed };
  }
  return { type: 'text', value: raw.toLowerCase() };
}

function compareSortValues(a, b) {
  if (a.type === b.type && (a.type === 'number' || a.type === 'date')) {
    return a.value - b.value;
  }
  return String(a.value).localeCompare(String(b.value), undefined, { numeric: true, sensitivity: 'base' });
}

function sortTableBy(table, columnIndex, header) {
  const direction = header.dataset.sortDir === 'asc' ? 'desc' : 'asc';
  [...table.rows[0].cells].forEach(cell => delete cell.dataset.sortDir);
  header.dataset.sortDir = direction;

  const dataRows = tableFilterRows(table);
  dataRows.sort((a, b) => {
    const result = compareSortValues(
      sortCellValue(a.cells[columnIndex]),
      sortCellValue(b.cells[columnIndex])
    );
    return direction === 'asc' ? result : -result;
  });
  const parent = dataRows[0]?.parentElement || table.tBodies[0] || table;
  dataRows.forEach(row => parent.appendChild(row));
  table._tablePaginationPage = 1;
  updateTablePagination(table);
}

function setupSortableTables(root) {
  root.querySelectorAll('table.sortable-table').forEach(table => {
    if (table._sortReady) return;
    table._sortReady = true;
    const header = table.rows[0];
    if (!header) return;
    [...header.cells].forEach((cell, index) => {
      if (cell.dataset.sort === 'off') return;
      cell.classList.add('sortable-th');
      cell.tabIndex = 0;
      cell.title = 'Click to sort';
      const run = () => sortTableBy(table, index, cell);
      cell.addEventListener('click', run);
      cell.addEventListener('keydown', event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        run();
      });
    });
  });
}

function enhanceTableFilters() {
  const roots = [document.getElementById('content')];
  if (!document.getElementById('modalBackdrop').hidden) roots.push(document.getElementById('modalBox'));
  roots.forEach(root => {
    if (!root) return;
    root.querySelectorAll('table').forEach(table => {
      if (TABLE_FILTER_SKIP.has(table.id)) {
        tableFilterRows(table).forEach(row => { row._tableFilterMatch = true; });
        updateTablePagination(table);
      } else {
        tableFilterBar(table);
        applyTableFilter(table);
      }
    });
    setupTableTopScrolls(root);
    setupSortableTables(root);
  });
  updateTableTopScrolls();
}

window.addEventListener('resize', updateTableTopScrolls);

const RENDER = { dashboard, books, stock, transfers: renderTransfers, purchases, returns: renderReturns, pos, payments, bank: bankDeposits, reports, finance, audit, users, locations };

function renderCurrentTab() {
  return RENDER[state.activeTab]().then(() => {
    document.querySelectorAll('#content table').forEach(table => {
      if (table.parentElement.classList.contains('table-scroll')) return;
      const wrapper = document.createElement('div');
      wrapper.className = 'table-scroll';
      table.parentElement.insertBefore(wrapper, table);
      wrapper.appendChild(table);
    });
    enhanceTableFilters();
  });
}

async function login() {
  const u = document.getElementById('loginUser').value.trim();
  const p = document.getElementById('loginPass').value;
  try {
    const res = await api('/api/auth/login', { method: 'POST', body: { username: u, password: p }, public: true });
    state.token = res.token;
    localStorage.setItem('tk', res.token);
    state.user = res.user;
    await showApp();
  } catch (e) { document.getElementById('loginError').textContent = e.message; }
}

function initials(name) {
  return String(name || '').trim().split(/\s+/).filter(Boolean).slice(0, 2)
    .map(part => part[0].toUpperCase()).join('') || 'U';
}

function setSidebarOpen(open) {
  const appView = document.getElementById('appView');
  appView.classList.toggle('sidebar-open', open);
  document.getElementById('sidebarOverlay').hidden = !open;
  document.getElementById('menuToggle').setAttribute('aria-expanded', String(open));
  document.body.classList.toggle('nav-open', open);
}

function setPageTitle(label) {
  document.getElementById('pageTitle').textContent = label;
  document.title = `${label} · ISKCON Book Inventory`;
}

const PROFILE_FALLBACK = [
  { id: 'marathon', label: 'Marathon' },
  { id: 'non_marathon', label: 'Non-Marathon' },
];

async function loadProfile() {
  try {
    const res = await api('/api/profile');
    state.profile = res.profile || 'marathon';
    state.profileLabel = res.label || 'Marathon';
    state.profileOptions = Array.isArray(res.profiles) && res.profiles.length
      ? res.profiles
      : PROFILE_FALLBACK;
  } catch (e) {
    state.profile = 'marathon';
    state.profileLabel = 'Marathon';
    state.profileOptions = PROFILE_FALLBACK;
  }
  renderProfileSwitch();
}

function renderProfileSwitch() {
  const box = document.getElementById('profileSwitch');
  if (!box) return;
  const select = document.getElementById('profileSelect');
  const badge = document.getElementById('profileBadge');
  const options = state.profileOptions.length ? state.profileOptions : PROFILE_FALLBACK;
  select.innerHTML = options
    .map(option => `<option value="${esc(option.id)}">${esc(option.label)}</option>`)
    .join('');
  select.value = state.profile;
  const canSwitch = hasRole('super_admin');
  box.hidden = false;
  select.hidden = !canSwitch;
  badge.hidden = canSwitch;
  badge.textContent = state.profileLabel;
  badge.classList.toggle('non-marathon', state.profile === 'non_marathon');
  document.body.dataset.profile = state.profile;
}

async function switchProfile(profile) {
  const select = document.getElementById('profileSelect');
  if (!hasRole('super_admin') || !profile || profile === state.profile) {
    if (select) select.value = state.profile;
    return;
  }
  const options = state.profileOptions.length ? state.profileOptions : PROFILE_FALLBACK;
  const option = options.find(item => item.id === profile);
  const label = option ? option.label : profile;
  if (!confirm(`Switch the whole app to the ${label} profile? Everyone using the app will see the ${label} profile.`)) {
    if (select) select.value = state.profile;
    return;
  }
  if (select) select.disabled = true;
  try {
    const res = await api('/api/profile', { method: 'POST', body: { profile } });
    state.profile = res.profile || profile;
    state.profileLabel = res.label || label;
    if (Array.isArray(res.profiles) && res.profiles.length) state.profileOptions = res.profiles;
    renderProfileSwitch();
    toast(`Switched to ${state.profileLabel} profile`, 'success');
    closeModal();
    renderCurrentTab().catch(e => toast(e.message, 'error'));
  } catch (e) {
    toast(e.message, 'error');
    renderProfileSwitch();
  } finally {
    if (select) select.disabled = false;
  }
}

function logout() {
  stopCam();
  state.token = ''; state.user = null; localStorage.removeItem('tk');
  state.invoicePdf = null; state.pendingPayment = null;
  state.profile = 'marathon'; state.profileLabel = 'Marathon';
  const profileSwitch = document.getElementById('profileSwitch');
  if (profileSwitch) profileSwitch.hidden = true;
  setSidebarOpen(false);
  document.getElementById('appView').hidden = true;
  document.getElementById('loginView').hidden = false;
}

async function showApp() {
  document.getElementById('loginView').hidden = true;
  document.getElementById('appView').hidden = false;
  const u = state.user;
  const loc = u.zone_name || 'Global';
  const fullInfo = `${u.name} (${u.role}) — ${loc}`;
  const av = initials(u.name);
  document.getElementById('userInfo').textContent = `${u.name} · ${loc}`;
  document.getElementById('userInfo').title = fullInfo;
  const roleLabel = String(u.role || '').replace(/_/g, ' ');
  document.getElementById('sidebarUserInfo').innerHTML =
    `<strong>${esc(u.name)}</strong><span>${esc(roleLabel)} · ${esc(loc)}</span>`;
  document.getElementById('userAvatar').textContent = av;
  document.getElementById('sidebarAvatar').textContent = av;
  await loadProfile();
  const nav = document.getElementById('tabs');
  setSidebarOpen(false);
  const allowedTabs = TABS.filter(t => hasAnyRole(...t.roles));
  nav.innerHTML = TAB_GROUPS.map(group => {
    const items = group.tabs.map(id => allowedTabs.find(t => t.id === id)).filter(Boolean);
    if (!items.length) return '';
    return `<div class="nav-group"><span class="nav-group-label">${group.label}</span>${items.map(navButton).join('')}</div>`;
  }).join('');
  const availableTabs = nav.querySelectorAll('button');
  document.getElementById('appView').classList.toggle('single-tab-nav', availableTabs.length === 1);
  nav.querySelectorAll('button').forEach(b => b.addEventListener('click', async () => {
    nav.querySelectorAll('button').forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    state.activeTab = b.dataset.tab;
    localStorage.setItem('activeTab', state.activeTab);
    setPageTitle(b.textContent.trim());
    stopCam();
    setSidebarOpen(false);
    await loadProfile();
    renderCurrentTab().catch(e => toast(e.message, 'error'));
  }));
  const savedTab = localStorage.getItem('activeTab');
  const firstTab = (savedTab && nav.querySelector(`button[data-tab="${savedTab}"]`)) || nav.querySelector('button');
  firstTab.classList.add('active');
  state.activeTab = firstTab.dataset.tab;
  setPageTitle(firstTab.textContent.trim());
  renderCurrentTab().catch(e => toast(e.message, 'error'));
}

function refreshCurrent() { if (state.user) renderCurrentTab().catch(e => toast(e.message, 'error')); }

// Rows in list tabs open their detail view when clicked, like the dashboard zone rows.
function rowOpen(event, fnName, ...args) {
  if (event.target.closest('button, a, input, select, label')) return;
  const fn = window[fnName];
  if (typeof fn === 'function') fn(...args);
}

document.getElementById('menuToggle').addEventListener('click', () => {
  setSidebarOpen(!document.getElementById('appView').classList.contains('sidebar-open'));
});
document.getElementById('sidebarOverlay').addEventListener('click', () => setSidebarOpen(false));
document.getElementById('sidebarLogout').addEventListener('click', logout);
// Any click on the page itself (not the menu) closes the open panel.
document.addEventListener('click', e => {
  const appView = document.getElementById('appView');
  if (!appView.classList.contains('sidebar-open')) return;
  if (e.target.closest('#sidebar') || e.target.closest('#menuToggle')) return;
  setSidebarOpen(false);
});
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  setSidebarOpen(false);
  closeModal();
});
window.addEventListener('resize', () => { if (window.innerWidth > 960) setSidebarOpen(false); });

function openModal(html) {
  stopCam();
  const modal = document.getElementById('modalBox');
  modal.innerHTML = `<button class="modal-close" type="button" aria-label="Close window" title="Close" onclick="closeModal()">&times;</button>${html}`;
  document.getElementById('modalBackdrop').hidden = false;
  enhanceTableFilters();
}
function closeModal() {
  stopCam();
  stopPaymentPolling();
  document.getElementById('modalBackdrop').hidden = true;
  scheduleRazorpayAuto();
}
document.getElementById('modalBackdrop').addEventListener('click', e => { if (e.target.id === 'modalBackdrop') closeModal(); });

function toast(msg, type = '') {
  const t = document.getElementById('toast');
  t.textContent = msg; t.className = type; t.hidden = false;
  setTimeout(() => t.hidden = true, 3200);
}

let busyTimer = null;
let busySeconds = 0;

// Freeze the screen while a slow action runs so the cashier does not tap the
// form twice. The elapsed counter shows that work is still in progress.
function showBusy(title, message) {
  const overlay = document.getElementById('busyOverlay');
  if (!overlay) return;
  const titleEl = document.getElementById('busyTitle');
  const messageEl = document.getElementById('busyMessage');
  const elapsedEl = document.getElementById('busyElapsed');
  if (titleEl) titleEl.textContent = title;
  if (messageEl) messageEl.textContent = message;
  if (elapsedEl) elapsedEl.textContent = 'Working… 0s';
  busySeconds = 0;
  if (busyTimer) clearInterval(busyTimer);
  busyTimer = setInterval(() => {
    busySeconds += 1;
    if (elapsedEl) elapsedEl.textContent = `Working… ${busySeconds}s`;
  }, 1000);
  overlay.hidden = false;
}

function hideBusy() {
  if (busyTimer) {
    clearInterval(busyTimer);
    busyTimer = null;
  }
  const overlay = document.getElementById('busyOverlay');
  if (overlay) overlay.hidden = true;
}

const scanDb = new Map();
let scanCameraHandler = null;

function scanBoxHTML(placeholder = 'Scan barcode / ISBN, press Enter', camera = false) {
  return `<div class="cart-item barcode-scan-row" style="margin-bottom:10px">
    <span style="font-size:12px;color:#8a5a1f;white-space:nowrap">Barcode scan</span>
    <input id="scanStripInput" placeholder="${esc(placeholder)}" autocomplete="off" style="flex:1;font-family:Consolas,monospace">
    ${camera ? '<button id="scanBoxCameraToggle" class="action" type="button" onclick="openScannerHere()">Scan with camera</button>' : ''}
  </div>`;
}

function bindScan(onScan, onInput, keepFocus = true) {
  const input = document.getElementById('scanStripInput');
  if (!input) return;
  const handleCode = async code => {
    const b = await api('/api/books/lookup/' + encodeURIComponent(code));
    scanDb.set('last', b);
    onScan(b);
    toast(b.title + ' matched', 'success');
    return b.title + ' matched';
  };
  scanCameraHandler = handleCode;
  input.focus();
  input.addEventListener('keydown', async (e) => {
    if (e.key !== 'Enter') return;
    const code = input.value.trim();
    input.value = '';
    if (!code) return;
    try { await handleCode(code); } catch (err) { toast(err.message, 'error'); }
    if (keepFocus) input.focus();
  });
  if (onInput) input.addEventListener('input', () => onInput(input.value));
  return input;
}

async function pageScanStrip(onScan, placeholder = 'Scan barcode / ISBN, press Enter', camera = false) {
  const holder = document.createElement('div');
  holder.id = 'pageScanStrip';
  holder.innerHTML = scanBoxHTML(placeholder, camera);
  document.getElementById('content').prepend(holder);
  return bindScan(onScan, null);
}

async function dashboard() {
  if (hasRole('distributor')) return distributorDashboard();
  const canViewZones = hasAnyRole('super_admin', 'zone_admin');
  const [stock, sales, tf, zones, dailyZones, godownOverview] = await Promise.all([
    api('/api/reports/stock-summary'), api('/api/reports/sales'), api('/api/reports/transfers'),
    canViewZones ? api('/api/reports/zones') : Promise.resolve([]),
    canViewZones ? api('/api/reports/daily-zone-sales?days=' + state.dailyZoneDays) : Promise.resolve(null),
    hasRole('super_admin') ? api('/api/reports/godown-overview') : Promise.resolve(null),
  ]);
  state.zones = zones;
  const totalUnits = stock.reduce((a, s) => a + (s.direct_total_units || 0), 0);
  const warehouseUnits = stock.filter(s => s.type === 'warehouse' && s.parent_id == null)
    .reduce((a, s) => a + (s.direct_total_units || 0), 0);
  const totalValue = stock.reduce((a, s) => a + (s.direct_stock_value || 0), 0);
  const revenue = sales.reduce((a, s) => a + (s.revenue || 0), 0);
  const open = tf.filter(t => t.status === 'requested').reduce((a, t) => a + t.n, 0);
  const zoneHtml = canViewZones ? `
    <div class="card">
      <h2>Zone overview</h2>
      <p class="hint">Books taken counts received transfers (less reversals); books left is current stock in the zone and its child locations. Select a zone for details; Godown-only shows direct warehouse activity.</p>
      <table class="zone-table">
        <tr><th>Zone</th><th>Books taken</th><th>Books sold</th><th>Books left</th><th>Stock value</th><th>Revenue</th><th>Collected</th><th>Outstanding</th><th>Due to zone</th><th>Pending to temple</th><th>Cash</th><th>UPI</th></tr>
        ${zones.map(z => `<tr class="zone-row" onclick="zoneDetails(${z.id})">
          <td><strong>${esc(z.name)}</strong><span class="cart-book-barcode">${esc(z.code)}</span></td>
          <td>${z.books_taken}</td>
          <td>${z.books_sold}</td>
          <td>${z.stock_units}</td>
          <td>&#8377;${Number(z.stock_value || 0).toFixed(0)}</td>
          <td>&#8377;${Number(z.revenue || 0).toFixed(2)}</td>
          <td>&#8377;${Number(z.collected || 0).toFixed(2)}</td>
          <td>${Number(z.outstanding || 0) > 0 ? `<strong>&#8377;${Number(z.outstanding).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
          <td>${Number(z.due_to_zone || 0) > 0 ? `<strong>&#8377;${Number(z.due_to_zone).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
          <td>${Number(z.pending_cash || 0) > 0 ? `<strong>&#8377;${Number(z.pending_cash).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
          <td>&#8377;${Number(z.cash_total || 0).toFixed(2)}</td>
          <td>&#8377;${Number(z.upi_total || 0).toFixed(2)}</td>
        </tr>`).join('') || '<tr><td colspan="12" class="hint">No zones found.</td></tr>'}
        ${godownOverview ? `<tr class="zone-row" onclick="godownDetails(${godownOverview.id})">
          <td><strong>Godown-only</strong><span class="cart-book-barcode">${esc(godownOverview.name)} · direct warehouse activity only</span></td>
          <td>&mdash;</td>
          <td>${godownOverview.books_sold}</td>
          <td>${godownOverview.stock_units}</td>
          <td>&#8377;${Number(godownOverview.stock_value || 0).toFixed(0)}</td>
          <td>&#8377;${Number(godownOverview.revenue || 0).toFixed(2)}</td>
          <td>&#8377;${Number(godownOverview.collected || 0).toFixed(2)}</td>
          <td>${Number(godownOverview.outstanding || 0) > 0 ? `<strong>&#8377;${Number(godownOverview.outstanding).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
          <td>&#8377;0.00</td>
          <td>&#8377;0.00</td>
          <td>&#8377;${Number(godownOverview.cash_total || 0).toFixed(2)}</td>
          <td>&#8377;${Number(godownOverview.upi_total || 0).toFixed(2)}</td>
        </tr>` : ''}
      </table>
    </div>` : '';
  document.getElementById('content').innerHTML = `
    <div class="card dashboard-exports">
      <h2>Export data</h2>
      <p class="hint">Download the data available to your account as CSV files.</p>
      <div class="toolbar">
        ${canViewZones ? `<button class="action" onclick="exportDashboardData('users')">Export users</button><button class="action" onclick="exportDashboardData('zones')">Export zones</button>` : ''}
        <button class="action" onclick="exportDashboardData('books')">Export books</button>
        <button class="action" onclick="exportDashboardData('pos')">Export POS invoices</button>
      </div>
    </div>
    <div class="stats">
      <div class="stat stock-units-stat"><div class="num">${totalUnits}</div><div class="lbl">Total stock (all locations)</div></div>
      <div class="stat warehouse-units-stat"><div class="num">${warehouseUnits}</div><div class="lbl">Warehouse stock available to issue</div></div>
      <div class="stat stock-value-stat"><div class="num">&#8377;${totalValue.toFixed(0)}</div><div class="lbl">Stock value</div></div>
      <div class="stat"><div class="num">&#8377;${revenue.toFixed(0)}</div><div class="lbl">Sales revenue</div></div>
      <div class="stat"><div class="num">${open}</div><div class="lbl">Open transfer requests</div></div>
    </div>
    ${dailyZoneCard(dailyZones)}
    ${zoneHtml}
    <div class="card stock-summary-card"><h2>Stock summary by location</h2><p class="hint">Zone rows include the zone and its child locations. Child locations are listed separately for detail but are already included in their parent zone total, so do not add them again. Taken is received transfers less reversals; sold is completed sales; left is current stock. Click a zone for its book-by-book details or another location to see its stock.</p>
      <table class="stock-summary-table"><tr><th>Location</th><th>Type</th><th>SKUs</th><th>Books taken</th><th>Books sold</th><th>Books left</th><th>Value</th></tr>
        ${stock.map(s => `<tr class="summary-clickable-row${s.type === 'zone' ? ' zone-stock-summary-row' : ''}" onclick="${s.type === 'zone' && canViewZones ? `zoneDetails(${Number(s.location_id)})` : `showLocationStock(${Number(s.location_id)})`}" title="${s.type === 'zone' && canViewZones ? 'Click to view books taken, sold, and left by title' : 'Click to view books at this location'}"><td>${esc(s.name)}${s.parent_name ? `<span class="cart-book-barcode">Under ${esc(s.parent_name)}</span>` : ''}</td><td><span class="stock-type ${esc(s.type)}">${esc(s.type)}</span></td><td>${s.skus}</td><td>${s.books_taken}</td><td>${s.books_sold}</td><td><span class="stock-quantity">${s.books_left}</span></td><td><span class="stock-value-text">&#8377;${(s.stock_value || 0).toFixed(0)}</span></td></tr>`).join('')}
      </table>
    </div>
    <div class="card"><h2>Sales by location</h2><p class="hint">Select a location to see sales by book.</p>
      <table><tr><th>Location</th><th>Invoices</th><th>Subtotal</th><th>Discount</th><th>Revenue</th><th>Collected</th><th>Outstanding</th></tr>
        ${sales.map(s => `<tr class="summary-clickable-row" onclick="showLocationSales(${Number(s.location_id)})" title="Click to view sales by book"><td>${esc(s.location_name)}</td><td>${s.invoice_count}</td><td>&#8377;${s.subtotal.toFixed(2)}</td><td>&#8377;${s.discount.toFixed(2)}</td><td>&#8377;${s.revenue.toFixed(2)}</td><td>&#8377;${Number(s.collected || 0).toFixed(2)}</td><td>${Number(s.outstanding || 0) > 0 ? `<strong>&#8377;${Number(s.outstanding).toFixed(2)}</strong>` : '&#8377;0.00'}</td></tr>`).join('')}
      </table>
    </div>
    <div class="card"><h2>Transfers by status</h2><p class="hint">Select a status to see its transfers and books.</p>
      <table><tr><th>Status</th><th>Count</th></tr>
        ${tf.map(t => `<tr class="summary-clickable-row" data-status="${esc(t.status)}" onclick="showTransferStatusDetails(this.dataset.status)" title="Click to view transfers and books"><td><span class="badge ${esc(t.status)}">${esc(t.status)}</span></td><td>${t.n}</td></tr>`).join('')}
      </table>
    </div>`;
}

async function distributorDashboard() {
  let data;
  try {
    data = await api('/api/reports/my-sales');
  } catch (e) {
    document.getElementById('content').innerHTML =
      '<div class="card"><p class="hint">Could not load your sales.</p></div>';
    toast(e.message, 'error');
    return;
  }
  const s = data.summary || {};
  const books = data.books || [];
  const invoices = data.invoices || [];
  const copies = books.reduce((sum, b) => sum + Number(b.qty || 0), 0);
  const bookValue = books.reduce((sum, b) => sum + Number(b.revenue || 0), 0);
  const bookRows = books.map(b => `<tr>
      <td>${esc(b.title)}</td>
      <td>${esc(b.barcode)}</td>
      <td>${b.qty}</td>
      <td>&#8377;${Number(b.revenue || 0).toFixed(2)}</td>
    </tr>`).join('') || '<tr><td colspan="4" class="hint">You have not sold any books yet.</td></tr>';
  const invoiceRows = invoices.map(i => `<tr class="clickable-row" onclick="rowOpen(event, 'invoiceDetail', ${i.id})">
      <td>${esc(i.invoice_number)}</td>
      <td>${esc(formatAuditTime(i.created_at))}</td>
      <td>${esc(i.customer_name || '—')}</td>
      <td>${esc(String(i.payment_mode || '').toUpperCase())}</td>
      <td><span class="badge ${esc(invoiceStatusClass(i, true))}">${esc(invoiceStatusLabel(i, true))}</span></td>
      <td>${Number(i.books_qty || 0)}</td>
      <td>&#8377;${Number(i.total || 0).toFixed(2)}</td>
      <td>&#8377;${Number(i.amount_paid || 0).toFixed(2)}</td>
      <td>${Number(i.balance_due || 0) > 0 ? `<strong>&#8377;${Number(i.balance_due).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
    </tr>`).join('') || '<tr><td colspan="9" class="hint">No bills yet.</td></tr>';
  document.getElementById('content').innerHTML = `
    <div class="stats">
      <div class="stat"><div class="num">${copies}</div><div class="lbl">Books sold (all time)</div></div>
      <div class="stat"><div class="num">&#8377;${Number(s.revenue || 0).toFixed(0)}</div><div class="lbl">Sales revenue</div></div>
      <div class="stat"><div class="num">&#8377;${Number(s.collected || 0).toFixed(0)}</div><div class="lbl">Collected from customers</div></div>
      <div class="stat"><div class="num">&#8377;${Number(s.outstanding || 0).toFixed(0)}</div><div class="lbl">Customer dues</div></div>
      <div class="stat"><div class="num">&#8377;${Number(s.due_to_zone || 0).toFixed(0)}</div><div class="lbl">Due to zone</div></div>
      <div class="stat"><div class="num">${Number(s.invoice_count || 0)}</div><div class="lbl">Bills</div></div>
    </div>
    <div class="card">
      <h2>Books sold till date</h2>
      <p class="hint">Every copy on bills credited to you, across all time. Revenue is the price charged on those bills.</p>
      <div class="table-scroll"><table class="sortable-table">
        <tr><th>Book</th><th>Barcode</th><th>Copies sold</th><th>Revenue</th></tr>
        ${bookRows}
        ${books.length ? `<tr><th>Total</th><th></th><th>${copies}</th><th>&#8377;${bookValue.toFixed(2)}</th></tr>` : ''}
      </table></div>
      ${books.length ? '<div class="toolbar"><button class="action" onclick="exportMyBooksSold()">Export books sold (CSV)</button></div>' : ''}
    </div>
    <div class="card">
      <h2>Your bills</h2>
      <p class="hint">Bills you rang or that are credited to you. Select a bill to see its items and payments.</p>
      <div class="table-scroll"><table class="sortable-table">
        <tr><th>Invoice</th><th>Date</th><th>Customer</th><th>Payment</th><th>Status</th><th>Books</th><th>Total</th><th>Received</th><th>Due</th></tr>
        ${invoiceRows}
      </table></div>
    </div>`;
}

async function exportMyBooksSold() {
  try {
    const data = await api('/api/reports/my-sales');
    const books = data.books || [];
    if (!books.length) { toast('No data available to export', 'error'); return; }
    downloadCsv(
      `iskcon-jamnagar-books-sold-${new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })}.csv`,
      [['title', 'Book'], ['barcode', 'Barcode'], ['qty', 'Copies sold'], ['revenue', 'Revenue']],
      books,
    );
    toast(`Exported ${books.length} book record${books.length === 1 ? '' : 's'}`, 'success');
  } catch (e) {
    toast(e.message, 'error');
  }
}

function formatDailyZoneDate(value) {
  const [year, month, day] = String(value).split('-').map(Number);
  if (!year || !month || !day) return value;
  return new Date(year, month - 1, day)
    .toLocaleDateString('en-IN', { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric' });
}

function setDailyZoneDays(value) {
  const days = Number(value);
  state.dailyZoneDays = Number.isFinite(days) && days > 0 ? days : 14;
  return dashboard();
}

function dailyZoneCard(data) {
  if (!data || !data.zones || !data.zones.length) return '';
  const zones = data.zones;
  const rows = data.rows || [];
  const totals = data.totals || {};
  const zoneValue = (values, zoneId) => Number(values?.[zoneId] ?? values?.[String(zoneId)] ?? 0);
  const periodOptions = [7, 14, 30, 90].map(days =>
    `<option value="${days}"${Number(data.days) === days ? ' selected' : ''}>Last ${days} days</option>`
  ).join('');
  const header = `<tr><th>Date</th>${zones.map(zone =>
    `<th title="${esc(zone.code)}">${esc(zone.name)}</th>`
  ).join('')}<th>Total</th></tr>`;
  const body = rows.map(row => `<tr>
      <td>${esc(formatDailyZoneDate(row.date))}</td>
      ${zones.map(zone => `<td>${zoneValue(row.zones, zone.id)}</td>`).join('')}
      <td><strong>${Number(row.total || 0)}</strong></td>
    </tr>`).join('') || `<tr><td colspan="${zones.length + 2}" class="hint">No books sold in the last ${Number(data.days)} days.</td></tr>`;
  const footer = `<tr class="daily-zone-total">
      <td>Total</td>
      ${zones.map(zone => `<td>${zoneValue(totals, zone.id)}</td>`).join('')}
      <td>${Number(data.total || 0)}</td>
    </tr>`;
  return `<div class="card daily-zone-card">
    <div class="daily-zone-head">
      <h2>Daily books sold by zone</h2>
      <select aria-label="Daily sales period" onchange="setDailyZoneDays(this.value)">${periodOptions}</select>
    </div>
    <p class="hint">Paid invoices grouped by IST sale date; quiet days show zero. The last column and bottom row are the sums across zones.</p>
    <div class="table-scroll"><table class="daily-zone-table">
      <thead>${header}</thead>
      <tbody>${body}</tbody>
      <tfoot>${footer}</tfoot>
    </table></div>
  </div>`;
}

async function showLocationStock(locationId) {
  try {
    const data = await api(`/api/reports/stock-summary/${locationId}/books`);
    const totalUnits = data.books.reduce((sum, book) => sum + Number(book.qty || 0), 0);
    const totalValue = data.books.reduce((sum, book) => sum + Number(book.stock_value || 0), 0);
    const rows = data.books.map(book => `<tr>
      <td>${esc(book.title)}</td><td>${esc(book.barcode)}</td><td>${esc(book.isbn || '—')}</td>
      <td>${Number(book.qty || 0)}</td><td>&#8377;${Number(book.price || 0).toFixed(2)}</td>
      <td>&#8377;${Number(book.stock_value || 0).toFixed(2)}</td>
    </tr>`).join('') || '<tr><td colspan="6" class="hint">No books found.</td></tr>';
    openModal(`<h3>${esc(data.location.name)} &mdash; stock details</h3>
      <p class="hint">${esc(data.location.code)} &middot; ${data.books.length} book types</p>
      <div class="mini-stats">${miniStat('Book types', data.books.length)}${miniStat('Total units', totalUnits)}${miniStat('Stock value', '&#8377;' + totalValue.toFixed(2))}</div>
      <div class="table-scroll"><table><tr><th>Book</th><th>Barcode</th><th>ISBN</th><th>Units</th><th>Unit price</th><th>Value</th></tr>${rows}</table></div>`);
  } catch (e) { toast(e.message, 'error'); }
}

async function showLocationSales(locationId) {
  try {
    const [sales, books] = await Promise.all([
      api(`/api/reports/sales?location_id=${locationId}`),
      api(`/api/reports/sales-by-book?location_id=${locationId}`),
    ]);
    const summary = sales[0];
    const rows = books.map(book => `<tr>
      <td>${esc(book.title)}</td><td>${esc(book.barcode)}</td><td>${Number(book.qty_sold || 0)}</td>
      <td>&#8377;${Number(book.revenue || 0).toFixed(2)}</td>
    </tr>`).join('') || '<tr><td colspan="4" class="hint">No books sold at this location.</td></tr>';
    openModal(`<h3>${esc(summary?.location_name || 'Location')} &mdash; sales details</h3>
      <div class="mini-stats">
        ${miniStat('Invoices', summary?.invoice_count || 0)}
        ${miniStat('Subtotal', '&#8377;' + Number(summary?.subtotal || 0).toFixed(2))}
        ${miniStat('Discount', '&#8377;' + Number(summary?.discount || 0).toFixed(2))}
        ${miniStat('Revenue', '&#8377;' + Number(summary?.revenue || 0).toFixed(2))}
        ${miniStat('Collected', '&#8377;' + Number(summary?.collected || 0).toFixed(2))}
        ${miniStat('Outstanding', '&#8377;' + Number(summary?.outstanding || 0).toFixed(2))}
      </div>
      <h4>Sales by book (${books.length} book types)</h4>
      <div class="table-scroll"><table><tr><th>Book</th><th>Barcode</th><th>Units sold</th><th>Revenue</th></tr>${rows}</table></div>`);
  } catch (e) { toast(e.message, 'error'); }
}

async function showTransferStatusDetails(status) {
  try {
    const data = await api(`/api/reports/transfers/${encodeURIComponent(status)}/details`);
    const bookRows = data.books.map(book => `<tr>
      <td>${esc(book.title)}</td><td>${esc(book.barcode)}</td><td>${book.qty}</td><td>${book.transfer_count}</td>
    </tr>`).join('') || '<tr><td colspan="4" class="hint">No books in these transfers.</td></tr>';
    const transferRows = data.transfers.map(transfer => `<tr>
      <td>${esc(transfer.request_number)}</td><td>${esc(transfer.from_location)}</td><td>${esc(transfer.to_location)}</td>
      <td>${esc(formatAuditTime(transfer.requested_at))}</td>
      <td>${transfer.items.map(item => `${esc(item.title)} &times; ${Number(item.qty)}`).join('<br>') || '—'}</td>
    </tr>`).join('') || '<tr><td colspan="5" class="hint">No transfers with this status.</td></tr>';
    openModal(`<h3>Transfers &mdash; ${esc(data.status)}</h3>
      <div class="mini-stats">${miniStat('Transfers', data.transfer_count)}${miniStat('Book types', data.books.length)}${miniStat('Total units', data.total_units)}</div>
      <h4>Book summary</h4>
      <div class="table-scroll"><table><tr><th>Book</th><th>Barcode</th><th>Total units</th><th>Transfers</th></tr>${bookRows}</table></div>
      <h4>Transfer details</h4>
      <div class="table-scroll"><table><tr><th>Request</th><th>From</th><th>To</th><th>Requested</th><th>Books</th></tr>${transferRows}</table></div>`);
  } catch (e) { toast(e.message, 'error'); }
}

function csvCell(value) {
  if (value == null) return '';
  const text = String(value);
  const safeText = typeof value === 'string' && /^[\s]*[=+\-@]/.test(text) ? `'${text}` : text;
  return `"${safeText.replace(/"/g, '""')}"`;
}

function downloadText(filename, text, mime = 'text/csv;charset=utf-8') {
  const url = URL.createObjectURL(new Blob(['\uFEFF', text], { type: mime }));
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

function downloadCsv(filename, columns, rows) {
  const csv = [
    columns.map(([, label]) => csvCell(label)),
    ...rows.map(row => columns.map(([key, , format]) =>
      csvCell(format ? format(row[key], row) : row[key])
    )),
  ].map(row => row.join(',')).join('\r\n');
  downloadText(filename, csv);
}

async function exportDashboardData(type) {
  const exports = {
    users: {
      endpoint: '/api/users',
      filename: 'users',
      columns: [
        ['id', 'User ID'], ['name', 'Name'], ['username', 'Username'], ['role', 'Role'],
        ['zone_name', 'Zone'], ['is_active', 'Status', value => value ? 'Active' : 'Inactive'],
        ['created_at', 'Created', formatAuditTime],
      ],
    },
    zones: {
      endpoint: '/api/reports/zones',
      filename: 'zones',
      columns: [
        ['code', 'Code'], ['name', 'Zone'], ['books_taken', 'Books taken'],
        ['books_sold', 'Books sold'], ['stock_units', 'Books left'],
        ['stock_value', 'Stock value'], ['distributor_count', 'Active distributors'],
        ['invoice_count', 'Bills'], ['revenue', 'Revenue'],
        ['cash_total', 'Cash'], ['upi_total', 'UPI'], ['razorpay_total', 'Razorpay'],
      ],
    },
    books: {
      endpoint: '/api/books',
      filename: 'books',
      columns: [
        ['id', 'Book ID'], ['title', 'Title'], ['barcode', 'Barcode'], ['isbn', 'ISBN'],
        ['language', 'Language'], ['publication', 'Publication'], ['price', 'Price'],
        ['created_at', 'Created', formatAuditTime],
      ],
    },
    pos: {
      endpoint: '/api/pos/invoices/export',
      filename: 'pos-invoices',
      columns: [
        ['invoice_number', 'Invoice'], ['created_at', 'Date', formatAuditTime],
        ['location_name', 'Location'], ['cashier_name', 'Cashier'],
        ['cashier_username', 'Cashier username'], ['customer_name', 'Customer'],
        ['customer_phone', 'Phone'], ['payment_mode', 'Payment mode'],
        ['payment_ref', 'Payment reference'], ['status', 'Status'],
        ['book_title', 'Book'], ['barcode', 'Barcode'], ['qty', 'Quantity'],
        ['unit_price', 'Unit price'], ['line_total', 'Line total'],
        ['subtotal', 'Invoice subtotal'], ['discount', 'Discount'], ['total', 'Invoice total'],
        ['amount_paid', 'Received'], ['balance_due', 'Due'],
      ],
    },
  };
  const config = exports[type];
  if (!config) { toast('Unknown export type', 'error'); return; }
  try {
    const rows = await api(config.endpoint);
    if (!rows.length) { toast('No data available to export', 'error'); return; }
    downloadCsv(
      `iskcon-jamnagar-${config.filename}-${new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })}.csv`,
      config.columns,
      rows,
    );
    toast(`Exported ${rows.length} ${type === 'pos' ? 'invoice line' : type} record${rows.length === 1 ? '' : 's'}`, 'success');
  } catch (e) {
    toast(e.message, 'error');
  }
}

function miniStat(label, value) {
  return `<div class="mini-stat"><div class="num">${value}</div><div class="lbl">${esc(label)}</div></div>`;
}

function renderZoneBookBreakdown(books) {
  const rows = books.map(book => `<tr>
      <td>${esc(book.title)}</td><td>${esc(book.barcode)}</td>
      <td>${book.books_taken}</td><td>${book.books_sold}</td><td>${book.books_left}</td>
    </tr>`).join('') || '<tr><td colspan="5" class="hint">No books have been taken, sold, or left at this zone.</td></tr>';
  return `<div class="table-scroll"><table>
    <tr><th>Book</th><th>Barcode</th><th>Taken</th><th>Sold</th><th>Left</th></tr>
    ${rows}
  </table></div>`;
}

async function reportZoneBookChange(zoneId) {
  state.reportZoneId = Number(zoneId) || null;
  const body = document.getElementById('zoneBookReportBody');
  if (!body || !state.reportZoneId) return;
  body.innerHTML = '<p class="hint">Loading book details…</p>';
  try {
    body.innerHTML = renderZoneBookBreakdown(
      await api(`/api/reports/zones/${state.reportZoneId}/books`)
    );
  } catch (e) {
    body.innerHTML = '<p class="hint">Could not load book details.</p>';
    toast(e.message, 'error');
  }
}

async function zoneDetails(zoneId) {
  const z = (state.zones || []).find(x => x.id === zoneId) || {};
  let distributors, invoices, zoneBooks;
  try {
    [distributors, invoices, zoneBooks] = await Promise.all([
      api('/api/reports/distributors?zone_id=' + zoneId),
      api('/api/reports/zones/' + zoneId + '/invoices'),
      api('/api/reports/zones/' + zoneId + '/books'),
    ]);
  } catch (e) { toast(e.message, 'error'); return; }
  state.zoneDistributors = distributors;
  const invoiceRows = invoices.map(i => `<tr>
      <td>${esc(i.invoice_number)}</td>
      <td>${esc(formatAuditTime(i.created_at))}</td>
      <td>${esc(i.cashier_name || '—')}<span class="cart-book-barcode">${esc(i.cashier_username || '')}</span></td>
      <td>${esc(i.customer_name || '—')}<span class="cart-book-barcode">${esc(i.customer_phone || '')}</span></td>
      <td>${esc(i.payment_mode.toUpperCase())}${i.payment_ref ? `<span class="cart-book-barcode">${esc(i.payment_ref)}</span>` : ''}</td>
      <td><span class="badge ${esc(invoiceStatusClass(i))}">${esc(invoiceStatusLabel(i))}</span></td>
      <td>${i.books_qty}</td>
      <td>&#8377;${Number(i.total).toFixed(2)}</td>
      <td>&#8377;${Number(i.amount_paid || 0).toFixed(2)}</td>
      <td>${Number(i.balance_due || 0) > 0 ? `<strong>&#8377;${Number(i.balance_due).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
      <td>${['paid', 'partial', 'unpaid'].includes(i.status) ? `<button class="action" onclick="downloadInvoicePdf(${i.id})">PDF</button>` : i.status === 'pending' ? `<button class="action" onclick="checkInvoicePayment(${i.id})">Check payment</button>` : ''}${hasRole('super_admin') ? `<button class="danger" onclick="invoiceDelete(${i.id}, 'zone', ${zoneId})">Delete</button>` : ''}</td>
    </tr>`).join('') || '<tr><td colspan="11" class="hint">No invoices in this zone yet.</td></tr>';
  openModal(`<h3>${esc(z.name || 'Zone')} &mdash; details</h3>
    <p class="hint">${esc(z.code || '')} &middot; ${z.stock_units ?? 0} stock units &middot; ${distributors.length} distributor / zone leader(s)</p>
    <div class="mini-stats">
      ${miniStat('Zone revenue', '&#8377;' + Number(z.revenue || 0).toFixed(2))}
      ${miniStat('Collected', '&#8377;' + Number(z.collected || 0).toFixed(2))}
      ${miniStat('Outstanding', '&#8377;' + Number(z.outstanding || 0).toFixed(2))}
      ${miniStat('Due to zone', '&#8377;' + Number(z.due_to_zone || 0).toFixed(2))}
      ${miniStat('Pending to temple', '&#8377;' + Number(z.pending_cash || 0).toFixed(2))}
      ${miniStat('Cash', '&#8377;' + Number(z.cash_total || 0).toFixed(2))}
      ${miniStat('UPI', '&#8377;' + Number(z.upi_total || 0).toFixed(2))}
      ${miniStat('Razorpay', '&#8377;' + Number(z.razorpay_total || 0).toFixed(2))}
      ${miniStat('Bills', z.invoice_count ?? invoices.length)}
      ${miniStat('Books taken', z.books_taken ?? 0)}
      ${miniStat('Books sold', z.books_sold ?? 0)}
      ${miniStat('Books left', z.stock_units ?? 0)}
      ${miniStat('Stock value', '&#8377;' + Number(z.stock_value || 0).toFixed(0))}
    </div>
    <p class="hint">Outstanding is what customers still owe. Due to zone is cash distributors collected and still hold &mdash; receive it with Receive cash. Pending to temple is cash the zone team has collected but not deposited at the temple &mdash; that is the amount collected in Payment In.</p>
    <h4>Books by title</h4>
    <p class="hint">Received and sold totals are all-time; left is current stock across this zone and its child locations.</p>
    ${renderZoneBookBreakdown(zoneBooks)}
    <h4>Distributors / zone leaders</h4>
    <p class="hint">A zone leader is listed even before their first bill. Bills they ring themselves, plus sales credited to them in POS Billing, are tracked here.</p>
    <table>
      <tr><th>Distributor</th><th>Bills</th><th>Books sold</th><th>Cash</th><th>UPI</th><th>Razorpay</th><th>Credit</th><th>Revenue</th><th>Collected</th><th>Outstanding</th><th>Due to zone</th><th>Pending to temple</th><th>Last sale</th><th></th></tr>
      ${distributors.map(d => `<tr class="zone-row" onclick="distributorDetails(${d.id}, ${zoneId})">
        <td><strong>${esc(d.name)}</strong>${d.role === 'zone_admin' ? '<span class="badge">zone leader</span>' : ''}<span class="cart-book-barcode">${esc(d.username)}</span></td>
        <td>${d.invoice_count}</td>
        <td>${d.books_sold}</td>
        <td>&#8377;${Number(d.cash_total || 0).toFixed(2)}</td>
        <td>&#8377;${Number(d.upi_total || 0).toFixed(2)}</td>
        <td>&#8377;${Number(d.razorpay_total || 0).toFixed(2)}</td>
        <td>&#8377;${Number(d.ledger_total || 0).toFixed(2)}</td>
        <td>&#8377;${Number(d.revenue || 0).toFixed(2)}</td>
        <td>&#8377;${Number(d.collected || 0).toFixed(2)}</td>
        <td>${Number(d.outstanding || 0) > 0 ? `<strong>&#8377;${Number(d.outstanding).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
        <td>${Number(d.due_to_zone || 0) > 0 ? `<strong>&#8377;${Number(d.due_to_zone).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
        <td>${Number(d.pending_to_temple || 0) > 0 ? `<strong>&#8377;${Number(d.pending_to_temple).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
        <td>${d.last_sale ? esc(formatAuditTime(d.last_sale)) : '&mdash;'}</td>
        <td><button class="action" onclick="event.stopPropagation(); distributorDetails(${d.id}, ${zoneId})">Details</button></td>
      </tr>`).join('') || '<tr><td colspan="14" class="hint">No distributors assigned to this zone.</td></tr>'}
    </table>
    <h4>Zone invoices (${invoices.length})</h4>
    <table>
      <tr><th>Invoice</th><th>Date</th><th>Billed by</th><th>Customer</th><th>Payment</th><th>Status</th><th>Qty</th><th>Total</th><th>Received</th><th>Due</th><th></th></tr>
      ${invoiceRows}
    </table>
    <div class="toolbar" style="margin:16px 0 0"><button class="action" onclick="closeModal()">Close</button></div>`);
}

async function godownDetails(warehouseId) {
  let distributors;
  try {
    distributors = await api('/api/reports/distributors');
  } catch (e) {
    toast(e.message, 'error');
    return;
  }
  const godownDistributors = distributors.filter(distributor => distributor.zone_id == null);
  const rows = godownDistributors.map(distributor => `<tr class="zone-row" onclick="distributorDetails(${distributor.id}, null, ${warehouseId})">
    <td><strong>${esc(distributor.name)}</strong><span class="cart-book-barcode">${esc(distributor.username)}</span></td>
    <td>${distributor.invoice_count}</td>
    <td>${distributor.books_sold}</td>
    <td>&#8377;${Number(distributor.revenue || 0).toFixed(2)}</td>
    <td>&#8377;${Number(distributor.collected || 0).toFixed(2)}</td>
    <td>${Number(distributor.outstanding || 0) > 0 ? `<strong>&#8377;${Number(distributor.outstanding).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
  </tr>`).join('') || '<tr><td colspan="6" class="hint">No distributors are assigned to the Godown.</td></tr>';
  openModal(`<h3>Godown-only &mdash; distributors</h3>
    <p class="hint">Sales, payment collected from customers, and outstanding amounts for distributors assigned to the Godown. Click a distributor to see their bills and the amount received on each.</p>
    <div class="table-scroll"><table>
      <tr><th>Distributor</th><th>Bills</th><th>Books sold</th><th>Sales</th><th>Payment received</th><th>Outstanding</th></tr>
      ${rows}
    </table></div>
    <div class="toolbar" style="margin-top:16px">
      <button class="action" onclick="showLocationStock(${warehouseId})">Godown stock</button>
      <button class="action" onclick="closeModal()">Close</button>
    </div>`);
}

async function distributorDetails(userId, zoneId, warehouseId = null) {
  let data;
  try {
    data = await api('/api/reports/distributors/' + userId);
  } catch (e) { toast(e.message, 'error'); return; }
  const d = data.distributor;
  const s = data.summary;
  const bookRows = data.books.map(b => `<tr>
      <td>${esc(b.title)}</td><td>${esc(b.barcode)}</td>
      <td>${b.qty}</td><td>&#8377;${Number(b.revenue).toFixed(2)}</td>
    </tr>`).join('') || '<tr><td colspan="4" class="hint">No books sold yet.</td></tr>';
  const invoiceRows = data.invoices.map(i => `<tr>
      <td>${esc(i.invoice_number)}</td>
      <td>${esc(formatAuditTime(i.created_at))}</td>
      <td>${esc(i.customer_name || '—')}<span class="cart-book-barcode">${esc(i.customer_phone || '')}</span></td>
      <td>${esc(i.payment_mode.toUpperCase())}${i.payment_ref ? `<span class="cart-book-barcode">${esc(i.payment_ref)}</span>` : ''}</td>
      <td><span class="badge ${esc(invoiceStatusClass(i, true))}">${esc(invoiceStatusLabel(i, true))}</span></td>
      <td>${i.books_qty}</td>
      <td>&#8377;${Number(i.total).toFixed(2)}</td>
      <td>&#8377;${Number(i.amount_paid || 0).toFixed(2)}</td>
      <td>${Number(i.balance_due || 0) > 0 ? `<strong>&#8377;${Number(i.balance_due).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
      <td>${['paid', 'partial', 'unpaid'].includes(i.status) ? `<button class="action" onclick="downloadInvoicePdf(${i.id})">PDF</button>` : ''}${canReceiveDistributorCash(i) ? `<button class="action" onclick="invoiceReceiveDistributorCash(${i.id})">Receive cash</button>` : ''}${hasRole('super_admin') ? `<button class="danger" onclick="${zoneId == null ? `invoiceDelete(${i.id}, 'godown', ${warehouseId})` : `invoiceDelete(${i.id}, 'dist', ${userId}, ${zoneId})`}">Delete</button>` : ''}</td>
    </tr>`).join('') || '<tr><td colspan="10" class="hint">No invoices yet.</td></tr>';
  openModal(`<h3>${esc(d.name)}</h3>
    <p class="hint">@${esc(d.username)} &middot; ${d.role === 'zone_admin' ? 'Zone leader' : 'Distributor'} &middot; ${esc(d.zone_name || (d.zone_id == null ? 'Godown-only' : '—'))} &middot; ${d.is_active ? 'Active' : 'Inactive'} &middot; Joined ${esc(formatAuditTime(d.created_at))}</p>
    <div class="mini-stats">
      ${miniStat('Total sales', '&#8377;' + Number(s.revenue || 0).toFixed(2))}
      ${miniStat('Collected', '&#8377;' + Number(s.collected || 0).toFixed(2))}
      ${miniStat('Outstanding', '&#8377;' + Number(s.outstanding || 0).toFixed(2))}
      ${miniStat('Due to zone', '&#8377;' + Number(s.due_to_zone || 0).toFixed(2))}
      ${miniStat('Pending to temple', '&#8377;' + Number(s.pending_to_temple || 0).toFixed(2))}
      ${miniStat('Bills', s.invoice_count)}
      ${miniStat('Cash', '&#8377;' + Number(s.cash_total || 0).toFixed(2))}
      ${miniStat('UPI', '&#8377;' + Number(s.upi_total || 0).toFixed(2))}
      ${miniStat('Razorpay', '&#8377;' + Number(s.razorpay_total || 0).toFixed(2))}
      ${miniStat('Credit', '&#8377;' + Number(s.ledger_total || 0).toFixed(2))}
      ${miniStat('Books sold', s.books_sold)}
      ${miniStat('Discount given', '&#8377;' + Number(s.discount || 0).toFixed(2))}
    </div>
    <p class="hint">Outstanding is what customers still owe this distributor. Due to zone is cash the distributor has collected but not yet handed to the zone leader &mdash; use Receive cash to record it. Pending to temple is cash the zone team already holds and has not deposited at the temple &mdash; hand it over in Payment In. Credit bills are settled with Collect credit.</p>
    <h4>Books sold (${data.books.length})</h4>
    <table><tr><th>Book</th><th>Barcode</th><th>Qty</th><th>Revenue</th></tr>${bookRows}</table>
    <h4>Invoices (${data.invoices.length})</h4>
    <table><tr><th>Invoice</th><th>Date</th><th>Customer</th><th>Payment</th><th>Status</th><th>Qty</th><th>Total</th><th>Received</th><th>Due</th><th></th></tr>${invoiceRows}</table>
    <div class="toolbar" style="margin:16px 0 0">
      <button class="action" onclick="${zoneId == null ? `godownDetails(${warehouseId})` : `zoneDetails(${zoneId})`}">Back to distributors</button>
      <button class="action" onclick="closeModal()">Close</button>
    </div>`);
}

let bookQuery = '';
let bookSearchTimer = null;

function canManageBooks() { return hasRole('super_admin'); }

async function books() {
  const canEdit = canManageBooks();
  const showCost = state.user.role !== 'distributor';
  document.getElementById('content').innerHTML = `
    <div class="card">
      <div class="toolbar">
        <input id="bookSearch" placeholder="Search title / ISBN / barcode" style="flex:1" value="${esc(bookQuery)}">
        ${canEdit ? '<button class="primary" onclick="bookForm()">+ New book</button>' : ''}
      </div>
      ${canEdit ? '' : '<p class="hint">Only Super Admin accounts can add or edit books.</p>'}
      <table>
        <tr><th>Title</th><th>Barcode</th><th>ISBN</th><th>Language</th><th>Publication</th><th>Price</th>${showCost ? '<th>Cost</th>' : ''}${canEdit ? '<th>Actions</th>' : ''}</tr>
        <tbody id="bookRows"></tbody>
      </table>
    </div>`;
  const input = document.getElementById('bookSearch');
  input.addEventListener('input', () => {
    bookQuery = input.value;
    clearTimeout(bookSearchTimer);
    bookSearchTimer = setTimeout(loadBookRows, 250);
  });
  await loadBookRows();
  if (['super_admin', 'zone_admin', 'distributor', 'temple'].includes(state.user.role)) {
    pageScanStrip(book => {
      bookQuery = book.barcode;
      refreshCurrent();
    }, 'Scan a book barcode to highlight it in the list', true);
  }
}

async function loadBookRows() {
  const rows = await api('/api/books' + (bookQuery ? '?q=' + encodeURIComponent(bookQuery) : ''));
  state.books = rows;
  const canEdit = canManageBooks();
  const showCost = state.user.role !== 'distributor';
  const body = document.getElementById('bookRows');
  if (!body) return;
  body.innerHTML = rows.map(b => {
    const hl = b.barcode === (scanDb.get('last')?.barcode);
    return `<tr class="clickable-row${hl ? ' hl' : ''}" onclick="rowOpen(event, 'bookRowOpen', ${b.id})">
    <td>${esc(b.title)}</td><td>${esc(b.barcode)}</td><td>${esc(b.isbn || '')}</td><td>${esc(b.language || '')}</td><td>${esc(b.publication || '')}</td><td>&#8377;${b.price}</td>
    ${showCost ? `<td>${Number(b.cost_price || 0) > 0 ? '&#8377;' + Number(b.cost_price).toFixed(2) : '<span class="hint">not set</span>'}</td>` : ''}
    ${canEdit ? `<td><button class="action" onclick="bookForm(${b.id})">Edit</button><button class="danger" onclick="bookDelete(${b.id})">Delete</button></td>` : ''}
  </tr>`;
  }).join('') || `<tr><td colspan="${6 + (showCost ? 1 : 0) + (canEdit ? 1 : 0)}" class="hint">No books found.</td></tr>`;
  enhanceTableFilters();
}

function bookRowOpen(bookId) {
  if (canManageBooks()) bookForm(bookId);
  else bookDetail(bookId);
}

function bookDetail(bookId) {
  const b = (state.books || []).find(x => x.id === bookId);
  if (!b) return;
  openModal(`<h3>${esc(b.title)}</h3>
    <div class="table-scroll"><table>
      <tr><th>Barcode</th><td>${esc(b.barcode)}</td></tr>
      <tr><th>ISBN</th><td>${esc(b.isbn || '—')}</td></tr>
      <tr><th>Language</th><td>${esc(b.language || '—')}</td></tr>
      <tr><th>Publication</th><td>${esc(b.publication || '—')}</td></tr>
      <tr><th>Price</th><td>&#8377;${b.price}</td></tr>
      ${b.cost_price !== undefined ? `<tr><th>Cost</th><td>&#8377;${Number(b.cost_price || 0).toFixed(2)}</td></tr>` : ''}
    </table></div>
    <div class="toolbar" style="margin-top:14px"><button class="action" onclick="closeModal()">Close</button></div>`);
}

function bookForm(bookId = null) {
  const b = bookId ? (state.books || []).find(x => x.id === bookId) : null;
  openModal(`<h3>${b ? 'Edit book' : 'New book'}</h3>
    <div class="form-grid">
      <div class="form-row"><label>Title *</label><input id="bkTitle" value="${esc(b?.title || '')}"></div>
      <div class="form-row"><label>Barcode *</label><input id="bkBarcode" placeholder="e.g. 9780892131343" value="${esc(b?.barcode || '')}"></div>
      <div class="form-row"><label>ISBN</label><input id="bkIsbn" placeholder="e.g. 9780892131343" value="${esc(b?.isbn || '')}"></div>
      <div class="form-row"><label>Language</label><input id="bkLang" value="${esc(b?.language || '')}"></div>
      <div class="form-row"><label>Publication</label><input id="bkPub" placeholder="e.g. Bhaktivedanta Book Trust (BBT)" value="${esc(b?.publication || '')}"></div>
      <div class="form-row"><label>Price (&#8377;)</label><input id="bkPrice" type="number" min="0" value="${b?.price ?? 0}"></div>
      <div class="form-row"><label>Cost price (&#8377;)</label><input id="bkCost" type="number" min="0" step="0.01" value="${b?.cost_price ?? 0}"><span class="hint">What one copy costs you. Used for profit reports; purchases update it automatically.</span></div>
    </div>
    <button class="primary" onclick="bookSave(${b ? b.id : 'null'})">${b ? 'Save changes' : 'Create book'}</button>`);
}

async function bookSave(bookId) {
  const body = {
    title: document.getElementById('bkTitle').value.trim(),
    barcode: document.getElementById('bkBarcode').value.trim(),
    isbn: document.getElementById('bkIsbn').value.trim() || null,
    language: document.getElementById('bkLang').value.trim() || null,
    publication: document.getElementById('bkPub').value.trim() || null,
    price: Number(document.getElementById('bkPrice').value) || 0,
    cost_price: Number(document.getElementById('bkCost').value) || 0,
  };
  if (!body.title || !body.barcode) { toast('Title and barcode are required', 'error'); return; }
  try {
    if (bookId) await api('/api/books/' + bookId, { method: 'PATCH', body });
    else await api('/api/books', { method: 'POST', body });
    closeModal(); toast(bookId ? 'Book updated' : 'Book added', 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function bookDelete(bookId) {
  const b = (state.books || []).find(x => x.id === bookId);
  if (!confirm(`Delete book "${b ? b.title : bookId}"? This cannot be undone.`)) return;
  try {
    await api('/api/books/' + bookId, { method: 'DELETE' });
    toast('Book deleted', 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

let stockLocFilter = '';

function stockVisibleLocations(locs) {
  if (state.user.role !== 'zone_admin' || !state.user.zone_id) return locs;
  const ids = locationDescendants(locs, state.user.zone_id);
  return locs.filter(l => ids.has(l.id));
}

async function stock() {
  const locs = stockVisibleLocations(await api('/api/locations'));
  const rows = await api('/api/stock' + (stockLocFilter ? '?location_id=' + stockLocFilter : ''));
  state.stockRows = rows;
  const role = state.user.role;
  const adjustmentWarehouse = ['super_admin', 'temple'].includes(role)
    ? locs.find(l => l.type === 'warehouse' && l.parent_id == null)
    : null;
  const canCount = hasAnyRole('super_admin', 'zone_admin', 'temple');
  const canViewLedger = canCount;
  const hasActions = Boolean(adjustmentWarehouse || canViewLedger);
  document.getElementById('content').innerHTML = `
    <div class="card">
      <div class="toolbar">
        <select id="stockLoc" onchange="stockLocFilter=this.value; refreshCurrent()">
          <option value="">All locations</option>
          ${locs.map(l => `<option value="${l.id}" ${String(l.id) === stockLocFilter ? 'selected' : ''}>${esc(l.name)}</option>`).join('')}
        </select>
        ${adjustmentWarehouse ? '<button class="primary" onclick="stockAdjustModal()">+ Receive stock at warehouse</button>' : ''}
        ${canCount ? '<button class="action" onclick="stockCountModal()">Start stock count</button>' : ''}
        ${canViewLedger ? '<button class="action" onclick="showLedger()">Stock ledger</button>' : ''}
      </div>
      <table class="stock-inventory-table">
        <tr><th>Location</th><th>Title</th><th>Barcode</th><th>Publication</th><th>Qty on hand</th><th>Price</th><th>Value</th>${hasActions ? '<th>Actions</th>' : ''}</tr>
        ${rows.map(r => {
          const hl = r.barcode === (scanDb.get('last')?.barcode);
          return `<tr class="clickable-row${hl ? ' hl' : ''}" onclick="rowOpen(event, 'stockRowOpen', ${r.location_id}, ${r.book_id})"><td>${esc(r.location_name)}</td><td>${esc(r.title)}</td><td>${esc(r.barcode)}</td><td>${esc(r.publication || '')}</td><td><span class="stock-quantity ${r.qty > 0 ? 'available' : 'empty'}">${r.qty}</span></td><td>&#8377;${r.price}</td><td><span class="stock-value-text">&#8377;${(r.qty * r.price).toFixed(2)}</span></td>${hasActions ? `<td>${adjustmentWarehouse && r.location_id === adjustmentWarehouse.id ? `<button class="action" onclick="stockAdjustModal(${r.book_id}, ${r.location_id})">Adjust</button>` : ''}${canViewLedger ? `<button class="action" onclick="showLedger(${r.location_id}, ${r.book_id})">Ledger</button>` : ''}</td>` : ''}</tr>`;
        }).join('') || `<tr><td colspan="${hasActions ? 8 : 7}" class="hint">No stock rows found.</td></tr>`}
      </table>
    </div>`;
  pageScanStrip(() => refreshCurrent(), 'Scan a barcode to highlight its stock row', true);
}

function stockRowOpen(locationId, bookId) {
  if (hasAnyRole('super_admin', 'zone_admin', 'temple')) {
    showLedger(locationId, bookId);
    return;
  }
  stockDetail(locationId, bookId);
}

function stockDetail(locationId, bookId) {
  const r = (state.stockRows || []).find(x => x.location_id === locationId && x.book_id === bookId);
  if (!r) return;
  openModal(`<h3>${esc(r.title)}</h3>
    <div class="table-scroll"><table>
      <tr><th>Location</th><td>${esc(r.location_name)}</td></tr>
      <tr><th>Barcode</th><td>${esc(r.barcode)}</td></tr>
      <tr><th>Publication</th><td>${esc(r.publication || '—')}</td></tr>
      <tr><th>Qty on hand</th><td>${r.qty}</td></tr>
      <tr><th>Price</th><td>&#8377;${r.price}</td></tr>
      <tr><th>Stock value</th><td>&#8377;${(r.qty * r.price).toFixed(2)}</td></tr>
    </table></div>
    <div class="toolbar" style="margin-top:14px"><button class="action" onclick="closeModal()">Close</button></div>`);
}

async function stockAdjustModal(bookId = null, locationId = null) {
  const canAdjust = ['super_admin', 'temple'].includes(state.user.role);
  if (!canAdjust) { toast('Only warehouse staff can adjust stock', 'error'); return; }
  const [locs, books] = await Promise.all([api('/api/locations?type=warehouse'), api('/api/books')]);
  const allowedLocations = locs.filter(l => l.type === 'warehouse' && l.parent_id == null);
  if (!allowedLocations.length) { toast('No assigned warehouse is available for stock entry', 'error'); return; }
  state.books = books;
  openModal(`<h3>Receive / adjust warehouse stock</h3>
    <div class="form-grid">
      <div class="form-row"><label>Warehouse</label><select id="saLoc">${allowedLocations.map(l => `<option value="${l.id}">${esc(l.name)}</option>`).join('')}</select></div>
      <div class="form-row"><label>Direction</label><select id="saDir"><option value="in">Stock in (+)</option><option value="out">Stock out (-)</option></select></div>
    </div>
    <h4>Books and quantities</h4>
    <div class="table-scroll"><table>
      <thead><tr><th>Book</th><th>Quantity</th><th></th></tr></thead>
      <tbody id="saItems"></tbody>
    </table></div>
    <button class="action" onclick="stockAdjustAddRow()">+ Add another book</button>
    <div class="form-row"><label>Note / reason</label><input id="saNote" placeholder="e.g. opening stock, purchase, correction"></div>
    <button class="primary" onclick="stockAdjustSubmit()">Save</button>`);
  if (locationId) document.getElementById('saLoc').value = String(locationId);
  stockAdjustAddRow(bookId);
}

function stockAdjustAddRow(bookId = null) {
  const rows = document.getElementById('saItems');
  if (!rows) return;
  const row = document.createElement('tr');
  row.className = 'sa-item';
  row.innerHTML = `<td><select class="sa-book" aria-label="Book">
    <option value="">Select book</option>
    ${state.books.map(b => `<option value="${b.id}">${esc(b.title)} (${esc(b.barcode)})</option>`).join('')}
  </select></td>
  <td><input class="sa-qty" type="number" min="1" step="1" value="1" aria-label="Quantity"></td>
  <td><button class="danger" type="button" onclick="this.closest('tr').remove()" aria-label="Remove book">&times;</button></td>`;
  rows.appendChild(row);
  if (bookId) row.querySelector('.sa-book').value = String(bookId);
}

async function stockAdjustSubmit() {
  const rows = [...document.querySelectorAll('#saItems .sa-item')];
  if (!rows.length) { toast('Add at least one book', 'error'); return; }
  const direction = document.getElementById('saDir').value;
  const bookIds = new Set();
  const items = [];
  for (const row of rows) {
    const bookId = Number(row.querySelector('.sa-book').value);
    const qty = Number(row.querySelector('.sa-qty').value);
    if (!bookId) { toast('Select a book for every row', 'error'); return; }
    if (!Number.isInteger(qty) || qty <= 0) { toast('Each quantity must be a positive whole number', 'error'); return; }
    if (bookIds.has(bookId)) { toast('Each book can only be listed once', 'error'); return; }
    bookIds.add(bookId);
    items.push({ book_id: bookId, qty: direction === 'in' ? qty : -qty });
  }
  try {
    const res = await api('/api/stock/adjust/batch', { method: 'POST', body: {
      location_id: Number(document.getElementById('saLoc').value),
      items,
      note: document.getElementById('saNote').value.trim() || null,
    }});
    closeModal(); toast(`Stock updated for ${res.items.length} book${res.items.length === 1 ? '' : 's'}`, 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function showLedger(locationId = null, bookId = null) {
  const params = new URLSearchParams({ limit: '200' });
  const loc = locationId ?? stockLocFilter;
  if (loc) params.set('location_id', loc);
  if (bookId) params.set('book_id', bookId);
  const rows = await api('/api/stock/ledger?' + params.toString());
  const book = bookId ? (state.books || []).find(b => b.id === bookId) : null;
  openModal(`<h3>Stock ledger (movements)${book ? ' — ' + esc(book.title) : ''}</h3>
    <table>
      <tr><th>Time</th><th>Location</th><th>Title</th><th>Type</th><th>Qty</th><th>Ref</th><th>Note</th><th>User</th></tr>
      ${rows.map(m => `<tr><td>${esc(formatAuditTime(m.created_at))}</td><td>${esc(m.location_code)}</td><td>${esc(m.title)}</td><td>${esc(m.change_type)}</td><td>${m.qty}</td><td>${esc(m.ref_type || '')}${m.ref_id ? '#' + m.ref_id : ''}</td><td>${esc(m.note || '')}</td><td>${esc(m.user_name || '')}</td></tr>`).join('') || '<tr><td colspan="8" class="hint">No movements yet.</td></tr>'}
    </table>`);
}

async function stockCountModal() {
  const locs = stockVisibleLocations(await api('/api/locations'));
  openModal(`<h3>Start stock count</h3>
    <div class="form-row"><label>Location</label><select id="scLoc">${locs.map(l => `<option value="${l.id}">${esc(l.name)}</option>`).join('')}</select></div>
    <button class="primary" onclick="scCreate()">Create count</button>`);
}

async function scCreate() {
  const loc = document.getElementById('scLoc').value;
  const res = await api('/api/stock/counts', { method: 'POST', body: { location_id: Number(loc) } });
  const rows = await api('/api/stock?location_id=' + loc);
  state.scCountId = res.count_id;
  openModal(`<h3>Stock count #${res.count_id} — enter counted quantities</h3>
    ${scanBoxHTML('Scan a barcode to jump to that book row', true)}
    <table id="scTable"><tr><th>Title</th><th>System qty</th><th>Counted</th></tr>
      ${rows.map(r => `<tr data-book="${r.book_id}" data-barcode="${esc(r.barcode)}"><td>${esc(r.title)}</td><td>${r.qty}</td><td><input type="number" min="0" value="${r.qty}" data-book="${r.book_id}"></td></tr>`).join('')}
    </table>
    <br><button class="primary" onclick="scComplete()">Complete count</button>`);
  bindScan(b => {
    const row = document.querySelector(`#scTable tr[data-barcode="${b.barcode}"]`);
    if (row) { showTableRow(row); row.scrollIntoView({ block: 'center' }); row.style.background = '#fff3cd'; row.querySelector('input').focus(); }
    else toast('No count row for that book', 'error');
  });
}

async function scComplete() {
  try {
    const items = [...document.querySelectorAll('#scTable input[data-book]')].map(i => ({ book_id: Number(i.dataset.book), counted_qty: Number(i.value) || 0 }));
    await api(`/api/stock/counts/${state.scCountId}/items`, { method: 'POST', body: items });
    const done = await api(`/api/stock/counts/${state.scCountId}/complete`, { method: 'POST' });
    closeModal(); toast('Count completed. Variances: ' + JSON.stringify(done.variances), 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function renderTransfers() {
  const rows = await api('/api/stock/transfers');
  document.getElementById('content').innerHTML = `
    <div class="card">
      <div class="toolbar"><button class="primary" onclick="transferForm()">+ Request transfer</button></div>
      <p class="hint">Select a transfer to see its progress and take the next step.</p>
      <table>
        <tr><th>Request #</th><th>Raised</th><th>Route</th><th>Items</th><th>Status</th><th>Next step</th><th>Raised by</th></tr>
        ${rows.map(t => `<tr class="clickable-row" onclick="rowOpen(event, 'transferDetail', ${t.id})">
          <td>${esc(t.request_number)}</td>
          <td>${esc(formatAuditTime(t.requested_at))}</td>
          <td>${esc(t.from_name)} &rarr; ${esc(t.to_name)}</td>
          <td>${t.item_count || 0} line${t.item_count === 1 ? '' : 's'} &middot; ${t.units || 0} units</td>
          <td><span class="badge ${esc(t.status)}">${esc(t.status)}</span></td>
          <td>${esc(transferNextStep(t))}</td>
          <td>${esc(t.requested_by_name || '')}</td>
        </tr>`).join('') || '<tr><td colspan="7" class="hint">No transfer requests yet.</td></tr>'}
      </table>
    </div>`;
}

function transferNextStep(t) {
  switch (t.status) {
    case 'requested': return 'Waiting for super admin approval';
    case 'approved': return 'Ready to dispatch';
    case 'dispatched': return 'In transit — confirm receipt';
    case 'received': return 'Completed';
    case 'rejected': return 'Rejected';
    default: return t.status || '';
  }
}

function transferTimeline(t) {
  const step = (label, at, by, cls) => `<div class="transfer-step ${cls}">
    <span class="step-label">${cls.includes('done') ? '✓ ' : ''}${esc(label)}</span>
    <span class="step-date">${at ? esc(formatAuditTime(at)) + (by ? ' · ' + esc(by) : '') : (cls.includes('current') ? 'Next step' : 'Pending')}</span>
  </div>`;
  if (t.status === 'rejected') {
    return `<div class="transfer-steps">
      ${step('Requested', t.requested_at, t.requested_by_name, 'done')}
      <div class="transfer-step rejected"><span class="step-label">Rejected</span><span class="step-date">No stock moved</span></div>
    </div>`;
  }
  const order = ['requested', 'approved', 'dispatched', 'received'];
  const currentIndex = order.indexOf(t.status);
  return `<div class="transfer-steps">
    ${step('Requested', t.requested_at, t.requested_by_name, t.status === 'received' || currentIndex > 0 ? 'done' : 'current')}
    ${step('Approved', t.approved_at, t.approved_by_name, t.status === 'received' || currentIndex > 1 ? 'done' : currentIndex === 1 ? 'current' : '')}
    ${step('Dispatched', t.dispatched_at, t.dispatched_by_name, t.status === 'received' || currentIndex > 2 ? 'done' : currentIndex === 2 ? 'current' : '')}
    ${step('Completed', t.received_at, t.received_by_name, t.status === 'received' ? 'done' : currentIndex === 3 ? 'current' : '')}
  </div>`;
}

function transferDetailActions(t) {
  const canApprove = hasRole('super_admin');
  const canManage = hasAnyRole('super_admin', 'zone_admin');
  let html = '';
  if (canApprove && t.status === 'requested') {
    html += `<button class="primary" onclick="tAction(${t.id}, 'approve')">Approve request</button>`;
    html += `<button class="danger" onclick="tAction(${t.id}, 'reject')">Reject</button>`;
  }
  if (canManage && t.status === 'approved') {
    html += `<button class="primary" onclick="tAction(${t.id}, 'dispatch')">Dispatch stock</button>`;
  }
  if (canManage && t.status === 'dispatched') {
    html += `<button class="primary" onclick="tAction(${t.id}, 'receive')">Complete transfer</button>`;
  }
  if (canManage && ['requested', 'rejected', 'received'].includes(t.status)) {
    html += `<button class="danger" onclick="tDelete(${t.id}, ${t.status === 'received'}, '${esc(t.request_number)}')">Delete request</button>`;
  }
  html += `<button class="action" onclick="printTransfer(${t.id})">Print</button>`;
  html += `<button class="action" onclick="closeModal()">Close</button>`;
  return html;
}

async function tAction(id, action) {
  const prompts = {
    approve: 'Approve this transfer request?',
    reject: 'Reject this transfer request?',
    dispatch: 'Dispatch the stock now? Warehouse stock will be reduced.',
    receive: 'Confirm the destination received all items? This completes the transfer.',
  };
  if (!confirm(prompts[action] || `Continue with ${action}?`)) return;
  const done = { approve: 'approved', reject: 'rejected', dispatch: 'dispatched', receive: 'completed' }[action] || action;
  try {
    await api(`/api/stock/transfers/${id}/${action}`, { method: 'POST' });
    toast('Transfer ' + done, 'success');
    refreshCurrent();
    await transferDetail(id);
  } catch (e) { toast(e.message, 'error'); }
}

async function tDelete(id, received = false, requestNumber = '') {
  const warning = received ? ' This will reverse the stock movement and requires all transferred items to still be at the destination.' : '';
  if (!confirm(`Delete transfer ${requestNumber || '#' + id}?${warning}`)) return;
  try {
    await api('/api/stock/transfers/' + id, { method: 'DELETE' });
    closeModal();
    toast('Transfer deleted', 'success');
    refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function transferDetail(id) {
  let t;
  try { t = await api('/api/stock/transfers/' + id); }
  catch (e) { toast(e.message, 'error'); return; }
  const totalUnits = t.items.reduce((sum, i) => sum + i.qty, 0);
  openModal(`<h3>Transfer ${esc(t.request_number)} — <span class="badge ${esc(t.status)}">${esc(t.status)}</span></h3>
    <p class="hint">${esc(transferNextStep(t))}</p>
    ${transferTimeline(t)}
    <div class="table-scroll"><table>
      <tr><th>Raised</th><td>${esc(formatAuditTime(t.requested_at))} by ${esc(t.requested_by_name || 'unknown')}</td></tr>
      <tr><th>Route</th><td>${esc(t.from_name)} &rarr; ${esc(t.to_name)}</td></tr>
      <tr><th>Items</th><td>${t.items.length} line${t.items.length === 1 ? '' : 's'} &middot; ${totalUnits} units</td></tr>
      ${t.note ? `<tr><th>Note</th><td>${esc(t.note)}</td></tr>` : ''}
    </table></div>
    <h4>Books</h4>
    <div class="table-scroll"><table>
      <tr><th>Title</th><th>Barcode</th><th>Qty</th><th>Price</th></tr>
      ${t.items.map(i => `<tr><td>${esc(i.title)}</td><td>${esc(i.barcode)}</td><td>${i.qty}</td><td>&#8377;${i.price}</td></tr>`).join('') || '<tr><td colspan="4" class="hint">No items.</td></tr>'}
    </table></div>
    <div class="toolbar" style="margin-top:16px">${transferDetailActions(t)}</div>`);
}

async function printTransfer(transferId) {
  const w = window.open('', '_blank');
  if (!w) { toast('Allow pop-ups to print the transfer', 'error'); return; }
  try {
    const res = await fetch('/api/stock/transfers/' + transferId + '/print', {
      headers: { Authorization: 'Bearer ' + state.token },
    });
    if (!res.ok) throw new Error('Could not load the transfer');
    const html = await res.text();
    const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
    w.location.href = url;
    w.focus();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (e) {
    try { w.close(); } catch (_) {}
    toast(e.message, 'error');
  }
}

let trItems = [];
async function transferForm() {
  trItems = [{ book_id: '', qty: 1 }];
  const [locs, books] = await Promise.all([api('/api/locations'), api('/api/books')]);
  const sources = locs.filter(l => l.type === 'warehouse' && l.parent_id == null);
  const destinations = locs.filter(l => l.type !== 'warehouse');
  if (!sources.length || !destinations.length) {
    toast('A root warehouse and at least one zone or store are required for stock issue', 'error');
    return;
  }
  state.books = books;
  openModal(`<h3>Request stock transfer</h3>
    <div class="form-grid">
      <div class="form-row"><label>From warehouse</label><select id="tfFrom">${sources.map(l => `<option value="${l.id}">${esc(l.name)}</option>`).join('')}</select></div>
      <div class="form-row"><label>To zone or store</label><select id="tfTo">${destinations.map(l => `<option value="${l.id}">${esc(l.name)}</option>`).join('')}</select></div>
    </div>
    <div class="form-row"><label>Note</label><input id="tfNote"></div>
    ${scanBoxHTML('Scan barcode to add book to transfer', true)}
    <div id="trItems"></div>
    <button class="action" onclick="trAddRow()">+ Add item</button>
    <br><br><button class="primary" onclick="trSubmit()">Submit request</button>`);
  trRenderRows();
  bindScan(b => {
    trItems = trItems.filter(i => i.book_id);
    const ex = trItems.find(i => i.book_id === b.id);
    if (ex) ex.qty++;
    else trItems.push({ book_id: b.id, qty: 1 });
    trRenderRows();
  });
}

function trRenderRows() {
  const books = state.books || [];
  document.getElementById('trItems').innerHTML = trItems.map((it, i) => `
    <div class="cart-item" style="margin-bottom:8px">
      <select style="flex:1" onchange="trSet(${i},'book_id',this.value)">
        <option value="">Select book</option>
        ${books.map(b => `<option value="${b.id}" ${String(b.id) === String(it.book_id) ? 'selected' : ''}>${esc(b.title)} (${esc(b.barcode)})</option>`).join('')}
      </select>
      <input type="number" min="1" value="${it.qty}" style="width:70px" onchange="trSet(${i},'qty',this.value)">
      <button class="danger" onclick="trDel(${i})">x</button>
    </div>`).join('');
}

function trSet(i, key, val) { trItems[i][key] = Number(val); }
function trAddRow() { trItems.push({ book_id: '', qty: 1 }); trRenderRows(); }
function trDel(i) { trItems.splice(i, 1); trRenderRows(); }

async function trSubmit() {
  const items = trItems.filter(i => i.book_id).map(i => ({ book_id: i.book_id, qty: i.qty }));
  if (!items.length) { toast('Add at least one item', 'error'); return; }
  try {
    await api('/api/stock/transfers', { method: 'POST', body: {
      from_location_id: Number(document.getElementById('tfFrom').value),
      to_location_id: Number(document.getElementById('tfTo').value),
      note: document.getElementById('tfNote').value, items,
    }});
    closeModal(); toast('Transfer requested', 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function renderReturns() {
  const [rows, damaged] = await Promise.all([api('/api/stock/returns'), api('/api/stock/damaged')]);
  state.damagedRows = damaged;
  const canProc = hasAnyRole('super_admin', 'zone_admin');
  document.getElementById('content').innerHTML = `
    <div class="card">
      <div class="toolbar">
        <button class="primary" onclick="returnForm()">+ Record return</button>
        <button class="primary" onclick="damagedForm()">Write off damaged</button>
      </div>
      <h2>Returns</h2>
      <table>
        <tr><th>Return #</th><th>Location</th><th>Reason</th><th>Units</th><th>Status</th><th>Actions</th></tr>
        ${rows.map(r => `<tr class="clickable-row" onclick="rowOpen(event, 'returnDetail', ${r.id})">
          <td>${esc(r.return_number)}</td><td>${esc(r.location_name)}</td><td>${esc(r.reason || '')}</td><td>${r.units}</td>
          <td><span class="badge ${esc(r.status)}">${esc(r.status)}</span></td>
          <td>${(r.status === 'recorded' && canProc) ? `<button class="action" onclick="processReturn(${r.id})">Process</button><button class="danger" onclick="rDelete(${r.id})">Delete</button>` : '&mdash;'}</td>
        </tr>`).join('') || '<tr><td colspan="6" class="hint">No returns recorded.</td></tr>'}
      </table>
    </div>
    <div class="card"><h2>Damaged write-offs</h2>
      <table><tr><th>Time</th><th>Location</th><th>Title</th><th>Qty</th><th>Reason</th><th>Actions</th></tr>
        ${damaged.map(d => `<tr class="clickable-row" onclick="rowOpen(event, 'damagedDetail', ${d.id})"><td>${esc(formatAuditTime(d.created_at))}</td><td>${esc(d.location_code)}</td><td>${esc(d.title)}</td><td>${d.qty}</td><td>${esc(d.reason_code)}</td><td>${canProc ? `<button class="danger" onclick="dDelete(${d.id})">Undo</button>` : '&mdash;'}</td></tr>`).join('') || '<tr><td colspan="6" class="hint">No damaged write-offs.</td></tr>'}
      </table>
    </div>`;
}

async function returnDetail(returnId) {
  let r;
  try { r = await api('/api/stock/returns/' + returnId); }
  catch (e) { toast(e.message, 'error'); return; }
  openModal(`<h3>Return ${esc(r.return_number)} — <span class="badge ${esc(r.status)}">${esc(r.status)}</span></h3>
    <p class="hint">Recorded ${esc(formatAuditTime(r.created_at))}${r.created_by_name ? ' by ' + esc(r.created_by_name) : ''}${r.processed_at ? ' · Processed ' + esc(formatAuditTime(r.processed_at)) + (r.processed_by_name ? ' by ' + esc(r.processed_by_name) : '') : ''}</p>
    <div class="table-scroll"><table>
      <tr><th>Location</th><td>${esc(r.location_name)}</td></tr>
      <tr><th>Credited to</th><td>${esc(r.credit_location_name || '—')}</td></tr>
      <tr><th>Reason</th><td>${esc(r.reason || '—')}</td></tr>
    </table></div>
    <h4>Books</h4>
    <div class="table-scroll"><table>
      <tr><th>Title</th><th>Barcode</th><th>Qty</th><th>Price</th></tr>
      ${r.items.map(i => `<tr><td>${esc(i.title)}</td><td>${esc(i.barcode)}</td><td>${i.qty}</td><td>&#8377;${i.price}</td></tr>`).join('') || '<tr><td colspan="4" class="hint">No items.</td></tr>'}
    </table></div>
    <div class="toolbar" style="margin-top:14px"><button class="action" onclick="closeModal()">Close</button></div>`);
}

function damagedDetail(damagedId) {
  const d = (state.damagedRows || []).find(x => x.id === damagedId);
  if (!d) return;
  openModal(`<h3>${esc(d.title)}</h3>
    <div class="table-scroll"><table>
      <tr><th>Recorded</th><td>${esc(formatAuditTime(d.created_at))}</td></tr>
      <tr><th>Location</th><td>${esc(d.location_code)}</td></tr>
      <tr><th>Qty</th><td>${d.qty}</td></tr>
      <tr><th>Reason</th><td>${esc(d.reason_code)}</td></tr>
    </table></div>
    <div class="toolbar" style="margin-top:14px"><button class="action" onclick="closeModal()">Close</button></div>`);
}

let rtItems = [];
async function returnForm() {
  rtItems = [{ book_id: '', qty: 1 }];
  const [locs, books] = await Promise.all([api('/api/locations'), api('/api/books')]);
  state.books = books;
  openModal(`<h3>Record return</h3>
    <div class="form-row"><label>Location</label><select id="rtLoc">${locs.map(l => `<option value="${l.id}">${esc(l.name)}</option>`).join('')}</select></div>
    <div class="form-row"><label>Reason</label><input id="rtReason"></div>
    ${scanBoxHTML('Scan barcode to add book to return', true)}
    <div id="rtItems"></div>
    <button class="action" onclick="rtAddRow()">+ Add item</button>
    <br><br><button class="primary" onclick="rtSubmit()">Record return</button>`);
  rtRenderRows();
  bindScan(b => {
    rtItems = rtItems.filter(i => i.book_id);
    const ex = rtItems.find(i => i.book_id === b.id);
    if (ex) ex.qty++;
    else rtItems.push({ book_id: b.id, qty: 1 });
    rtRenderRows();
  });
}

function rtRenderRows() {
  const books = state.books || [];
  document.getElementById('rtItems').innerHTML = rtItems.map((it, i) => `
    <div class="cart-item" style="margin-bottom:8px">
      <select style="flex:1" onchange="rtSet(${i},'book_id',this.value)">
        <option value="">Select book</option>
        ${books.map(b => `<option value="${b.id}" ${String(b.id) === String(it.book_id) ? 'selected' : ''}>${esc(b.title)} (${esc(b.barcode)})</option>`).join('')}
      </select>
      <input type="number" min="1" value="${it.qty}" style="width:70px" onchange="rtSet(${i},'qty',this.value)">
      <button class="danger" onclick="rtDel(${i})">x</button>
    </div>`).join('');
}

function rtSet(i, key, val) { rtItems[i][key] = Number(val); }
function rtAddRow() { rtItems.push({ book_id: '', qty: 1 }); rtRenderRows(); }
function rtDel(i) { rtItems.splice(i, 1); rtRenderRows(); }

async function rtSubmit() {
  const items = rtItems.filter(i => i.book_id).map(i => ({ book_id: i.book_id, qty: i.qty }));
  if (!items.length) { toast('Add at least one item', 'error'); return; }
  try {
    await api('/api/stock/returns', { method: 'POST', body: {
      location_id: Number(document.getElementById('rtLoc').value),
      reason: document.getElementById('rtReason').value, items,
    }});
    closeModal(); toast('Return recorded', 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function processReturn(id) {
  const locs = await api('/api/locations');
  openModal(`<h3>Process return #${id}</h3>
    <div class="form-row"><label>Credit stock to location</label>
      <select id="prLoc">${locs.map(l => `<option value="${l.id}">${esc(l.name)}</option>`).join('')}</select>
    </div>
    <button class="primary" onclick="prSubmit(${id})">Process return</button>`);
}

async function prSubmit(id) {
  try {
    await api(`/api/stock/returns/${id}/process?credit_location_id=` + document.getElementById('prLoc').value, { method: 'PATCH' });
    closeModal(); toast('Return processed and credited', 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function rDelete(id) {
  if (!confirm(`Delete return #${id}?`)) return;
  try { await api('/api/stock/returns/' + id, { method: 'DELETE' }); toast('Return deleted', 'success'); refreshCurrent(); }
  catch (e) { toast(e.message, 'error'); }
}

async function dDelete(id) {
  if (!confirm(`Undo damaged write-off #${id}? Stock will be restored.`)) return;
  try { await api('/api/stock/damaged/' + id, { method: 'DELETE' }); toast('Write-off reversed', 'success'); refreshCurrent(); }
  catch (e) { toast(e.message, 'error'); }
}

async function damagedForm() {
  const [locs, books] = await Promise.all([api('/api/locations'), api('/api/books')]);
  state.books = books;
  openModal(`<h3>Write off damaged stock</h3>
    <div class="form-row"><label>Location</label><select id="dmLoc">${locs.map(l => `<option value="${l.id}">${esc(l.name)}</option>`).join('')}</select></div>
    ${scanBoxHTML('Scan barcode to select book', true)}
    <div class="form-row"><label>Book</label>
      <select id="dmBook"><option value="">Select book</option>
        ${books.map(b => `<option value="${b.id}">${esc(b.title)} (${esc(b.barcode)})</option>`).join('')}
      </select>
    </div>
    <div class="form-grid">
      <div class="form-row"><label>Qty</label><input id="dmQty" type="number" min="1" value="1"></div>
      <div class="form-row"><label>Reason code</label>
        <select id="dmReason">
          <option value="DAMAGED">Damaged</option><option value="STAINED">Stained</option>
          <option value="MISSING_PAGES">Missing pages</option><option value="PRINT_ERROR">Print error</option>
          <option value="OTHER">Other</option>
        </select>
      </div>
    </div>
    <div class="form-row"><label>Note</label><input id="dmNote"></div>
    <button class="primary" onclick="dmSubmit()">Write off</button>`);
  bindScan(b => {
    const sel = document.getElementById('dmBook');
    const opt = [...sel.options].find(o => String(o.value) === String(b.id));
    if (opt) { sel.value = opt.value; }
    else toast('Book not in list', 'error');
  });
}

async function dmSubmit() {
  try {
    await api('/api/stock/damaged', { method: 'POST', body: {
      location_id: Number(document.getElementById('dmLoc').value),
      book_id: Number(document.getElementById('dmBook').value),
      qty: Number(document.getElementById('dmQty').value) || 1,
      reason_code: document.getElementById('dmReason').value,
      note: document.getElementById('dmNote').value,
    }});
    closeModal(); toast('Damaged stock written off', 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function pos() {
  const [books, locs, users] = await Promise.all([
    api('/api/books'),
    api('/api/locations'),
    state.user.role === 'super_admin' || state.user.role === 'zone_admin' ? api('/api/users') : Promise.resolve([]),
  ]);
  state.books = books;
  state.locations = locs;
  // A zone leader can also distribute books and hold the bill in their name.
  state.posDistributors = users.filter(user => (user.role === 'distributor' || user.role === 'zone_admin') && user.is_active);
  state.cart = [];
  state.razorpayAutoTried = null;
  const isZoneMapped = state.user.role !== 'super_admin' && state.user.zone_id != null;
  const defaultWarehouse = locs.find(l => l.type === 'warehouse' && l.parent_id == null);
  const defLoc = isZoneMapped
    ? state.user.zone_id
    : state.user.zone_id ||
      (state.user.role === 'super_admin' ? defaultWarehouse?.id || locs[0]?.id : null);
  const billingLocation = locs.find(l => l.id === (isZoneMapped ? state.user.zone_id : defLoc));
  if (!billingLocation && state.user.role !== 'super_admin') {
    toast('No assigned billing location is available', 'error'); return;
  }
  document.getElementById('content').innerHTML = `
    <div class="card">
      <h2>Quick-scan billing</h2>
      <div class="toolbar pos-scan-toolbar" id="scanBox">
        ${isZoneMapped ? `<span class="billing-location">Billing zone: <strong>${esc(billingLocation.name)}</strong></span>` : `<select id="billLoc" style="max-width:220px" onchange="renderPosDistributorOptions(); loadPosManualBooks(this.value)">${locs.map(l => `<option value="${l.id}" ${String(l.id) === String(defLoc) ? 'selected' : ''}>${esc(l.name)}</option>`).join('')}</select>`}
        <input id="scanInput" placeholder="Scan / type barcode or ISBN, press Enter" style="flex:1" onkeydown="if(event.key==='Enter')doScan(this.value)">
        <button id="cameraToggle" class="primary" onclick="openScannerPOS()">Scan with camera</button>
        <button class="action" onclick="invoiceList()">Invoice history</button>
        <select id="manualBook" onchange="posAddBySelect(this.value)" style="max-width:260px">
          <option value="">Loading assigned books...</option>
        </select>
      </div>
      <div id="posDistributorRow" class="form-row" style="max-width:420px"></div>
      <table id="cartTable">
        <tr><th>Book</th><th>Price</th><th>Qty</th><th>Total</th><th></th></tr>
      </table>
      <div id="cartEmpty" style="color:#8a6d3b;font-size:13px;margin-top:8px">Cart is empty. Scan a book to begin.</div>
      <div class="form-grid" style="margin-top:14px">
        <div class="form-row"><label>Customer name *</label><input id="custName" required onchange="scheduleRazorpayAuto()"></div>
        <div class="form-row"><label>Phone *</label><input id="custPhone" type="tel" required onchange="scheduleRazorpayAuto()"></div>
        <div class="form-row"><label id="payModeLabel">Payment mode</label>
          <select id="payMode" onchange="syncBillingPayer()">
            <option value="cash">Cash</option>
            <option value="upi">UPI</option>
            <option value="razorpay">Razorpay</option>
          </select>
        </div>
        <div class="form-row" id="payCollectedRow" hidden><label>Cash received at temple now (&#8377;)</label><input id="payAmountReceived" type="number" min="0" step="0.01" placeholder="Leave blank if the distributor still holds it" oninput="renderCart()"></div>
        <div class="form-row"><label>Payment ref (optional)</label><input id="payRef"></div>
        <div class="form-row"><label>Discount (&#8377;)</label><input id="discount" type="number" min="0" value="" oninput="renderCart()"></div>
      </div>
      <p id="payAmountHint" class="hint"></p>
      <div id="upiQrPanel" class="upi-qr-panel" hidden>
        <p>Scan this UPI QR code to pay. Save the invoice after payment.</p>
        <p class="hint">If this zone has no QR configured, the default QR is used.</p>
        <img src="/upi-qr.jpeg" alt="ISKCON Jamnagar Books and Gifts UPI payment QR code">
      </div>
      <div id="razorpayInfo" class="upi-qr-panel" hidden>
        <p id="razorpayAutoHint" class="hint"></p>
        <button id="razorpayShowPending" class="action" type="button" hidden onclick="reopenPendingPayment()">Show pending QR</button>
      </div>
      <div style="margin-top:14px;display:flex;justify-content:space-between;align-items:center">
        <div><strong>Total:</strong> <span id="cartTotal">&#8377;0.00</span></div>
        <button id="checkoutButton" class="primary" onclick="checkout()">Save / Share</button>
      </div>
    </div>`;
  renderPosDistributorOptions();
  await loadPosManualBooks(defLoc);
  renderCart();
  toggleUpiQr();
  document.getElementById('scanInput').focus();
}

function billingIsDistributorBill() {
  if (state.user.role === 'distributor') return true;
  const select = document.getElementById('posDistributor');
  return Boolean(select && select.value);
}

// A distributor bill always starts with the distributor holding the customer's
// cash, even when a zone leader rang it, so only the temple counter records how
// much it took at billing. The zone receives the distributor's cash later with
// Receive cash and hands it over in Payment In.
function billingCanCollectPayer() {
  return hasRole('super_admin') && billingIsDistributorBill();
}

// Only cash taken by the temple is recorded at billing. Online payments reach
// the temple directly, and zone-collected cash stays Due to zone until it is
// received.
function billingCollectsCash() {
  const mode = document.getElementById('payMode')?.value || 'cash';
  return billingCanCollectPayer() && mode === 'cash';
}

// A distributor bill is paid by the customer when it is rung. This field only
// records how much of that cash the temple took at billing; the rest stays with
// the distributor and is received later with Receive cash.
function syncBillingPayer() {
  const distributorBill = billingIsDistributorBill();
  const collectPayer = billingCollectsCash();
  const collectedRow = document.getElementById('payCollectedRow');
  if (collectedRow) collectedRow.hidden = !collectPayer;
  const modeLabel = document.getElementById('payModeLabel');
  if (modeLabel) modeLabel.textContent = distributorBill ? 'Customer paid by' : 'Payment mode';
  const collectedInput = document.getElementById('payAmountReceived');
  if (collectedInput && !collectPayer) collectedInput.value = '';
  toggleUpiQr();
  scheduleRazorpayAuto();
}

let razorpayAutoTimer = null;

// The Razorpay QR can only be created once the bill is complete, because the
// invoice and its stock reservation are created together with the QR. So wait
// for a cart and customer details, then save the bill automatically instead of
// making the cashier press Save / Share.
function razorpayAutoMissing() {
  if (!state.cart.length) return 'Add at least one book to the cart';
  const name = (document.getElementById('custName')?.value || '').trim();
  if (!name) return 'Enter the customer name';
  const phone = (document.getElementById('custPhone')?.value || '').replace(/\D/g, '');
  if (phone.length < 10) return 'Enter the customer phone number';
  return '';
}

// The pending bill is identified by what the cashier has entered. Remembering
// the last attempt stops a rejected save from firing again on every keystroke.
function razorpayAutoSignature() {
  return JSON.stringify({
    cart: state.cart.map(item => [item.barcode, item.qty]),
    name: (document.getElementById('custName')?.value || '').trim(),
    phone: (document.getElementById('custPhone')?.value || '').replace(/\D/g, ''),
    discount: document.getElementById('discount')?.value || '',
    location: document.getElementById('billLoc')?.value || '',
    distributor: document.getElementById('posDistributor')?.value || '',
    received: document.getElementById('payAmountReceived')?.value || '',
  });
}

function updateRazorpayAutoHint() {
  const hint = document.getElementById('razorpayAutoHint');
  if (!hint) return;
  const reopen = document.getElementById('razorpayShowPending');
  const mode = document.getElementById('payMode')?.value;
  if (mode !== 'razorpay') {
    hint.textContent = '';
    if (reopen) reopen.hidden = true;
    return;
  }
  const pending = state.pendingPayment && !state.pendingPayment.paymentRef
    ? state.pendingPayment
    : null;
  if (reopen) reopen.hidden = !(pending && pending.razorpayQrImageUrl);
  if (pending) {
    hint.textContent = `A Razorpay QR for ${pending.invoiceNumber} is still pending. Show it again for the customer, or close that payment screen when they are done.`;
    return;
  }
  const missing = razorpayAutoMissing();
  if (missing) {
    hint.textContent = `${missing}. The QR is generated automatically when the bill is ready.`;
    return;
  }
  hint.textContent = state.razorpayAutoTried === razorpayAutoSignature()
    ? 'The QR was not generated automatically. Fix the message above, or press Save / Share.'
    : 'Generating the Razorpay QR…';
}

function scheduleRazorpayAuto(delay = 250) {
  if (razorpayAutoTimer) clearTimeout(razorpayAutoTimer);
  razorpayAutoTimer = setTimeout(maybeAutoGenerateRazorpay, delay);
}

async function maybeAutoGenerateRazorpay() {
  razorpayAutoTimer = null;
  if (document.getElementById('payMode')?.value !== 'razorpay') return;
  const backdrop = document.getElementById('modalBackdrop');
  if (backdrop && !backdrop.hidden) return;
  updateRazorpayAutoHint();
  if (state.pendingPayment || submitLocks.has('checkout')) return;
  if (razorpayAutoMissing()) return;
  const signature = razorpayAutoSignature();
  if (state.razorpayAutoTried === signature) return;
  state.razorpayAutoTried = signature;
  await checkout();
  if (!state.pendingPayment) updateRazorpayAutoHint();
}

function reopenPendingPayment() {
  const pending = state.pendingPayment;
  if (!pending || pending.paymentRef) return;
  if (!pending.razorpayQrImageUrl) {
    toast('Open this invoice from Invoice history to see its QR code.', 'info');
    return;
  }
  showPendingPayment({
    invoice_id: pending.invoiceId,
    invoice_number: pending.invoiceNumber,
    total: pending.total,
    razorpay_qr_image_url: pending.razorpayQrImageUrl,
  });
}

function renderPosDistributorOptions() {
  const row = document.getElementById('posDistributorRow');
  if (!row) return;
  if (!hasAnyRole('super_admin', 'zone_admin')) {
    row.hidden = true;
    row.innerHTML = '';
    syncBillingPayer();
    return;
  }
  const locationSelect = document.getElementById('billLoc');
  const location = locationSelect
    ? state.locations.find(l => l.id === Number(locationSelect.value))
    : state.locations.find(l => l.id === state.user.zone_id);
  const isSuper = state.user.role === 'super_admin';
  const isWarehouse = location?.type === 'warehouse';
  // Super admins can attribute a godown sale to anyone, or a zone sale to a
  // distributor or zone leader from that zone. Zone admins are already limited
  // to their own zone by the users endpoint.
  const distributors = isSuper
    ? (isWarehouse ? state.posDistributors
      : state.posDistributors.filter(user => Number(user.zone_id) === Number(location?.id)))
    : state.posDistributors;
  if (!distributors.length) {
    row.hidden = true;
    row.innerHTML = '';
    syncBillingPayer();
    return;
  }
  const previous = document.getElementById('posDistributor')?.value || '';
  // A zone admin usually distributes the books themselves, so their own name
  // is the default distributor. Choosing Walk-in is one change away when the
  // sale really is a plain zone sale.
  const selfId = !isSuper && state.user.role === 'zone_admin'
    && distributors.some(user => Number(user.id) === Number(state.user.id))
    ? String(state.user.id)
    : '';
  const selectedId = previous || selfId;
  const label = isSuper
    ? (isWarehouse
      ? 'Bill this godown sale to a distributor or zone leader (optional)'
      : 'Bill this sale to a distributor or zone leader in this zone (optional)')
    : 'Bill this sale to a distributor or zone leader in your zone (optional)';
  row.hidden = false;
  row.innerHTML = `<label for="posDistributor">${label}</label>
    <select id="posDistributor" onchange="syncBillingPayer()">
      <option value=""${selectedId === '' ? ' selected' : ''}>Walk-in customer (paid in full)</option>
      ${distributors.map(distributor => `<option value="${distributor.id}"${String(distributor.id) === selectedId ? ' selected' : ''}>${esc(distributor.name)}${distributor.role === 'zone_admin' ? ' (zone leader)' : ''}</option>`).join('')}
    </select>
    <span class="hint">${isSuper
      ? 'Only a cash bill is due to the zone; a UPI or Razorpay payment settles it at billing. A distributor bill is not added to distributor stock.'
      : 'Your name is selected by default, so cash bills start Due to zone. Choose Walk-in for a plain zone sale; UPI or Razorpay settles at billing.'}</span>`;
  syncBillingPayer();
}

function toggleUpiQr() {
  const panel = document.getElementById('upiQrPanel');
  const razorpayInfo = document.getElementById('razorpayInfo');
  const modeSelect = document.getElementById('payMode');
  const mode = modeSelect ? modeSelect.value : 'cash';
  if (panel) panel.hidden = mode !== 'upi';
  const qrImage = panel?.querySelector('img');
  const billingLocation = document.getElementById('billLoc');
  const locationId = billingLocation ? billingLocation.value : state.user?.zone_id;
  if (qrImage) {
    const source = locationId
      ? `/api/locations/${encodeURIComponent(locationId)}/upi-qr`
      : '/upi-qr.jpeg';
    if (qrImage.dataset.locationId !== String(locationId || '') || qrImage.dataset.source !== source) {
      qrImage.src = source;
      qrImage.dataset.locationId = String(locationId || '');
      qrImage.dataset.source = source;
    }
  }
  if (razorpayInfo) razorpayInfo.hidden = mode !== 'razorpay';
  const amountInput = document.getElementById('payAmountReceived');
  if (amountInput) amountInput.disabled = !billingCollectsCash();
  renderCart();
}

function addToCart(b) {
  const ex = state.cart.find(i => i.barcode === b.barcode);
  if (ex) ex.qty++;
  else state.cart.push({ barcode: b.barcode, title: b.title, price: b.price, qty: 1 });
  renderCart();
}

function posAddBySelect(val) {
  document.getElementById('manualBook').value = '';
  if (!val) return;
  (async () => {
    try { const b = await api('/api/books/lookup/' + encodeURIComponent(val)); addToCart(b); toast(b.title + ' added', 'success'); }
    catch (e) { toast(e.message, 'error'); }
  })();
}

async function loadPosManualBooks(locationId) {
  const select = document.getElementById('manualBook');
  if (!select) return;
  if (!locationId) {
    select.innerHTML = '<option value="">No billing location selected</option>';
    return;
  }
  select.innerHTML = '<option value="">Loading assigned books...</option>';
  try {
    const stock = await api('/api/stock?location_id=' + encodeURIComponent(locationId));
    const selectedLocationId = document.getElementById('billLoc')?.value || state.user?.zone_id;
    if (Number(selectedLocationId) !== Number(locationId)) return;
    const availableBookIds = new Set(
      stock.filter(item => Number(item.qty) > 0).map(item => Number(item.book_id))
    );
    const books = state.books.filter(book => availableBookIds.has(Number(book.id)));
    select.innerHTML = books.length
      ? `<option value="">&mdash; manual search &mdash;</option>${books.map(book => `<option value="${esc(book.barcode)}">${esc(book.title)}</option>`).join('')}`
      : '<option value="">No books in stock at this location</option>';
  } catch (e) {
    const selectedLocationId = document.getElementById('billLoc')?.value || state.user?.zone_id;
    if (Number(selectedLocationId) !== Number(locationId)) return;
    select.innerHTML = '<option value="">Could not load assigned books</option>';
    toast(e.message, 'error');
  }
}

async function doScan(code, opts = {}) {
  const c = document.getElementById('scanInput');
  if (c) c.value = '';
  if (!code) return;
  try {
    const b = await api('/api/books/lookup/' + encodeURIComponent(code.trim()));
    addToCart(b);
    const message = b.title + ' added. Ready for the next scan.';
    toast(message, 'success');
    if (c) c.focus();
    return message;
  } catch (e) {
    if (!opts.rethrow) toast(e.message, 'error');
    if (c) c.focus();
    if (opts.rethrow) throw e;
  }
}

function setCartQty(i, v) { state.cart[i].qty = Math.max(1, Number(v) || 1); renderCart(); }
function removeCart(i) { state.cart.splice(i, 1); renderCart(); }

function renderCart() {
  const table = document.getElementById('cartTable');
  if (!table) return;
  const subtotal = state.cart.reduce((a, i) => a + i.price * i.qty, 0);
  const disc = Number(document.getElementById('discount')?.value) || 0;
  const total = Math.max(0, subtotal - disc);
  document.getElementById('cartEmpty').hidden = state.cart.length > 0;
  table.innerHTML = `<tr><th>Book</th><th>Price</th><th>Qty</th><th>Total</th><th></th></tr>` +
    state.cart.map((i, idx) => `<tr>
      <td><span class="cart-book-title">${esc(i.title)}</span><span class="cart-book-barcode">${esc(i.barcode)}</span></td>
      <td>&#8377;${i.price.toFixed(2)}</td>
      <td><input type="number" min="1" value="${i.qty}" style="width:60px" onchange="setCartQty(${idx},this.value)"></td>
      <td>&#8377;${(i.price * i.qty).toFixed(2)}</td>
      <td><button class="danger" onclick="removeCart(${idx})">x</button></td>
    </tr>`).join('');
  updateTablePagination(table);
  document.getElementById('cartTotal').textContent = `&#8377;${total.toFixed(2)}`;
  document.getElementById('cartTotal').innerHTML = `&#8377;${total.toFixed(2)}`;
  const hint = document.getElementById('payAmountHint');
  if (hint) {
    const mode = document.getElementById('payMode')?.value;
    if (mode === 'razorpay') {
      hint.textContent = 'Razorpay collects the full amount through the QR code. The bill saves automatically when the QR is generated.';
    } else if (!billingIsDistributorBill()) {
      hint.textContent = 'The customer pays the full amount at billing.';
    } else if (mode === 'upi' || mode === 'card') {
      hint.textContent = 'The customer paid online, so the temple has the money and this bill is settled at billing. Nothing is due to the zone.';
    } else if (!billingCanCollectPayer()) {
      hint.textContent = 'The distributor collected the full amount from the customer; this bill is due to the zone until Receive cash.';
    } else if (!billingCollectsCash()) {
      hint.textContent = 'A credit sale has no cash to collect yet; this bill is due to the zone.';
    } else {
      const raw = document.getElementById('payAmountReceived')?.value;
      if (raw === '' || raw === undefined || raw === null) {
        hint.textContent = 'Nothing collected at the temple yet; the full amount stays due to the zone.';
      } else {
        const received = Math.max(0, Number(raw) || 0);
        const due = Math.max(0, Math.round((total - received) * 100) / 100);
        hint.textContent = due > 0
          ? `Collected ₹${received.toFixed(2)} at the temple; ₹${due.toFixed(2)} stays due to the zone.`
          : 'The temple has collected this bill in full; nothing is due to the zone.';
      }
    }
  }
  scheduleRazorpayAuto();
}

function whatsappPhoneNumber(value) {
  const raw = String(value || '').trim();
  let digits = raw.replace(/\D/g, '');
  if (digits.startsWith('00')) digits = digits.slice(2);
  if (digits.length === 10) digits = '91' + digits;
  else if (digits.length === 11 && digits.startsWith('0')) digits = '91' + digits.slice(1);
  return digits.length >= 11 && digits.length <= 15 ? digits : null;
}

let zxingLoadPromise = null;

const SCAN_FORMATS = [
  'qr_code', 'ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_128', 'code_39', 'code_93',
  'itf', 'codabar', 'data_matrix', 'pdf417', 'aztec',
];

const scanner = {
  session: 0, stream: null, detector: null, reader: null, canvas: null, timer: null,
  open: false, facing: 'environment', torch: false, lastCode: '', lastAt: 0,
  onResult: null, continuous: false, hits: 0, nativeMissing: false, playing: false,
};

function scannerEl(id) { return document.getElementById(id); }

function scannerStatus(text, kind = '') {
  const el = scannerEl('scanStatus');
  if (!el) return;
  el.textContent = text;
  el.className = 'scanner-status' + (kind ? ' ' + kind : '');
}

let scanAudioCtx = null;

function scanBeep() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (Ctx) {
      if (!scanAudioCtx) scanAudioCtx = new Ctx();
      if (scanAudioCtx.state === 'suspended') scanAudioCtx.resume().catch(() => {});
      const osc = scanAudioCtx.createOscillator();
      const gain = scanAudioCtx.createGain();
      const t = scanAudioCtx.currentTime;
      osc.type = 'sine';
      osc.frequency.value = 1150;
      gain.gain.setValueAtTime(0.0001, t);
      gain.gain.exponentialRampToValueAtTime(0.2, t + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.12);
      osc.connect(gain).connect(scanAudioCtx.destination);
      osc.start(t);
      osc.stop(t + 0.14);
    }
  } catch (e) { /* sound is a bonus, never a requirement */ }
  if (navigator.vibrate) navigator.vibrate(45);
}

function scannerVideoEl() { return scannerEl('scanVideo'); }

function scannerTrack() {
  return scanner.stream ? (scanner.stream.getVideoTracks()[0] || null) : null;
}

async function scannerBuildDetector() {
  if (scanner.nativeMissing || !('BarcodeDetector' in window)) { scanner.nativeMissing = true; return null; }
  try {
    const supported = await BarcodeDetector.getSupportedFormats();
    const formats = SCAN_FORMATS.filter(f => supported.includes(f));
    if (!formats.length) { scanner.nativeMissing = true; return null; }
    return new BarcodeDetector({ formats });
  } catch (e) {
    scanner.nativeMissing = true;
    return null;
  }
}

function scannerBuildReader() {
  if (scanner.reader || !window.ZXingBrowser?.BrowserMultiFormatReader) return scanner.reader;
  let hints;
  const Z = window.ZXing;
  if (Z?.DecodeHintType) {
    hints = new Map();
    hints.set(Z.DecodeHintType.TRY_HARDER, true);
    if (Z.BarcodeFormat) {
      const picks = ['QR_CODE', 'EAN_13', 'EAN_8', 'UPC_A', 'UPC_E', 'CODE_128', 'CODE_39', 'ITF',
        'DATA_MATRIX', 'PDF_417', 'AZTEC', 'CODABAR']
        .map(name => Z.BarcodeFormat[name]).filter(Boolean);
      if (picks.length) hints.set(Z.DecodeHintType.POSSIBLE_FORMATS, picks);
    }
  }
  scanner.reader = new ZXingBrowser.BrowserMultiFormatReader(hints);
  return scanner.reader;
}

async function scannerDecodeFrameZxing(video) {
  const reader = scannerBuildReader();
  if (!reader || !video.videoWidth || !video.videoHeight) return null;
  if (!scanner.canvas) scanner.canvas = document.createElement('canvas');
  const canvas = scanner.canvas;
  const scale = Math.min(1, 1280 / video.videoWidth);
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext('2d', { willReadFrequently: true })
    .drawImage(video, 0, 0, canvas.width, canvas.height);
  const result = await reader.decodeFromCanvas(canvas);
  return result?.getText?.() || null;
}

function scannerLoop(session) {
  clearTimeout(scanner.timer);
  const step = async () => {
    if (!scanner.open || session !== scanner.session) return;
    const video = scannerVideoEl();
    if (video && video.readyState >= 2) {
      let code = null;
      try {
        if (scanner.detector) {
          const found = await scanner.detector.detect(video);
          if (found.length) code = found[0].rawValue;
        } else {
          code = await scannerDecodeFrameZxing(video);
        }
      } catch (e) { /* an unreadable frame is the normal case */ }
      if (code && scanner.open && session === scanner.session) scannerHit(code);
    }
    if (!scanner.open || session !== scanner.session) return;
    scanner.timer = setTimeout(step, scanner.detector ? 120 : 240);
  };
  step();
}

async function scannerHit(code) {
  const value = String(code || '').trim();
  if (!value) return;
  const now = Date.now();
  // The camera keeps seeing the same code while it is held up: staying on a
  // repeat should not re-add the book. Only accept the code again once it has
  // been out of view for a moment (or a different code was scanned in between).
  if (value === scanner.lastCode && now - scanner.lastAt < 1200) {
    scanner.lastAt = now;
    return;
  }
  scanner.lastCode = value;
  scanner.lastAt = now;
  scanBeep();
  const cb = scanner.onResult;
  if (scanner.continuous) {
    scanner.hits += 1;
    const tag = scannerEl('scanCount');
    if (tag) { tag.hidden = false; tag.textContent = `${scanner.hits} scanned`; }
    scannerStatus(`${value}`, 'ok');
    if (cb) {
      try {
        const message = await cb(value);
        if (message) scannerStatus(`\u2713 ${message}`, 'ok');
      } catch (e) {
        scannerStatus(e.message || 'Not found', 'error');
      }
    }
    return;
  }
  scannerStop();
  closeModal();
  if (cb) {
    try { await cb(value); } catch (e) { toast(e.message || 'Scan failed', 'error'); }
  }
}

function scannerCameraError(err) {
  const name = err?.name || '';
  if (name === 'NotAllowedError') return 'Camera permission blocked. Allow it from the address bar, or type the code instead.';
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return 'No camera found on this device. Type the code instead.';
  if (name === 'NotReadableError') return 'The camera is busy in another app. Close it and try again.';
  return 'Camera unavailable: ' + (err?.message || err);
}

async function scannerRefreshControls() {
  const torchBtn = scannerEl('scanTorch');
  if (torchBtn) {
    const caps = scannerTrack()?.getCapabilities?.() || {};
    torchBtn.hidden = !caps.torch;
    torchBtn.textContent = scanner.torch ? 'Torch off' : 'Torch on';
  }
  const flipBtn = scannerEl('scanFlip');
  if (flipBtn) {
    try {
      const cams = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'videoinput');
      flipBtn.hidden = cams.length < 2;
    } catch (e) {
      flipBtn.hidden = true;
    }
  }
}

async function scannerStartCamera() {
  const session = ++scanner.session;
  const video = scannerVideoEl();
  if (!video) return;
  scannerStatus('Starting camera\u2026');
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: {
        facingMode: { ideal: scanner.facing },
        width: { ideal: 1920 },
        height: { ideal: 1080 },
        frameRate: { ideal: 30 },
        advanced: [{ focusMode: 'continuous' }],
      },
    });
    if (!scanner.open || session !== scanner.session) { stream.getTracks().forEach(t => t.stop()); return; }
    scanner.stream = stream;
    video.srcObject = stream;
    await video.play().catch(() => {});
    scanner.playing = true;
    scannerRefreshControls();
    scannerStatus(scanner.continuous
      ? 'Camera stays on \u2014 scan each item in turn.'
      : 'Point the camera at the barcode or QR code.');
    scannerLoop(session);
  } catch (err) {
    scannerStatus(scannerCameraError(err), 'error');
  }
}

async function scannerToggleTorch() {
  const track = scannerTrack();
  if (!track) return;
  try {
    scanner.torch = !scanner.torch;
    await track.applyConstraints({ advanced: [{ torch: scanner.torch }] });
    scannerRefreshControls();
  } catch (e) {
    scanner.torch = false;
    toast('Torch is not available on this camera', 'error');
  }
}

async function scannerFlip() {
  if (!scanner.open) return;
  scanner.facing = scanner.facing === 'environment' ? 'user' : 'environment';
  scanner.session++;
  clearTimeout(scanner.timer);
  scanner.timer = null;
  if (scanner.stream) { scanner.stream.getTracks().forEach(t => t.stop()); scanner.stream = null; }
  scanner.torch = false;
  const video = scannerVideoEl();
  if (video) video.srcObject = null;
  await scannerStartCamera();
}

async function scannerDecodeFile(file) {
  if (!file) return;
  scannerStatus('Reading image\u2026');
  let code = null;
  const url = URL.createObjectURL(file);
  try {
    const det = scanner.detector || await scannerBuildDetector();
    if (det && window.createImageBitmap) {
      try {
        const bitmap = await createImageBitmap(file);
        const found = await det.detect(bitmap);
        if (found.length) code = found[0].rawValue;
        if (bitmap.close) bitmap.close();
      } catch (e) { /* fall back to ZXing below */ }
    }
    if (!code) {
      await loadZXing();
      const result = await scannerBuildReader().decodeFromImageUrl(url);
      code = result?.getText?.() || null;
    }
  } catch (e) {
    code = null;
  } finally {
    URL.revokeObjectURL(url);
    const input = scannerEl('scanFile');
    if (input) input.value = '';
  }
  if (!scanner.open) return;
  if (code) scannerHit(code);
  else scannerStatus('No barcode found in that image. Try a sharper, closer photo.', 'error');
}

async function openScanner({ onResult = null, continuous = false } = {}) {
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    toast('Camera scanning needs HTTPS and camera permission. Type the code instead.', 'error');
    return;
  }
  openModal(`
    <h3>Scan barcode or QR</h3>
    <div class="scanner">
      <div class="scanner-stage">
        <video id="scanVideo" playsinline muted autoplay></video>
        <div class="scanner-frame" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
        <div class="scanner-laser" aria-hidden="true"></div>
        ${continuous ? '<span class="scanner-count" id="scanCount" hidden></span>' : ''}
      </div>
      <p class="scanner-status" id="scanStatus">Starting camera\u2026</p>
      <div class="scanner-actions">
        <button id="scanTorch" class="action" type="button" hidden>Torch on</button>
        <button id="scanFlip" class="action" type="button" hidden>Switch camera</button>
        <label class="action scanner-file">Upload image<input id="scanFile" type="file" accept="image/*" hidden></label>
        <button id="scanClose" class="primary" type="button">Done</button>
      </div>
      <p class="hint">No camera? Close this and type the code in the scan field.</p>
    </div>`);
  scanner.open = true;
  scanner.session++;
  scanner.continuous = continuous;
  scanner.onResult = onResult;
  scanner.hits = 0;
  scanner.torch = false;
  scanner.lastCode = '';
  scanner.lastAt = 0;
  scanner.detector = null;
  scanner.reader = null;
  scannerEl('scanTorch').addEventListener('click', scannerToggleTorch);
  scannerEl('scanFlip').addEventListener('click', scannerFlip);
  scannerEl('scanClose').addEventListener('click', () => closeModal());
  scannerEl('scanFile').addEventListener('change', e => scannerDecodeFile(e.target.files?.[0]));
  scanner.detector = await scannerBuildDetector();
  if (!scanner.open) return;
  if (!scanner.detector) loadZXing().catch(() => {});
  await scannerStartCamera();
}

function openScannerHere() {
  const handler = scanCameraHandler;
  openScanner({ onResult: handler ? code => handler(code) : null });
}

function openScannerPOS() {
  openScanner({ continuous: true, onResult: code => doScan(code, { rethrow: true }) });
}

async function loadZXing() {
  if (window.ZXingBrowser?.BrowserMultiFormatReader) return;
  if (!zxingLoadPromise) {
    zxingLoadPromise = (async () => {
      for (const file of ['zxing-library.min.js', 'zxing-browser.min.js']) {
        await new Promise((resolve, reject) => {
          const script = document.createElement('script');
          script.src = new URL('/vendor/' + file, document.baseURI).href;
          script.onload = resolve;
          script.onerror = () => reject(new Error(`Failed to load camera scanner (${file})`));
          document.head.append(script);
        });
      }
    })().catch(e => {
      zxingLoadPromise = null;
      throw e;
    });
  }
  await zxingLoadPromise;
}

function scannerPause() {
  clearTimeout(scanner.timer);
  scanner.timer = null;
  if (scanner.stream) {
    scanner.stream.getTracks().forEach(t => t.stop());
    scanner.stream = null;
  }
  const video = scannerVideoEl();
  if (video) video.srcObject = null;
}

function scannerStop() {
  scanner.open = false;
  scanner.session++;
  scannerPause();
  scanner.torch = false;
  scanner.playing = false;
}

function stopCam() { scannerStop(); }

// Phones and laptops can hold the camera open when the tab goes away; release
// it while the page is hidden and resume the preview when it comes back.
document.addEventListener('visibilitychange', () => {
  if (!scanner.open) return;
  if (document.hidden) {
    scanner.session++;
    scannerPause();
  } else if (scanner.playing) {
    scannerStartCamera();
  }
});

function billAreaCacheKey() {
  try {
    return JSON.parse(localStorage.getItem('billArea') || 'null');
  } catch (e) {
    return null;
  }
}

function billAreaFromCoordinates(latitude, longitude) {
  const cached = billAreaCacheKey();
  if (!cached || !cached.area) return null;
  if (Date.now() - Number(cached.at || 0) > 6 * 60 * 60 * 1000) return null;
  const dLat = Math.abs(Number(cached.lat) - latitude);
  const dLon = Math.abs(Number(cached.lon) - longitude);
  // Roughly 300 m; staff bill from the same stall all day.
  return dLat < 0.003 && dLon < 0.003 ? cached.area : null;
}

function rememberBillArea(latitude, longitude, area) {
  try {
    localStorage.setItem('billArea', JSON.stringify({
      lat: latitude, lon: longitude, area, at: Date.now(),
    }));
  } catch (e) { /* storage may be full or disabled */ }
}

function areaFromNominatim(result) {
  const address = (result && result.address) || {};
  const pick = keys => keys.map(k => address[k]).find(Boolean);
  const locality = pick(['neighbourhood', 'suburb', 'quarter', 'city_district', 'residential', 'village']);
  const city = pick(['city', 'town', 'municipality', 'county']);
  const district = address.state_district;
  const state = address.state;
  const parts = [];
  [locality, city, district, state].forEach(part => {
    if (part && !parts.some(existing => existing.toLowerCase() === String(part).toLowerCase())) {
      parts.push(part);
    }
  });
  return parts.join(', ') || result?.display_name || '';
}

function areaFromBigDataCloud(result) {
  const parts = [];
  [result?.locality, result?.city, result?.principalSubdivision].forEach(part => {
    if (part && !parts.some(existing => existing.toLowerCase() === String(part).toLowerCase())) {
      parts.push(part);
    }
  });
  return parts.join(', ');
}

async function fetchJsonWithin(url, ms) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    const response = await fetch(url, { signal: controller.signal, headers: { Accept: 'application/json' } });
    if (!response.ok) throw new Error('HTTP ' + response.status);
    return await response.json();
  } finally {
    clearTimeout(timer);
  }
}

// PythonAnywhere's free tier blocks outbound requests to OpenStreetMap, so the
// server cannot name the place. The browser can, and its answer travels with
// the bill. A fallback provider keeps one outage from blanking the area.
async function lookupBillArea(latitude, longitude) {
  const cached = billAreaFromCoordinates(latitude, longitude);
  if (cached) return cached;
  const queries = [
    () => fetchJsonWithin(
      'https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=18&addressdetails=1&lat='
        + encodeURIComponent(latitude) + '&lon=' + encodeURIComponent(longitude),
      2500,
    ).then(areaFromNominatim),
    () => fetchJsonWithin(
      'https://api.bigdatacloud.net/data/reverse-geocode-client?latitude='
        + encodeURIComponent(latitude) + '&longitude=' + encodeURIComponent(longitude)
        + '&localityLanguage=en',
      2500,
    ).then(areaFromBigDataCloud),
  ];
  for (const query of queries) {
    try {
      const area = String(await query() || '').trim();
      if (area) {
        rememberBillArea(latitude, longitude, area);
        return area;
      }
    } catch (error) { /* try the next provider */ }
  }
  return '';
}

function currentPosition() {
  if (!navigator.geolocation) {
    return Promise.resolve({ location: null, reason: 'Location is not supported by this browser.' });
  }
  return new Promise(resolve => {
    try {
      navigator.geolocation.getCurrentPosition(
        position => resolve({
          location: {
            latitude: position.coords.latitude,
            longitude: position.coords.longitude,
          },
          reason: '',
        }),
        error => {
          const reasons = {
            1: 'Location permission was denied.',
            2: 'The device could not determine its location.',
            3: 'Location lookup timed out.',
          };
          resolve({
            location: null,
            reason: reasons[error.code] || 'Location could not be captured.',
          });
        },
        { enableHighAccuracy: false, maximumAge: 30000, timeout: 12000 },
      );
    } catch (error) {
      resolve({ location: null, reason: 'Location could not be captured.' });
    }
  });
}

async function captureBillLocation() {
  const { location, reason } = await currentPosition();
  if (!location) return { location: null, areaName: '', reason };
  const areaName = await lookupBillArea(location.latitude, location.longitude);
  return {
    location,
    areaName,
    reason: areaName ? '' : 'The area name could not be looked up.',
  };
}

async function checkout() {
  if (!beginSubmit('checkout', 'checkoutButton', 'Saving bill…')) return;
  const razorpay = document.getElementById('payMode')?.value === 'razorpay';
  if (razorpay) {
    showBusy(
      'Generating Razorpay QR…',
      'Saving the bill and creating the QR code. This can take a few seconds.',
    );
  }
  try {
    await checkoutOnce();
  } finally {
    if (razorpay) hideBusy();
    endSubmit('checkout', 'checkoutButton');
  }
}

async function checkoutOnce() {
  if (!state.cart.length) { toast('Cart is empty', 'error'); return; }
  const custName = document.getElementById('custName').value.trim();
  const custPhone = document.getElementById('custPhone').value.trim();
  const payMode = document.getElementById('payMode').value;
  const payRef = document.getElementById('payRef').value.trim();
  if (!custName) return toast('Customer name is required', 'error');
  if (!custPhone) return toast('Phone number is required', 'error');
  let amountReceived = null;
  if (billingCollectsCash()) {
    const amountRaw = document.getElementById('payAmountReceived').value.trim();
    if (amountRaw !== '') amountReceived = Number(amountRaw);
    if (amountReceived !== null && (!Number.isFinite(amountReceived) || amountReceived < 0)) {
      return toast('Amount collected must be zero or more', 'error');
    }
  }
  const purchasedItems = state.cart.map(i => ({ title: i.title, qty: i.qty }));
  const distributorSelect = document.getElementById('posDistributor');
  const distributorId = distributorSelect && distributorSelect.value ? Number(distributorSelect.value) : null;
  if (!state.checkoutRequestId) state.checkoutRequestId = newRequestId();
  const { location, areaName, reason: locationWarning } = await captureBillLocation();
  let res;
  try {
    res = await api('/api/pos/invoices', { method: 'POST', body: {
      location_id: state.user.role !== 'super_admin' ? state.user.zone_id : Number(document.getElementById('billLoc').value),
      distributor_id: distributorId,
      latitude: location?.latitude ?? null,
      longitude: location?.longitude ?? null,
      area_name: areaName || null,
      customer_name: custName, customer_phone: custPhone,
      payment_mode: payMode, payment_ref: payRef,
      amount_received: amountReceived,
      discount: Number(document.getElementById('discount').value) || 0,
      client_request_id: state.checkoutRequestId,
      items: state.cart.map(i => ({ barcode: i.barcode, qty: i.qty })),
    }});
  } catch (e) {
    toast(e.message, 'error');
    return;
  }
  state.checkoutRequestId = newRequestId();
  state.cart = [];
  renderCart();
  state.lastInvoice = {
    invoiceId: res.invoice_id, invoiceNumber: res.invoice_number,
    customerName: custName, customerPhone: custPhone,
    total: Number(res.total), items: purchasedItems,
    shareToken: res.share_token,
  };
  const billLocationWarning = locationWarning || res.location_warning;
  if (payMode === 'razorpay' && res.status === 'paid') {
    showSavedInvoice(res, 'Razorpay payment already confirmed');
    toast(`Invoice ${res.invoice_number} was already paid through Razorpay`, 'success');
    return;
  }
  if (payMode === 'razorpay' && res.status === 'failed') {
    toast('This Razorpay QR was closed without payment. Create a new bill to retry.', 'error');
    return;
  }
  if (payMode === 'razorpay') {
    state.pendingPayment = {
      invoiceId: res.invoice_id,
      invoiceNumber: res.invoice_number,
      customerName: custName,
      customerPhone: custPhone,
      total: Number(res.total),
      items: purchasedItems,
      razorpayQrImageUrl: res.razorpay_qr_image_url,
    };
    showPendingPayment(res);
    toast(billLocationWarning
      ? `Invoice saved${location ? ' with coordinates' : ' without location'}: ${billLocationWarning}`
      : (res.duplicate
        ? 'This bill was already saved; waiting for Razorpay payment confirmation'
        : 'Invoice saved; waiting for Razorpay payment confirmation'), billLocationWarning ? 'info' : 'success');
    return;
  }
  showSavedInvoice(res, `Payment: ${res.payment_mode.toUpperCase()}${payRef ? ` (${payRef})` : ''}`);
  toast(billLocationWarning
    ? `Invoice saved${location ? ' with coordinates' : ' without location'}: ${billLocationWarning}`
    : (res.duplicate ? 'This bill was already saved: ' + res.invoice_number : 'Invoice saved: ' + res.invoice_number),
    billLocationWarning ? 'info' : 'success');
}

function showSavedInvoice(invoice, detail) {
  const hasLocation = invoice.latitude != null && invoice.longitude != null
    && Number.isFinite(Number(invoice.latitude)) && Number.isFinite(Number(invoice.longitude));
  const mapUrl = hasLocation
    ? `https://www.google.com/maps?q=${Number(invoice.latitude)},${Number(invoice.longitude)}`
    : '';
  openModal(`<h3>Invoice saved</h3>
    <p><strong>${esc(invoice.invoice_number)}</strong> &mdash; &#8377;${Number(invoice.total).toFixed(2)}</p>
    ${hasLocation ? `<p class="hint"><strong>Bill area:</strong> ${esc(invoice.area_name || 'Area name unavailable')} · <a href="${mapUrl}" target="_blank" rel="noopener noreferrer">View on map</a></p>` : ''}
    <p class="hint">${esc(detail)}. Share opens the customer's WhatsApp chat with their invoice and a secure link to view or download the PDF. Save downloads the PDF again.</p>
    <div class="toolbar">
      <button class="primary" onclick="shareSavedInvoice(${invoice.invoice_id})">Share</button>
      <button id="saveInvoiceButton" class="action" disabled onclick="downloadInvoicePdf(${invoice.invoice_id})">Save</button>
      <button class="action" onclick="finishSavedInvoice()">Done</button>
    </div>
    <p id="invoicePdfStatus" class="hint">Preparing invoice PDF...</p>`);
  prepareInvoicePdf(invoice.invoice_id);
}

function resetBillingForm() {
  state.cart = [];
  state.lastInvoice = null;
  state.invoicePdf = null;
  state.pendingPayment = null;
  state.razorpayAutoTried = null;
  ['custName', 'custPhone', 'payRef', 'discount', 'payAmountReceived'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  const mode = document.getElementById('payMode');
  if (mode) mode.value = 'cash';
  renderCart();
  toggleUpiQr();
  document.getElementById('scanInput')?.focus();
}

function finishSavedInvoice() {
  closeModal();
  resetBillingForm();
  refreshCurrent();
}

function shareSavedInvoice(invoiceId) {
  // Send the customer a WhatsApp message with a public invoice link.
  shareInvoice(invoiceId);
}

function invoiceShareMeta(inv) {
  return {
    invoiceId: inv.invoiceId ?? inv.invoice_id ?? inv.id,
    invoiceNumber: inv.invoiceNumber ?? inv.invoice_number,
    customerName: (inv.customerName ?? inv.customer_name) || 'Customer',
    customerPhone: inv.customerPhone ?? inv.customer_phone,
    total: Number(inv.total),
    items: (inv.items || []).map(i => ({ title: i.title, qty: i.qty })),
    shareToken: inv.shareToken ?? inv.share_token,
  };
}

function invoiceShareLink(meta) {
  return meta.shareToken ? `${location.origin}/i/${encodeURIComponent(meta.shareToken)}` : null;
}

// Detail modals cache their invoice so Share can prepare the PDF without an
// extra invoice lookup.
const invoiceShareCache = {};

function whatsappInvoiceMessage(meta) {
  const lines = [
    `Hare Krishna ${meta.customerName},`,
    'Thank you for your purchase from ISKCON Jamnagar Books & Gifts.',
    '',
    `Invoice: ${meta.invoiceNumber}`,
    `Total: \u20b9${Number(meta.total).toFixed(2)}`,
  ];
  const link = invoiceShareLink(meta);
  if (link) lines.push('', 'View or download your invoice PDF here:', link);
  if (meta.items && meta.items.length) {
    lines.push('', 'Items:', ...meta.items.map(i => `- ${i.title} x ${i.qty}`));
  }
  return lines.join('\n');
}

function whatsappShareUrl(meta) {
  const number = whatsappPhoneNumber(meta.customerPhone);
  if (!number) throw new Error('This bill has no valid WhatsApp phone number');
  return `https://wa.me/${number}?text=${encodeURIComponent(whatsappInvoiceMessage(meta))}`;
}

function openWhatsApp(url) {
  const win = window.open(url, '_blank');
  if (win) {
    try { win.opener = null; win.focus(); } catch (_) {}
    return;
  }
  // Popups can be blocked. Navigating the current tab still takes the user
  // straight to the customer's chat instead of failing silently.
  window.location.href = url;
}

async function resolveInvoiceShareMeta(invoiceOrId) {
  if (invoiceOrId && typeof invoiceOrId === 'object') return invoiceShareMeta(invoiceOrId);
  if (invoiceOrId != null && state.lastInvoice?.invoiceId === invoiceOrId) return state.lastInvoice;
  if (invoiceOrId != null && invoiceShareCache[invoiceOrId]) return invoiceShareCache[invoiceOrId];

  const invoiceId = invoiceOrId ?? state.lastInvoice?.invoiceId;
  if (!invoiceId) throw new Error('Invoice details are not available');
  return invoiceShareMeta(await api('/api/pos/invoices/' + invoiceId));
}

async function shareInvoice(invoiceOrId) {
  let meta;
  try {
    meta = await resolveInvoiceShareMeta(invoiceOrId);
  } catch (e) {
    toast(e.message, 'error');
    return;
  }

  // Primary: WhatsApp chat with the customer and a public link to the invoice.
  const link = invoiceShareLink(meta);
  if (link) {
    try {
      openWhatsApp(whatsappShareUrl(meta));
      toast('Opening WhatsApp for ' + meta.customerName, 'success');
      return;
    } catch (_) {
      // No usable phone number; fall back to the device share sheet below.
    }
  }

  // Fallback: attach the PDF through the device share sheet when possible.
  let blob;
  try { blob = await fetchInvoicePdf(meta.invoiceId); }
  catch (e) { toast(e.message, 'error'); return; }

  const file = typeof File === 'undefined' ? null
    : new File([blob], `invoice-${meta.invoiceNumber || meta.invoiceId}.pdf`, { type: 'application/pdf' });
  if (file && navigator.share && navigator.canShare && navigator.canShare({ files: [file] })) {
    try {
      await navigator.share({
        files: [file],
        title: `Invoice ${meta.invoiceNumber || meta.invoiceId}`,
        text: whatsappInvoiceMessage(meta),
      });
      toast('Invoice PDF shared', 'success');
      return;
    } catch (e) {
      if (e.name === 'AbortError') return;
      // Device share failed; fall back to saving the PDF.
    }
  }

  savePdfFile(blob, meta.invoiceId);
  toast('Invoice PDF saved.', 'info');
}

async function fetchInvoicePdf(invoiceId) {
  if (state.invoicePdf?.invoiceId === invoiceId) return state.invoicePdf.file;
  const response = await fetch(`/api/pos/invoices/${invoiceId}/pdf`, {
    headers: { Authorization: 'Bearer ' + state.token },
  });
  if (response.status === 401) { logout(); throw new Error('Session expired'); }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || response.statusText || 'Could not load invoice PDF');
  }
  const file = await response.blob();
  state.invoicePdf = { invoiceId, file };
  return file;
}

async function prepareInvoicePdf(invoiceId) {
  const saveButton = document.getElementById('saveInvoiceButton');
  const status = document.getElementById('invoicePdfStatus');
  try {
    await fetchInvoicePdf(invoiceId);
    if (saveButton) saveButton.disabled = false;
    if (status) status.textContent = 'PDF is ready to save.';
  } catch (e) {
    if (saveButton) saveButton.disabled = false;
    if (status) status.textContent = `PDF could not be prepared yet: ${e.message}. Select Save to retry.`;
  }
}

function savePdfFile(file, invoiceId) {
  const url = URL.createObjectURL(file);
  const link = document.createElement('a');
  link.href = url;
  link.download = `invoice-${invoiceId}.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

async function downloadInvoicePdf(invoiceId) {
  try {
    const file = await fetchInvoicePdf(invoiceId);
    savePdfFile(file, invoiceId);
    toast('Invoice PDF downloaded', 'success');
  } catch (e) {
    toast(e.message, 'error');
  }
}

function showPendingPayment(invoice) {
  openModal(`<h3>Payment pending — ${esc(invoice.invoice_number)}</h3>
    <p>Total: &#8377;${Number(invoice.total).toFixed(2)}</p>
    <p class="hint">Ask the customer to scan this one-time QR code. The invoice is finalized only after Razorpay confirms the payment.</p>
    <div class="upi-qr-panel">
      <img src="${esc(invoice.razorpay_qr_image_url)}" alt="Razorpay payment QR code" onerror="this.hidden=true">
    </div>
    <p id="razorpayPaymentStatus" class="hint">Waiting for payment confirmation — this screen updates itself.</p>
    <button class="primary" onclick="checkInvoicePayment()">Check payment status</button>
    <button class="danger" onclick="cancelPendingPayment()">Cancel payment</button>
    <button class="action" onclick="stopPaymentPolling(); closeModal(); refreshCurrent()">Close (keep pending)</button>`);
  startPaymentPolling(invoice.invoice_id ?? state.pendingPayment?.invoiceId);
}

async function cancelPendingPayment() {
  const pending = state.pendingPayment;
  if (!pending) return;
  if (!window.confirm(
    'Cancel this Razorpay payment? The customer cannot scan this QR afterwards, and the reserved stock will be returned.'
  )) return;
  paymentCancelBusy = true;
  stopPaymentPolling();
  const statusEl = document.getElementById('razorpayPaymentStatus');
  if (statusEl) statusEl.textContent = 'Cancelling the QR and restoring stock...';
  try {
    await api(`/api/pos/invoices/${pending.invoiceId}/razorpay/cancel`, { method: 'POST' });
  } catch (e) {
    // The customer may have paid at the same moment; check before reporting.
    paymentCancelBusy = false;
    await checkInvoicePayment(pending.invoiceId, { silent: true });
    if (state.pendingPayment) {
      if (statusEl) statusEl.textContent = e.message;
      toast(e.message, 'error');
    }
    return;
  }
  stopPaymentPolling();
  closeModal();
  resetBillingForm();
  paymentCancelBusy = false;
  toast('Razorpay payment cancelled; stock restored', 'info');
  refreshCurrent();
}

let paymentPollTimer = null;
let paymentPollBusy = false;
let paymentCancelBusy = false;

function stopPaymentPolling() {
  if (paymentPollTimer) {
    clearInterval(paymentPollTimer);
    paymentPollTimer = null;
  }
}

// The Razorpay webhook settles the bill on the server. Polling our own invoice
// endpoint keeps the open screen in step, so the cashier never has to press
// anything. It stops as soon as the modal closes or the bill is finalized.
function startPaymentPolling(invoiceId) {
  stopPaymentPolling();
  if (!invoiceId) return;
  paymentPollTimer = setInterval(async () => {
    if (!document.getElementById('razorpayPaymentStatus')) { stopPaymentPolling(); return; }
    if (document.hidden || paymentPollBusy) return;
    if (state.pendingPayment?.invoiceId !== invoiceId) { stopPaymentPolling(); return; }
    paymentPollBusy = true;
    try {
      await checkInvoicePayment(invoiceId, { silent: true });
    } finally {
      paymentPollBusy = false;
    }
  }, 4000);
}

async function checkInvoicePayment(invoiceId, options = {}) {
  const silent = options.silent === true;
  const pending = state.pendingPayment?.invoiceId === invoiceId || !invoiceId
    ? state.pendingPayment
    : null;
  const id = invoiceId || pending?.invoiceId;
  if (!id) return;
  const statusEl = document.getElementById('razorpayPaymentStatus');
  if (statusEl && !silent) statusEl.textContent = 'Checking with the server...';
  try {
    const invoice = await api('/api/pos/invoices/' + id);
    if (paymentCancelBusy) return;
    if (invoice.status === 'paid') {
      stopPaymentPolling();
      const confirmed = pending || {
        invoiceId: id,
        invoiceNumber: invoice.invoice_number,
        customerName: invoice.customer_name,
        customerPhone: invoice.customer_phone,
        total: Number(invoice.total),
        items: invoice.items.map(i => ({ title: i.title, qty: i.qty })),
      };
      state.pendingPayment = null;
      state.razorpayAutoTried = null;
      updateRazorpayAutoHint();
      state.lastInvoice = {
        invoiceId: id,
        invoiceNumber: confirmed.invoiceNumber,
        customerName: confirmed.customerName || invoice.customer_name,
        customerPhone: confirmed.customerPhone || invoice.customer_phone,
        total: Number(confirmed.total),
        items: confirmed.items || invoice.items,
        shareToken: invoice.share_token,
      };
      showSavedInvoice({
        ...invoice,
        invoice_id: id,
        invoice_number: confirmed.invoiceNumber,
        total: confirmed.total,
      }, 'Razorpay payment confirmed');
      toast('Payment confirmed', 'success');
    } else if (invoice.status === 'failed') {
      stopPaymentPolling();
      if (pending) {
        openModal(`<h3>QR expired — ${esc(pending.invoiceNumber)}</h3>
          <p class="hint">No payment was received before the QR code closed. The reserved stock has been restored; create a new invoice to retry.</p>
          <button class="action" onclick="closeModal(); refreshCurrent()">Done</button>`);
      }
      if (state.pendingPayment?.invoiceId === id) state.pendingPayment = null;
      state.razorpayAutoTried = null;
      updateRazorpayAutoHint();
      toast('Payment QR expired; stock restored', 'error');
    } else if (invoice.status === 'pending') {
      if (!silent) {
        if (statusEl) statusEl.textContent = 'Still waiting for Razorpay payment confirmation.';
        else toast('Still waiting for Razorpay payment confirmation', 'info');
      }
    }
  } catch (e) {
    if (!silent) {
      if (statusEl) statusEl.textContent = 'Could not check payment status.';
      toast(e.message, 'error');
    }
  }
}

function isDistributorBill(inv) {
  if (!inv) return false;
  return inv.distributor_id != null || inv.cashier_role === 'distributor';
}

function invoiceStatusLabel(inv, forceDistributor = false) {
  const distributorBill = forceDistributor || isDistributorBill(inv);
  // Only money billed by the zone team (zone leaders and distributors) is
  // handed over to the temple later. A bill rung by the temple or a super admin
  // is a temple counter sale: the temple already has the money, so it stays
  // Paid even when it was rung at a zone location.
  const zoneTeamBill = distributorBill || inv.cashier_role === 'zone_admin';
  const credit = distributorBill && String(inv.payment_mode || '').toLowerCase() === 'ledger';
  // Three cash positions, each with its own action:
  //   1. The distributor still holds the cash he
  //      collected                         -> Due to zone
  //      (the zone leader receives it with Receive cash).
  //   2. The zone leader holds the cash and
  //      owes it to the temple            -> Pending to temple
  //      (Hand over cash records the Payment In).
  //   3. The temple has the money          -> Settled / Paid.
  const distributorCash = Number(inv.distributor_cash || 0);
  const cashHeld = zoneTeamBill && Number(inv.cash_remittable || 0) > 0;
  if (inv.status === 'paid') {
    if (distributorCash > 0) return 'Due to zone';
    if (cashHeld) return 'Pending to temple';
    return zoneTeamBill ? 'Settled' : 'Paid';
  }
  if (inv.status === 'partial') {
    if (credit) return 'Credit';
    return distributorBill ? 'Due to zone' : 'Part paid';
  }
  if (inv.status === 'unpaid') {
    if (credit) return 'Credit';
    return distributorBill ? 'Due to zone' : 'Unpaid';
  }
  if (inv.status === 'pending') return 'Awaiting Razorpay';
  if (inv.status === 'failed') return 'Failed';
  return inv.status;
}

function invoiceStatusClass(inv, forceDistributor = false) {
  const label = invoiceStatusLabel(inv, forceDistributor);
  if (label === 'Due to zone' || label === 'Credit') return 'unpaid';
  if (label === 'Pending to temple') return 'partial';
  return inv.status;
}

function canEditInvoice(inv) {
  if (!['paid', 'partial', 'unpaid'].includes(inv.status)) return false;
  // Once money has been collected against a bill, its amount and items are
  // locked until those payments are voided.
  if (Number(inv.amount_paid || 0) > 0 && Number(inv.balance_due || 0) > 0) return false;
  if (state.user.role === 'super_admin') return true;
  if (state.user.role === 'distributor') {
    return Number(inv.cashier_id) === state.user.id || Number(inv.distributor_id) === state.user.id;
  }
  return false;
}

function canReceiveInvoicePayment(inv) {
  // A cash bill is paid by the customer when it is rung; the distributor's
  // cash is tracked as Due to zone and moves with Receive cash. Only a credit
  // bill still has a customer balance to collect.
  if (!hasAnyRole('super_admin', 'zone_admin')) return false;
  if (!isDistributorBill(inv)) return false;
  if (!['paid', 'partial', 'unpaid'].includes(inv.status)) return false;
  if (inv.razorpay_qr_code_id) return false;
  if (String(inv.payment_mode || '').toLowerCase() !== 'ledger') return false;
  return Number(inv.balance_due || 0) > 0;
}

function canHandOverCash(inv) {
  // Cash the zone team collected from a customer stays with the zone until it
  // is handed over in Payment In. That is the Pending to temple stage; the
  // distributor's own cash is received with Receive cash first.
  if (!hasAnyRole('super_admin', 'zone_admin', 'temple')) return false;
  if (invoiceStatusLabel(inv) !== 'Pending to temple') return false;
  return Number(inv.cash_remittable || 0) > 0;
}

function canReceiveDistributorCash(inv) {
  // The customer already paid the distributor in cash, so the money is with the
  // distributor until the zone leader records receiving it. That step turns a
  // Due to zone bill into Pending to temple.
  if (!hasAnyRole('super_admin', 'zone_admin')) return false;
  if (!isDistributorBill(inv)) return false;
  if (!['paid', 'partial', 'unpaid'].includes(inv.status)) return false;
  if (inv.razorpay_qr_code_id) return false;
  return Number(inv.distributor_cash || 0) > 0;
}

async function invoiceReceiveDistributorCash(invoiceId) {
  let inv;
  try { inv = await api('/api/pos/invoices/' + invoiceId); }
  catch (e) { toast(e.message, 'error'); return; }
  const cash = Math.max(0, Number(inv.distributor_cash || 0));
  if (!(cash > 0)) {
    toast('No cash from this bill is with the distributor', 'error');
    return;
  }
  openModal(`<h3>Receive cash from distributor</h3>
    <p class="hint">${esc(inv.invoice_number)} &middot; ${esc(inv.distributor_name || inv.cashier_name || 'Distributor')}. Record the cash handed to the zone leader. The bill then becomes Pending to temple until it is deposited.</p>
    <div class="mini-stats">
      ${miniStat('Cash with distributor', '&#8377;' + cash.toFixed(2))}
    </div>
    <div class="form-row"><label>Cash received (&#8377;)</label>
      <input id="distCashAmount" type="number" min="0.01" step="0.01" max="${cash.toFixed(2)}" value="${cash.toFixed(2)}">
    </div>
    <div class="form-row"><label>Note</label>
      <input id="distCashNote" type="text" placeholder="Optional">
    </div>
    <div class="toolbar"><button class="primary" onclick="invoiceReceiveDistributorCashSave(${inv.id})">Record cash received</button><button class="action" onclick="closeModal()">Cancel</button></div>`);
}

async function invoiceReceiveDistributorCashSave(invoiceId) {
  const amount = Number(document.getElementById('distCashAmount').value);
  const note = document.getElementById('distCashNote').value.trim();
  if (!(amount > 0)) { toast('Enter the cash received', 'error'); return; }
  try {
    const res = await api('/api/pos/invoices/' + invoiceId + '/distributor-cash', {
      method: 'POST',
      body: { amount, note },
    });
    toast(`Received &#8377;${money(res.amount)} from the distributor &middot; ${esc(res.receipt_number)}`, 'success');
    closeModal();
    invoiceDetail(invoiceId);
  } catch (e) {
    toast(e.message, 'error');
  }
}

async function invoiceHandover(invoiceId) {
  let inv;
  try { inv = await api('/api/pos/invoices/' + invoiceId); }
  catch (e) { toast(e.message, 'error'); return; }
  if (!(Number(inv.cash_remittable || 0) > 0)) {
    toast('No cash from this bill is with the zone any more', 'error');
    return;
  }
  if (inv.zone_admin_id == null) {
    toast('No active zone leader for this zone. Activate one in Users first.', 'error');
    return;
  }
  paymentForm(inv.zone_admin_id, inv.invoice_number);
}

async function invoiceList() {
  const rows = await api('/api/pos/invoices');
  const canDeleteAny = hasAnyRole('super_admin', 'zone_admin');
  openModal(`<h3>Invoice history</h3>
    ${hasAnyRole('super_admin', 'zone_admin') ? `<div class="toolbar" style="margin-top:0;margin-bottom:10px">
      <button class="primary" onclick="invoiceBulkReceiveCash()">Receive cash from distributor</button>
      <button class="action" onclick="invoiceBulkCollect()">Collect credit bills</button>
      ${hasRole('super_admin') ? `<button class="action" onclick="invoiceBulkAssignDistributor()">Assign a biller's bills</button>` : ''}
    </div>` : ''}
    <p class="hint">Super admins see every bill. Zone admins see bills for their own zone only. Distributors see bills credited to them. &ldquo;Due to zone&rdquo; means the distributor still holds the cash &mdash; use Receive cash (or Receive cash from distributor for several bills at once) to record handing it to the zone leader. &ldquo;Pending to temple&rdquo; means the zone team holds the cash and has to deposit it &mdash; use Hand over cash (or Payments &rarr; Payment In). Once the temple has the money the bill is Settled. Credit bills are settled with Collect credit.</p>
    <div id="invoiceHistoryTable" class="table-scroll"><table class="sortable-table">
      <tr><th>Invoice</th><th>Date</th><th>Billed by</th><th>Location</th><th>Bill area</th><th>Customer</th><th>Payment</th><th>Status</th><th>Total</th><th>Received</th><th>Due</th><th data-sort="off">Actions</th></tr>
      ${rows.map(i => `<tr class="clickable-row" onclick="rowOpen(event, 'invoiceDetail', ${i.id})">
        <td>${esc(i.invoice_number)}</td><td>${esc(formatAuditTime(i.created_at))}</td><td>${esc(i.cashier_name || '—')}</td><td>${esc(i.location_name)}</td>
        <td>${esc(i.area_name || '—')}</td>
        <td>${esc(i.customer_name || '')}</td><td>${esc(i.razorpay_qr_code_id ? 'RAZORPAY' : i.payment_mode.toUpperCase())}</td><td><span class="badge ${esc(invoiceStatusClass(i))}">${esc(invoiceStatusLabel(i))}</span></td><td>&#8377;${Number(i.total).toFixed(2)}</td><td>&#8377;${Number(i.amount_paid || 0).toFixed(2)}</td><td>${Number(i.balance_due || 0) > 0 ? `<strong>&#8377;${Number(i.balance_due).toFixed(2)}</strong>` : '&#8377;0.00'}</td>
        <td>${['paid', 'partial', 'unpaid'].includes(i.status) ? `<button class="action" onclick="downloadInvoicePdf(${i.id})">PDF</button>` : ''}${canHandOverCash(i) ? `<button class="action" onclick="event.stopPropagation(); invoiceHandover(${i.id})">Hand over cash</button>` : ''}${canReceiveDistributorCash(i) ? `<button class="action" onclick="event.stopPropagation(); invoiceReceiveDistributorCash(${i.id})">Receive cash</button>` : ''}${canEditInvoice(i) ? `<button class="action" onclick="invoiceEdit(${i.id})">Edit</button>` : ''}${canReceiveInvoicePayment(i) ? `<button class="action" onclick="invoiceReceivePayment(${i.id})">Collect credit</button>` : ''}${i.status === 'pending' ? `<button class="action" onclick="checkInvoicePayment(${i.id})">Check payment</button>` : ''}${(i.status !== 'pending' || hasRole('super_admin')) && (canDeleteAny || (state.user.role !== 'distributor' && i.cashier_id === state.user.id)) ? `<button class="danger" onclick="event.stopPropagation(); invoiceDelete(${i.id})">Delete</button>` : ''}</td>
      </tr>`).join('') || '<tr><td colspan="12" class="hint">No invoices yet.</td></tr>'}
    </table></div>`);
}

async function invoiceDetail(invoiceId) {
  let inv;
  try { inv = await api('/api/pos/invoices/' + invoiceId); }
  catch (e) { toast(e.message, 'error'); return; }
  invoiceShareCache[inv.id] = invoiceShareMeta(inv);
  const settled = ['paid', 'partial', 'unpaid'].includes(inv.status);
  // Preload the PDF so Share can open the native share sheet immediately from
  // the click; mobile browsers require that user activation.
  if (settled) fetchInvoicePdf(inv.id).catch(() => {});
  const payments = inv.payments || [];
  const zoneCash = Math.max(0, Number(inv.cash_remittable || 0));
  const distributorCash = Math.max(0, Number(inv.distributor_cash || 0));
  const distributorReceipts = inv.distributor_receipts || [];
  const cashHandovers = inv.cash_handovers || [];
  const paymentRows = payments.map(p => `<tr>
      <td>${esc(formatAuditTime(p.received_at))}</td>
      <td>${esc(String(p.method || '').toUpperCase())}${p.reference ? ' · ' + esc(p.reference) : ''}</td>
      <td>${esc(p.received_by_name || '—')}</td>
      <td>${esc(p.note || '—')}</td>
      <td>&#8377;${Number(p.amount).toFixed(2)}</td>
    </tr>`).join('') || '<tr><td colspan="5" class="hint">No payments recorded yet.</td></tr>';
  const receivedTotal = distributorReceipts.reduce((sum, r) => sum + Number(r.amount || 0), 0);
  const distributorReceiptRows = distributorReceipts.map(r => `<tr>
      <td>${esc(r.receipt_number || '—')}</td>
      <td>${esc(formatAuditTime(r.received_at))}</td>
      <td>${esc(r.received_by_name || '—')}</td>
      <td>${esc(r.recorded_by_name || '—')}</td>
      <td>${esc(r.note || '—')}</td>
      <td>&#8377;${Number(r.amount).toFixed(2)}</td>
    </tr>`).join('');
  const cashHandoverRows = cashHandovers.map(h => `<tr>
      <td>${esc(h.receipt_number)}</td>
      <td>${esc(formatAuditTime(h.created_at))}</td>
      <td>${esc(h.submitted_by_name || '—')}</td>
      <td>${esc(h.recorded_by_name || '—')}</td>
      <td>&#8377;${Number(h.amount).toFixed(2)}</td>
    </tr>`).join('');
  const hasLocation = inv.latitude != null && inv.longitude != null
    && Number.isFinite(Number(inv.latitude)) && Number.isFinite(Number(inv.longitude));
  const mapUrl = hasLocation
    ? `https://www.google.com/maps?q=${Number(inv.latitude)},${Number(inv.longitude)}`
    : '';
  openModal(`<h3>Invoice ${esc(inv.invoice_number)}</h3>
    <div class="table-scroll"><table>
      <tr><th>Date</th><td>${esc(formatAuditTime(inv.created_at))}</td></tr>
      <tr><th>Customer</th><td>${esc(inv.customer_name || '—')}${inv.customer_phone ? ' · ' + esc(inv.customer_phone) : ''}</td></tr>
      <tr><th>Billed by</th><td>${esc(inv.cashier_name || '—')} · ${esc(inv.location_name)}</td></tr>
      <tr><th>Bill area</th><td>${hasLocation
        ? `${esc(inv.area_name || 'Area name unavailable')} · <a href="${mapUrl}" target="_blank" rel="noopener noreferrer">View on map</a>`
        : 'Not captured'}</td></tr>
      ${inv.distributor_name ? `<tr><th>Credited distributor / zone leader</th><td>${esc(inv.distributor_name)}</td></tr>` : ''}
      <tr><th>Payment</th><td>${esc(inv.payment_mode.toUpperCase())}${inv.payment_ref ? ' · ' + esc(inv.payment_ref) : ''}</td></tr>
      <tr><th>Status</th><td><span class="badge ${esc(invoiceStatusClass(inv))}">${esc(invoiceStatusLabel(inv))}</span></td></tr>
      ${distributorCash > 0 ? `<tr><th>Due to zone</th><td>&#8377;${distributorCash.toFixed(2)} of cash collected by the distributor is still with them &middot; use Receive cash to record it</td></tr>` : ''}
      ${zoneCash > 0 ? `<tr><th>Pending to temple</th><td>&#8377;${zoneCash.toFixed(2)} of cash collected by the zone team is still with them &middot; use Hand over cash to record the deposit</td></tr>` : ''}
      <tr><th>Payment In</th><td>${cashHandovers.length
        ? `Included in ${cashHandovers.length === 1 ? 'receipt' : 'receipts'} ${esc(cashHandovers.map(h => h.receipt_number).join(', '))}`
        : 'Not handed over to the temple yet'}</td></tr>
      <tr><th>Received from distributor</th><td>${distributorReceipts.length
        ? `&#8377;${receivedTotal.toFixed(2)} received by the zone in ${distributorReceipts.length} receipt${distributorReceipts.length === 1 ? '' : 's'}`
        : 'Not received by the zone yet'}</td></tr>
    </table></div>
    <p class="hint">Area details by <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap contributors</a>.</p>
    <h4>Items</h4>
    <div class="table-scroll"><table>
      <tr><th>Title</th><th>Barcode</th><th>Qty</th><th>Price</th><th>Total</th></tr>
      ${inv.items.map(i => `<tr><td>${esc(i.title)}</td><td>${esc(i.barcode)}</td><td>${i.qty}</td><td>&#8377;${Number(i.unit_price).toFixed(2)}</td><td>&#8377;${Number(i.line_total).toFixed(2)}</td></tr>`).join('')}
    </table></div>
    <p><strong>Total:</strong> &#8377;${Number(inv.total).toFixed(2)}
      &middot; <strong>Received:</strong> &#8377;${Number(inv.amount_paid || 0).toFixed(2)}
      &middot; <strong>Due:</strong> &#8377;${Number(inv.balance_due || 0).toFixed(2)}</p>
    <h4>Payments</h4>
    <div class="table-scroll"><table>
      <tr><th>When</th><th>Method</th><th>Received by</th><th>Note</th><th>Amount</th></tr>
      ${paymentRows}
    </table></div>
    <h4>Cash received from the distributor</h4>
    <div class="table-scroll"><table>
      <tr><th>Receipt</th><th>When</th><th>Received by</th><th>Recorded by</th><th>Note</th><th>Amount</th></tr>
      ${distributorReceiptRows || '<tr><td colspan="6" class="hint">The zone has not received this cash yet.</td></tr>'}
    </table></div>
    <h4>Payment In receipts</h4>
    <div class="table-scroll"><table>
      <tr><th>Receipt</th><th>When</th><th>Handed over by</th><th>Recorded by</th><th>Amount</th></tr>
      ${cashHandoverRows || '<tr><td colspan="5" class="hint">This cash has not been handed over to the temple yet.</td></tr>'}
    </table></div>
    <div class="toolbar" style="margin-top:14px">
      ${settled ? `<button class="action" onclick="downloadInvoicePdf(${inv.id})">PDF</button>` : ''}
      ${settled ? `<button class="action" onclick="shareInvoice(${inv.id})">Share</button>` : ''}
      ${hasRole('super_admin') && settled ? `<button class="action" onclick="invoiceAssignDistributor(${inv.id})">Assign distributor</button>` : ''}
      ${canHandOverCash(inv) ? `<button class="primary" onclick="invoiceHandover(${inv.id})">Hand over cash</button>` : ''}
      ${canReceiveDistributorCash(inv) ? `<button class="primary" onclick="invoiceReceiveDistributorCash(${inv.id})">Receive cash</button>` : ''}
      ${canEditInvoice(inv) ? `<button class="action" onclick="invoiceEdit(${inv.id})">Edit</button>` : ''}
      ${canReceiveInvoicePayment(inv) ? `<button class="primary" onclick="invoiceReceivePayment(${inv.id})">Collect credit</button>` : ''}
      ${inv.status === 'pending' ? `<button class="action" onclick="checkInvoicePayment(${inv.id})">Check payment</button>` : ''}
      ${hasRole('super_admin') && inv.status === 'pending' ? `<button class="danger" onclick="invoiceDelete(${inv.id})">Delete bill</button>` : ''}
      <button class="action" onclick="invoiceList()">Back</button>
    </div>`);
}

async function invoiceAssignDistributor(invoiceId) {
  try {
    const [inv, users, locations] = await Promise.all([
      api('/api/pos/invoices/' + invoiceId),
      api('/api/users'),
      api('/api/locations'),
    ]);
    const location = locations.find(item => item.id === inv.location_id);
    const eligible = users.filter(user =>
      ['distributor', 'zone_admin'].includes(user.role)
      && (location?.type === 'warehouse' || user.zone_id === inv.location_id)
    );
    const current = users.find(user => user.id === inv.distributor_id);
    if (current && !eligible.some(user => user.id === current.id)) eligible.push(current);
    openModal(`<h3>Assign distributor to ${esc(inv.invoice_number)}</h3>
      <p class="hint">This updates sales attribution only. The invoice amount and recorded customer payment will not change.</p>
      <div class="form-row"><label>Distributor / zone leader</label>
        <select id="invoiceDistributorSelect">
          <option value="">Walk-in / not assigned</option>
          ${eligible.map(user => `<option value="${user.id}"${user.id === inv.distributor_id ? ' selected' : ''}>${esc(user.name)}${user.role === 'zone_admin' ? ' (zone leader)' : ''}${user.is_active ? '' : ' (inactive)'}</option>`).join('')}
        </select>
      </div>
      <div class="toolbar" style="margin-top:16px">
        <button class="primary" onclick="invoiceAssignDistributorSave(${inv.id})">Save attribution</button>
        <button class="action" onclick="invoiceDetail(${inv.id})">Cancel</button>
      </div>`);
  } catch (e) { toast(e.message, 'error'); }
}

async function invoiceAssignDistributorSave(invoiceId) {
  const select = document.getElementById('invoiceDistributorSelect');
  if (!select) return;
  const selected = select.options[select.selectedIndex]?.text || 'Walk-in / not assigned';
  if (!confirm(`Set invoice #${invoiceId} distributor attribution to "${selected}"? The recorded payment will not change.`)) return;
  try {
    await api(`/api/pos/invoices/${invoiceId}/distributor`, {
      method: 'PATCH',
      body: { distributor_id: select.value ? Number(select.value) : null },
    });
    toast('Invoice distributor attribution updated', 'success');
    await invoiceDetail(invoiceId);
  } catch (e) { toast(e.message, 'error'); }
}

async function invoiceReceivePayment(invoiceId) {
  let inv;
  try { inv = await api('/api/pos/invoices/' + invoiceId); }
  catch (e) { toast(e.message, 'error'); return; }
  const due = Math.max(0, Number(inv.balance_due || 0));
  openModal(`<h3>Collect a credit bill</h3>
    <p class="hint">${esc(inv.invoice_number)} &middot; ${esc(inv.distributor_name || inv.cashier_name || 'Distributor / zone leader')}. This credit bill still has a balance. Record the money handed over; it will then appear in Payment in for handover.</p>
    <div class="mini-stats">
      ${miniStat('Bill total', '&#8377;' + Number(inv.total).toFixed(2))}
      ${miniStat('Already collected', '&#8377;' + Number(inv.amount_paid || 0).toFixed(2))}
      ${miniStat('Outstanding', '&#8377;' + due.toFixed(2))}
    </div>
    <div class="form-row"><label>Amount collected (&#8377;)</label>
      <input id="recvAmount" type="number" min="0.01" step="0.01" value="${due.toFixed(2)}" readonly oninput="invoiceReceiveSyncLabel(${due})">
      <span id="recvAmountHint" class="hint">Collecting the full outstanding amount.</span>
    </div>
    <div class="form-row"><label><input type="checkbox" id="recvPartial" onchange="invoiceReceivePartialToggle(${due})"> Collect a different amount</label></div>
    <div class="form-grid">
      <div class="form-row"><label>Method</label>
        <select id="recvMethod">
          <option value="cash">Cash</option>
          <option value="upi">UPI</option>
          <option value="card">Card</option>
        </select>
      </div>
    </div>
    <div class="form-row"><label><input type="checkbox" id="recvDetails" onchange="document.getElementById('recvDetailsRows').hidden = !this.checked"> Add reference or note</label></div>
    <div id="recvDetailsRows" hidden>
      <div class="form-row"><label>Reference</label><input id="recvRef"></div>
      <div class="form-row"><label>Note</label><input id="recvNote"></div>
    </div>
    <p id="recvError" class="error"></p>
    <div class="toolbar">
      <button id="recvSubmit" class="primary" onclick="invoiceReceivePaymentSave(${invoiceId})">Collect &#8377;${due.toFixed(2)}</button>
      <button class="action" onclick="invoiceDetail(${invoiceId})">Cancel</button>
    </div>`);
  document.getElementById('recvSubmit').focus();
}

function invoiceReceivePartialToggle(due) {
  const input = document.getElementById('recvAmount');
  const checked = document.getElementById('recvPartial').checked;
  if (!input) return;
  input.readOnly = !checked;
  if (checked) {
    input.value = '';
    input.focus();
  } else {
    input.value = Number(due).toFixed(2);
  }
  invoiceReceiveSyncLabel(due);
}

function invoiceReceiveSyncLabel(due) {
  const input = document.getElementById('recvAmount');
  const amount = Number(input?.value);
  const valid = Number.isFinite(amount) && amount > 0;
  const hint = document.getElementById('recvAmountHint');
  const button = document.getElementById('recvSubmit');
  if (hint) {
    hint.textContent = valid && amount + 0.009 < Number(due)
      ? `Part collection. \u20b9${(Number(due) - amount).toFixed(2)} will stay due.`
      : 'Collecting the full outstanding amount.';
  }
  if (button) {
    button.textContent = valid ? `Collect \u20b9${amount.toFixed(2)}` : 'Collect';
  }
}

async function invoiceReceivePaymentSave(invoiceId) {
  const lockKey = 'recv-' + invoiceId;
  if (!beginSubmit(lockKey, 'recvSubmit', 'Saving…')) return;
  try {
    await invoiceReceivePaymentSaveOnce(invoiceId);
  } finally {
    endSubmit(lockKey, 'recvSubmit');
  }
}

async function invoiceReceivePaymentSaveOnce(invoiceId) {
  const amount = Number(document.getElementById('recvAmount').value);
  const errorEl = document.getElementById('recvError');
  if (!Number.isFinite(amount) || amount <= 0) {
    if (errorEl) errorEl.textContent = 'Enter an amount greater than zero';
    return;
  }
  try {
    const res = await api(`/api/pos/invoices/${invoiceId}/payments`, { method: 'POST', body: {
      amount,
      method: document.getElementById('recvMethod').value,
      reference: document.getElementById('recvRef')?.value.trim() || '',
      note: document.getElementById('recvNote')?.value.trim() || '',
    }});
    toast(`Collection saved; \u20b9${Number(res.balance_due).toFixed(2)} still due`, 'success');
    invoiceDetail(invoiceId);
  } catch (e) {
    if (errorEl) errorEl.textContent = e.message;
  }
}

let invoiceBulkState = null;

function invoiceBulkKey(inv) {
  if (inv.distributor_id != null) return Number(inv.distributor_id);
  if (inv.cashier_role === 'distributor') return Number(inv.cashier_id);
  return null;
}

function invoiceBulkBills() {
  const s = invoiceBulkState;
  if (!s) return [];
  return s.invoices
    .filter(inv => invoiceBulkKey(inv) === Number(s.distributorId))
    .sort((a, b) => String(a.created_at || '').localeCompare(String(b.created_at || '')) || a.id - b.id);
}

function invoiceBulkTotals() {
  if (!invoiceBulkState) return { selected: [], total: 0 };
  const bills = invoiceBulkBills();
  const selected = bills.filter(inv => invoiceBulkState.selected.has(Number(inv.id)));
  const total = Math.round(selected.reduce((sum, inv) => sum + Number(inv.balance_due || 0), 0) * 100) / 100;
  return { selected, total };
}

async function invoiceBulkCollect() {
  let rows;
  try { rows = await api('/api/pos/invoices'); }
  catch (e) { toast(e.message, 'error'); return; }
  const invoices = rows.filter(inv => canReceiveInvoicePayment(inv) && invoiceBulkKey(inv) != null);
  if (!invoices.length) {
    toast('No credit bills are waiting for collection', 'info');
    return;
  }
  const distributors = new Map();
  for (const inv of invoices) {
    const id = invoiceBulkKey(inv);
    if (!distributors.has(id)) {
      distributors.set(id, inv.distributor_name || inv.cashier_name || `Distributor / zone leader ${id}`);
    }
  }
  invoiceBulkState = {
    invoices,
    distributors: [...distributors.entries()]
      .map(([id, name]) => ({ id, name }))
      .sort((a, b) => a.name.localeCompare(b.name)),
    distributorId: [...distributors.keys()][0],
    selected: new Set(),
  };
  invoiceBulkSelectDistributor(invoiceBulkState.distributorId);
}

function invoiceBulkSelectDistributor(value) {
  if (!invoiceBulkState) return;
  invoiceBulkState.distributorId = Number(value);
  invoiceBulkState.selected = new Set(invoiceBulkBills().map(inv => Number(inv.id)));
  renderInvoiceBulkCollect();
}

function renderInvoiceBulkCollect() {
  const s = invoiceBulkState;
  if (!s) return;
  const bills = invoiceBulkBills();
  const { selected, total } = invoiceBulkTotals();
  const options = s.distributors.map(d =>
    `<option value="${d.id}" ${Number(s.distributorId) === Number(d.id) ? 'selected' : ''}>${esc(d.name)}</option>`
  ).join('');
  const rows = bills.map(inv => `<tr>
      <td><input type="checkbox" data-bill="${inv.id}" ${s.selected.has(Number(inv.id)) ? 'checked' : ''} onchange="invoiceBulkToggle(${inv.id}, this.checked)"></td>
      <td>${esc(inv.invoice_number)}</td>
      <td>${esc(formatAuditTime(inv.created_at))}</td>
      <td>${esc(inv.customer_name || '—')}</td>
      <td>&#8377;${Number(inv.total).toFixed(2)}</td>
      <td><strong>&#8377;${Number(inv.balance_due || 0).toFixed(2)}</strong></td>
    </tr>`).join('') || '<tr><td colspan="6" class="hint">No pending bills for this distributor.</td></tr>';
  openModal(`<h3>Collect credit from distributor / leader</h3>
    <p class="hint">Tick every credit bill the distributor or zone leader handed over. If the amount is less than the total, it is applied to the oldest bills first.</p>
    <div class="form-row"><label>Distributor / zone leader</label>
      <select id="bulkDistributor" onchange="invoiceBulkSelectDistributor(this.value)">${options}</select>
    </div>
    <div class="table-scroll"><table>
      <tr><th></th><th>Invoice</th><th>Date</th><th>Customer</th><th>Bill total</th><th>Outstanding</th></tr>
      ${rows}
    </table></div>
    <div class="mini-stats">
      <div class="mini-stat"><div class="num" id="bulkCount">${selected.length}</div><div class="lbl">Bills selected</div></div>
      <div class="mini-stat"><div class="num" id="bulkTotal">&#8377;${total.toFixed(2)}</div><div class="lbl">Total outstanding</div></div>
    </div>
    <div class="form-row"><label>Amount collected (&#8377;)</label>
      <input id="bulkAmount" type="number" min="0.01" step="0.01" value="${total.toFixed(2)}" readonly oninput="invoiceBulkSync()">
      <span id="bulkAmountHint" class="hint">Collecting the full outstanding amount.</span>
    </div>
    <div class="form-row"><label><input type="checkbox" id="bulkPartial" onchange="invoiceBulkPartialToggle()"> Collect a different amount</label></div>
    <div class="form-row"><label>Method</label>
      <select id="bulkMethod">
        <option value="cash">Cash</option>
        <option value="upi">UPI</option>
        <option value="card">Card</option>
      </select>
    </div>
    <div class="form-row"><label><input type="checkbox" id="bulkDetails" onchange="document.getElementById('bulkDetailsRows').hidden = !this.checked"> Add reference or note</label></div>
    <div id="bulkDetailsRows" hidden>
      <div class="form-row"><label>Reference</label><input id="bulkRef"></div>
      <div class="form-row"><label>Note</label><input id="bulkNote"></div>
    </div>
    <p id="bulkError" class="error"></p>
    <div class="toolbar">
      <button id="bulkSubmit" class="primary" ${selected.length ? '' : 'disabled'} onclick="invoiceBulkCollectSave()">Collect &#8377;${total.toFixed(2)}</button>
      <button class="action" onclick="invoiceList()">Cancel</button>
    </div>`);
}

function invoiceBulkToggle(invoiceId, checked) {
  if (!invoiceBulkState) return;
  const id = Number(invoiceId);
  if (checked) invoiceBulkState.selected.add(id);
  else invoiceBulkState.selected.delete(id);
  const partial = document.getElementById('bulkPartial')?.checked;
  const { selected, total } = invoiceBulkTotals();
  const count = document.getElementById('bulkCount');
  if (count) count.textContent = String(selected.length);
  const totalEl = document.getElementById('bulkTotal');
  if (totalEl) totalEl.innerHTML = '&#8377;' + total.toFixed(2);
  const amount = document.getElementById('bulkAmount');
  if (amount && !partial) amount.value = total.toFixed(2);
  invoiceBulkSync();
}

function invoiceBulkPartialToggle() {
  const input = document.getElementById('bulkAmount');
  const checked = document.getElementById('bulkPartial').checked;
  if (!input) return;
  input.readOnly = !checked;
  if (checked) {
    input.value = '';
    input.focus();
  } else {
    input.value = invoiceBulkTotals().total.toFixed(2);
  }
  invoiceBulkSync();
}

function invoiceBulkSync() {
  const input = document.getElementById('bulkAmount');
  const { selected, total } = invoiceBulkTotals();
  const amount = Number(input?.value);
  const hasAmount = Number.isFinite(amount) && amount > 0;
  const withinTotal = hasAmount && amount <= total + 0.009;
  const valid = selected.length > 0 && withinTotal;
  const hint = document.getElementById('bulkAmountHint');
  const button = document.getElementById('bulkSubmit');
  if (hint) {
    if (!selected.length) hint.textContent = 'Tick at least one bill to collect.';
    else if (!hasAmount) hint.textContent = 'Enter an amount greater than zero.';
    else if (!withinTotal) hint.textContent = `The selected bills total \u20b9${total.toFixed(2)}.`;
    else if (amount + 0.009 < total) hint.textContent = `Part collection. \u20b9${(total - amount).toFixed(2)} will stay due.`;
    else hint.textContent = 'Collecting the full outstanding amount.';
  }
  if (button) {
    button.disabled = !valid;
    button.textContent = valid ? `Collect \u20b9${amount.toFixed(2)}` : 'Collect';
  }
}

async function invoiceBulkCollectSave() {
  const s = invoiceBulkState;
  if (!s) return;
  const { selected, total } = invoiceBulkTotals();
  const errorEl = document.getElementById('bulkError');
  if (!selected.length) {
    if (errorEl) errorEl.textContent = 'Tick at least one bill to collect';
    return;
  }
  const amount = Number(document.getElementById('bulkAmount').value);
  if (!Number.isFinite(amount) || amount <= 0) {
    if (errorEl) errorEl.textContent = 'Enter an amount greater than zero';
    return;
  }
  if (amount > total + 0.009) {
    if (errorEl) errorEl.textContent = `The selected bills total \u20b9${total.toFixed(2)}`;
    return;
  }
  if (!beginSubmit('bulk', 'bulkSubmit', 'Collecting…')) return;
  try {
    const res = await api('/api/pos/invoices/collect', { method: 'POST', body: {
      invoice_ids: selected.map(inv => inv.id),
      amount,
      method: document.getElementById('bulkMethod').value,
      reference: document.getElementById('bulkRef')?.value.trim() || '',
      note: document.getElementById('bulkNote')?.value.trim() || '',
    }});
    const remaining = Number(res.balance_due || 0);
    toast(`Collected \u20b9${Number(res.total_collected).toFixed(2)} across ${res.invoice_count} bill${res.invoice_count === 1 ? '' : 's'}${remaining > 0 ? `; \u20b9${remaining.toFixed(2)} still due` : ''}`, 'success');
    invoiceBulkState = null;
    invoiceList();
  } catch (e) {
    if (errorEl) errorEl.textContent = e.message;
  } finally {
    endSubmit('bulk', 'bulkSubmit');
  }
}

let invoiceBulkCashState = null;

function invoiceBulkCashBills() {
  const s = invoiceBulkCashState;
  if (!s) return [];
  return s.invoices
    .filter(inv => invoiceBulkKey(inv) === Number(s.distributorId))
    .sort((a, b) => String(a.created_at || '').localeCompare(String(b.created_at || '')) || a.id - b.id);
}

function invoiceBulkCashTotals() {
  if (!invoiceBulkCashState) return { selected: [], total: 0 };
  const bills = invoiceBulkCashBills();
  const selected = bills.filter(inv => invoiceBulkCashState.selected.has(Number(inv.id)));
  const total = Math.round(selected.reduce((sum, inv) => sum + Number(inv.distributor_cash || 0), 0) * 100) / 100;
  return { selected, total };
}

async function invoiceBulkReceiveCash() {
  let rows;
  try { rows = await api('/api/pos/invoices'); }
  catch (e) { toast(e.message, 'error'); return; }
  const invoices = rows.filter(inv => canReceiveDistributorCash(inv) && invoiceBulkKey(inv) != null);
  if (!invoices.length) {
    toast('No distributor cash is waiting to be received', 'info');
    return;
  }
  const distributors = new Map();
  for (const inv of invoices) {
    const id = invoiceBulkKey(inv);
    if (!distributors.has(id)) {
      distributors.set(id, inv.distributor_name || inv.cashier_name || `Distributor / zone leader ${id}`);
    }
  }
  invoiceBulkCashState = {
    invoices,
    distributors: [...distributors.entries()]
      .map(([id, name]) => ({ id, name }))
      .sort((a, b) => a.name.localeCompare(b.name)),
    distributorId: [...distributors.keys()][0],
    selected: new Set(),
  };
  invoiceBulkCashSelectDistributor(invoiceBulkCashState.distributorId);
}

function invoiceBulkCashSelectDistributor(value) {
  if (!invoiceBulkCashState) return;
  invoiceBulkCashState.distributorId = Number(value);
  invoiceBulkCashState.selected = new Set(invoiceBulkCashBills().map(inv => Number(inv.id)));
  renderInvoiceBulkReceiveCash();
}

function renderInvoiceBulkReceiveCash() {
  const s = invoiceBulkCashState;
  if (!s) return;
  const bills = invoiceBulkCashBills();
  const { selected, total } = invoiceBulkCashTotals();
  const options = s.distributors.map(d =>
    `<option value="${d.id}" ${Number(s.distributorId) === Number(d.id) ? 'selected' : ''}>${esc(d.name)}</option>`
  ).join('');
  const rows = bills.map(inv => `<tr>
      <td><input type="checkbox" data-bill="${inv.id}" ${s.selected.has(Number(inv.id)) ? 'checked' : ''} onchange="invoiceBulkCashToggle(${inv.id}, this.checked)"></td>
      <td>${esc(inv.invoice_number)}</td>
      <td>${esc(formatAuditTime(inv.created_at))}</td>
      <td>${esc(inv.customer_name || '—')}</td>
      <td>&#8377;${Number(inv.total).toFixed(2)}</td>
      <td><strong>&#8377;${Number(inv.distributor_cash || 0).toFixed(2)}</strong></td>
    </tr>`).join('') || '<tr><td colspan="6" class="hint">No cash bills are with this distributor.</td></tr>';
  openModal(`<h3>Receive cash from distributor / leader</h3>
    <p class="hint">Tick every bill whose cash the distributor handed to the zone leader. The full cash amount on each bill is received; it then becomes Pending to temple until it is deposited.</p>
    <div class="form-row"><label>Distributor / zone leader</label>
      <select id="bulkCashDistributor" onchange="invoiceBulkCashSelectDistributor(this.value)">${options}</select>
    </div>
    <div class="table-scroll"><table>
      <tr><th></th><th>Invoice</th><th>Date</th><th>Customer</th><th>Bill total</th><th>Cash with distributor</th></tr>
      ${rows}
    </table></div>
    <div class="mini-stats">
      <div class="mini-stat"><div class="num" id="bulkCashCount">${selected.length}</div><div class="lbl">Bills selected</div></div>
      <div class="mini-stat"><div class="num" id="bulkCashTotal">&#8377;${total.toFixed(2)}</div><div class="lbl">Cash received</div></div>
    </div>
    <div class="form-row"><label>Note</label>
      <input id="bulkCashNote" type="text" placeholder="Optional">
    </div>
    <p id="bulkCashError" class="error"></p>
    <div class="toolbar">
      <button id="bulkCashSubmit" class="primary" ${selected.length ? '' : 'disabled'} onclick="invoiceBulkReceiveCashSave()">Receive &#8377;${total.toFixed(2)}</button>
      <button class="action" onclick="invoiceList()">Cancel</button>
    </div>`);
}

function invoiceBulkCashToggle(invoiceId, checked) {
  if (!invoiceBulkCashState) return;
  const id = Number(invoiceId);
  if (checked) invoiceBulkCashState.selected.add(id);
  else invoiceBulkCashState.selected.delete(id);
  const { selected, total } = invoiceBulkCashTotals();
  const count = document.getElementById('bulkCashCount');
  if (count) count.textContent = String(selected.length);
  const totalEl = document.getElementById('bulkCashTotal');
  if (totalEl) totalEl.innerHTML = '&#8377;' + total.toFixed(2);
  const button = document.getElementById('bulkCashSubmit');
  if (button) {
    button.disabled = !selected.length;
    button.textContent = selected.length ? `Receive \u20b9${total.toFixed(2)}` : 'Receive';
  }
}

async function invoiceBulkReceiveCashSave() {
  const s = invoiceBulkCashState;
  if (!s) return;
  const { selected } = invoiceBulkCashTotals();
  const errorEl = document.getElementById('bulkCashError');
  if (!selected.length) {
    if (errorEl) errorEl.textContent = 'Tick at least one bill to receive';
    return;
  }
  if (!beginSubmit('bulkCash', 'bulkCashSubmit', 'Receiving…')) return;
  try {
    const res = await api('/api/pos/invoices/distributor-cash/bulk', { method: 'POST', body: {
      invoice_ids: selected.map(inv => inv.id),
      note: document.getElementById('bulkCashNote')?.value.trim() || '',
    }});
    toast(`Received \u20b9${money(res.total)} across ${res.invoice_count} bill${res.invoice_count === 1 ? '' : 's'} &middot; ${esc(res.receipt_number)}`, 'success');
    invoiceBulkCashState = null;
    invoiceList();
  } catch (e) {
    if (errorEl) errorEl.textContent = e.message;
  } finally {
    endSubmit('bulkCash', 'bulkCashSubmit');
  }
}

let invoiceBulkAssignState = null;

function invoiceBulkAssignBillers() {
  const s = invoiceBulkAssignState;
  if (!s) return [];
  const billers = new Map();
  for (const inv of s.rows) {
    if (!['paid', 'partial', 'unpaid'].includes(inv.status)) continue;
    if (inv.cashier_id == null) continue;
    const id = Number(inv.cashier_id);
    const entry = billers.get(id) || {
      id,
      name: inv.cashier_name || `User ${id}`,
      count: 0,
      unassigned: 0,
    };
    entry.count += 1;
    if (inv.distributor_id == null) entry.unassigned += 1;
    billers.set(id, entry);
  }
  return [...billers.values()].sort((a, b) => a.name.localeCompare(b.name));
}

function invoiceBulkAssignBillerBills() {
  const s = invoiceBulkAssignState;
  if (!s) return [];
  return s.rows.filter(inv =>
    Number(inv.cashier_id) === Number(s.cashierId)
    && ['paid', 'partial', 'unpaid'].includes(inv.status)
    && (s.replaceExisting || inv.distributor_id == null)
  );
}

function invoiceBulkAssignCandidates() {
  const s = invoiceBulkAssignState;
  if (!s) return [];
  const bills = s.rows.filter(inv =>
    Number(inv.cashier_id) === Number(s.cashierId)
    && ['paid', 'partial', 'unpaid'].includes(inv.status)
  );
  const zoneIds = new Set(bills.map(inv => Number(inv.location_id)));
  const hasWarehouse = bills.some(inv => {
    const loc = s.locations.find(item => Number(item.id) === Number(inv.location_id));
    return loc?.type === 'warehouse';
  });
  return s.users
    .filter(user => ['distributor', 'zone_admin'].includes(user.role) && user.is_active)
    .filter(user => hasWarehouse || zoneIds.has(Number(user.zone_id)))
    .sort((a, b) => a.name.localeCompare(b.name));
}

function invoiceBulkAssignDefaults(cashierId) {
  const s = invoiceBulkAssignState;
  if (!s) return;
  s.cashierId = Number(cashierId);
  const candidates = invoiceBulkAssignCandidates();
  const current = candidates.find(user => Number(user.id) === Number(s.distributorId));
  s.distributorId = current
    ? current.id
    : (candidates.find(user => Number(user.id) === Number(s.cashierId))?.id || candidates[0]?.id || null);
}

async function invoiceBulkAssignDistributor() {
  let rows, users, locations;
  try {
    [rows, users, locations] = await Promise.all([
      api('/api/pos/invoices'),
      api('/api/users'),
      api('/api/locations'),
    ]);
  } catch (e) { toast(e.message, 'error'); return; }
  const settled = rows.filter(inv => ['paid', 'partial', 'unpaid'].includes(inv.status));
  if (!settled.length) {
    toast('No settled bills to assign', 'info');
    return;
  }
  if (!users.some(user => ['distributor', 'zone_admin'].includes(user.role) && user.is_active)) {
    toast('No active distributor or zone leader', 'error');
    return;
  }
  invoiceBulkAssignState = {
    rows,
    users,
    locations,
    cashierId: null,
    distributorId: null,
    replaceExisting: false,
  };
  const billers = invoiceBulkAssignBillers();
  const first = billers.find(biller => biller.unassigned > 0) || billers[0];
  if (!first) {
    toast('No bills to assign', 'info');
    invoiceBulkAssignState = null;
    return;
  }
  invoiceBulkAssignDefaults(first.id);
  renderInvoiceBulkAssign();
}

function renderInvoiceBulkAssign() {
  const s = invoiceBulkAssignState;
  if (!s) return;
  const billers = invoiceBulkAssignBillers();
  const candidates = invoiceBulkAssignCandidates();
  const bills = invoiceBulkAssignBillerBills();
  const total = Math.round(bills.reduce((sum, inv) => sum + Number(inv.total || 0), 0) * 100) / 100;
  const billerOptions = billers.map(biller =>
    `<option value="${biller.id}"${Number(biller.id) === Number(s.cashierId) ? ' selected' : ''}>${esc(biller.name)} — ${biller.unassigned} unassigned of ${biller.count} bills</option>`
  ).join('');
  const candidateOptions = candidates.map(user =>
    `<option value="${user.id}"${Number(user.id) === Number(s.distributorId) ? ' selected' : ''}>${esc(user.name)}${user.role === 'zone_admin' ? ' (zone leader)' : ''}</option>`
  ).join('') || '<option value="">No eligible distributor in this zone</option>';
  openModal(`<h3>Assign a biller's bills to one distributor</h3>
    <p class="hint">Every settled bill rung by this user is credited to the chosen distributor. Amounts and recorded payments do not change; cash bills then follow Due to zone &rarr; Receive cash &rarr; Payment In.</p>
    <div class="form-row"><label>Billed by</label>
      <select id="bulkAssignBiller" onchange="invoiceBulkAssignSelectBiller(this.value)">${billerOptions}</select>
    </div>
    <div class="form-row"><label>Assign to</label>
      <select id="bulkAssignDistributor" onchange="invoiceBulkAssignSelectDistributor(this.value)">${candidateOptions}</select>
    </div>
    <div class="form-row"><label><input type="checkbox" id="bulkAssignReplace" ${s.replaceExisting ? 'checked' : ''} onchange="invoiceBulkAssignToggleReplace(this.checked)"> Also change bills already credited to another distributor</label></div>
    <div class="mini-stats">
      <div class="mini-stat"><div class="num" id="bulkAssignCount">${bills.length}</div><div class="lbl">Bills to update</div></div>
      <div class="mini-stat"><div class="num" id="bulkAssignTotal">&#8377;${total.toFixed(2)}</div><div class="lbl">Bill value</div></div>
    </div>
    <p id="bulkAssignError" class="error"></p>
    <div class="toolbar">
      <button id="bulkAssignSubmit" class="primary" ${bills.length && candidates.length ? '' : 'disabled'} onclick="invoiceBulkAssignSave()">Assign ${bills.length} bill${bills.length === 1 ? '' : 's'}</button>
      <button class="action" onclick="invoiceList()">Cancel</button>
    </div>`);
}

function invoiceBulkAssignSelectBiller(value) {
  const s = invoiceBulkAssignState;
  if (!s) return;
  s.distributorId = null;
  invoiceBulkAssignDefaults(value);
  renderInvoiceBulkAssign();
}

function invoiceBulkAssignSelectDistributor(value) {
  const s = invoiceBulkAssignState;
  if (!s) return;
  s.distributorId = Number(value);
}

function invoiceBulkAssignToggleReplace(checked) {
  const s = invoiceBulkAssignState;
  if (!s) return;
  s.replaceExisting = Boolean(checked);
  renderInvoiceBulkAssign();
}

async function invoiceBulkAssignSave() {
  const s = invoiceBulkAssignState;
  if (!s) return;
  const cashierId = Number(document.getElementById('bulkAssignBiller')?.value || s.cashierId);
  const distributorId = Number(document.getElementById('bulkAssignDistributor')?.value || s.distributorId);
  const errorEl = document.getElementById('bulkAssignError');
  if (!cashierId || !distributorId) {
    if (errorEl) errorEl.textContent = 'Choose a biller and a distributor';
    return;
  }
  if (!beginSubmit('bulkAssign', 'bulkAssignSubmit', 'Assigning…')) return;
  try {
    const res = await api('/api/pos/invoices/assign-distributor/bulk', { method: 'POST', body: {
      cashier_id: cashierId,
      distributor_id: distributorId,
      replace_existing: s.replaceExisting,
    }});
    toast(`Assigned ${res.invoice_count} bill${res.invoice_count === 1 ? '' : 's'} by ${res.biller_name} to ${res.distributor_name}`, 'success');
    invoiceBulkAssignState = null;
    invoiceList();
  } catch (e) {
    if (errorEl) errorEl.textContent = e.message;
  } finally {
    endSubmit('bulkAssign', 'bulkAssignSubmit');
  }
}

let invoiceEditState = null;

async function invoiceEdit(invoiceId) {
  try {
    const [inv, books] = await Promise.all([api('/api/pos/invoices/' + invoiceId), api('/api/books')]);
    if (!['paid', 'partial', 'unpaid'].includes(inv.status)) { toast('This invoice cannot be edited', 'error'); return; }
    const partiallyPaid = Number(inv.amount_paid || 0) > 0 && Number(inv.balance_due || 0) > 0;
    invoiceEditState = {
      invoice: inv,
      books,
      amountLocked: Boolean(inv.razorpay_qr_code_id || inv.handed_over || partiallyPaid),
      items: (inv.items || []).map(i => ({
        barcode: i.barcode, title: i.title, qty: Number(i.qty), price: Number(i.unit_price),
      })),
      form: {
        name: inv.customer_name || '',
        phone: inv.customer_phone || '',
        mode: inv.razorpay_qr_code_id ? 'razorpay' : inv.payment_mode,
        ref: inv.payment_ref || '',
        discount: Number(inv.discount || 0),
      },
    };
    renderInvoiceEdit();
  } catch (e) { toast(e.message, 'error'); }
}

function invoiceEditCapture() {
  if (!invoiceEditState) return;
  document.querySelectorAll('#modalBox input[data-inv-item]').forEach(input => {
    const idx = Number(input.dataset.invItem);
    if (invoiceEditState.items[idx]) {
      invoiceEditState.items[idx].qty = Math.max(0, Number(input.value) || 0);
    }
  });
  const get = id => document.getElementById(id);
  invoiceEditState.form = {
    name: get('invEditName')?.value ?? invoiceEditState.form.name,
    phone: get('invEditPhone')?.value ?? invoiceEditState.form.phone,
    mode: get('invEditMode')?.value ?? invoiceEditState.form.mode,
    ref: get('invEditRef')?.value ?? invoiceEditState.form.ref,
    discount: get('invEditDiscount')?.value ?? invoiceEditState.form.discount,
  };
}

function renderInvoiceEdit() {
  const s = invoiceEditState;
  if (!s) return;
  const inv = s.invoice;
  const f = s.form;
  const locked = s.amountLocked;
  const modeOptions = locked
    ? `<option value="${esc(f.mode)}" selected>${esc(String(f.mode || '').toUpperCase())}</option>`
    : ['cash', 'upi', 'card', 'ledger'].map(m =>
        `<option value="${m}" ${m === f.mode ? 'selected' : ''}>${m.toUpperCase()}</option>`).join('');
  const availableBooks = s.books.filter(b => !s.items.some(i => i.barcode === b.barcode));
  const lockHint = inv.razorpay_qr_code_id
    ? 'Razorpay invoices can only have their customer and reference details edited.'
    : 'This bill is already included in a cash handover to the temple, so its items and amount cannot be changed.';
  openModal(`<h3>Edit invoice ${esc(inv.invoice_number)}</h3>
    <p class="hint">${locked ? esc(lockHint) : 'Correct the receipt details. Changing item quantities adjusts stock automatically.'}</p>
    <div class="form-grid">
      <div class="form-row"><label>Customer name *</label><input id="invEditName" value="${esc(f.name)}"></div>
      <div class="form-row"><label>Phone *</label><input id="invEditPhone" type="tel" value="${esc(f.phone)}"></div>
      <div class="form-row"><label>Payment mode</label><select id="invEditMode" ${locked ? 'disabled' : ''}>${modeOptions}</select></div>
      <div class="form-row"><label>Payment reference</label><input id="invEditRef" value="${esc(f.ref)}"></div>
      <div class="form-row"><label>Discount</label><input id="invEditDiscount" type="number" min="0" step="0.01" value="${Number(f.discount) || 0}" ${locked ? 'disabled' : ''}></div>
    </div>
    <h4>Items</h4>
    <div class="table-scroll"><table>
      <tr><th>Title</th><th>Barcode</th><th>Price</th><th>Qty</th>${locked ? '' : '<th></th>'}</tr>
      ${s.items.map((i, idx) => `<tr>
        <td>${esc(i.title)}</td><td>${esc(i.barcode)}</td><td>&#8377;${Number(i.price).toFixed(2)}</td>
        <td>${locked ? i.qty : `<input type="number" min="0" step="1" value="${i.qty}" style="width:82px" data-inv-item="${idx}" onchange="invoiceEditQty(${idx}, this.value)">`}</td>
        ${locked ? '' : `<td><button class="danger" type="button" onclick="invoiceEditRemove(${idx})" aria-label="Remove item">&times;</button></td>`}
      </tr>`).join('') || '<tr><td colspan="5" class="hint">No items.</td></tr>'}
    </table></div>
    ${locked ? '' : `<div class="form-row" style="margin-top:12px">
      <label>Add book</label>
      <select id="invEditAddBook"><option value="">Select a book</option>${availableBooks.map(b => `<option value="${esc(b.barcode)}">${esc(b.title)} (${esc(b.barcode)})</option>`).join('')}</select>
      <input id="invEditAddQty" type="number" min="1" value="1" style="width:82px" aria-label="Quantity to add">
      <button class="action" type="button" onclick="invoiceEditAdd()">Add</button>
    </div>`}
    <div class="toolbar" style="margin-top:16px">
      <button class="primary" onclick="invoiceEditSave()">Save changes</button>
      <button class="action" onclick="invoiceEditCancel()">Cancel</button>
    </div>`);
}

function invoiceEditQty(idx, value) {
  invoiceEditCapture();
  if (invoiceEditState?.items[idx]) invoiceEditState.items[idx].qty = Math.max(0, Number(value) || 0);
}

function invoiceEditRemove(idx) {
  if (!invoiceEditState) return;
  invoiceEditCapture();
  invoiceEditState.items.splice(idx, 1);
  renderInvoiceEdit();
}

function invoiceEditAdd() {
  if (!invoiceEditState) return;
  invoiceEditCapture();
  const barcode = document.getElementById('invEditAddBook').value;
  const qty = Number(document.getElementById('invEditAddQty').value) || 1;
  if (!barcode) return toast('Select a book to add', 'error');
  if (qty < 1) return toast('Quantity must be at least 1', 'error');
  const book = invoiceEditState.books.find(b => b.barcode === barcode);
  if (!book) return;
  const existing = invoiceEditState.items.find(i => i.barcode === barcode);
  if (existing) existing.qty += qty;
  else invoiceEditState.items.push({ barcode: book.barcode, title: book.title, qty, price: Number(book.price) });
  renderInvoiceEdit();
}

function invoiceEditCancel() {
  const invoiceId = invoiceEditState?.invoice.id;
  invoiceEditState = null;
  if (invoiceId) invoiceDetail(invoiceId);
  else closeModal();
}

async function invoiceEditSave() {
  const s = invoiceEditState;
  if (!s) return;
  invoiceEditCapture();
  document.querySelectorAll('#modalBox input[data-inv-item]').forEach(input => {
    const idx = Number(input.dataset.invItem);
    if (s.items[idx]) s.items[idx].qty = Math.max(0, Number(input.value) || 0);
  });
  const f = s.form;
  const name = String(f.name || '').trim();
  const phone = String(f.phone || '').trim();
  if (!name) return toast('Customer name is required', 'error');
  if (!phone) return toast('Phone number is required', 'error');
  const body = { customer_name: name, customer_phone: phone, payment_ref: String(f.ref || '').trim() };
  if (!s.amountLocked) {
    const items = s.items.filter(i => i.qty > 0).map(i => ({ barcode: i.barcode, qty: i.qty }));
    if (!items.length) return toast('An invoice must have at least one item', 'error');
    body.payment_mode = f.mode;
    body.discount = Number(f.discount) || 0;
    body.items = items;
  }
  try {
    const updated = await api('/api/pos/invoices/' + s.invoice.id, { method: 'PATCH', body });
    invoiceEditState = null;
    toast('Invoice updated', 'success');
    await invoiceDetail(updated.id);
    refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function invoiceDelete(invoiceId, view, ...args) {
  if (!confirm(`Delete invoice #${invoiceId}? Any stock held by the bill will be returned. A pending Razorpay QR will be closed first.`)) return;
  let result;
  try {
    result = await api('/api/pos/invoices/' + invoiceId, { method: 'DELETE' });
  } catch (e) {
    toast(e.message, 'error');
    return;
  }
  if (state.pendingPayment?.invoiceId === invoiceId) {
    state.pendingPayment = null;
    state.razorpayAutoTried = null;
    updateRazorpayAutoHint();
  }
  toast(result.stock_restored ? 'Invoice deleted and stock restored' : 'Invoice deleted; stock was already restored', 'success');
  try {
    if (view === 'zone' || view === 'dist' || view === 'godown') await dashboard();
    if (view === 'zone') await zoneDetails(args[0]);
    else if (view === 'dist') await distributorDetails(args[0], args[1]);
    else if (view === 'godown') await godownDetails(args[0]);
    else await invoiceList();
  } catch (e) {
    toast(`Invoice deleted and stock restored, but the list could not be refreshed: ${e.message}`, 'error');
  }
}

/* ---- payment in (cash handover to the temple) ---- */
async function payments() {
  const templeSide = hasAnyRole('temple', 'super_admin');
  const summarySide = templeSide || hasAnyRole('zone_admin');
  const [rows, pendingZones, distributorReceipts] = await Promise.all([
    api('/api/payments'),
    summarySide ? api('/api/payments/pending-summary') : Promise.resolve([]),
    summarySide ? api('/api/pos/distributor-cash/receipts') : Promise.resolve([]),
  ]);
  state.distributorCashReceipts = distributorReceipts;
  const canRecord = hasAnyRole('super_admin', 'temple', 'zone_admin');
  const selfOnly = !templeSide;
  const total = rows.reduce((a, r) => a + Number(r.amount || 0), 0);
  const pendingTotal = pendingZones.reduce((a, z) => a + Number(z.amount || 0), 0);
  const onlineTotal = pendingZones.reduce((a, z) => a + Number(z.online_received || 0), 0);
  const cashCollectedTotal = pendingZones.reduce((a, z) => a + Number(z.cash_collected || 0), 0);
  const handedOverTotal = pendingZones.reduce((a, z) => a + Number(z.cash_remitted || 0), 0);
  const collectedTotal = pendingZones.reduce((a, z) => a + Number(z.total_collected || 0), 0);
  const receivedFromDistributors = distributorReceipts.reduce((a, r) => a + Number(r.amount || 0), 0);
  const distributorHandedOver = distributorReceipts.reduce((a, r) => a + Number(r.handed_over || 0), 0);
  const distributorPending = distributorReceipts.reduce((a, r) => a + Number(r.pending || 0), 0);
  const money = value => '&#8377;' + Number(value || 0).toFixed(2);
  const tallyAction = z => {
    if (!(Number(z.amount) > 0)) return '';
    if (!templeSide) return '<button class="primary" onclick="paymentForm()">Hand over</button>';
    return z.zone_admins.length
      ? `<button class="primary" onclick="paymentForm(${z.zone_admins[0].id})">Collect</button>`
      : '';
  };
  const distributorReceiptsHtml = !summarySide ? '' : `<div class="card">
      <div class="report-card-head">
        <div>
          <h2>Cash received from distributors</h2>
          <p class="hint">Every Receive cash is kept under a DCR receipt number. A receipt shows how much of that cash has since been handed over in Payment In, and which bills are still with the zone. Click a receipt to see its bills.</p>
        </div>
      </div>
      <div class="stats">
        <div class="stat"><div class="num">${distributorReceipts.length}</div><div class="lbl">Receipts</div></div>
        <div class="stat"><div class="num">${money(receivedFromDistributors)}</div><div class="lbl">Cash received</div></div>
        <div class="stat"><div class="num">${money(distributorHandedOver)}</div><div class="lbl">Handed over</div></div>
        <div class="stat"><div class="num">${money(distributorPending)}</div><div class="lbl">Still with the zone</div></div>
      </div>
      <div class="table-scroll"><table>
        <tr><th>Receipt</th><th>Date</th><th>Distributor</th><th>Bills</th><th>Cash received</th><th>In Payment In</th><th>Still with zone</th><th>Received by</th><th>Recorded by</th><th></th></tr>
        ${distributorReceipts.map((r, index) => `<tr>
          <td>${r.receipt_number ? esc(r.receipt_number) : '<span class="hint">Before numbering</span>'}</td>
          <td>${esc(formatAuditTime(r.received_at))}</td>
          <td>${esc(r.distributor_name || '—')}</td>
          <td>${r.bill_count}</td>
          <td>${money(r.amount)}</td>
          <td>${money(r.handed_over)}</td>
          <td>${Number(r.pending) > 0 ? `<strong>${money(r.pending)}</strong>` : money(0)}</td>
          <td>${esc(r.received_by_name || '—')}</td>
          <td>${esc(r.recorded_by_name || '—')}</td>
          <td><button class="action" onclick="distributorCashReceiptDetail(${index})">View</button></td>
        </tr>`).join('') || '<tr><td colspan="10" class="hint">No distributor cash received yet.</td></tr>'}
        ${distributorReceipts.length ? `<tr class="report-total-row"><td class="hint">Total</td><td></td><td></td><td></td><td>${money(receivedFromDistributors)}</td><td>${money(distributorHandedOver)}</td><td><strong>${money(distributorPending)}</strong></td><td></td><td></td><td></td></tr>` : ''}
      </table></div>
    </div>`;
  document.getElementById('content').innerHTML = `
    <div class="stats">
      <div class="stat"><div class="num">${rows.length}</div><div class="lbl">Cash handovers</div></div>
      <div class="stat"><div class="num">&#8377;${total.toFixed(2)}</div><div class="lbl">Total cash received</div></div>
      ${summarySide ? `<div class="stat"><div class="num">${money(pendingTotal)}</div><div class="lbl">${templeSide ? 'To collect from zones' : 'Pending cash'}</div></div>
      <div class="stat"><div class="num">${money(onlineTotal)}</div><div class="lbl">Online received</div></div>` : ''}
    </div>
    ${summarySide ? `<div class="card">
      <h2>${templeSide ? 'Collect from zones' : 'Your zone cash tally'}</h2>      <p class="hint">Tally ${templeSide ? 'each zone' : 'your zone'}: cash collected = handed over + pending cash. Online received is UPI, card and Razorpay money that reached the temple account directly.${templeSide ? ' The Godown row is cash the temple took at billing on a zone bill, so it is already with the temple and nothing is pending.' : ''} ${templeSide ? 'Pending cash is what the temple still has to collect from the zone leader.' : 'Pending cash is what you still have to hand over to the temple.'}</p>
      ${pendingZones.length ? `<div class="table-scroll"><table class="tally-table">
        <tr><th>Zone</th><th>Cash collected</th><th>Handed over</th><th>Pending cash</th><th>Online received</th><th>Total collected</th><th></th></tr>
        ${pendingZones.map(z => `<tr>
          <td>${esc(z.zone_name)}<span class="cart-book-barcode">${z.godown
            ? 'Cash received directly at the temple'
            : z.zone_admins.length
            ? esc(z.zone_admins.map(a => a.name).join(', '))
            : 'No active zone leader'}</span></td>
          <td>${money(z.cash_collected)}</td>
          <td>${money(z.cash_remitted)}</td>
          <td>${Number(z.amount) > 0 ? `<strong>${money(z.amount)}</strong>` : money(0)}</td>
          <td>${money(z.online_received)}</td>
          <td>${money(z.total_collected)}</td>
          <td>${z.godown ? '' : tallyAction(z)}</td>
        </tr>`).join('')}
        <tr class="report-total-row"><td class="hint">Total</td><td>${money(cashCollectedTotal)}</td><td>${money(handedOverTotal)}</td><td><strong>${money(pendingTotal)}</strong></td><td>${money(onlineTotal)}</td><td>${money(collectedTotal)}</td><td></td></tr>
      </table></div>` : '<p class="hint">No zone collections recorded yet.</p>'}
    </div>` : ''}
    ${distributorReceiptsHtml}
    <div class="card">
      <h2>Payment in</h2>
      <p class="hint">${selfOnly
        ? 'Record the cash you have handed over to the temple, including the cash billed by your distributors in your zone. Open or print any receipt below.'
        : canRecord
        ? 'Record cash handed over by a zone leader. This includes the cash billed by their distributors, and the total is summed from the receipt numbers.'
        : 'Cash you have handed over to the temple, including your distributors\' cash. Open or print any confirmation below.'}</p>
      <div class="toolbar">${canRecord ? '<button class="primary" onclick="paymentForm()">New payment in</button>' : ''}</div>
      <div class="table-scroll"><table>
        <tr><th>Receipt</th><th>Date</th><th>Zone admin</th><th>Zone</th><th>Receipts</th><th>Cash received</th><th>Recorded by</th><th>Actions</th></tr>
        ${rows.map(r => `<tr class="clickable-row" onclick="rowOpen(event, 'paymentDetail', ${r.id})">
          <td>${esc(r.receipt_number)}</td>
          <td>${esc(formatAuditTime(r.created_at))}</td>
          <td>${esc(r.zone_admin_name)}<span class="cart-book-barcode">${esc(r.zone_admin_username)}</span></td>
          <td>${esc(r.zone_name)}</td>
          <td>${r.invoice_count}</td>
          <td>&#8377;${Number(r.amount).toFixed(2)}</td>
          <td>${esc(r.recorded_by_name)}</td>
          <td><button class="action" onclick="paymentDetail(${r.id})">View</button><button class="action" onclick="printPayment(${r.id})">Print</button></td>
        </tr>`).join('') || '<tr><td colspan="8" class="hint">No cash handovers yet.</td></tr>'}
      </table></div>
    </div>`;
}

function distributorCashReceiptDetail(index) {
  const receipt = (state.distributorCashReceipts || [])[index];
  if (!receipt) return;
  const money = value => '&#8377;' + Number(value || 0).toFixed(2);
  const billRows = receipt.bills.map(bill => `<tr>
      <td>${esc(bill.invoice_number)}</td>
      <td>${money(bill.amount)}</td>
      <td>${money(bill.handed_over)}</td>
      <td>${bill.payment_in_receipts.length ? esc(bill.payment_in_receipts.join(', ')) : '<span class="hint">Not in Payment In yet</span>'}</td>
      <td><button class="action" onclick="invoiceDetail(${bill.invoice_id})">Open bill</button></td>
    </tr>`).join('');
  openModal(`<h3>${receipt.receipt_number ? esc(receipt.receipt_number) : 'Cash received before receipt numbers'}</h3>
    <p class="hint">${esc(formatAuditTime(receipt.received_at))} &middot; received by ${esc(receipt.received_by_name || '—')} &middot; recorded by ${esc(receipt.recorded_by_name || '—')}${receipt.note ? ' &middot; ' + esc(receipt.note) : ''}</p>
    <div class="mini-stats">
      <div class="mini-stat"><div class="num">${money(receipt.amount)}</div><div class="lbl">Cash received</div></div>
      <div class="mini-stat"><div class="num">${money(receipt.handed_over)}</div><div class="lbl">In Payment In</div></div>
      <div class="mini-stat"><div class="num">${money(receipt.pending)}</div><div class="lbl">Still with zone</div></div>
    </div>
    <div class="table-scroll"><table>
      <tr><th>Bill</th><th>Cash received</th><th>Handed over</th><th>Payment In receipt</th><th></th></tr>
      ${billRows || '<tr><td colspan="5" class="hint">No bills on this receipt.</td></tr>'}
    </table></div>
    ${Number(receipt.pending) > 0
      ? `<p class="hint">${money(receipt.pending)} of this cash is still with the zone. Hand it over with <strong>Hand over cash</strong> on the bill, or with a new payment in.</p>`
      : '<p class="hint">All of this cash has been handed over to the temple.</p>'}
    <div class="toolbar"><button class="action" onclick="closeModal()">Close</button></div>`);
}

async function bankDeposits() {
  try {
    state.bankOverview = await api('/api/bank/overview');
    renderBankDeposits(state.bankOverview);
  } catch (e) {
    toast(e.message, 'error');
    document.getElementById('content').innerHTML = '<div class="card"><p class="error">Could not load bank deposits.</p></div>';
  }
}

function bankMoney(value) {
  return Number(value || 0).toLocaleString('en-IN', {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  });
}

function renderBankDeposits(data) {
  const cashRows = data.cash_deposits || [];
  const upiRows = data.upi_settlements || [];
  const openingAmount = data.opening_balance == null
    ? '<span class="hint">Not set</span>'
    : `&#8377;${bankMoney(data.opening_balance)}`;
  document.getElementById('content').innerHTML = `
    <div class="card">
      <div class="report-card-head">
        <div>
          <h2>Bank balance</h2>
          <p class="hint">Opening balance plus recorded cash deposits and confirmed UPI settlements.</p>
        </div>
        <div class="report-actions">
          <button class="action" onclick="bankOpeningBalanceForm()">${data.opening_balance == null ? 'Set opening balance' : 'Adjust opening balance'}</button>
          <button class="action" onclick="bankCashDepositForm()">Record cash deposit</button>
          <button class="primary" onclick="bankUpiSettlementForm()">Record UPI settlement</button>
        </div>
      </div>
      <div class="stats">
        <div class="stat"><div class="num">${openingAmount}</div><div class="lbl">Opening balance</div></div>
        <div class="stat"><div class="num">&#8377;${bankMoney(data.payment_in_received)}</div><div class="lbl">Cash received in Payment In</div></div>
        <div class="stat"><div class="num">&#8377;${bankMoney(data.direct_cash_received)}</div><div class="lbl">Cash received directly at temple</div></div>
        <div class="stat"><div class="num">&#8377;${bankMoney(data.cash_deposited)}</div><div class="lbl">Cash deposited</div></div>
        <div class="stat"><div class="num">&#8377;${bankMoney(data.cash_with_temple)}</div><div class="lbl">Cash with temple (not deposited)</div></div>
        <div class="stat"><div class="num">&#8377;${bankMoney(data.upi_settled)}</div><div class="lbl">UPI settled</div></div>
        <div class="stat"><div class="num">&#8377;${bankMoney(data.bank_balance)}</div><div class="lbl">Current bank balance</div></div>
      </div>
      <p class="hint">Cash with temple = Payment In cash + cash received directly at the temple &minus; cash deposited. Cash received directly is money the temple took at billing (including sales at the temple counter); &#8377;${bankMoney(data.direct_cash_remaining)} of it is still to be deposited.</p>
    </div>
    <div class="card report-card">
      <h2>Cash deposited</h2>
      <p class="hint">Each bank deposit can take part or all of a Payment In receipt and/or part of the cash the temple received directly. Whatever is left stays in Cash with temple until it is deposited.</p>
      ${cashRows.length ? `<div class="table-scroll"><table class="sortable-table">
        <tr><th>Bank receipt</th><th>Payment In receipts</th><th>Direct temple cash</th><th>Depositor</th><th>Date / time</th><th>Amount</th><th>Recorded by</th></tr>
        ${cashRows.map(row => `<tr>
          <td>${esc(row.bank_receipt_number)}</td><td>${esc(row.source_receipts || '') || '&mdash;'}</td>
          <td>${Number(row.direct_amount) > 0 ? `&#8377;${bankMoney(row.direct_amount)}` : '&mdash;'}</td>
          <td>${esc(row.deposited_by)}</td><td>${esc(formatAuditTime(row.deposited_at))}</td>
          <td>&#8377;${bankMoney(row.amount)}</td><td>${esc(row.recorded_by_name)}</td>
        </tr>`).join('')}
      </table></div>` : '<p class="hint">No cash deposits recorded.</p>'}
    </div>
    <div class="card report-card">
      <h2>Online UPI deposited</h2>
      <p class="hint">Record a bank-confirmed UPI settlement. The amount is added to the balance automatically after it is saved.</p>
      ${upiRows.length ? `<div class="table-scroll"><table class="sortable-table">
        <tr><th>Bank reference / UTR</th><th>Settlement date / time</th><th>Amount</th><th>Note</th><th>Recorded by</th></tr>
        ${upiRows.map(row => `<tr>
          <td>${esc(row.reference)}</td><td>${esc(formatAuditTime(row.settled_at))}</td>
          <td>&#8377;${bankMoney(row.amount)}</td><td>${esc(row.note || '')}</td>
          <td>${esc(row.recorded_by_name)}</td>
        </tr>`).join('')}
      </table></div>` : '<p class="hint">No UPI settlements recorded.</p>'}
    </div>`;
  enhanceTableFilters();
}

function bankNowIstInput() {
  return new Date(Date.now() + 330 * 60 * 1000).toISOString().slice(0, 16);
}

function bankOpeningBalanceForm() {
  const amount = state.bankOverview?.opening_balance ?? '';
  openModal(`<h3>${amount === '' ? 'Set opening bank balance' : 'Adjust opening bank balance'}</h3>
    <p class="hint">This amount is the starting bank balance. Cash deposits and recorded UPI settlements are added to it.</p>
    <div class="form-row"><label for="bankOpeningAmount">Opening balance (&#8377;)</label>
      <input id="bankOpeningAmount" type="number" min="0" step="0.01" value="${amount}" required>
    </div>
    <button class="primary" onclick="bankSaveOpeningBalance()">Save opening balance</button>`);
}

async function bankSaveOpeningBalance() {
  const amount = Number(document.getElementById('bankOpeningAmount')?.value);
  if (!Number.isFinite(amount) || amount < 0) {
    toast('Enter a valid opening balance', 'error');
    return;
  }
  try {
    state.bankOverview = await api('/api/bank/opening-balance', {
      method: 'POST',
      body: { amount },
    });
    closeModal();
    toast('Opening bank balance saved', 'success');
    renderBankDeposits(state.bankOverview);
  } catch (e) {
    toast(e.message, 'error');
  }
}

async function bankCashDepositForm() {
  let overview;
  try { overview = await api('/api/bank/overview'); }
  catch (e) { toast(e.message, 'error'); return; }
  state.bankOverview = overview;
  const receipts = overview.available_payment_in || [];
  const directRemaining = Number(overview.direct_cash_remaining || 0);
  if (!receipts.length && directRemaining <= 0) {
    toast('There is no cash with the temple left to deposit', 'info');
    return;
  }
  openModal(`<h3>Record cash bank deposit</h3>
    <p class="hint">Enter how much of each Payment In receipt and/or how much of the cash the temple received directly is in this bank deposit. Both can be deposited in parts; the remainder stays with the temple.</p>
    <div class="form-grid">
      <div class="form-row"><label for="bankCashReceipt">Bank deposit receipt number *</label><input id="bankCashReceipt" required></div>
      <div class="form-row"><label for="bankCashDepositor">Deposited by *</label><input id="bankCashDepositor" required></div>
      <div class="form-row"><label for="bankCashDate">Deposit date / time (IST) *</label><input id="bankCashDate" type="datetime-local" value="${bankNowIstInput()}" required></div>
    </div>
    <h4>Cash received directly at the temple</h4>
    ${directRemaining > 0 ? `<div class="table-scroll"><table>
      <tr><th>Source</th><th>Remaining</th><th>Deposit amount</th></tr>
      <tr>
        <td>Temple counter and direct billing cash</td>
        <td>&#8377;${bankMoney(directRemaining)}</td>
        <td><input id="bankDirectAmount" type="number" data-remaining="${directRemaining}"
          min="0" max="${directRemaining}" step="0.01" value="0"
          oninput="updateBankCashDepositTotal()"></td>
      </tr>
    </table></div>` : '<p class="hint">No cash received directly at the temple is left to deposit.</p>'}
    <h4>Available Payment In receipts</h4>
    ${receipts.length ? `<div class="table-scroll"><table>
      <tr><th>Select</th><th>Payment In receipt</th><th>Zone</th><th>Handed in by</th><th>Received at</th><th>Remaining</th><th>Deposit amount</th></tr>
      ${receipts.map(row => `<tr>
        <td><input type="checkbox" class="bank-payment-in-check" data-id="${row.id}" onchange="bankToggleDepositRow(this)"></td>
        <td>${esc(row.receipt_number)}</td><td>${esc(row.zone_name)}</td>
        <td>${esc(row.submitted_by_name)}</td><td>${esc(formatAuditTime(row.created_at))}</td>
        <td>&#8377;${bankMoney(row.remaining)}${Number(row.deposited) > 0
          ? `<span class="cart-book-barcode">&#8377;${bankMoney(row.deposited)} already deposited</span>` : ''}</td>
        <td><input type="number" class="bank-payment-in-amount" data-id="${row.id}"
          data-remaining="${Number(row.remaining)}" min="0.01" max="${Number(row.remaining)}"
          step="0.01" value="${Number(row.remaining)}" disabled
          oninput="updateBankCashDepositTotal()"></td>
      </tr>`).join('')}
    </table></div>` : '<p class="hint">No Payment In receipts are left to deposit.</p>'}
    <p class="hint">Selected total: <strong id="bankCashSelectedTotal">&#8377;0.00</strong></p>
    <div class="toolbar"><button class="primary" onclick="bankSaveCashDeposit()">Save cash deposit</button>
      <button class="action" onclick="closeModal()">Cancel</button></div>`);
}

function bankToggleDepositRow(checkbox) {
  const input = document.querySelector(`.bank-payment-in-amount[data-id="${checkbox.dataset.id}"]`);
  if (!input) return;
  input.disabled = !checkbox.checked;
  if (checkbox.checked) input.value = input.dataset.remaining;
  updateBankCashDepositTotal();
}

function updateBankCashDepositTotal() {
  const receiptTotal = [...document.querySelectorAll('.bank-payment-in-check:checked')]
    .reduce((sum, checkbox) => {
      const input = document.querySelector(`.bank-payment-in-amount[data-id="${checkbox.dataset.id}"]`);
      return sum + (Number(input?.value) || 0);
    }, 0);
  const directTotal = Number(document.getElementById('bankDirectAmount')?.value) || 0;
  const output = document.getElementById('bankCashSelectedTotal');
  if (output) output.innerHTML = '&#8377;' + bankMoney(receiptTotal + directTotal);
}

async function bankSaveCashDeposit() {
  const checked = [...document.querySelectorAll('.bank-payment-in-check:checked')];
  const items = checked.map(checkbox => {
    const input = document.querySelector(`.bank-payment-in-amount[data-id="${checkbox.dataset.id}"]`);
    return {
      payment_in_id: Number(checkbox.dataset.id),
      amount: Number(input?.value),
      remaining: Number(input?.dataset.remaining || 0),
    };
  });
  const directInput = document.getElementById('bankDirectAmount');
  const directAmount = Number(directInput?.value) || 0;
  const directRemaining = Number(directInput?.dataset.remaining || 0);
  const bankReceiptNumber = document.getElementById('bankCashReceipt')?.value.trim();
  const depositedBy = document.getElementById('bankCashDepositor')?.value.trim();
  const depositedAt = document.getElementById('bankCashDate')?.value;
  if (!bankReceiptNumber || !depositedBy || !depositedAt) {
    toast('Enter the bank receipt, depositor and date/time', 'error');
    return;
  }
  if (!items.length && !(directAmount > 0)) {
    toast('Select a Payment In receipt or enter direct temple cash to deposit', 'error');
    return;
  }
  const invalid = items.find(item => !(item.amount > 0) || item.amount > item.remaining + 0.009);
  if (invalid) {
    toast('Each selected receipt needs a deposit amount up to its remaining cash', 'error');
    return;
  }
  if (directAmount < 0 || directAmount > directRemaining + 0.009) {
    toast('Direct temple cash must be between zero and the remaining cash', 'error');
    return;
  }
  try {
    await api('/api/bank/cash-deposits', {
      method: 'POST',
      body: {
        bank_receipt_number: bankReceiptNumber,
        deposited_by: depositedBy,
        deposited_at: depositedAt,
        items: items.map(({ payment_in_id, amount }) => ({ payment_in_id, amount })),
        direct_amount: directAmount,
      },
    });
    closeModal();
    toast('Cash bank deposit recorded', 'success');
    await bankDeposits();
  } catch (e) {
    toast(e.message, 'error');
  }
}

function bankUpiSettlementForm() {
  openModal(`<h3>Record UPI bank settlement</h3>
    <p class="hint">Record the amount after it appears in the bank. Saving a settlement adds it to the bank balance.</p>
    <div class="form-grid">
      <div class="form-row"><label for="bankUpiReference">Bank reference / UTR *</label><input id="bankUpiReference" required></div>
      <div class="form-row"><label for="bankUpiAmount">Settled amount (&#8377;) *</label><input id="bankUpiAmount" type="number" min="0.01" step="0.01" required></div>
      <div class="form-row"><label for="bankUpiDate">Settlement date / time (IST) *</label><input id="bankUpiDate" type="datetime-local" value="${bankNowIstInput()}" required></div>
      <div class="form-row"><label for="bankUpiNote">Note</label><input id="bankUpiNote"></div>
    </div>
    <button class="primary" onclick="bankSaveUpiSettlement()">Record UPI settlement</button>`);
}

async function bankSaveUpiSettlement() {
  const reference = document.getElementById('bankUpiReference')?.value.trim();
  const amount = Number(document.getElementById('bankUpiAmount')?.value);
  const settledAt = document.getElementById('bankUpiDate')?.value;
  const note = document.getElementById('bankUpiNote')?.value.trim() || null;
  if (!reference || !Number.isFinite(amount) || amount <= 0 || !settledAt) {
    toast('Enter the UPI bank reference, amount and settlement date/time', 'error');
    return;
  }
  try {
    await api('/api/bank/upi-settlements', {
      method: 'POST',
      body: { reference, amount, settled_at: settledAt, note },
    });
    closeModal();
    toast('UPI settlement recorded and added to the balance', 'success');
    await bankDeposits();
  } catch (e) {
    toast(e.message, 'error');
  }
}

async function paymentForm(zoneUserId = null, pickReceipt = null) {
  let users;
  try { users = await api('/api/payments/zone-admins'); }
  catch (e) { toast(e.message, 'error'); return; }
  if (!users.length) { toast('No active zone admins found', 'error'); return; }
  const selfOnly = !hasAnyRole('super_admin', 'temple');
  const self = users[0];
  const targetId = zoneUserId != null && users.some(u => u.id === Number(zoneUserId))
    ? Number(zoneUserId)
    : users[0].id;
  state.payZoneAdmins = users;
  openModal(`<h3>New payment in</h3>
    <p class="hint">${selfOnly
      ? 'Tick the pending cash receipts you are handing over to the temple. This includes cash billed by your distributors in your zone. Each receipt leaves the pending list once its cash is handed over.'
      : 'Select the zone leader handing over cash, then tick the pending cash receipts they are depositing. Receipts billed by their distributors count too.'}</p>
    <div class="form-row"><label>${selfOnly ? 'Handing over as' : 'Zone leader'}</label>
      <select id="payUser" ${selfOnly ? 'disabled' : 'onchange="paymentPendingLoad()"'}>
        ${selfOnly
          ? `<option value="${self.id}" selected>${esc(self.name)} &mdash; ${esc(self.zone_name)}</option>`
          : users.map(u => `<option value="${u.id}"${u.id === targetId ? ' selected' : ''}>${esc(u.name)} &mdash; ${esc(u.zone_name)}</option>`).join('')}
      </select>
    </div>
    <div class="form-row"><label>Filter by distributor</label>
      <select id="payDistributorFilter" onchange="paymentPendingFilterChange()" disabled>
        <option value="">All bills</option>
      </select>
    </div>
    <p id="payError" class="error"></p>
    <h4>Pending cash receipts</h4>
    <p class="hint">Tick the receipts being handed over. Use the header checkbox to select all receipts on the current page, or filter by distributor to narrow the list. Only cash that this zone's leaders and distributors have collected and not yet handed over appears here.</p>
    <p id="payPendingTotal" class="hint"></p>
    <div class="table-scroll"><table id="payPendingTable"></table></div>
    <div class="pay-total"><strong>Selected:</strong> <span id="payTotal">&#8377;0.00</span> <span id="payCount" class="hint">No receipts selected</span></div>
    <div class="form-row"><label><input type="checkbox" id="payPartialToggle" onchange="paymentPartialToggle()"> Hand over a part amount</label></div>
    <div class="form-row" id="payPartialRow" hidden><label>Handed-over amount (&#8377;)</label>
      <input id="payAmount" type="number" min="0" step="0.01" placeholder="Allocated oldest bill first" oninput="paymentUpdateSummary()">
      <span id="payAvailable" class="hint"></span>
    </div>
    <div class="form-row"><label>Note (optional)</label><input id="payNote" placeholder="e.g. Counted by the temple treasurer"></div>
    <div class="toolbar"><button class="primary" onclick="paymentSubmit()">${selfOnly ? 'Record handover' : 'Confirm payment'} &amp; generate receipt</button><button class="action" onclick="closeModal()">Cancel</button></div>`);
  await paymentPendingLoad();
  if (pickReceipt) {
    const row = (state.payPendingRows || []).find(r => r.invoice_number === pickReceipt);
    if (row) {
      state.payPendingPicked.add(row.invoice_number);
      paymentPendingRender();
    } else {
      toast(`Bill ${pickReceipt} is not pending cash for that zone leader`, 'error');
    }
  }
}

async function paymentPendingLoad() {
  state.payPendingPicked = new Set();
  const userSelect = document.getElementById('payUser');
  if (!userSelect) return;
  document.getElementById('payError').textContent = '';
  let rows = [];
  try { rows = await api('/api/payments/pending?user_id=' + Number(userSelect.value)); }
  catch (e) { toast(e.message, 'error'); }
  if (!document.getElementById('payPendingTable')) return;
  state.payPendingRows = rows;
  paymentPendingPopulateDistributors();
  paymentPendingRender();
}

function paymentPendingPopulateDistributors() {
  const select = document.getElementById('payDistributorFilter');
  if (!select) return;
  const current = select.value;
  const distributors = [...new Map(
    state.payPendingRows
      .filter(r => r.cashier_role === 'distributor' && r.cashier_id != null)
      .map(r => [String(r.cashier_id), r.cashier_name || 'Distributor'])
  ).entries()];
  select.innerHTML = '<option value="">All bills</option>' +
    distributors.map(([id, name]) => `<option value="${esc(id)}">${esc(name)}</option>`).join('');
  if ([...select.options].some(o => o.value === current)) select.value = current;
  select.disabled = distributors.length === 0;
}

function paymentPendingVisibleRows() {
  const filter = document.getElementById('payDistributorFilter');
  const all = state.payPendingRows || [];
  return filter && filter.value
    ? all.filter(r => String(r.cashier_id) === filter.value)
    : all;
}

function paymentPendingRender() {
  const table = document.getElementById('payPendingTable');
  if (!table) return;
  if (!table._paymentPageSyncReady) {
    table._paymentPageSyncReady = true;
    table.addEventListener('tablepagechange', paymentPendingSyncPickAll);
  }
  const filter = document.getElementById('payDistributorFilter');
  const picked = state.payPendingPicked;
  const rows = paymentPendingVisibleRows();
  const pageRows = paymentPendingPageRows();
  const allChecked = pageRows.length > 0 && pageRows.every(r => picked.has(r.invoice_number));
  const someChecked = pageRows.some(r => picked.has(r.invoice_number));
  table.innerHTML = `<tr>
      <th class="pay-pick-head"><input type="checkbox" id="payPickAll" ${allChecked ? 'checked' : ''} onchange="paymentToggleAll(this.checked)" aria-label="Select all pending receipts on this page"></th>
      <th>Receipt</th><th>Billed by</th><th>Date</th><th>Invoice total</th><th>Available cash</th>
    </tr>` +
    (rows.map(r => `<tr>
      <td><input type="checkbox" class="pay-pick" data-receipt="${esc(r.invoice_number)}" ${picked.has(r.invoice_number) ? 'checked' : ''} onchange="paymentTogglePick(this)" aria-label="Add ${esc(r.invoice_number)}"></td>
      <td>${esc(r.invoice_number)}</td>
      <td>${esc(r.cashier_name || '—')}${r.cashier_role === 'distributor' ? '<span class="cart-book-barcode">distributor</span>' : ''}</td>
      <td>${esc(formatAuditTime(r.created_at))}</td>
      <td>&#8377;${Number(r.invoice_total || 0).toFixed(2)}</td>
      <td><strong>&#8377;${Number(r.remittable || 0).toFixed(2)}</strong></td>
    </tr>`).join('') || `<tr><td colspan="6" class="hint">${filter && filter.value ? 'No pending cash receipts from this distributor.' : 'No pending cash receipts for this zone admin.'}</td></tr>`);
  updateTablePagination(table);
  const head = document.getElementById('payPickAll');
  if (head) head.indeterminate = someChecked && !allChecked;
  const pendingEl = document.getElementById('payPendingTotal');
  if (pendingEl) {
    const all = state.payPendingRows || [];
    const totalPending = all.reduce((sum, r) => sum + Number(r.remittable || 0), 0);
    pendingEl.innerHTML = all.length
      ? `Pending in this zone: <strong>&#8377;${totalPending.toFixed(2)}</strong> across ${all.length} bill${all.length === 1 ? '' : 's'}.`
      : 'Nothing is pending in this zone.';
  }
  paymentUpdateSummary();
}

function paymentPendingFilterChange() {
  const table = document.getElementById('payPendingTable');
  if (table) table._tablePaginationPage = 1;
  paymentPendingRender();
}

function paymentPendingPageRows() {
  const rows = paymentPendingVisibleRows();
  const table = document.getElementById('payPendingTable');
  const pageCount = Math.max(1, Math.ceil(rows.length / TABLE_PAGE_SIZE));
  const page = Math.min(Math.max(table?._tablePaginationPage || 1, 1), pageCount);
  if (table) table._tablePaginationPage = page;
  return rows.slice((page - 1) * TABLE_PAGE_SIZE, page * TABLE_PAGE_SIZE);
}

function paymentTogglePick(el) {
  const number = el.dataset.receipt;
  if (!number) return;
  if (el.checked) state.payPendingPicked.add(number);
  else state.payPendingPicked.delete(number);
  paymentPendingSyncPickAll();
  paymentUpdateSummary();
}

function paymentToggleAll(checked) {
  paymentPendingPageRows().forEach(r => {
    if (checked) state.payPendingPicked.add(r.invoice_number);
    else state.payPendingPicked.delete(r.invoice_number);
  });
  paymentPendingRender();
}

function paymentPendingSyncPickAll() {
  const head = document.getElementById('payPickAll');
  if (!head) return;
  const rows = paymentPendingPageRows();
  const picked = state.payPendingPicked;
  head.checked = rows.length > 0 && rows.every(r => picked.has(r.invoice_number));
  head.indeterminate = !head.checked && rows.some(r => picked.has(r.invoice_number));
}

function paymentSelectedRows() {
  const picked = state.payPendingPicked || new Set();
  return (state.payPendingRows || []).filter(r => picked.has(r.invoice_number));
}

function paymentUpdateSummary() {
  const rows = paymentSelectedRows();
  const available = rows.reduce((sum, r) => sum + Number(r.remittable || 0), 0);
  const totalEl = document.getElementById('payTotal');
  if (totalEl) totalEl.innerHTML = '&#8377;' + available.toFixed(2);
  const countEl = document.getElementById('payCount');
  if (countEl) {
    countEl.textContent = rows.length
      ? `${rows.length} receipt${rows.length === 1 ? '' : 's'} selected`
      : 'No receipts selected';
  }
  const availEl = document.getElementById('payAvailable');
  if (availEl) {
    availEl.textContent = rows.length
      ? `Available in selected receipts: \u20b9${available.toFixed(2)}`
      : '';
  }
}

function paymentPartialToggle() {
  const toggle = document.getElementById('payPartialToggle');
  const row = document.getElementById('payPartialRow');
  if (!toggle || !row) return;
  row.hidden = !toggle.checked;
  const amount = document.getElementById('payAmount');
  if (!amount) return;
  if (!toggle.checked) amount.value = '';
  else amount.focus();
  paymentUpdateSummary();
}

async function paymentSubmit() {
  const picked = [...(state.payPendingPicked || [])];
  if (!picked.length) { toast('Select at least one pending receipt', 'error'); return; }
  const partial = Boolean(document.getElementById('payPartialToggle')?.checked);
  const amountEl = document.getElementById('payAmount');
  const amountRaw = partial && amountEl ? amountEl.value.trim() : '';
  if (partial && amountRaw === '') {
    toast('Enter the part amount being handed over', 'error');
    return;
  }
  const userSelect = document.getElementById('payUser');
  const body = {
    user_id: Number(userSelect.value),
    receipt_numbers: picked,
    note: document.getElementById('payNote').value.trim(),
  };
  if (amountRaw !== '') body.amount = Number(amountRaw);
  try {
    const res = await api('/api/payments', { method: 'POST', body });
    toast('Payment confirmed: ' + res.receipt_number, 'success');
    paymentDetail(res.id);
  } catch (e) { toast(e.message, 'error'); }
}

async function paymentDetail(paymentId) {
  let p;
  try { p = await api('/api/payments/' + paymentId); }
  catch (e) { toast(e.message, 'error'); return; }
  openModal(`<h3>Cash receipt ${esc(p.receipt_number)}</h3>
    <div class="mini-stats">
      ${miniStat('Cash received', '&#8377;' + Number(p.amount).toFixed(2))}
      ${miniStat('Receipts', p.invoice_count)}
      ${miniStat('Zone', esc(p.zone_name))}
    </div>
    <p class="hint">Handed over by <strong>${esc(p.zone_admin_name)}</strong> (${esc(p.zone_admin_username)})
      on ${esc(formatAuditTime(p.created_at))} &middot; recorded by ${esc(p.recorded_by_name)}</p>
    <div class="table-scroll"><table id="payDetailTable">
      <tr><th>Receipt</th><th>Billed by</th><th>Billed at</th><th>Location</th><th>Invoice total</th><th>Invoice paid</th><th>Handed over</th><th>Balance</th></tr>
      ${p.items.map(i => `<tr>
        <td>${esc(i.invoice_number)}</td>
        <td>${esc(i.cashier_name || '—')}</td>
        <td>${esc(formatAuditTime(i.created_at))}</td>
        <td>${esc(i.location_name)}</td>
        <td>&#8377;${Number(i.invoice_total || 0).toFixed(2)}</td>
        <td>&#8377;${Number(i.amount_paid || 0).toFixed(2)}</td>
        <td><strong>&#8377;${Number(i.amount).toFixed(2)}</strong></td>
        <td>&#8377;${Number(i.balance_due || 0).toFixed(2)}</td>
      </tr>`).join('')}
      <tr class="report-total-row"><td colspan="6" style="text-align:right"><strong>Total cash received</strong></td><td><strong>&#8377;${Number(p.amount).toFixed(2)}</strong></td><td></td></tr>
    </table></div>
    ${p.note ? `<p class="hint">Note: ${esc(p.note)}</p>` : ''}
    <div class="toolbar" style="margin-top:14px">
      <button class="primary" onclick="printPayment(${p.id})">Print receipt</button>
      <button class="action" onclick="closeModal(); refreshCurrent()">Done</button>
    </div>`);
}

async function printPayment(paymentId) {
  const w = window.open('', '_blank');
  if (!w) { toast('Allow pop-ups to open the receipt in a new tab', 'error'); return; }
  try {
    const res = await fetch('/api/payments/' + paymentId + '/print', { headers: { Authorization: 'Bearer ' + state.token } });
    if (!res.ok) throw new Error('Could not load receipt');
    const html = await res.text();
    const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
    w.location.href = url;
    w.focus();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (e) {
    try { w.close(); } catch (_) {}
    toast(e.message, 'error');
  }
}

/* ---- Purchases: book inward bills ---- */
let purchaseRows = [];
let purchaseLocs = [];
let purchaseBooks = [];
let purchaseFormItems = [];
let purchaseRequestId = null;
let purchaseFilter = { frm: '', to: '', location_id: '' };

function localDateInput(date = new Date()) {
  const shifted = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return shifted.toISOString().slice(0, 10);
}

function money(n) { return Number(n || 0).toFixed(2); }

async function purchases() {
  [purchaseLocs, purchaseBooks] = await Promise.all([api('/api/locations'), api('/api/books')]);
  await loadPurchases();
}

async function loadPurchases() {
  ['purFrom', 'purTo', 'purLoc'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    if (id === 'purFrom') purchaseFilter.frm = el.value;
    if (id === 'purTo') purchaseFilter.to = el.value;
    if (id === 'purLoc') purchaseFilter.location_id = el.value;
  });
  if (purchaseFilter.frm && purchaseFilter.to && purchaseFilter.frm > purchaseFilter.to) {
    toast('From date cannot be after To date', 'error');
    return;
  }
  const params = new URLSearchParams();
  if (purchaseFilter.frm) params.set('frm', purchaseFilter.frm);
  if (purchaseFilter.to) params.set('to', purchaseFilter.to);
  if (purchaseFilter.location_id) params.set('location_id', purchaseFilter.location_id);
  const query = params.toString();
  purchaseRows = await api('/api/finance/purchases' + (query ? '?' + query : ''));
  renderPurchases();
}

function renderPurchases() {
  const bills = purchaseRows.length;
  const value = purchaseRows.reduce((a, r) => a + Number(r.total || 0), 0);
  const paid = purchaseRows.reduce((a, r) => a + Number(r.amount_paid || 0), 0);
  const balance = purchaseRows.reduce((a, r) => a + Number(r.balance || 0), 0);
  document.getElementById('content').innerHTML = `
    <div class="card">
      <h2>Purchases</h2>
      <p class="hint">Record the bills you pay when books arrive. Each purchase adds stock and updates the book's landed cost, which drives the Profit &amp; Loss report.</p>
      <div class="toolbar">
        <label>From <input id="purFrom" type="date" value="${esc(purchaseFilter.frm)}"></label>
        <label>To <input id="purTo" type="date" value="${esc(purchaseFilter.to)}"></label>
        <select id="purLoc">
          <option value="">All locations</option>
          ${purchaseLocs.map(l => `<option value="${l.id}" ${String(l.id) === String(purchaseFilter.location_id) ? 'selected' : ''}>${esc(l.name)}</option>`).join('')}
        </select>
        <button class="primary" onclick="loadPurchases()">Load</button>
        <button class="action" onclick="purchaseForm()">+ Record purchase</button>
      </div>
      <div class="stats">
        <div class="stat"><div class="num">${bills}</div><div class="lbl">Purchase bills</div></div>
        <div class="stat"><div class="num">&#8377;${money(value)}</div><div class="lbl">Goods received (incl. freight)</div></div>
        <div class="stat"><div class="num">&#8377;${money(paid)}</div><div class="lbl">Paid to suppliers</div></div>
        <div class="stat"><div class="num">&#8377;${money(balance)}</div><div class="lbl">Still payable</div></div>
      </div>
      <div id="purchaseTable">${purchaseTableHtml()}</div>
    </div>`;
  enhanceTableFilters();
}

function purchaseTableHtml() {
  if (!purchaseRows.length) return '<p class="hint">No purchase bills found for this period.</p>';
  return `<table>
    <tr><th>Date</th><th>Bill no.</th><th>Supplier</th><th>Location</th><th>Lines</th><th>Units</th><th>Total</th><th>Paid</th><th>Balance</th><th>Actions</th></tr>
    ${purchaseRows.map(p => `<tr class="clickable-row" onclick="rowOpen(event, 'purchaseDetail', ${p.id})">
      <td>${esc(p.purchase_date)}</td><td>${esc(p.bill_number || '—')}</td><td>${esc(p.supplier)}</td>
      <td>${esc(p.location_name || '')}</td><td>${p.item_count}</td><td>${p.units}</td>
      <td>&#8377;${money(p.total)}</td><td>&#8377;${money(p.amount_paid)}</td>
      <td>${Number(p.balance) > 0 ? `<strong>&#8377;${money(p.balance)}</strong>` : '&#8377;0.00'}</td>
      <td><button class="action" onclick="event.stopPropagation(); purchaseDetail(${p.id})">View</button>
          <button class="danger" onclick="event.stopPropagation(); purchaseDelete(${p.id})">Delete</button></td>
    </tr>`).join('')}
  </table>`;
}

async function purchaseDetail(purchaseId) {
  let p;
  try { p = await api('/api/finance/purchases/' + purchaseId); }
  catch (e) { toast(e.message, 'error'); return; }
  openModal(`<h3>Purchase bill ${esc(p.bill_number || '#' + p.id)}</h3>
    <div class="table-scroll"><table>
      <tr><th>Supplier</th><td>${esc(p.supplier)}</td></tr>
      <tr><th>Date</th><td>${esc(p.purchase_date)}</td></tr>
      <tr><th>Location</th><td>${esc(p.location_name || '')}</td></tr>
      <tr><th>Payment</th><td>${esc(String(p.payment_mode || '').toUpperCase())}</td></tr>
      ${p.note ? `<tr><th>Note</th><td>${esc(p.note)}</td></tr>` : ''}
    </table></div>
    <h4>Books</h4>
    <div class="table-scroll"><table>
      <tr><th>Book</th><th>Qty</th><th>Unit cost</th><th>Landed cost</th><th>Line total</th></tr>
      ${p.items.map(i => `<tr><td>${esc(i.title)}<span class="cart-book-barcode">${esc(i.barcode)}</span></td>
        <td>${i.qty}</td><td>&#8377;${money(i.unit_cost)}</td><td>&#8377;${money(i.landed_unit_cost)}</td><td>&#8377;${money(i.line_total)}</td></tr>`).join('')}
    </table></div>
    <div class="table-scroll"><table>
      <tr><th>Subtotal</th><td>&#8377;${money(p.subtotal)}</td></tr>
      <tr><th>Freight</th><td>&#8377;${money(p.freight)}</td></tr>
      <tr><th>Discount</th><td>&#8377;${money(p.discount)}</td></tr>
      <tr><th>Total</th><td><strong>&#8377;${money(p.total)}</strong></td></tr>
      <tr><th>Paid</th><td>&#8377;${money(p.amount_paid)}</td></tr>
      <tr><th>Balance</th><td>&#8377;${money(p.balance)}</td></tr>
    </table></div>
    <div class="toolbar" style="margin-top:14px"><button class="action" onclick="closeModal()">Close</button></div>`);
}

async function purchaseDelete(purchaseId) {
  if (!confirm('Delete this purchase bill and reverse its stock? This only works while the stock is still here.')) return;
  try {
    await api('/api/finance/purchases/' + purchaseId, { method: 'DELETE' });
    toast('Purchase bill deleted', 'success');
    loadPurchases();
  } catch (e) { toast(e.message, 'error'); }
}

async function purchaseForm() {
  purchaseRequestId = newRequestId();
  purchaseFormItems = [{ book_id: '', qty: 1, unit_cost: 0 }];
  const warehouses = purchaseLocs.filter(l => l.type === 'warehouse');
  const defaultLoc = warehouses[0] || purchaseLocs[0];
  openModal(`<h3>Record purchase</h3>
    <p class="hint">The bill value is put into stock. Freight and discount are spread across the books to get the landed cost.</p>
    <div class="form-grid">
      <div class="form-row"><label>Supplier *</label><input id="purSupplier" placeholder="e.g. Bhaktivedanta Book Trust"></div>
      <div class="form-row"><label>Supplier bill no.</label><input id="purBill" placeholder="e.g. BBT/1234"></div>
      <div class="form-row"><label>Purchase date *</label><input id="purDate" type="date" value="${localDateInput()}"></div>
      <div class="form-row"><label>Receive at</label><select id="purLocation">${purchaseLocs.map(l => `<option value="${l.id}" ${defaultLoc && l.id === defaultLoc.id ? 'selected' : ''}>${esc(l.name)}</option>`).join('')}</select></div>
      <div class="form-row"><label>Freight (&#8377;)</label><input id="purFreight" type="number" min="0" step="0.01" value="0" oninput="purchaseFormTotalsUpdate()"></div>
      <div class="form-row"><label>Discount (&#8377;)</label><input id="purDiscount" type="number" min="0" step="0.01" value="0" oninput="purchaseFormTotalsUpdate()"></div>
      <div class="form-row"><label>Paid now (&#8377;)</label><input id="purPaid" type="number" min="0" step="0.01" value="0"></div>
      <div class="form-row"><label>Payment mode</label><select id="purMode"><option value="credit">Credit (pay later)</option><option value="cash">Cash</option><option value="upi">UPI</option><option value="card">Card</option></select></div>
    </div>
    <div id="purchaseRows"></div>
    <button class="action" onclick="purchaseFormAddRow()">+ Add book</button>
    <div id="purchaseTotals" class="hint" style="margin-top:10px"></div>
    <div class="form-row"><label>Note</label><input id="purNote"></div>
    <button id="purchaseSaveButton" class="primary" onclick="purchaseFormSubmit()">Save purchase</button>`);
  purchaseFormRenderRows();
}

function purchaseFormRenderRows() {
  const rows = document.getElementById('purchaseRows');
  if (!rows) return;
  rows.innerHTML = purchaseFormItems.map((it, i) => `
    <div class="cart-item" style="margin-bottom:8px;flex-wrap:wrap">
      <select style="flex:1;min-width:180px" onchange="purchaseFormSet(${i},'book_id',this.value)">
        <option value="">Select book</option>
        ${purchaseBooks.map(b => `<option value="${b.id}" ${String(b.id) === String(it.book_id) ? 'selected' : ''}>${esc(b.title)} (${esc(b.barcode)})</option>`).join('')}
      </select>
      <input type="number" min="1" value="${it.qty}" title="Quantity" style="width:80px" onchange="purchaseFormSet(${i},'qty',this.value)">
      <input type="number" min="0" step="0.01" value="${it.unit_cost}" title="Unit cost" style="width:100px" onchange="purchaseFormSet(${i},'unit_cost',this.value)">
      <button class="danger" onclick="purchaseFormDel(${i})">x</button>
    </div>`).join('');
  purchaseFormTotalsUpdate();
}

function purchaseFormSet(i, key, val) {
  if (!purchaseFormItems[i]) return;
  if (key === 'book_id') {
    purchaseFormItems[i].book_id = val ? Number(val) : '';
    const book = purchaseBooks.find(b => b.id === purchaseFormItems[i].book_id);
    if (book && !Number(purchaseFormItems[i].unit_cost)) {
      purchaseFormItems[i].unit_cost = Number(book.cost_price || 0);
    }
  } else {
    purchaseFormItems[i][key] = Number(val) || 0;
  }
  purchaseFormRenderRows();
}

function purchaseFormAddRow() { purchaseFormItems.push({ book_id: '', qty: 1, unit_cost: 0 }); purchaseFormRenderRows(); }
function purchaseFormDel(i) { purchaseFormItems.splice(i, 1); purchaseFormRenderRows(); }

function purchaseFormTotalsUpdate() {
  const el = document.getElementById('purchaseTotals');
  if (!el) return;
  const subtotal = purchaseFormItems.reduce((a, it) => a + (Number(it.qty) || 0) * (Number(it.unit_cost) || 0), 0);
  const freight = Number(document.getElementById('purFreight')?.value) || 0;
  const discount = Number(document.getElementById('purDiscount')?.value) || 0;
  const total = subtotal - discount + freight;
  el.innerHTML = `Subtotal <strong>&#8377;${money(subtotal)}</strong> &middot; Freight &#8377;${money(freight)} &middot; Discount &#8377;${money(discount)} &middot; Bill total <strong>&#8377;${money(total)}</strong>`;
}

async function purchaseFormSubmit() {
  if (!beginSubmit('purchase', 'purchaseSaveButton', 'Saving purchase…')) return;
  try {
    await purchaseFormSubmitOnce();
  } finally {
    endSubmit('purchase', 'purchaseSaveButton');
  }
}

async function purchaseFormSubmitOnce() {
  const items = purchaseFormItems
    .filter(i => i.book_id && Number(i.qty) > 0)
    .map(i => ({ book_id: Number(i.book_id), qty: Number(i.qty), unit_cost: Number(i.unit_cost) || 0 }));
  if (!items.length) { toast('Add at least one book', 'error'); return; }
  const body = {
    supplier: document.getElementById('purSupplier').value.trim(),
    bill_number: document.getElementById('purBill').value.trim() || null,
    location_id: Number(document.getElementById('purLocation').value),
    purchase_date: document.getElementById('purDate').value,
    freight: Number(document.getElementById('purFreight').value) || 0,
    discount: Number(document.getElementById('purDiscount').value) || 0,
    amount_paid: Number(document.getElementById('purPaid').value) || 0,
    payment_mode: document.getElementById('purMode').value,
    note: document.getElementById('purNote').value.trim() || null,
    client_request_id: purchaseRequestId || (purchaseRequestId = newRequestId()),
    items,
  };
  if (!body.supplier) { toast('Supplier is required', 'error'); return; }
  if (!body.purchase_date) { toast('Purchase date is required', 'error'); return; }
  try {
    const res = await api('/api/finance/purchases', { method: 'POST', body });
    purchaseRequestId = null;
    closeModal();
    toast(res.duplicate
      ? `This purchase was already saved as bill #${res.purchase_id}`
      : `Purchase saved: ${res.units} books for ${money(res.total)}`, 'success');
    loadPurchases();
  } catch (e) { toast(e.message, 'error'); }
}

/* ---- Profit & Loss ---- */
let plReport = null;
let plLocs = [];
let expenseRows = [];
let expenseRequestId = null;
let plFilter = { frm: '', to: '', location_id: '' };

const EXPENSE_CATEGORIES = ['Rent', 'Salary', 'Transport', 'Printing', 'Programme', 'Utilities', 'Office', 'Marketing', 'Other'];

function monthStartInput() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`;
}

async function finance() {
  plLocs = await api('/api/locations');
  if (!plFilter.frm) plFilter.frm = monthStartInput();
  if (!plFilter.to) plFilter.to = localDateInput();
  document.getElementById('content').innerHTML = `
    <div class="card">
      <h2>Profit &amp; Loss</h2>
      <p class="hint">Sales minus what those books cost, minus running expenses. Purchases add stock, not expenses; the cost is counted when a book is sold.</p>
      <div class="toolbar">
        <label>From <input id="plFrom" type="date" value="${esc(plFilter.frm)}"></label>
        <label>To <input id="plTo" type="date" value="${esc(plFilter.to)}"></label>
        <select id="plLoc">
          <option value="">All locations</option>
          ${plLocs.map(l => `<option value="${l.id}" ${String(l.id) === String(plFilter.location_id) ? 'selected' : ''}>${esc(l.name)}</option>`).join('')}
        </select>
        <button class="primary" onclick="loadProfitLoss(true)">Load report</button>
        <button class="action" onclick="expenseForm()">+ Add expense</button>
      </div>
      <div id="plSummary"><p class="hint">Loading…</p></div>
    </div>
    <div id="plExpenses"></div>`;
  await loadProfitLoss(true);
}

async function loadProfitLoss(reloadExpenses = false) {
  ['plFrom', 'plTo', 'plLoc'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    if (id === 'plFrom') plFilter.frm = el.value;
    if (id === 'plTo') plFilter.to = el.value;
    if (id === 'plLoc') plFilter.location_id = el.value;
  });
  if (plFilter.frm && plFilter.to && plFilter.frm > plFilter.to) {
    toast('From date cannot be after To date', 'error');
    return;
  }
  const params = new URLSearchParams();
  if (plFilter.frm) params.set('frm', plFilter.frm);
  if (plFilter.to) params.set('to', plFilter.to);
  if (plFilter.location_id) params.set('location_id', plFilter.location_id);
  try {
    plReport = await api('/api/reports/profit-loss?' + params.toString());
    renderProfitLoss();
    if (reloadExpenses) await loadExpenses();
  } catch (e) { toast(e.message, 'error'); }
}

function profitClass(value) { return Number(value) < 0 ? 'style="color:#b42318"' : ''; }

function renderProfitLoss() {
  const r = plReport;
  if (!r) return;
  const missing = r.missing_cost_books || [];
  const missingHtml = missing.length ? `<div class="card">
      <h2>Cost price missing</h2>
      <p class="hint">These books sold in this period but have no cost price, so their profit is overstated. Set the cost on the Books tab, or record a purchase.</p>
      <table><tr><th>Book</th><th>Barcode</th><th>Units sold</th></tr>
        ${missing.map(b => `<tr><td>${esc(b.title)}</td><td>${esc(b.barcode)}</td><td>${b.units}</td></tr>`).join('')}
      </table>
    </div>` : '';
  const locations = r.locations || [];
  const books = r.books || [];
  const categories = r.expenses.by_category || [];
  document.getElementById('plSummary').innerHTML = `
    <div class="stats">
      <div class="stat"><div class="num">&#8377;${money(r.revenue.net_revenue)}</div><div class="lbl">Net sales</div></div>
      <div class="stat"><div class="num">&#8377;${money(r.cogs)}</div><div class="lbl">Cost of books sold</div></div>
      <div class="stat"><div class="num" ${profitClass(r.gross_profit)}>&#8377;${money(r.gross_profit)}</div><div class="lbl">Gross profit (${money(r.gross_margin_pct)}%)</div></div>
      <div class="stat"><div class="num">&#8377;${money(r.expenses.total)}</div><div class="lbl">Operating expenses</div></div>
      <div class="stat"><div class="num" ${profitClass(r.net_profit)}>&#8377;${money(r.net_profit)}</div><div class="lbl">Net profit (${money(r.net_margin_pct)}%)</div></div>
    </div>
    <h3>Summary</h3>
    <div class="table-scroll"><table>
      <tr><th>Gross sales</th><td>&#8377;${money(r.revenue.gross_sales)}</td></tr>
      <tr><th>Less discounts</th><td>&#8377;${money(r.revenue.discounts)}</td></tr>
      <tr><th>Net sales</th><td><strong>&#8377;${money(r.revenue.net_revenue)}</strong> <span class="hint">(${r.revenue.invoice_count} bills)</span></td></tr>
      <tr><th>Cost of books sold</th><td>&#8377;${money(r.cogs)}</td></tr>
      <tr><th>Gross profit</th><td><strong>&#8377;${money(r.gross_profit)}</strong></td></tr>
      <tr><th>Operating expenses</th><td>&#8377;${money(r.expenses.total)}</td></tr>
      <tr><th>Damaged / written off</th><td>&#8377;${money(r.stock_loss.damaged_value)} <span class="hint">(${r.stock_loss.damaged_units} copies)</span></td></tr>
      <tr><th>Net profit</th><td><strong ${profitClass(r.net_profit)}>&#8377;${money(r.net_profit)}</strong></td></tr>
    </table></div>
    ${missingHtml}
    <div class="card"><h2>By location</h2>
      <table><tr><th>Location</th><th>Sales</th><th>Book cost</th><th>Gross profit</th><th>Expenses</th><th>Stock loss</th><th>Net profit</th></tr>
        ${locations.map(l => `<tr><td>${esc(l.location_name)}</td><td>&#8377;${money(l.revenue)}</td><td>&#8377;${money(l.cogs)}</td><td>&#8377;${money(l.gross_profit)}</td><td>&#8377;${money(l.expenses)}</td><td>&#8377;${money(l.stock_loss)}</td><td><strong ${profitClass(l.net_profit)}>&#8377;${money(l.net_profit)}</strong></td></tr>`).join('') || '<tr><td colspan="7" class="hint">No location activity in this period.</td></tr>'}
      </table></div>
    <div class="card"><h2>By book</h2>
      <table><tr><th>Book</th><th>Barcode</th><th>Units</th><th>Revenue</th><th>Book cost</th><th>Gross profit</th><th>Margin</th></tr>
        ${books.map(b => `<tr><td>${esc(b.title)}</td><td>${esc(b.barcode)}</td><td>${b.qty_sold}</td><td>&#8377;${money(b.revenue)}</td><td>&#8377;${money(b.cogs)}</td><td>&#8377;${money(b.gross_profit)}</td><td>${money(b.margin_pct)}%</td></tr>`).join('') || '<tr><td colspan="7" class="hint">No sales in this period.</td></tr>'}
      </table></div>
    <div class="card"><h2>Purchases in this period</h2>
      <p class="hint">These are stock purchases, not expenses. They only affect profit through the cost of books sold.</p>
      <div class="stats">
        <div class="stat"><div class="num">${r.purchases.bills}</div><div class="lbl">Bills</div></div>
        <div class="stat"><div class="num">&#8377;${money(r.purchases.value)}</div><div class="lbl">Goods received</div></div>
        <div class="stat"><div class="num">&#8377;${money(r.purchases.paid)}</div><div class="lbl">Paid</div></div>
        <div class="stat"><div class="num">&#8377;${money(r.purchases.balance)}</div><div class="lbl">Payable</div></div>
      </div>
    </div>`;
}

async function loadExpenses() {
  const params = new URLSearchParams();
  if (plFilter.frm) params.set('frm', plFilter.frm);
  if (plFilter.to) params.set('to', plFilter.to);
  if (plFilter.location_id) params.set('location_id', plFilter.location_id);
  expenseRows = await api('/api/finance/expenses?' + params.toString());
  renderExpenses();
}

function renderExpenses() {
  const target = document.getElementById('plExpenses');
  if (!target) return;
  const categories = (plReport?.expenses?.by_category) || [];
  const total = expenseRows.reduce((a, e) => a + Number(e.amount || 0), 0);
  target.innerHTML = `<div class="card">
    <h2>Operating expenses</h2>
    <p class="hint">Rent, salaries, travel and other running costs for the selected period.</p>
    <div class="toolbar"><button class="primary" onclick="expenseForm()">+ Add expense</button></div>
    <div class="stats">
      <div class="stat"><div class="num">&#8377;${money(total)}</div><div class="lbl">Expenses shown</div></div>
      <div class="stat"><div class="num">${expenseRows.length}</div><div class="lbl">Entries</div></div>
    </div>
    ${categories.length ? `<div class="table-scroll"><table><tr><th>Category</th><th>Amount</th></tr>${categories.map(c => `<tr><td>${esc(c.category)}</td><td>&#8377;${money(c.amount)}</td></tr>`).join('')}</table></div>` : ''}
    <div class="table-scroll"><table>
      <tr><th>Date</th><th>Category</th><th>Location</th><th>Vendor</th><th>Amount</th><th>Note</th><th></th></tr>
      ${expenseRows.map(e => `<tr>
        <td>${esc(e.expense_date)}</td><td>${esc(e.category)}</td><td>${esc(e.location_name || 'Global')}</td>
        <td>${esc(e.vendor || '—')}</td><td>&#8377;${money(e.amount)}</td><td>${esc(e.note || '')}</td>
        <td><button class="danger" onclick="expenseDelete(${e.id})">Delete</button></td>
      </tr>`).join('') || '<tr><td colspan="7" class="hint">No expenses recorded for this period.</td></tr>'}
    </table></div>
  </div>`;
  enhanceTableFilters();
}

function expenseForm() {
  expenseRequestId = newRequestId();
  const canGlobal = hasAnyRole('super_admin', 'temple');
  openModal(`<h3>Add expense</h3>
    <div class="form-grid">
      <div class="form-row"><label>Date *</label><input id="expDate" type="date" value="${localDateInput()}"></div>
      <div class="form-row"><label>Category *</label><select id="expCategory">${EXPENSE_CATEGORIES.map(c => `<option>${esc(c)}</option>`).join('')}</select></div>
      <div class="form-row"><label>Amount (&#8377;) *</label><input id="expAmount" type="number" min="0.01" step="0.01"></div>
      <div class="form-row"><label>Location</label><select id="expLocation">${canGlobal ? '<option value="">Global (not tied to a location)</option>' : ''}${plLocs.map(l => `<option value="${l.id}" ${String(l.id) === String(state.user.zone_id) ? 'selected' : ''}>${esc(l.name)}</option>`).join('')}</select></div>
      <div class="form-row"><label>Paid to / vendor</label><input id="expVendor"></div>
    </div>
    <div class="form-row"><label>Note</label><input id="expNote"></div>
    <button id="expenseSaveButton" class="primary" onclick="expenseSave()">Save expense</button>`);
}

async function expenseSave() {
  if (!beginSubmit('expense', 'expenseSaveButton', 'Saving expense…')) return;
  try {
    await expenseSaveOnce();
  } finally {
    endSubmit('expense', 'expenseSaveButton');
  }
}

async function expenseSaveOnce() {
  const location = document.getElementById('expLocation').value;
  const body = {
    expense_date: document.getElementById('expDate').value,
    category: document.getElementById('expCategory').value,
    amount: Number(document.getElementById('expAmount').value) || 0,
    location_id: location ? Number(location) : null,
    vendor: document.getElementById('expVendor').value.trim() || null,
    note: document.getElementById('expNote').value.trim() || null,
    client_request_id: expenseRequestId || (expenseRequestId = newRequestId()),
  };
  if (!body.expense_date) { toast('Expense date is required', 'error'); return; }
  if (body.amount <= 0) { toast('Enter an amount greater than zero', 'error'); return; }
  try {
    const res = await api('/api/finance/expenses', { method: 'POST', body });
    expenseRequestId = null;
    closeModal();
    toast(res.duplicate ? 'This expense was already saved' : 'Expense saved', 'success');
    await loadProfitLoss(true);
  } catch (e) { toast(e.message, 'error'); }
}

async function expenseDelete(expenseId) {
  if (!confirm('Delete this expense?')) return;
  try {
    await api('/api/finance/expenses/' + expenseId, { method: 'DELETE' });
    toast('Expense deleted', 'success');
    await loadProfitLoss(true);
  } catch (e) { toast(e.message, 'error'); }
}

function istDateInput(date = new Date()) {
  return date.toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });
}

function shiftIsoDate(iso, days) {
  const [year, month, day] = iso.split('-').map(Number);
  const value = new Date(Date.UTC(year, month - 1, day));
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

function reportPresetRange(preset) {
  const today = istDateInput();
  const [year, month] = today.split('-').map(Number);
  const monthStart = new Date(Date.UTC(year, month - 1, 1)).toISOString().slice(0, 10);
  switch (preset) {
    case 'today':
      return { from: today, to: today };
    case 'yesterday': {
      const yesterday = shiftIsoDate(today, -1);
      return { from: yesterday, to: yesterday };
    }
    case 'last7':
      return { from: shiftIsoDate(today, -6), to: today };
    case 'last30':
      return { from: shiftIsoDate(today, -29), to: today };
    case 'last_month': {
      const last = shiftIsoDate(monthStart, -1);
      return { from: last.slice(0, 7) + '-01', to: last };
    }
    case 'this_month':
    default:
      return { from: monthStart, to: today };
  }
}

function ensureReportRange() {
  if (!state.reportFrom || !state.reportTo) {
    const preset = state.reportPreset || 'this_month';
    const range = reportPresetRange(preset);
    state.reportPreset = preset;
    state.reportFrom = range.from;
    state.reportTo = range.to;
  }
  return { from: state.reportFrom, to: state.reportTo };
}

function reportRangeQuery() {
  const { from, to } = ensureReportRange();
  return new URLSearchParams({ frm: from, to }).toString();
}

function formatReportDate(iso) {
  if (!iso) return '';
  const value = new Date(iso + 'T00:00:00Z');
  if (isNaN(value)) return iso;
  return value.toLocaleDateString('en-IN', {
    timeZone: 'UTC', day: '2-digit', month: 'short', year: 'numeric',
  });
}

function formatReportRange(from, to) {
  if (!from) return '';
  if (!to || to === from) return formatReportDate(from);
  return `${formatReportDate(from)} \u2013 ${formatReportDate(to)}`;
}

function reportMoney(value) {
  return Number(value || 0).toLocaleString('en-IN', {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  });
}

function reportDelta(current, previous, moneyValue = false) {
  if (previous == null) return '';
  const now = Number(current || 0);
  const before = Number(previous || 0);
  if (!now && !before) return '';
  const diff = now - before;
  if (Math.abs(diff) < 0.005) {
    return '<span class="report-delta flat">No change vs previous period</span>';
  }
  const direction = diff > 0 ? 'up' : 'down';
  const arrow = diff > 0 ? '\u2191' : '\u2193';
  if (!before) {
    const amount = moneyValue ? ` (+\u20B9${reportMoney(now)})` : '';
    return `<span class="report-delta ${direction}">${arrow} New vs previous period${amount}</span>`;
  }
  const percent = Math.abs(diff / before * 100).toFixed(1) + '%';
  const amount = moneyValue
    ? ` (${diff > 0 ? '+' : '\u2212'}\u20B9${reportMoney(Math.abs(diff))})`
    : '';
  return `<span class="report-delta ${direction}">${arrow} ${percent}${amount}</span>`;
}

async function reports() {
  const { from, to } = ensureReportRange();
  const query = reportRangeQuery();
  const canViewDistributorSales = hasAnyRole('super_admin', 'zone_admin');
  const canViewSalesSummary = hasAnyRole('super_admin');
  const canViewZoneBooks = hasAnyRole('super_admin', 'zone_admin');
  const [distributorSummary, distributorSales, salesSummary, zones] = await Promise.all([
    api('/api/reports/distributor-summary?' + query),
    canViewDistributorSales ? api('/api/reports/distributor-sales?' + query) : Promise.resolve([]),
    canViewSalesSummary ? api('/api/reports/sales-summary?' + query) : Promise.resolve(null),
    canViewZoneBooks ? api('/api/reports/zones') : Promise.resolve([]),
  ]);
  state.zones = zones;
  const selectedZoneId = zones.some(zone => zone.id === Number(state.reportZoneId))
    ? Number(state.reportZoneId)
    : zones[0]?.id;
  state.reportZoneId = selectedZoneId || null;
  let initialZoneBooks = [];
  let zoneBooksError = false;
  if (selectedZoneId) {
    try {
      initialZoneBooks = await api(`/api/reports/zones/${selectedZoneId}/books`);
    } catch (e) {
      zoneBooksError = true;
      toast(e.message, 'error');
    }
  }
  state.salesSummary = salesSummary;
  state.distributorSales = distributorSales;
  state.distributorSummary = distributorSummary;

  const preset = state.reportPreset || 'this_month';
  const presetOptions = [
    ['today', 'Today'],
    ['yesterday', 'Yesterday'],
    ['last7', 'Last 7 days'],
    ['last30', 'Last 30 days'],
    ['this_month', 'This month'],
    ['last_month', 'Last month'],
    ['custom', 'Custom'],
  ];
  const rangeLabel = formatReportRange(from, to);
  const previous = salesSummary?.previous;
  const comparison = previous
    ? ` Compared with ${formatReportRange(previous.from, previous.to)}.`
    : '';
  const generatedAt = formatAuditTime(new Date().toISOString());

  const controlsHtml = `<div class="card report-controls">
    <div class="report-controls-head">
      <div>
        <h2>Reports</h2>
        <p class="hint">Showing <strong>${rangeLabel}</strong> (IST).${comparison}</p>
        <p class="hint report-generated">Generated ${generatedAt}.</p>
      </div>
      <div class="report-actions">
        <button class="action" onclick="printReports()">Print / PDF</button>
        <button class="action" onclick="exportAllReports()">Export all CSV</button>
      </div>
    </div>
    <div class="toolbar" style="margin-bottom:0">
      <label>From <input id="reportFrom" type="date" value="${from}"></label>
      <label>To <input id="reportTo" type="date" value="${to}"></label>
      <label>Quick range <select id="reportPreset" onchange="applyReportPreset(this.value)">
        ${presetOptions.map(([value, label]) => `<option value="${value}"${value === preset ? ' selected' : ''}>${label}</option>`).join('')}
      </select></label>
      <button class="primary" onclick="applyReportRange()">Apply</button>
      <button class="action" onclick="applyReportPreset('this_month')">Reset</button>
    </div>
  </div>`;

  let salesSummaryHtml = '';
  if (canViewSalesSummary && salesSummary) {
    salesSummaryHtml = `<div class="card report-card">
      <div class="report-card-head">
        <h2>Sales summary</h2>
        <div class="report-actions">
          <button class="action" onclick="exportSalesSummaryCsv()">Export summary CSV</button>
        </div>
      </div>
      <p class="hint">Super admin only. Settled bills (paid, partial and unpaid) by IST sale date.</p>
      <div id="salesSummaryBody">${renderSalesSummary(salesSummary)}</div>
    </div>`;
  }

  const distributorSummaryHtml = `<div class="card report-card">
    <div class="report-card-head">
      <h2>Distributor sales summary</h2>
      <div class="report-actions">
        <button class="action" onclick="exportDistributorSummaryCsv()">Export CSV</button>
      </div>
    </div>
    <p class="hint">Online is the combined UPI and Razorpay amount; UPI shows direct UPI only.</p>
    ${renderDistributorSummary(distributorSummary)}
  </div>`;

  let locationsHtml = '';
  let dailyHtml = '';
  if (salesSummary) {
    locationsHtml = `<div class="card report-card">
      <div class="report-card-head">
        <h2>Zone / location breakdown</h2>
        <div class="report-actions">
          <button class="action" onclick="exportLocationsCsv()">Export CSV</button>
        </div>
      </div>
      ${renderLocationBreakdown(salesSummary.locations)}
    </div>`;
    dailyHtml = `<div class="card report-card">
      <div class="report-card-head">
        <h2>Daily sales</h2>
        <div class="report-actions">
          <button class="action" onclick="exportDailyCsv()">Export CSV</button>
        </div>
      </div>
      <p class="hint">Every date in the selected period, including quiet days.</p>
      ${renderDailySeries(salesSummary.daily)}
    </div>`;
  }

  const distributorSalesHtml = canViewDistributorSales ? `<div class="card report-card">
    <div class="report-card-head">
      <h2>Distributor sales by bill</h2>
      <div class="report-actions">
        <button class="action" onclick="exportDistributorSales()">Export CSV</button>
      </div>
    </div>
    <div id="distributorSalesTable">${renderDistributorSalesRows(distributorSales)}</div>
  </div>` : '';

  const zoneBooksHtml = canViewZoneBooks ? `<div class="card report-card">
    <div class="report-card-head"><h2>Books by zone</h2></div>
    ${zones.length ? `<div class="toolbar"><label>Zone <select id="reportZoneBookSelect" onchange="reportZoneBookChange(this.value)">
      ${zones.map(zone => `<option value="${zone.id}"${zone.id === selectedZoneId ? ' selected' : ''}>${esc(zone.name)}</option>`).join('')}
    </select></label></div>
    <div id="zoneBookReportBody">${zoneBooksError ? '<p class="hint">Could not load book details.</p>' : renderZoneBookBreakdown(initialZoneBooks)}</div>`
    : '<p class="hint">No zones available for this account.</p>'}
  </div>` : '';

  document.getElementById('content').innerHTML = `
    ${controlsHtml}
    ${salesSummaryHtml}
    ${distributorSummaryHtml}
    ${locationsHtml}
    ${dailyHtml}
    ${distributorSalesHtml}
    ${zoneBooksHtml}`;
  enhanceTableFilters();
}

function renderSalesSummary(summary) {
  if (!summary) return '<p class="hint">No sales summary available.</p>';
  const previous = summary.previous || {};
  const modes = summary.payment_modes || [];
  return `
    <div class="stats">
      <div class="stat"><div class="num">${summary.books_sold}</div><div class="lbl">Books sold</div>${reportDelta(summary.books_sold, previous.books_sold)}</div>
      <div class="stat"><div class="num">\u20B9${reportMoney(summary.upi_total)}</div><div class="lbl">UPI sum (incl. Razorpay)</div>${reportDelta(summary.upi_total, previous.upi_total, true)}</div>
      <div class="stat"><div class="num">\u20B9${reportMoney(summary.total)}</div><div class="lbl">Total sum</div>${reportDelta(summary.total, previous.total, true)}</div>
      <div class="stat"><div class="num">${summary.invoice_count}</div><div class="lbl">Bills</div>${reportDelta(summary.invoice_count, previous.invoice_count)}</div>
      <div class="stat"><div class="num">\u20B9${reportMoney(summary.average_bill)}</div><div class="lbl">Average bill</div></div>
    </div>
    <h3>Payment modes</h3>
    <div class="table-scroll report-table-scroll"><table class="sortable-table">
      <tr><th>Payment mode</th><th>Amount</th><th>Share</th></tr>
      ${modes.map(mode => `<tr><td>${esc(mode.label)}</td><td>\u20B9${reportMoney(mode.total)}</td><td>${Number(mode.percent || 0).toFixed(1)}%</td></tr>`).join('')}
      <tr class="report-total-row"><th>Total</th><th>\u20B9${reportMoney(summary.total)}</th><th>${summary.total ? '100%' : '0%'}</th></tr>
    </table></div>`;
}

function renderDistributorSummary(rows) {
  if (!rows || !rows.length) return '<p class="hint">No distributor sales found for this period.</p>';
  const totals = rows.reduce((sum, row) => {
    ['invoice_count', 'books_sold', 'online_total', 'upi_total', 'razorpay_total', 'total_sales']
      .forEach(key => { sum[key] = (sum[key] || 0) + Number(row[key] || 0); });
    return sum;
  }, {});
  return `<div class="table-scroll report-table-scroll"><table class="sortable-table">
    <tr><th>Distributor</th><th>Bills</th><th>Books sold</th><th>Online (UPI + Razorpay)</th><th>UPI</th><th>Razorpay</th><th>Total sales</th></tr>
    ${rows.map(row => `<tr>
      <td>${esc(row.distributor_name)}<span class="cart-book-barcode">${esc(row.distributor_username)}</span></td>
      <td>${row.invoice_count}</td><td>${row.books_sold}</td>
      <td>\u20B9${reportMoney(row.online_total)}</td><td>\u20B9${reportMoney(row.upi_total)}</td>
      <td>\u20B9${reportMoney(row.razorpay_total)}</td><td><strong>\u20B9${reportMoney(row.total_sales)}</strong></td>
    </tr>`).join('')}
    <tr class="report-total-row"><th>Total</th><th>${totals.invoice_count}</th><th>${totals.books_sold}</th>
      <th>\u20B9${reportMoney(totals.online_total)}</th><th>\u20B9${reportMoney(totals.upi_total)}</th>
      <th>\u20B9${reportMoney(totals.razorpay_total)}</th><th>\u20B9${reportMoney(totals.total_sales)}</th></tr>
  </table></div>`;
}

function renderLocationBreakdown(rows) {
  if (!rows || !rows.length) return '<p class="hint">No location sales in this period.</p>';
  const totals = rows.reduce((acc, row) => {
    ['invoice_count', 'books_sold', 'cash_total', 'upi_total', 'card_total',
      'razorpay_total', 'ledger_total', 'total'].forEach(key => {
      acc[key] = (acc[key] || 0) + Number(row[key] || 0);
    });
    return acc;
  }, {});
  return `<div class="table-scroll report-table-scroll"><table class="sortable-table">
    <tr><th>Location</th><th>Bills</th><th>Books sold</th><th>Cash</th><th>UPI</th><th>Card</th><th>Razorpay</th><th>Credit</th><th>Total</th></tr>
    ${rows.map(row => `<tr>
      <td>${esc(row.location_name)}<span class="cart-book-barcode">${esc(row.location_code)}</span></td>
      <td>${row.invoice_count}</td><td>${row.books_sold}</td>
      <td>\u20B9${reportMoney(row.cash_total)}</td><td>\u20B9${reportMoney(row.upi_total)}</td>
      <td>\u20B9${reportMoney(row.card_total)}</td><td>\u20B9${reportMoney(row.razorpay_total)}</td>
      <td>\u20B9${reportMoney(row.ledger_total)}</td><td><strong>\u20B9${reportMoney(row.total)}</strong></td>
    </tr>`).join('')}
    <tr class="report-total-row"><th>Total</th><th>${totals.invoice_count}</th><th>${totals.books_sold}</th>
      <th>\u20B9${reportMoney(totals.cash_total)}</th><th>\u20B9${reportMoney(totals.upi_total)}</th>
      <th>\u20B9${reportMoney(totals.card_total)}</th><th>\u20B9${reportMoney(totals.razorpay_total)}</th>
      <th>\u20B9${reportMoney(totals.ledger_total)}</th><th>\u20B9${reportMoney(totals.total)}</th></tr>
  </table></div>`;
}

function renderDailySeries(rows) {
  if (!rows || !rows.length) return '<p class="hint">No days in this period.</p>';
  const totals = rows.reduce((acc, row) => {
    acc.invoice_count += Number(row.invoice_count || 0);
    acc.books_sold += Number(row.books_sold || 0);
    acc.total += Number(row.total || 0);
    return acc;
  }, { invoice_count: 0, books_sold: 0, total: 0 });
  return `<div class="table-scroll report-table-scroll"><table class="sortable-table">
    <tr><th>Date</th><th>Bills</th><th>Books sold</th><th>Total</th></tr>
    ${rows.map(row => `<tr>
      <td>${formatReportDate(row.date)}</td><td>${row.invoice_count}</td>
      <td>${row.books_sold}</td><td>\u20B9${reportMoney(row.total)}</td>
    </tr>`).join('')}
    <tr class="report-total-row"><th>Total</th><th>${totals.invoice_count}</th><th>${totals.books_sold}</th><th>\u20B9${reportMoney(totals.total)}</th></tr>
  </table></div>`;
}

function applyReportPreset(preset) {
  if (preset === 'custom') return;
  const range = reportPresetRange(preset);
  state.reportPreset = preset;
  state.reportFrom = range.from;
  state.reportTo = range.to;
  reports();
}

function applyReportRange() {
  const from = document.getElementById('reportFrom').value;
  const to = document.getElementById('reportTo').value;
  if (!from || !to) { toast('Choose both From and To dates', 'error'); return; }
  if (from > to) { toast('From date must not be after To date', 'error'); return; }
  state.reportPreset = 'custom';
  state.reportFrom = from;
  state.reportTo = to;
  reports();
}

function printReports() {
  window.print();
}

function reportCsvHeader(lines, title, headers) {
  lines.push(csvCell(title));
  lines.push(headers.map(csvCell).join(','));
}

function exportSalesSummaryCsv() {
  const summary = state.salesSummary;
  if (!summary) { toast('No sales summary to export', 'error'); return; }
  const lines = [];
  lines.push(csvCell('Sales summary'));
  lines.push([csvCell('From'), csvCell(summary.from)].join(','));
  lines.push([csvCell('To'), csvCell(summary.to)].join(','));
  lines.push([csvCell('Generated'), csvCell(formatAuditTime(new Date().toISOString()))].join(','));
  lines.push('');
  reportCsvHeader(lines, 'Totals', ['Metric', 'Value']);
  [
    ['Books sold', summary.books_sold],
    ['Total', summary.total],
    ['UPI sum (incl. Razorpay)', summary.upi_total],
    ['Cash', summary.cash_total],
    ['Card', summary.card_total],
    ['Razorpay QR', summary.razorpay_total],
    ['Credit / Ledger', summary.ledger_total],
    ['Collected', summary.collected],
    ['Bills', summary.invoice_count],
    ['Average bill', summary.average_bill],
  ].forEach(([label, value]) => lines.push([csvCell(label), csvCell(value)].join(',')));
  lines.push('');
  reportCsvHeader(lines, 'Payment modes', ['Payment mode', 'Amount', 'Share %']);
  summary.payment_modes.forEach(mode =>
    lines.push([csvCell(mode.label), csvCell(mode.total), csvCell(mode.percent)].join(','))
  );
  lines.push([csvCell('Total'), csvCell(summary.total), csvCell(summary.total ? 100 : 0)].join(','));
  downloadText(`sales-summary-${summary.from}-to-${summary.to}.csv`, lines.join('\r\n'));
}

function exportDistributorSummaryCsv() {
  const rows = state.distributorSummary || [];
  if (!rows.length) { toast('No distributor sales to export', 'error'); return; }
  const { from, to } = ensureReportRange();
  downloadCsv(`distributor-summary-${from}-to-${to}.csv`, [
    ['distributor_name', 'Distributor'], ['distributor_username', 'Username'],
    ['invoice_count', 'Bills'], ['books_sold', 'Books sold'],
    ['online_total', 'Online (UPI + Razorpay)'], ['upi_total', 'UPI'],
    ['razorpay_total', 'Razorpay'], ['total_sales', 'Total sales'],
  ], rows);
}

function exportLocationsCsv() {
  const rows = state.salesSummary?.locations || [];
  if (!rows.length) { toast('No location breakdown to export', 'error'); return; }
  const { from, to } = ensureReportRange();
  downloadCsv(`location-sales-${from}-to-${to}.csv`, [
    ['location_code', 'Code'], ['location_name', 'Location'], ['invoice_count', 'Bills'],
    ['books_sold', 'Books sold'], ['cash_total', 'Cash'], ['upi_total', 'UPI'],
    ['card_total', 'Card'], ['razorpay_total', 'Razorpay'], ['ledger_total', 'Credit'],
    ['total', 'Total'],
  ], rows);
}

function exportDailyCsv() {
  const rows = state.salesSummary?.daily || [];
  if (!rows.length) { toast('No daily sales to export', 'error'); return; }
  const { from, to } = ensureReportRange();
  downloadCsv(`daily-sales-${from}-to-${to}.csv`, [
    ['date', 'Date'], ['invoice_count', 'Bills'], ['books_sold', 'Books sold'],
    ['total', 'Total'],
  ], rows);
}

function exportAllReports() {
  const summary = state.salesSummary;
  const distributorSummary = state.distributorSummary || [];
  const distributorSales = state.distributorSales || [];
  const { from, to } = ensureReportRange();
  const lines = [];
  lines.push(csvCell('ISKCON Book Inventory report'));
  lines.push([csvCell('From'), csvCell(from)].join(','));
  lines.push([csvCell('To'), csvCell(to)].join(','));
  lines.push([csvCell('Generated'), csvCell(formatAuditTime(new Date().toISOString()))].join(','));
  lines.push('');

  if (summary) {
    reportCsvHeader(lines, 'Sales summary', ['Metric', 'Value']);
    [
      ['Books sold', summary.books_sold],
      ['Total', summary.total],
      ['UPI sum (incl. Razorpay)', summary.upi_total],
      ['Cash', summary.cash_total],
      ['Card', summary.card_total],
      ['Razorpay QR', summary.razorpay_total],
      ['Credit / Ledger', summary.ledger_total],
      ['Collected', summary.collected],
      ['Bills', summary.invoice_count],
      ['Average bill', summary.average_bill],
    ].forEach(([label, value]) => lines.push([csvCell(label), csvCell(value)].join(',')));
    lines.push('');
    reportCsvHeader(lines, 'Payment modes', ['Payment mode', 'Amount', 'Share %']);
    summary.payment_modes.forEach(mode =>
      lines.push([csvCell(mode.label), csvCell(mode.total), csvCell(mode.percent)].join(','))
    );
    lines.push([csvCell('Total'), csvCell(summary.total), csvCell(summary.total ? 100 : 0)].join(','));
    lines.push('');
    reportCsvHeader(lines, 'Location breakdown', [
      'Code', 'Location', 'Bills', 'Books sold', 'Cash', 'UPI', 'Card',
      'Razorpay', 'Credit', 'Total',
    ]);
    summary.locations.forEach(row => lines.push([
      row.location_code, row.location_name, row.invoice_count, row.books_sold,
      row.cash_total, row.upi_total, row.card_total, row.razorpay_total,
      row.ledger_total, row.total,
    ].map(csvCell).join(',')));
    lines.push('');
    reportCsvHeader(lines, 'Daily sales', ['Date', 'Bills', 'Books sold', 'Total']);
    summary.daily.forEach(row => lines.push([
      row.date, row.invoice_count, row.books_sold, row.total,
    ].map(csvCell).join(',')));
    lines.push('');
  }

  reportCsvHeader(lines, 'Distributor sales summary', [
    'Distributor', 'Username', 'Bills', 'Books sold', 'Online (UPI + Razorpay)',
    'UPI', 'Razorpay', 'Total sales',
  ]);
  distributorSummary.forEach(row => lines.push([
    row.distributor_name, row.distributor_username, row.invoice_count, row.books_sold,
    row.online_total, row.upi_total, row.razorpay_total, row.total_sales,
  ].map(csvCell).join(',')));
  lines.push('');

  if (distributorSales.length) {
    reportCsvHeader(lines, 'Distributor sales', [
      'Date', 'Bill', 'Distributor', 'Username', 'Location', 'Book', 'Barcode',
      'Quantity', 'Payment mode', 'Amount',
    ]);
    distributorSales.forEach(row => lines.push([
      formatAuditTime(row.sold_at), row.invoice_number, row.distributor_name,
      row.distributor_username, row.location_name, row.book_title, row.barcode,
      row.qty, row.payment_mode, row.amount,
    ].map(csvCell).join(',')));
  }

  downloadText(`iskcon-report-${from}-to-${to}.csv`, lines.join('\r\n'));
}

function renderDistributorSalesRows(rows) {
  if (!rows.length) return '<p class="hint">No distributor sales found for this period.</p>';
  const totalQty = rows.reduce((sum, row) => sum + Number(row.qty || 0), 0);
  const totalAmount = rows.reduce((sum, row) => sum + Number(row.amount || 0), 0);
  return `<div class="table-scroll report-table-scroll"><table class="sortable-table">
    <tr><th>Date</th><th>Bill</th><th>Distributor</th><th>Location</th><th>Book</th><th>Qty</th><th>Payment mode</th><th>Amount</th></tr>
    ${rows.map(sale => `<tr>
      <td>${esc(formatAuditTime(sale.sold_at))}</td><td>${esc(sale.invoice_number)}</td>
      <td>${esc(sale.distributor_name)} (${esc(sale.distributor_username)})</td>
      <td>${esc(sale.location_name)}</td><td>${esc(sale.book_title)}</td><td>${sale.qty}</td>
      <td>${esc(sale.payment_mode.toUpperCase())}</td><td>\u20B9${reportMoney(sale.amount)}</td>
    </tr>`).join('')}
    <tr class="report-total-row"><th colspan="5">Total</th><th>${totalQty}</th><th></th><th>\u20B9${reportMoney(totalAmount)}</th></tr>
  </table></div>`;
}

function exportDistributorSales() {
  if (!state.distributorSales.length) { toast('No distributor sales to export', 'error'); return; }
  const { from, to } = ensureReportRange();
  downloadCsv(`distributor-sales-${from}-to-${to}.csv`, [
    ['sold_at', 'Date', value => formatAuditTime(value)],
    ['invoice_number', 'Bill'], ['distributor_name', 'Distributor'],
    ['distributor_username', 'Username'], ['location_name', 'Location'],
    ['book_title', 'Book'], ['barcode', 'Barcode'], ['qty', 'Quantity'],
    ['payment_mode', 'Payment mode'], ['amount', 'Amount'],
  ], state.distributorSales);
}

const AUDIT_ACTION_LABELS = {
  LOGIN: 'Signed in',
  INVOICE_CREATE: 'Sale billed',
  INVOICE_DISTRIBUTOR_ASSIGNMENT: 'Invoice distributor attribution changed',
  INVOICE_DELETE: 'Invoice deleted',
  BOOK_CREATE: 'Book added',
  BOOK_UPDATE: 'Book updated',
  BOOK_DELETE: 'Book deleted',
  USER_CREATE: 'User added',
  USER_UPDATE: 'User updated',
  USER_DELETE: 'User deleted',
  LOCATION_CREATE: 'Location added',
  LOCATION_UPDATE: 'Location updated',
  LOCATION_DELETE: 'Location deleted',
  STOCK_ADJUST: 'Stock adjusted',
  STOCK_COUNT_START: 'Stock count started',
  STOCK_COUNT_COMPLETE: 'Stock count completed',
  STOCK_COUNT_DELETE: 'Stock count deleted',
  TRANSFER_REQUEST: 'Transfer requested',
  TRANSFER_APPROVE: 'Transfer approved',
  TRANSFER_REJECT: 'Transfer rejected',
  TRANSFER_DISPATCH: 'Transfer dispatched',
  TRANSFER_RECEIVE: 'Transfer received',
  TRANSFER_DELETE: 'Transfer deleted',
  RETURN_CREATE: 'Return recorded',
  RETURN_PROCESS: 'Return processed',
  RETURN_DELETE: 'Return deleted',
  DAMAGED_WRITEOFF: 'Damaged stock written off',
  DAMAGED_DELETE: 'Damaged write-off deleted',
  PAYMENT_IN: 'Cash payment received',
  BANK_OPENING_BALANCE_SET: 'Opening bank balance updated',
  BANK_CASH_DEPOSIT: 'Cash deposited to bank',
  BANK_UPI_SETTLEMENT: 'UPI bank settlement recorded',
};

const AUDIT_ENTITY_LABELS = {
  invoices: 'Invoice', books: 'Book', book: 'Book', users: 'User', user: 'User',
  locations: 'Location', location: 'Location', stock: 'Stock', stock_counts: 'Stock count',
  transfers: 'Transfer', returns: 'Return', damaged: 'Damaged stock',
  cash_submissions: 'Payment in',
  bank_opening_balance: 'Bank opening balance',
  bank_cash_deposits: 'Cash bank deposit',
  bank_upi_settlements: 'UPI bank settlement',
};

function auditActionLabel(action) {
  return AUDIT_ACTION_LABELS[action] || String(action || '—').toLowerCase().replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());
}

function auditActionClass(action) {
  const a = String(action || '');
  if (a === 'LOGIN') return 'auth';
  if (a.startsWith('STOCK')) return 'stock';
  if (a.includes('DELETE')) return 'delete';
  if (a === 'BANK_OPENING_BALANCE_SET') return 'update';
  if (a === 'BANK_CASH_DEPOSIT' || a === 'BANK_UPI_SETTLEMENT') return 'create';
  if (a.includes('CREATE') || a.includes('REQUEST') || a.includes('RECEIVE') || a.includes('PROCESS') || a.includes('WRITEOFF') || a.includes('ADJUST') || a === 'PAYMENT_IN') return 'create';
  if (a.includes('UPDATE') || a.includes('APPROVE') || a.includes('DISPATCH') || a.includes('COMPLETE')) return 'update';
  return 'other';
}

function auditEntityLabel(entity) {
  if (!entity) return '—';
  return AUDIT_ENTITY_LABELS[entity] || String(entity).replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());
}

function formatAuditTime(value) {
  if (!value) return '';
  const raw = String(value);
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/i.test(raw) ? raw : raw.replace(' ', 'T') + 'Z';
  const d = new Date(timestamp);
  if (isNaN(d)) return raw;
  return d.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) + ' IST';
}

let auditTimer = null;
function debounceAuditSearch() {
  clearTimeout(auditTimer);
  auditTimer = setTimeout(loadAudit, 300);
}

function auditFilters() {
  return {
    q: document.getElementById('auditSearch')?.value.trim() || '',
    action: document.getElementById('auditAction')?.value || '',
    username: document.getElementById('auditUser')?.value || '',
    frm: document.getElementById('auditFrom')?.value || '',
    to: document.getElementById('auditTo')?.value || '',
  };
}

async function audit() {
  const options = await api('/api/audit/options');
  document.getElementById('content').innerHTML = `
    <div class="card">
      <h2>Audit trail</h2>
      <p class="hint">Every important change is recorded here, with who made it and when.</p>
      <div class="toolbar">
        <input id="auditSearch" placeholder="Search user, action or details" style="flex:1;min-width:200px" oninput="debounceAuditSearch()">
        <select id="auditAction" onchange="loadAudit()"><option value="">All actions</option>${options.actions.map(a => `<option value="${esc(a.action)}">${esc(auditActionLabel(a.action))} (${a.n})</option>`).join('')}</select>
        <select id="auditUser" onchange="loadAudit()"><option value="">All users</option>${options.users.map(u => `<option value="${esc(u.username)}">${esc(u.username)} (${u.n})</option>`).join('')}</select>
        <label>From <input id="auditFrom" type="date" onchange="loadAudit()"></label>
        <label>To <input id="auditTo" type="date" onchange="loadAudit()"></label>
        <button class="action" onclick="clearAuditFilters()">Clear filters</button>
      </div>
      <div id="auditMeta" class="hint"></div>
      <table class="audit-table">
        <thead><tr><th>When</th><th>User</th><th>Action</th><th>Record</th><th>Details</th></tr></thead>
        <tbody id="auditRows"></tbody>
      </table>
    </div>`;
  await loadAudit();
}

async function loadAudit() {
  const f = auditFilters();
  if (f.frm && f.to && f.frm > f.to) { toast('From date cannot be after To date', 'error'); return; }
  const params = new URLSearchParams({ limit: '500' });
  if (f.q) params.set('q', f.q);
  if (f.action) params.set('action', f.action);
  if (f.username) params.set('username', f.username);
  if (f.frm) params.set('frm', f.frm);
  if (f.to) params.set('to', f.to);
  try {
    const rows = await api('/api/audit?' + params.toString());
    state.auditRows = rows;
    const body = document.getElementById('auditRows');
    if (!body) return;
    body.innerHTML = rows.map(a => `<tr class="clickable-row" onclick="rowOpen(event, 'auditDetail', ${a.id})">
      <td class="audit-when">${esc(formatAuditTime(a.created_at))}</td>
      <td>${esc(a.username || '—')}</td>
      <td><span class="audit-tag ${auditActionClass(a.action)}">${esc(auditActionLabel(a.action))}</span></td>
      <td>${esc(auditEntityLabel(a.entity))}${a.entity_id ? ' #' + a.entity_id : ''}</td>
      <td class="audit-details" title="${esc(a.details || '')}">${esc(a.details || '—')}</td>
    </tr>`).join('') || '<tr><td colspan="5" class="hint">No audit entries match these filters.</td></tr>';
    const meta = document.getElementById('auditMeta');
    if (meta) meta.textContent = `${rows.length} ${rows.length === 1 ? 'entry' : 'entries'} shown` +
      (rows.length >= 500 ? ' — showing the most recent 500, narrow the filters to see older entries' : '');
    enhanceTableFilters();
  } catch (e) { toast(e.message, 'error'); }
}

function auditDetail(auditId) {
  const a = (state.auditRows || []).find(x => x.id === auditId);
  if (!a) return;
  openModal(`<h3>${esc(auditActionLabel(a.action))}</h3>
    <div class="table-scroll"><table>
      <tr><th>When</th><td>${esc(formatAuditTime(a.created_at))}</td></tr>
      <tr><th>User</th><td>${esc(a.username || '—')}</td></tr>
      <tr><th>Action</th><td>${esc(auditActionLabel(a.action))}</td></tr>
      <tr><th>Record</th><td>${esc(auditEntityLabel(a.entity))}${a.entity_id ? ' #' + a.entity_id : ''}</td></tr>
      <tr><th>Details</th><td>${esc(a.details || '—')}</td></tr>
      <tr><th>IP</th><td>${esc(a.ip || '—')}</td></tr>
    </table></div>
    <div class="toolbar" style="margin-top:14px"><button class="action" onclick="closeModal()">Close</button></div>`);
}

function clearAuditFilters() {
  ['auditSearch', 'auditAction', 'auditUser', 'auditFrom', 'auditTo'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  loadAudit();
}

const ROLE_LABELS = { super_admin: 'Super Admin', zone_admin: 'Zone Admin', distributor: 'Distributor', temple: 'Temple / Store' };

async function users() {
  const rows = await api('/api/users');
  state.users = rows;
  const canEdit = state.user.role === 'super_admin';
  const canCreate = hasAnyRole('super_admin', 'zone_admin');
  const canManageUsers = hasAnyRole('super_admin', 'zone_admin');
  document.getElementById('content').innerHTML = `
    <div class="card">
      <div class="toolbar">${canCreate ? '<button class="primary" onclick="userForm()">+ New user</button>' : ''}</div>
      <table>
        <tr><th>Username</th><th>Name</th><th>Role</th><th>Zone</th><th>Active</th>${canManageUsers ? '<th>Actions</th>' : ''}</tr>
        ${rows.map(u => `<tr class="clickable-row" onclick="rowOpen(event, 'userRowOpen', ${u.id})">
          <td>${esc(u.username)}</td><td>${esc(u.name)}</td><td>${esc(ROLE_LABELS[u.role] || u.role)}</td>
          <td>${esc(u.zone_name || (u.role === 'distributor' ? 'Godown-only' : ''))}</td><td>${u.is_active ? 'Yes' : 'No'}</td>
          ${canManageUsers ? `<td>${canEdit || (u.role === 'distributor' && u.zone_id === state.user.zone_id) ? `
            <button class="action" onclick="event.stopPropagation(); userForm(${u.id})">Edit</button>
            <button class="action" onclick="event.stopPropagation(); userToggle(${u.id})">${u.is_active ? 'Disable' : 'Enable'}</button>
            <button class="danger" onclick="event.stopPropagation(); userDelete(${u.id})">Delete</button>
          ` : ''}</td>` : ''}
        </tr>`).join('') || `<tr><td colspan="${canManageUsers ? 6 : 5}" class="hint">No users found.</td></tr>`}
      </table>
    </div>`;
}

async function userForm(userId = null) {
  const zoneAdmin = hasRole('zone_admin');
  const u = userId ? (state.users || []).find(x => x.id === userId) : null;
  if (zoneAdmin && userId && (!u || u.role !== 'distributor' || u.zone_id !== state.user.zone_id)) {
    toast('Zone admins can only manage distributors in their own zone', 'error');
    return;
  }
  const zones = zoneAdmin
    ? [{ id: state.user.zone_id, name: state.user.zone_name }]
    : (await api('/api/locations')).filter(l => l.type === 'zone');
  const r = u?.role || (zoneAdmin ? 'distributor' : 'temple');
  openModal(`<h3>${u ? 'Edit user — ' + esc(u.username) : 'New user'}</h3>
    <div class="form-grid">
      <div class="form-row"><label>Username *</label><input id="uUser" value="${esc(u?.username || '')}" autocomplete="off"></div>
      <div class="form-row"><label>Password ${u ? '(leave blank to keep)' : '*'}</label><input id="uPass" type="password" autocomplete="new-password" placeholder="${u ? 'Set a new password' : ''}"></div>
      <div class="form-row"><label>Name *</label><input id="uName" value="${esc(u?.name || '')}"></div>
      ${zoneAdmin ? '<div class="form-row"><label>Role</label><input value="Distributor" readonly></div>' : `<div class="form-row"><label>Role</label>
        <select id="uRole">
          <option value="super_admin" ${r === 'super_admin' ? 'selected' : ''}>Super Admin</option>
          <option value="zone_admin" ${r === 'zone_admin' ? 'selected' : ''}>Zone Admin</option>
          <option value="distributor" ${r === 'distributor' ? 'selected' : ''}>Distributor</option>
          <option value="temple" ${r === 'temple' ? 'selected' : ''}>Temple / Store</option>
        </select>
      </div>`}
      ${zoneAdmin
        ? `<div class="form-row"><label>Zone</label><input value="${esc(state.user.zone_name || '')}" readonly></div>`
        : `<div class="form-row"><label>Zone (optional for distributors)</label>
          <select id="uZone"><option value="">— none —</option>${zones.map(z => `<option value="${z.id}" ${String(u?.zone_id) === String(z.id) ? 'selected' : ''}>${esc(z.name)}</option>`).join('')}</select>
        </div>`}
      <div class="form-row"><label>Active</label>
        <select id="uActive"><option value="1" ${u?.is_active !== 0 ? 'selected' : ''}>Yes</option><option value="0" ${u?.is_active === 0 ? 'selected' : ''}>No</option></select>
      </div>
    </div>
    <button class="primary" onclick="userSave(${u ? u.id : 'null'})">${u ? 'Save changes' : 'Create user'}</button>`);
}

function userRowOpen(userId) {
  const u = (state.users || []).find(x => x.id === userId);
  if (state.user.role === 'super_admin' ||
      (state.user.role === 'zone_admin' && u?.role === 'distributor' && u.zone_id === state.user.zone_id)) {
    userForm(userId);
  } else {
    userDetail(userId);
  }
}

function userDetail(userId) {
  const u = (state.users || []).find(x => x.id === userId);
  if (!u) return;
  openModal(`<h3>${esc(u.username)}</h3>
    <div class="table-scroll"><table>
      <tr><th>Name</th><td>${esc(u.name)}</td></tr>
      <tr><th>Role</th><td>${esc(ROLE_LABELS[u.role] || u.role)}</td></tr>
      <tr><th>Zone</th><td>${esc(u.zone_name || '—')}</td></tr>
      <tr><th>Active</th><td>${u.is_active ? 'Yes' : 'No'}</td></tr>
    </table></div>
    <div class="toolbar" style="margin-top:14px"><button class="action" onclick="closeModal()">Close</button></div>`);
}

async function userSave(userId) {
  const zoneAdmin = hasRole('zone_admin');
  const role = zoneAdmin ? 'distributor' : document.getElementById('uRole').value;
  const password = document.getElementById('uPass').value;
  const username = document.getElementById('uUser').value.trim();
  if (!username) { toast('Username is required', 'error'); return; }
  if (/\s/.test(username)) { toast('Username cannot contain spaces', 'error'); return; }
  const body = {
    username,
    name: document.getElementById('uName').value.trim(),
    is_active: Number(document.getElementById('uActive').value),
  };
  if (!zoneAdmin || !userId) {
    body.role = role;
    body.zone_id = zoneAdmin ? state.user.zone_id :
      (role === 'super_admin' ? null : (Number(document.getElementById('uZone').value) || null));
  }
  if (password) body.password = password;
  if (!body.name) { toast('Name is required', 'error'); return; }
  try {
    if (userId) {
      await api('/api/users/' + userId, { method: 'PATCH', body });
    } else {
      if (!password) { toast('Password is required', 'error'); return; }
      await api('/api/users', { method: 'POST', body: { ...body, password } });
    }
    closeModal(); toast(userId ? 'User updated' : 'User created', 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function userToggle(userId) {
  const u = (state.users || []).find(x => x.id === userId);
  if (!u) return;
  try {
    await api('/api/users/' + userId, { method: 'PATCH', body: { is_active: u.is_active ? 0 : 1 } });
    toast(u.is_active ? 'User disabled' : 'User enabled', 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function userDelete(userId) {
  const u = (state.users || []).find(x => x.id === userId);
  if (!confirm(`Permanently delete user "${u ? u.username : userId}" and their audit history? Other activity such as bills, transfers, or stock movements will still prevent deletion.`)) return;
  try {
    await api('/api/users/' + userId, { method: 'DELETE' });
    toast('User deleted', 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function locations() {
  const rows = await api('/api/locations');
  state.locations = rows;
  document.getElementById('content').innerHTML = `
    <div class="card">
      <div class="toolbar"><button class="primary" onclick="locationForm()">+ New location</button></div>
      <table>
        <tr><th>Code</th><th>Name</th><th>Type</th><th>Parent</th><th>Actions</th></tr>
        ${rows.map(l => `<tr class="clickable-row" onclick="rowOpen(event, 'locationForm', ${l.id})"><td>${esc(l.code)}</td><td>${esc(l.name)}</td><td>${esc(l.type)}</td><td>${esc(l.parent_name || '')}</td><td><button class="action" onclick="locationForm(${l.id})">Edit</button><button class="danger" onclick="locationDelete(${l.id})">Delete</button></td></tr>`).join('')}
      </table>
    </div>`;
}

function locationDescendants(rows, locationId) {
  const ids = new Set([locationId]);
  let changed = true;
  while (changed) {
    changed = false;
    rows.forEach(l => {
      if (l.parent_id != null && ids.has(l.parent_id) && !ids.has(l.id)) {
        ids.add(l.id);
        changed = true;
      }
    });
  }
  return ids;
}

async function locationDelete(locationId) {
  if (!confirm(`Delete location #${locationId}?`)) return;
  try {
    await api('/api/locations/' + locationId, { method: 'DELETE' });
    toast('Location deleted', 'success'); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function locationForm(locationId = null) {
  const rows = state.locations || await api('/api/locations');
  const l = locationId ? rows.find(x => x.id === locationId) : null;
  const excluded = l ? locationDescendants(rows, l.id) : new Set();
  const parents = rows.filter(x => !excluded.has(x.id));
  const type = l?.type || 'warehouse';
  const qrStatus = l?.type === 'zone'
    ? await api(`/api/locations/${l.id}/upi-qr/status`)
    : null;
  const qrStatusText = qrStatus?.has_custom_qr
    ? 'This zone has a custom QR uploaded.'
    : qrStatus?.has_zone_default_qr
      ? 'This zone uses its supplied QR image. Uploading a custom QR will override it.'
      : 'No zone QR is set; the general default QR is used.';
  openModal(`<h3>${l ? 'Edit location — ' + esc(l.name) : 'New location'}</h3>
    <div class="form-grid">
      <div class="form-row"><label>Code *</label><input id="lCode" placeholder="e.g. Z3" value="${esc(l?.code || '')}"></div>
      <div class="form-row"><label>Name *</label><input id="lName" value="${esc(l?.name || '')}"></div>
      <div class="form-row"><label>Type</label>
        <select id="lType"><option value="warehouse" ${type === 'warehouse' ? 'selected' : ''}>Warehouse</option><option value="zone" ${type === 'zone' ? 'selected' : ''}>Zone</option><option value="store" ${type === 'store' ? 'selected' : ''}>Temple / Store</option></select>
      </div>
      <div class="form-row"><label>Parent (for Zone/Store)</label>
        <select id="lParent"><option value="">— none —</option>${parents.map(p => `<option value="${p.id}" ${String(l?.parent_id) === String(p.id) ? 'selected' : ''}>${esc(p.name)} (${esc(p.type)})</option>`).join('')}</select>
      </div>
    </div>
    ${l?.type === 'zone' ? `<hr>
      <h4>UPI Direct QR</h4>
      <p class="hint">${qrStatusText} Upload a JPEG, PNG, or WebP image up to 5 MB.</p>
      <img class="zone-qr-preview" src="/api/locations/${l.id}/upi-qr?v=${Date.now()}" alt="UPI QR preview for ${esc(l.name)}">
      <div class="form-row"><input id="zoneQrFile" type="file" accept="image/jpeg,image/png,image/webp"></div>
      <button class="primary" onclick="locationUploadQr(${l.id})">Upload zone QR</button>
      <button class="action" onclick="locationRemoveQr(${l.id})"${qrStatus.has_custom_qr ? '' : ' disabled'}>Remove custom override</button>
    ` : ''}
    <button class="primary" onclick="locationSave(${l ? l.id : 'null'})">${l ? 'Save changes' : 'Create'}</button>`);
}

async function locationUploadQr(locationId) {
  const file = document.getElementById('zoneQrFile')?.files[0];
  if (!file) { toast('Choose a QR image to upload', 'error'); return; }
  try {
    const headers = { 'Content-Type': file.type };
    if (state.token) headers.Authorization = 'Bearer ' + state.token;
    const response = await fetch(`/api/locations/${locationId}/upi-qr`, {
      method: 'PUT',
      headers,
      body: file,
    });
    const data = await response.json().catch(() => ({}));
    if (response.status === 401) { logout(); throw new Error('Session expired'); }
    if (!response.ok) throw new Error(data.detail || response.statusText);
    toast('Zone UPI QR updated', 'success');
    closeModal();
    refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function locationRemoveQr(locationId) {
  if (!confirm("Remove the custom QR and restore this zone's configured QR?")) return;
  try {
    await api(`/api/locations/${locationId}/upi-qr`, { method: 'DELETE' });
    toast('Zone default UPI QR restored', 'success');
    closeModal();
    refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

async function locationSave(locationId) {
  const body = {
    code: document.getElementById('lCode').value.trim(),
    name: document.getElementById('lName').value.trim(),
    type: document.getElementById('lType').value,
    parent_id: Number(document.getElementById('lParent').value) || null,
  };
  if (!body.code) { toast('Location code is required', 'error'); return; }
  if (!body.name) { toast('Location name is required', 'error'); return; }
  try {
    if (locationId) {
      await api('/api/locations/' + locationId, { method: 'PATCH', body });
      toast('Location updated', 'success');
    } else {
      await api('/api/locations', { method: 'POST', body });
      toast('Location created', 'success');
    }
    closeModal(); refreshCurrent();
  } catch (e) { toast(e.message, 'error'); }
}

document.getElementById('loginBtn').addEventListener('click', login);
document.getElementById('loginPass').addEventListener('keydown', e => { if (e.key === 'Enter') login(); });
document.getElementById('loginUser').addEventListener('keydown', e => { if (e.key === 'Enter') document.getElementById('loginPass').focus(); });
document.getElementById('logoutBtn').addEventListener('click', logout);

(async function init() {
  if (!state.token) { return; }
  try {
    const res = await api('/api/auth/me', { public: true });
    state.user = res.user;
    await showApp();
  } catch (e) { logout(); }
})();

// Temporary opt-in layout readout: open the app with ?diag=1 to see the real
// viewport measurements and any element that spills past the window.
if (new URLSearchParams(location.search).has('diag')) {
  const box = document.createElement('div');
  box.id = 'diagBox';
  box.style.cssText = 'position:fixed;left:8px;bottom:8px;z-index:9999;max-width:calc(100vw - 16px);' +
    'background:#1b1208;color:#ffe9c7;font:12px/1.55 Consolas,monospace;padding:10px 12px;' +
    'border-radius:8px;white-space:pre-wrap;box-shadow:0 8px 24px rgba(0,0,0,.45)';
  const update = () => {
    const de = document.documentElement;
    const vv = window.visualViewport;
    const spill = [...document.querySelectorAll('#appView *')]
      .map(el => ({ el, r: el.getBoundingClientRect() }))
      .filter(x => x.r.width > 0 && x.r.right > de.clientWidth + 1)
      .sort((a, b) => b.r.right - a.r.right)
      .slice(0, 3)
      .map(x => `${x.el.tagName.toLowerCase()}.${String(x.el.className).split(' ')[0]} @${Math.round(x.r.right)}`);
    box.textContent = [
      `innerWidth ${window.innerWidth}  clientWidth ${de.clientWidth}`,
      `scrollWidth ${de.scrollWidth}  overflow ${de.scrollWidth - de.clientWidth}px`,
      `devicePixelRatio ${window.devicePixelRatio}`,
      `screen ${window.screen.width}x${window.screen.height}`,
      `visualViewport ${vv ? `${Math.round(vv.width)}px scale ${vv.scale}` : 'n/a'}`,
      `window outer ${window.outerWidth}x${window.outerHeight}`,
      spill.length ? `spill: ${spill.join('  ')}` : 'spill: none',
    ].join('\n');
  };
  update();
  setInterval(update, 800);
  window.addEventListener('resize', update);
  document.body.appendChild(box);
}
