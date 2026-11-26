/* portfolio.js - People list: progress against the expected readiness date.
 *
 * The backend filters, sorts and pages (GET /api/cases with limit/offset); totals by pace and by project come
 * from its X-Totals header. Default order (sort=most_behind), most in need of attention first:
 *   1. clearly behind (most working days first)  2. slightly behind  3. can't tell  4. on track  5. ahead.
 * Scope toggle: the 10 detailed cases from the brief, or all people (including synthetic ones).
 */
const PAGE_SIZES = [25, 50, 100];
// Table column -> backend sort key
const SORT_KEYS = { employee: 'name', project: 'project', progress: 'progress', pace: 'most_behind',
  target_date: 'target', projected_ready_date: 'projected' };

function portfolio() {
  return {
    meta: {},
    rows: [],
    total: 0,
    totals: null,
    loading: true,
    error: '',
    asOf: '',
    scope: 'detailed',
    q: '',
    project: '',
    manager: '',
    pace: '',
    sortKey: 'pace',
    order: 'asc',
    offset: 0,
    limit: 25,
    pageSizes: PAGE_SIZES,
    columns: [
      { key: 'employee', label: 'Name' },
      { key: 'project', label: 'Project' },
      { key: 'progress', label: 'Progress' },
      { key: 'pace', label: 'Pace' },
      { key: 'target_date', label: 'Target', num: true },
      { key: 'projected_ready_date', label: 'Projected', num: true },
    ],

    async init() {
      try {
        this.meta = await PixelClient.getMeta();
        const p = (k) => Ui.param(k) || '';
        this.asOf = p('as_of') || this.meta.reference_date || Ui.todayIso();
        this.scope = p('scope') === 'all' ? 'all' : 'detailed';
        this.q = p('q'); this.project = p('project'); this.manager = p('manager'); this.pace = p('pace');
        this.offset = Number(p('offset')) || 0;
        await this.load();
      } catch (e) {
        this.error = 'Could not load people: ' + e.message;
        this.loading = false;
      }
    },

    params() {
      return {
        // The default as-of (no parameter) lets the backend use the latest evidence date when it is newer.
        as_of: this.asOf !== this.meta.reference_date ? this.asOf : '',
        synthetic: this.scope === 'detailed' ? 'false' : '',
        q: this.q.trim(), project: this.project, manager: this.manager, pace: this.pace,
        sort: SORT_KEYS[this.sortKey], order: this.order, limit: this.limit, offset: this.offset,
      };
    },

    async load() {
      this.loading = true;
      this.error = '';
      try {
        const page = await PixelClient.getCasePage(this.params());
        this.rows = page.rows;
        this.total = page.total;
        this.totals = page.totals;
        this.keepInAddress();
      } catch (e) {
        this.error = 'Could not load people: ' + e.message;
      } finally {
        this.loading = false;
      }
    },

    // Filters, scope and page live in the address, so reloads and the back button keep them.
    keepInAddress() {
      const url = new URL(location.href);
      const set = (k, v) => (v ? url.searchParams.set(k, v) : url.searchParams.delete(k));
      set('as_of', this.asOf !== this.meta.reference_date ? this.asOf : '');
      set('scope', this.scope === 'all' ? 'all' : '');
      set('q', this.q.trim()); set('project', this.project); set('manager', this.manager); set('pace', this.pace);
      set('offset', this.offset ? String(this.offset) : '');
      history.replaceState(null, '', url);
    },

    // Any filter change starts again at the first page.
    refetch() { this.offset = 0; return this.load(); },
    setScope(s) { if (this.scope !== s) { this.scope = s; this.project = ''; this.manager = ''; this.refetch(); } },

    get offline() { return !this.totals && this.rows.length > 0 && !this.rows.some((c) => c.forecast_available); },
    get allCount() { return this.totals ? this.totals.all : this.rows.length; },
    get summary() {
      const order = ['ahead', 'on_track', 'slightly', 'clearly', 'cant_tell'];
      const by = this.totals ? this.totals.by_pace : {};
      return order.map((k) => ({ key: k, label: Ui.PACE[k].label, count: by[k] || 0 }));
    },
    get projectTotals() { return this.totals ? this.totals.by_project : []; },

    get projects() {
      return [...(this.meta.projects || []).map((p) => ({ value: p, label: p })), { value: '-', label: 'Not recorded' }];
    },
    get managers() {
      return [...(this.meta.managers || []).map((m) => ({ value: m, label: m })), { value: '-', label: 'Not recorded' }];
    },
    get filtered() { return !!(this.q || this.project || this.manager || this.pace); },
    clearFilters() { this.q = ''; this.project = ''; this.manager = ''; this.pace = ''; this.refetch(); },
    filterProject(p) { this.project = p === null ? '-' : p; this.refetch(); },

    // ---------- paging ----------
    get from() { return this.total ? this.offset + 1 : 0; },
    get to() { return Math.min(this.offset + this.rows.length, this.total); },
    get hasPrev() { return this.offset > 0; },
    get hasNext() { return this.offset + this.limit < this.total; },
    prev() { if (this.hasPrev) { this.offset = Math.max(0, this.offset - this.limit); this.load(); } },
    next() { if (this.hasNext) { this.offset += this.limit; this.load(); } },

    // ---------- sorting (by the backend) ----------
    sortBy(key) {
      if (this.sortKey === key) this.order = this.order === 'asc' ? 'desc' : 'asc';
      else { this.sortKey = key; this.order = 'asc'; }
      this.refetch();
    },
    ariaSort(key) { return this.sortKey !== key ? 'none' : (this.order === 'asc' ? 'ascending' : 'descending'); },
    sortMark(key) { return this.sortKey !== key ? '' : (this.order === 'asc' ? ' ↑' : ' ↓'); },

    num: (n) => Number(n || 0).toLocaleString('en-GB'),
    pct(c) { return c.progress && c.progress.total ? Math.round((100 * c.progress.reached) / c.progress.total) : 0; },
    link(c) {
      const asOf = this.asOf && this.asOf !== this.meta.reference_date ? `&as_of=${this.asOf}` : '';
      return `case.html?id=${encodeURIComponent(c.case_id)}${asOf}`;
    },
    open(c) { location.href = this.link(c); },
  };
}
