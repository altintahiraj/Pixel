/* portfolio.js - Screen 1: all cases, tracker vs evidence. */
function portfolio() {
  return {
    meta: {},
    cases: [],
    loading: true,
    error: '',
    offline: false,
    filter: null,
    sortKey: 'severity',
    sortDir: 1,
    flagTypes: ['BLOCKED', 'UNANSWERED', 'CONFLICT', 'STALE', 'MISSING'],

    async init() {
      try {
        this.meta = await PixelClient.getMeta();
        this.cases = await PixelClient.getCases();
        this.offline = PixelClient.isMock();
      } catch (e) {
        this.error = 'Could not load cases: ' + e.message;
      } finally {
        this.loading = false;
      }
    },

    count(type) { return this.cases.filter((c) => (c.flags || []).some((f) => f.type === type)).length; },
    get needAttention() { return this.cases.filter((c) => Ui.severity(c) <= 4).length; },

    sortBy(key) {
      if (this.sortKey === key) this.sortDir *= -1; else { this.sortKey = key; this.sortDir = key === 'days_since_update' ? -1 : 1; }
    },

    get visible() {
      const list = this.cases.filter((c) => !this.filter || (c.flags || []).some((f) => f.type === this.filter));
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
