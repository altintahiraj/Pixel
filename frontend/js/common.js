/* common.js - shared look-and-feel helpers for all Pixel screens. */
(function () {
  const STATUS = {
    'Ready':              { cls: 'bg-emerald-600 text-white', dot: 'bg-emerald-500' },
    'Independent':        { cls: 'bg-emerald-600 text-white', dot: 'bg-emerald-500' },
    'Ready with Support': { cls: 'bg-amber-500 text-white',   dot: 'bg-amber-500' },
    'Partially Ready':    { cls: 'bg-amber-500 text-white',   dot: 'bg-amber-500' },
    'Supported':          { cls: 'bg-amber-500 text-white',   dot: 'bg-amber-500' },
    'Shadowing':          { cls: 'bg-amber-500 text-white',   dot: 'bg-amber-500' },
    'Blocked':            { cls: 'bg-red-600 text-white',     dot: 'bg-red-600' },
    "Can't judge yet":    { cls: 'bg-slate-400 text-white',   dot: 'bg-slate-400' },
  };
  // MISSING / STALE / CONFLICT are calm; BLOCKED / UNANSWERED are urgent.
  const FLAG = {
    BLOCKED:    { cls: 'bg-red-600 text-white border-red-600', urgent: true, order: 0 },
    UNANSWERED: { cls: 'bg-red-50 text-red-700 border-red-300', urgent: true, order: 1 },
    CONFLICT:   { cls: 'bg-amber-50 text-amber-800 border-amber-300', urgent: false, order: 2 },
    STALE:      { cls: 'bg-orange-50 text-orange-800 border-orange-200', urgent: false, order: 3 },
    MISSING:    { cls: 'bg-slate-100 text-slate-600 border-slate-200', urgent: false, order: 4 },
  };
  const CHECK = {
    done:    { label: 'Done',    cls: 'text-emerald-700 bg-emerald-50 border-emerald-200', mark: '✓' },
    missing: { label: 'Missing', cls: 'text-slate-600 bg-slate-100 border-slate-200',     mark: '–' },
    blocked: { label: 'Blocked', cls: 'text-red-700 bg-red-50 border-red-200',             mark: '✕' },
    unknown: { label: 'Unknown', cls: 'text-slate-500 bg-white border-slate-200 border-dashed', mark: '?' },
  };

  const Ui = {
    STATUS, FLAG, CHECK,
    LEVELS: ['Shadowing', 'Supported', 'Partially Ready', 'Ready with Support', 'Ready'],
    statusClass: (s) => (STATUS[s] || STATUS["Can't judge yet"]).cls,
    statusDot: (s) => (STATUS[s] || STATUS["Can't judge yet"]).dot,
    flagClass: (t) => (FLAG[t] || FLAG.MISSING).cls,
    isUrgent: (t) => !!(FLAG[t] && FLAG[t].urgent),
    flagOrder: (t) => (FLAG[t] ? FLAG[t].order : 9),
    checkClass: (s) => (CHECK[s] || CHECK.unknown).cls,
    checkMark: (s) => (CHECK[s] || CHECK.unknown).mark,
    checkLabel: (s) => (CHECK[s] || CHECK.unknown).label,
    confidenceClass: (c) => ({ high: 'text-emerald-700', medium: 'text-amber-700', low: 'text-slate-500' }[c] || 'text-slate-500'),
    fmtDate: (d) => {
      if (!d) return '';
      const dt = new Date(d + 'T00:00:00');
      return dt.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
    },
    // Unique flags by type with reasons joined, sorted urgent first (used for compact chips).
    groupFlags: (flags) => {
      const map = {};
      (flags || []).forEach((f) => {
        map[f.type] = map[f.type] || { type: f.type, reasons: [], source_ids: [] };
        map[f.type].reasons.push(f.reason);
        map[f.type].source_ids.push(...(f.source_ids || []));
      });
      return Object.values(map).sort((a, b) => Ui.flagOrder(a.type) - Ui.flagOrder(b.type));
    },
    severity: (row) => {
      const types = (row.flags || []).map((f) => f.type);
      if (types.includes('BLOCKED')) return 0;
      if (types.includes('UNANSWERED')) return 1;
      if (types.includes('CONFLICT')) return 2;
      if (types.includes('STALE')) return 3;
      if (row.evidence_status === "Can't judge yet") return 4;
      return 5;
    },
    param: (name) => new URLSearchParams(location.search).get(name),
    escape: (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])),
    // Wrap every quote found in text with <mark>. Text is escaped first (safe for x-html).
    highlight: (text, quotes, activeQuote) => {
      let html = Ui.escape(text);
      const uniq = [...new Set((quotes || []).filter(Boolean))].sort((a, b) => b.length - a.length);
      uniq.forEach((q) => {
        const eq = Ui.escape(q);
        const idx = html.indexOf(eq);
        if (idx === -1) return;
        const cls = q === activeQuote ? 'receipt-mark receipt-active' : 'receipt-mark';
        html = html.slice(0, idx) + `<mark class="${cls}">${eq}</mark>` + html.slice(idx + eq.length);
      });
      return html;
    },
  };
  window.Ui = Ui;
})();
