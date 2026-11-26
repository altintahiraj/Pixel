/* common.js - shared helpers for all Pixel screens: dates, working days, pace labels, receipts.
 * Loaded before client.js (client.js uses the working-day helpers). */
(function () {
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const pad2 = (n) => String(n).padStart(2, '0');

  // 'YYYY-MM-DD' (or an ISO timestamp) -> Date at UTC midnight. Working in UTC avoids daylight-saving surprises.
  function parse(d) {
    const [y, m, day] = String(d).slice(0, 10).split('-').map(Number);
    return new Date(Date.UTC(y, m - 1, day));
  }
  const iso = (dt) => dt.toISOString().slice(0, 10);
  const isWorkday = (dt) => dt.getUTCDay() !== 0 && dt.getUTCDay() !== 6;

  // PACE: the display label, CSS class and colour meaning for each pace value.
  // green = ahead / on track, amber = slightly behind, red = clearly behind, grey = can't tell.
  const PACE = {
    ahead:    { label: 'Ahead',           cls: 'pace-good' },
    on_track: { label: 'On track',        cls: 'pace-good' },
    slightly: { label: 'Slightly behind', cls: 'pace-warn' },
    clearly:  { label: 'Clearly behind',  cls: 'pace-bad' },
    cant_tell:{ label: "Can't tell",      cls: 'pace-none' },
  };

  const Ui = {
    // The one date formatter: "14 Oct 2026". Empty string for missing dates.
    fmtDate(d) {
      if (!d) return '';
      const dt = parse(d);
      if (isNaN(dt)) return String(d);
      return `${pad2(dt.getUTCDate())} ${MONTHS[dt.getUTCMonth()]} ${dt.getUTCFullYear()}`;
    },
    // Timestamp for history rows: "14 Oct 2026, 09:05" (time only when present).
    fmtDateTime(ts) {
      if (!ts) return '';
      const t = String(ts);
      const time = t.length > 10 ? t.slice(11, 16) : '';
      return Ui.fmtDate(t) + (time ? ', ' + time : '');
    },
    todayIso: () => iso(new Date()),

    // Working days (Monday to Friday; public holidays are not modelled).
    addWorkdays(d, n) {
      const dt = parse(d);
      const step = n < 0 ? -1 : 1;
      let left = Math.abs(Math.round(n));
      while (left > 0) { dt.setUTCDate(dt.getUTCDate() + step); if (isWorkday(dt)) left -= 1; }
      return iso(dt);
    },
    // Working days from a to b: positive when b is after a, negative when before.
    workdaysBetween(a, b) {
      if (!a || !b || a === b) return 0;
      const sign = a < b ? 1 : -1;
      const dt = parse(a < b ? a : b);
      const end = parse(a < b ? b : a);
      let n = 0;
      while (dt < end) { dt.setUTCDate(dt.getUTCDate() + 1); if (isWorkday(dt)) n += 1; }
      return sign * n;
    },

    // Pace key used for colour and label: 'ahead' | 'on_track' | 'slightly' | 'clearly' | 'cant_tell'.
    paceKey(c) {
      if (!c || !c.pace) return 'cant_tell';
      if (c.pace === 'behind') return c.pace_severity === 'slightly' ? 'slightly' : 'clearly';
      return PACE[c.pace] ? c.pace : 'cant_tell';
    },
    paceLabel: (c) => (Ui.hasPace(c) ? PACE[Ui.paceKey(c)].label : 'Not available'),
    paceClass: (c) => (c && c.ready_validated ? 'pace-good' : PACE[Ui.paceKey(c)].cls),
    // Badge text with days, e.g. "Clearly behind 3d" (d = working days), "On track · self-reported"
    // (progress only the employee reports: capped at on track until the technical owner validates it).
    // "Not available" when the data has no forecast at all (offline sample data).
    paceText(c) {
      if (!Ui.hasPace(c)) return 'Not available';
      // Readiness validated by the technical owner: the exact level and date, e.g. "Ready with Support, 13 Oct 2026".
      if (c.ready_validated && c.validated_level) return `${c.validated_level}, ${Ui.fmtDate(c.validated_date)}`;
      const k = Ui.paceKey(c);
      const days = c && c.pace_days ? ` ${c.pace_days}d` : '';
      return PACE[k].label + (k === 'ahead' || k === 'slightly' || k === 'clearly' ? days : '')
        + (c.pace_self_reported ? ' · self-reported' : '');
    },
    hasPace: (c) => !!c && c.pace !== undefined && c.pace !== null,
    PACE_KEYS: ['clearly', 'slightly', 'cant_tell', 'on_track', 'ahead'],
    PACE,

    param: (name) => new URLSearchParams(location.search).get(name),
    escape: (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])),
    // Wrap every quote found in the text with <mark>. The text is escaped first (safe for x-html).
    highlight(text, quotes) {
      let html = Ui.escape(text);
      const uniq = [...new Set((quotes || []).filter(Boolean))].sort((a, b) => b.length - a.length);
      uniq.forEach((q) => {
        const eq = Ui.escape(q);
        const idx = html.indexOf(eq);
        if (idx === -1) return;
        html = html.slice(0, idx) + `<mark>${eq}</mark>` + html.slice(idx + eq.length);
      });
      return html;
    },
    plural: (n, one, many) => `${n} ${n === 1 ? one : (many || one + 's')}`,
  };

  window.Ui = Ui;
})();
