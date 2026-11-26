/* portfolio.js - Screen 1: all cases, tracker vs evidence. */
function portfolio() {
  return {
    meta: {},
    cases: [],
    loading: true,
    error: '',
    offline: false,
    filter: null,          // flag type
    statusFilter: null,    // evidence status (from the distribution bar)
    q: '',
    view: 'cards',
    animate: false,
    sortKey: 'severity',
    sortDir: 1,
    flagTypes: ['BLOCKED', 'UNANSWERED', 'CONFLICT', 'STALE', 'MISSING'],

    async init() {
      try { const v = localStorage.getItem('pixel-view'); if (v) this.view = v; } catch (e) { /* ignore */ }
      this.$watch('view', (v) => { try { localStorage.setItem('pixel-view', v); } catch (e) { /* ignore */ } });
      try {
        this.meta = await PixelClient.getMeta();
        this.cases = await PixelClient.getCases();
        this.offline = PixelClient.isMock();
      } catch (e) {
        this.error = 'Could not load cases: ' + e.message;
      } finally {
        this.loading = false;
        setTimeout(() => { this.animate = true; }, 250);
        this.$nextTick(() => this.mountGalaxy());
      }
    },

    mountGalaxy() {
      if (!this.cases.length || !window.Galaxy || !this.$refs.galaxy) return;
      const g = Galaxy.mount(this.$refs.galaxy, this.$refs.gtip, this.cases, (c) => this.open(c.case_id));
      const sync = () => {
        const shown = new Set(this.visible.map((c) => c.case_id));
        g.setDim((c) => !shown.has(c.case_id));
      };
      this.$watch('filter', sync); this.$watch('statusFilter', sync); this.$watch('q', sync);
    },

    count(type) { return this.cases.filter((c) => (c.flags || []).some((f) => f.type === type)).length; },
    get needAttention() { return this.cases.filter((c) => Ui.severity(c) <= 4).length; },
    get trackerOk() { return this.cases.filter((c) => Ui.TRACKER_POSITIVE.includes(c.tracker_status)); },
    get confirmed() { return this.trackerOk.filter((c) => !['Blocked', "Can't judge yet"].includes(c.evidence_status)); },
    get distribution() {
      const order = ['Blocked', "Can't judge yet", 'Shadowing', 'Supported', 'Partially Ready', 'Ready with Support', 'Ready'];
      const m = {};
      this.cases.forEach((c) => { m[c.evidence_status] = (m[c.evidence_status] || 0) + 1; });
      return Object.keys(m).sort((a, b) => order.indexOf(a) - order.indexOf(b)).map((s) => ({ status: s, count: m[s] }));
    },
    glow(s) { return s === 'Blocked' ? 'glow-red' : (s === 'Ready' ? 'glow-green' : (s === "Can't judge yet" ? '' : 'glow-amber')); },

    sortBy(key) {
      if (this.sortKey === key) this.sortDir *= -1; else { this.sortKey = key; this.sortDir = key === 'days_since_update' ? -1 : 1; }
    },

    get visible() {
      const q = this.q.toLowerCase().trim();
      const list = this.cases.filter((c) =>
        (!this.filter || (c.flags || []).some((f) => f.type === this.filter)) &&
        (!this.statusFilter || c.evidence_status === this.statusFilter) &&
        (!q || [c.employee, c.case_id, c.project, c.tracker_status, c.evidence_status].join(' ').toLowerCase().includes(q)));
      const k = this.sortKey, dir = this.sortDir;
      return [...list].sort((a, b) => {
        const va = k === 'severity' ? Ui.severity(a) : a[k];
        const vb = k === 'severity' ? Ui.severity(b) : b[k];
        if (va === vb) return (b.days_since_update || 0) - (a.days_since_update || 0);
        return (va > vb ? 1 : -1) * dir;
      });
    },

    open(id) { location.href = `case.html?id=${encodeURIComponent(id)}`; },
  };
}
