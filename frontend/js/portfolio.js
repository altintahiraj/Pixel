/* portfolio.js - People list: progress against the expected readiness date. */

// Default order, most in need of attention first:
//   1. clearly behind (most working days behind first)  - the person will miss the target unless someone acts
//   2. slightly behind (most days first)                 - may still recover, worth a look
//   3. can't tell                                        - the risk is unknown; the evidence must be completed
//   4. on track
//   5. ahead (least ahead first)
// Ties are broken by name.
const PACE_RANK = { clearly: 0, slightly: 1, cant_tell: 2, on_track: 3, ahead: 4 };
function defaultOrder(a, b) {
  const ka = Ui.paceKey(a); const kb = Ui.paceKey(b);
  if (PACE_RANK[ka] !== PACE_RANK[kb]) return PACE_RANK[ka] - PACE_RANK[kb];
  const da = a.pace_days || 0; const db = b.pace_days || 0;
  if (da !== db) return ka === 'ahead' ? da - db : db - da;
  return String(a.employee).localeCompare(String(b.employee));
}

const NONE = '__none__';

function portfolio() {
  return {
    meta: {},
    cases: [],
    loading: true,
    error: '',
    asOf: '',
    q: '',
    project: '',
    manager: '',
    pace: '',
    sortKey: 'pace',
    sortDir: 1,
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
        this.asOf = Ui.param('as_of') || this.meta.reference_date || Ui.todayIso();
        await this.load();
      } catch (e) {
        this.error = 'Could not load people: ' + e.message;
        this.loading = false;
      }
    },

    async load() {
      this.loading = true;
      this.error = '';
      try {
        // The default as-of (no parameter) lets the backend use the latest evidence date when it is newer.
        this.cases = await PixelClient.getCases(this.asOf !== this.meta.reference_date ? this.asOf : undefined);
      } catch (e) {
        this.error = 'Could not load people: ' + e.message;
      } finally {
        this.loading = false;
      }
    },

    // As-of date changed: keep it in the address (so links and reloads keep it) and recompute.
    async reload() {
      if (!this.asOf) return;
      const url = new URL(location.href);
      if (this.asOf === this.meta.reference_date) url.searchParams.delete('as_of'); else url.searchParams.set('as_of', this.asOf);
      history.replaceState(null, '', url);
      await this.load();
    },

    get summary() {
      const order = ['ahead', 'on_track', 'slightly', 'clearly', 'cant_tell'];
      return order.map((k) => ({ key: k, label: Ui.PACE[k].label, count: this.cases.filter((c) => Ui.paceKey(c) === k).length }));
    },
    // Offline sample data (no backend) has no forecast: those columns say "Not available".
    get noForecast() { return this.cases.length > 0 && !this.cases.some((c) => c.forecast_available); },

    options(field, emptyLabel) {
      const vals = [...new Set(this.cases.map((c) => c[field] || NONE))];
      return vals.sort((a, b) => (a === NONE) - (b === NONE) || a.localeCompare(b))
        .map((v) => ({ value: v, label: v === NONE ? emptyLabel : v }));
    },
    get projects() { return this.options('project', 'Not recorded'); },
    get managers() { return this.options('manager', 'Not recorded'); },
    get filtered() { return !!(this.q || this.project || this.manager || this.pace); },
    clearFilters() { this.q = ''; this.project = ''; this.manager = ''; this.pace = ''; },

    get visible() {
      const q = this.q.toLowerCase().trim();
      const match = (val, want) => !want || (want === NONE ? !val : val === want);
      const list = this.cases.filter((c) =>
        (!q || String(c.employee).toLowerCase().includes(q)) &&
        match(c.project, this.project) && match(c.manager, this.manager) &&
        (!this.pace || Ui.paceKey(c) === this.pace));
      return [...list].sort((a, b) => this.compare(a, b));
    },

    compare(a, b) {
      const k = this.sortKey;
      if (k === 'pace') return defaultOrder(a, b) * this.sortDir;
      let va; let vb;
      if (k === 'progress') { va = a.progress ? a.progress.reached : -1; vb = b.progress ? b.progress.reached : -1; }
      else { va = a[k] || ''; vb = b[k] || ''; }
      // Empty values (no project, no projection) always go last.
      if (va === '' && vb !== '') return 1;
      if (vb === '' && va !== '') return -1;
      if (va === vb) return defaultOrder(a, b);
      return (va > vb ? 1 : -1) * this.sortDir;
    },
    sortBy(key) {
      if (this.sortKey === key) this.sortDir *= -1;
      else { this.sortKey = key; this.sortDir = 1; }
    },
    ariaSort(key) { return this.sortKey !== key ? 'none' : (this.sortDir === 1 ? 'ascending' : 'descending'); },
    sortMark(key) { return this.sortKey !== key ? '' : (this.sortDir === 1 ? ' ↑' : ' ↓'); },

    pct(c) { return c.progress && c.progress.total ? Math.round((100 * c.progress.reached) / c.progress.total) : 0; },
    link(c) {
      const asOf = this.asOf && this.asOf !== this.meta.reference_date ? `&as_of=${this.asOf}` : '';
      return `case.html?id=${encodeURIComponent(c.case_id)}${asOf}`;
    },
    open(c) { location.href = this.link(c); },
  };
}
