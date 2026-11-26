/* case.js - Person page: pace against the target date, why, milestones with receipts,
 * target adjustment (by the user, with a reason), evidence, suggested follow-ups and history. */
const ROLES = ['Access Support', 'Technical Lead', 'Technical Manager', 'KT Owner', 'Line Manager',
  'Project Manager', 'PMO Coordinator', 'HR', 'Employee'];
const DEMO_EMAIL = 'Orion Portal access approved. Leo logged in successfully today. Helix still pending, ticket HX-221.';
const URGENT = ['BLOCKED', 'UNANSWERED'];
const EVENT_LABEL = {
  target_adjusted: 'Target date adjusted', action_approved: 'Follow-up approved', action_rejected: 'Follow-up rejected',
  facts_extracted: 'Facts extracted', flags_raised: 'Flags raised', conflict_resolved: 'Conflict resolved',
  evidence_added: 'Evidence added',
};

function caseView() {
  return {
    id: Ui.param('id'),
    meta: {},
    c: null,
    audit: [],
    localHistory: [],
    error: '',
    message: '',
    asOf: '',
    tab: 'evidence',
    busy: false,
    roles: ROLES,
    // source dialog
    src: { ev: null, quotes: [] },
    // adjust target form
    adj: { open: false, date: '', reason: '', error: '', fromSuggestion: false },
    // follow-up drafts being edited: { [action_id]: text }
    editing: {},
    edited: {},
    // add evidence form
    add: { open: false, text: '', from_role: 'Access Support', date: '', facts: null, error: '' },

    async init() {
      if (!this.id) { this.error = 'No person selected. Open someone from the People list.'; return; }
      try {
        this.meta = await PixelClient.getMeta();
        this.asOf = Ui.param('as_of') || this.meta.reference_date || Ui.todayIso();
        this.add.date = this.meta.reference_date || '';
        await this.load();
      } catch (e) {
        this.error = 'Could not load this person: ' + e.message;
      }
    },
    async load() {
      this.c = await PixelClient.getCase(this.id, this.asOf);
      document.title = `Pixel - ${this.c.record.employee}`;
      this.loadHistory();
    },
    async changeAsOf() {
      if (!this.asOf) return;
      const url = new URL(location.href);
      if (this.asOf === this.meta.reference_date) url.searchParams.delete('as_of'); else url.searchParams.set('as_of', this.asOf);
      history.replaceState(null, '', url);
      try { await this.load(); } catch (e) { this.error = e.message; }
    },
    async loadHistory() {
      try { this.audit = await PixelClient.getAudit(this.id); } catch (e) { this.audit = []; }
      this.localHistory = PixelClient.getLocalHistory(this.id);
    },
    get backLink() { return this.asOf && this.asOf !== this.meta.reference_date ? `index.html?as_of=${this.asOf}` : 'index.html'; },

    // ---------- top line ----------
    get paceKey() { return Ui.paceKey(this.c); },
    get topLine() {
      const c = this.c;
      const proj = Ui.fmtDate(c.projected_ready_date);
      const target = Ui.fmtDate(c.target_date);
      const tail = proj ? ` Projected ready ${proj}, target ${target}.` : (target ? ` Target ${target}.` : '');
      const days = c.pace_days ? Ui.plural(c.pace_days, 'working day') : '';
      switch (this.paceKey) {
        case 'clearly':
        case 'slightly': return (days ? `Behind by ${days}.` : 'Behind.') + tail;
        case 'ahead': return (days ? `Ahead by ${days}.` : 'Ahead.') + tail;
        case 'on_track': return 'On track.' + tail;
        default: {
          const first = (c.why || [])[0];
          const reason = first ? this.whyText(first).replace(/\.$/, '') : 'there is not enough evidence';
          return `Can't tell yet: ${reason.charAt(0).toLowerCase()}${reason.slice(1)}.${target ? ` Target ${target}.` : ''}`;
        }
      }
    },
    get pct() { const p = this.c.progress; return p && p.total ? Math.round((100 * p.reached) / p.total) : 0; },
    get targetSourceText() {
      return {
        default: `default plan (start date + 40 working days); no expected readiness date is recorded`,
        evidence: 'recorded in the evidence', adjusted: 'adjusted by you',
      }[this.c.target_source] || (this.c.target_source || '');
    },
    get usesPlaceholder() { return (this.c.placeholder_fields || []).length > 0; },

    // ---------- why ----------
    whyText(w) { return typeof w === 'string' ? w : (w.text || w.reason || ''); },
    whyIds(w) { return this.uniqIds(w && w.source_ids); },
    uniqIds(ids) { return [...new Set((ids || []).filter(Boolean))]; },
    whyFlag(w) { return w && (w.flag_type || w.type); },
    isUrgent(t) { return URGENT.includes(t); },

    // ---------- sources (receipts) ----------
    ev(id) { return (this.c.evidence || []).find((e) => e.evidence_id === id); },
    evLabel(id) {
      const e = this.ev(id);
      return e ? `${this.typeLabel(e.type)} from ${e.from_role}, ${Ui.fmtDate(e.date)}` : id;
    },
    typeLabel(t) { return ({ email: 'Email', tracker: 'Tracker row', tracker_note: 'Tracker note', 'tracker-note': 'Tracker note', check_in: 'Check-in', 'check-in': 'Check-in', note: 'Note', decision: 'Decision' }[t] || t || 'Source'); },
    quotesFor(evId) {
      const q = (this.c.facts || []).filter((f) => f.source_id === evId).map((f) => f.quote);
      (this.c.flags || []).forEach((f) => { if (f.quote && (f.source_ids || []).includes(evId)) q.push(f.quote); });
      return q;
    },
    // Open a source in the dialog. `quotes` = the exact quotes to highlight; default: every fact quoted from it.
    openSource(id, quotes) {
      const e = this.ev(id);
      if (!e) { this.message = `Source ${id} is not in this case.`; return; }
      const own = (quotes || []).filter((q) => q && e.text && e.text.includes(q));
      this.src = { ev: e, quotes: own.length ? own : this.quotesFor(id) };
      this.$refs.srcDialog.showModal();
    },
    srcHtml() { return this.src.ev ? Ui.highlight(this.src.ev.text, this.src.quotes) : ''; },
    evHtml(e) { return Ui.highlight(e.text, this.quotesFor(e.evidence_id)); },
    get timeline() { return [...(this.c.evidence || [])].sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0)); },

    // ---------- milestones ----------
    milestoneQuotes(m) { return (m.quotes && m.quotes.length) ? m.quotes : [m.quote]; },

    // ---------- adjust target ----------
    openAdjust(suggestion) {
      this.adj = { open: true, date: suggestion ? suggestion.date : (this.c.target_date || ''), reason: '', error: '', fromSuggestion: !!suggestion };
      this.$nextTick(() => { const el = document.getElementById('adj-date'); if (el) el.focus(); });
    },
    get adjReady() { return !!(this.adj.date && this.adj.reason.trim()); },
    async submitAdjust() {
      if (!this.adjReady) { this.adj.error = 'Enter both a new date and a reason.'; return; }
      this.busy = true;
      try {
        const res = await PixelClient.setTarget(this.id, { date: this.adj.date, reason: this.adj.reason.trim() });
        if (res.local) {
          // PLACEHOLDER: the backend has no target endpoint yet; recompute the forecast with the change kept in this browser.
          this.c = PixelClient.recompute(this.c, this.asOf);
          this.message = `Target set to ${Ui.fmtDate(this.adj.date)}. Saved in this browser only (prototype).`;
        } else {
          await this.load();
          this.message = `Target set to ${Ui.fmtDate(this.adj.date)}.`;
        }
        this.adj.open = false;
        this.localHistory = PixelClient.getLocalHistory(this.id);
      } catch (e) { this.adj.error = e.message; }
      finally { this.busy = false; }
    },

    // ---------- follow-ups ----------
    get openCount() { return (this.c.actions || []).filter((a) => a.state === 'proposed').length; },
    ownerText(a) { return a.owner_name ? `${a.owner_name} (${a.owner_role})` : a.owner_role; },
    startEdit(a) { this.editing[a.action_id] = this.edited[a.action_id] ?? a.draft_text ?? ''; },
    cancelEdit(a) { delete this.editing[a.action_id]; },
    saveEdit(a) { this.edited[a.action_id] = this.editing[a.action_id]; delete this.editing[a.action_id]; },
    draftOf(a) { return this.edited[a.action_id] ?? a.draft_text; },
    async decide(a, decision) {
      this.busy = true;
      try {
        const body = { decision };
        const text = this.edited[a.action_id];
        if (text !== undefined && text !== a.draft_text) body.edited_text = text;
        await PixelClient.decideAction(a.action_id, body, this.id);
        a.state = decision === 'approve' ? 'approved' : 'rejected';
        if (body.edited_text) a.draft_text = body.edited_text;
        a.decided_locally = true;
        delete this.edited[a.action_id];
        this.message = decision === 'approve'
          ? `Follow-up approved: "${a.action}". It is ready for you to send; nothing is sent automatically.`
          : `Follow-up rejected: "${a.action}".`;
        this.loadHistory();
      } catch (e) { this.message = 'Could not save the decision: ' + e.message; }
      finally { this.busy = false; }
    },

    // ---------- history ----------
    get history() {
      const rows = [...this.localHistory, ...(this.audit || [])];
      return rows.sort((x, y) => (x.at < y.at ? 1 : x.at > y.at ? -1 : 0));
    },
    eventLabel(e) { return EVENT_LABEL[e] || String(e || '').replace(/_/g, ' '); },

    // ---------- add evidence ----------
    fillDemo() { Object.assign(this.add, { text: DEMO_EMAIL, from_role: 'Access Support', date: '2026-10-15', facts: null, error: '' }); },
    async preview() {
      const a = this.add;
      a.error = '';
      if (a.text.trim().length < 10) { a.error = 'Paste the email or note first.'; return; }
      if (/password|passwd|token:/i.test(a.text)) { a.error = 'This looks like it contains credentials. Remove them before saving.'; return; }
      this.busy = true;
      try {
        const res = await PixelClient.previewEvidence(this.id, { text: a.text, from_role: a.from_role, date: a.date });
        a.facts = res.facts || [];
      } catch (e) { a.error = e.message; }
      finally { this.busy = false; }
    },
    async saveEvidence() {
      const a = this.add;
      this.busy = true;
      try {
        const res = await PixelClient.saveEvidence(this.id, { text: a.text, from_role: a.from_role, date: a.date, facts: a.facts || undefined });
        this.c = PixelClient.recompute(res.case || res, this.asOf);
        Object.assign(this.add, { open: false, text: '', facts: null, error: '' });
        this.message = 'Evidence saved. Pace, milestones and follow-ups were recalculated.';
        this.loadHistory();
      } catch (e) { a.error = e.message; }
      finally { this.busy = false; }
    },
  };
}
