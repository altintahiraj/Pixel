/* case.js - Person page: pace against the target date, why, milestones with receipts, readiness and
 * technical-owner validation, target adjustment (by the user, with a reason), evidence, suggested follow-ups
 * and history. Every forecast value comes from the backend; nothing is computed here. */
const ROLES = ['Access Support', 'Technical Lead', 'Technical Manager', 'KT Owner', 'Line Manager',
  'Project Manager', 'PMO Coordinator', 'HR', 'Employee'];
const DEMO_EMAIL = 'Orion Portal access approved. Leo logged in successfully today. Helix still pending, ticket HX-221.';
const URGENT = ['BLOCKED', 'UNANSWERED'];
const EVENT_LABEL = {
  target_adjusted: 'Target date adjusted', validation_recorded: 'Technical-owner validation recorded',
  action_approved: 'Follow-up approved', action_rejected: 'Follow-up rejected', evidence_added: 'Evidence added',
  facts_extracted: 'Facts extracted', flags_raised: 'Flags raised', conflict_resolved: 'Conflict resolved',
};
const NO_TECH_OWNER = 'No Technical Lead or Technical Manager message yet. Add one as evidence first.';

function caseView() {
  return {
    id: Ui.param('id'),
    meta: {},
    c: null,
    audit: [],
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
    // technical-owner validation form
    val: { open: false, level: '', source_id: '', note: '', error: '' },
    // follow-up drafts being edited: { [action_id]: text }
    editing: {},
    edited: {},
    // add evidence form
    add: { open: false, text: '', from_role: 'Access Support', date: '', facts: null, error: '' },
    // progress brief and document upload
    brief: null,
    briefLoading: false,
    q: { text: '', busy: false, result: null, error: '' },
    up: { open: false, file: null, from_role: 'Access Support', date: '', error: '', busy: false },

    async init() {
      if (!this.id) { this.error = 'No person selected. Open someone from the People list.'; return; }
      try {
        this.meta = await PixelClient.getMeta();
        this.asOf = Ui.param('as_of') || this.meta.reference_date || Ui.todayIso();
        this.add.date = this.meta.reference_date || '';
        this.up.date = this.meta.reference_date || '';
        await this.load();
      } catch (e) {
        this.error = 'Could not load this person: ' + e.message;
      }
    },
    // Without ?as_of= the backend uses the scenario date, or the latest evidence date when newer.
    get asOfParam() { return this.asOf && this.asOf !== this.meta.reference_date ? this.asOf : undefined; },
    async load() {
      this.show(await PixelClient.getCase(this.id, this.asOfParam));
    },
    show(c) {
      this.c = c;
      document.title = `Pixel - ${c.record.employee}`;
      this.loadHistory();
      this.loadBrief();
    },
    async loadBrief() {
      this.briefLoading = true;
      try { this.brief = await PixelClient.getBrief(this.id); } catch (e) { this.brief = null; }
      this.briefLoading = false;
    },
    async askQuestion() {
      const text = this.q.text.trim();
      if (!text || this.q.busy) return;
      this.q.busy = true; this.q.error = ''; this.q.result = null;
      try { this.q.result = Object.assign({ question: text }, await PixelClient.ask(this.id, text)); }
      catch (e) { this.q.error = e.message; }
      finally { this.q.busy = false; }
    },
    get upReady() { return !!(this.up.file && this.up.from_role && this.up.date) && !this.up.busy; },
    async uploadDoc() {
      if (!this.upReady) return;
      this.up.busy = true; this.up.error = '';
      try {
        const c = await PixelClient.uploadEvidence(this.id, this.up.file, this.up.from_role, this.up.date);
        this.message = `Uploaded ${this.up.file.name}: its text was added as evidence.`;
        this.up = { open: false, file: null, from_role: this.up.from_role, date: this.up.date, error: '', busy: false };
        await this.showUpdated(c);
      } catch (e) {
        this.up.error = e.message;
      } finally {
        this.up.busy = false;
      }
    },
    // A POST returns the updated case computed for the default as-of; reload when another as-of is chosen.
    async showUpdated(c) {
      if (this.asOfParam) await this.load(); else this.show(c);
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
    },
    get backLink() { return this.asOf && this.asOf !== this.meta.reference_date ? `index.html?as_of=${this.asOf}` : 'index.html'; },
    get hasForecast() { return !!(this.c && this.c.forecast_available); },

    // ---------- top line ----------
    get paceKey() { return Ui.paceKey(this.c); },
    get topLine() {
      const c = this.c;
      if (!this.hasForecast) return 'Forecast not available: this offline sample data has no pace, milestones or target. Start the backend to see them.';
      const proj = Ui.fmtDate(c.projected_ready_date);
      const target = Ui.fmtDate(c.target_date);
      const tail = proj ? ` Projected ready ${proj}, target ${target}.` : (target ? ` Target ${target}.` : '');
      const days = c.pace_days ? Ui.plural(c.pace_days, 'working day') : '';
      const v = this.validated;
      // Validated by the technical owner: say the exact level and date first.
      if (c.ready_validated && c.validated_level) {
        return `Validated ready: ${c.validated_level}, ${Ui.fmtDate(c.validated_date)}`
          + (v && v.by ? `, by the ${v.by}.` : '.') + (target ? ` Target ${target}.` : '');
      }
      const lead = c.validated_level ? `Validated level: ${c.validated_level}, ${Ui.fmtDate(c.validated_date)}. ` : '';
      return lead + this.paceSentence(days, tail);
    },
    paceSentence(days, tail) {
      const c = this.c;
      const target = Ui.fmtDate(c.target_date);
      switch (this.paceKey) {
        case 'clearly':
        case 'slightly': return (days ? `Behind by ${days}.` : 'Behind.') + tail;
        case 'ahead': return (days ? `Ahead by ${days}.` : 'Ahead.') + tail;
        case 'on_track':
          return (c.pace_self_reported ? 'On track (self-reported, not yet validated by the technical owner).' : 'On track.') + tail;
        default: {
          const first = (c.reasons || [])[0];
          const reason = first ? String(first.text || '').replace(/\.$/, '') : 'there is not enough evidence';
          return `Can't tell yet: ${reason.charAt(0).toLowerCase()}${reason.slice(1)}.${target ? ` Target ${target}.` : ''}`;
        }
      }
    },
    get pct() { const p = this.c.progress; return p && p.total ? Math.round((100 * p.reached) / p.total) : 0; },
    get targetSourceText() {
      const c = this.c;
      if (c.target_source === 'default') {
        const plan = c.plan_basis || 'default plan';
        const days = c.plan_working_days ? ` (start date + ${c.plan_working_days} working days)` : '';
        return `${plan}${days}; no expected readiness date is recorded`;
      }
      if (c.target_source === 'evidence') return 'recorded in the evidence';
      if (c.target_source === 'adjusted') {
        const last = (this.audit || []).filter((h) => h.event === 'target_adjusted').slice(-1)[0];
        const reason = last && String(last.detail || '').split(': ').slice(1).join(': ');
        return reason ? `adjusted by you. Reason: ${reason}` : 'adjusted by you';
      }
      return c.target_source || '';
    },

    // ---------- why ----------
    uniqIds(ids) { return [...new Set((ids || []).filter(Boolean))]; },
    isUrgent(t) { return URGENT.includes(t); },
    // Quotes to highlight for a reason: the flag's quote, or the milestone's receipt.
    reasonQuotes(r) {
      const q = [];
      const flag = r.flag_id && (this.c.flags || []).find((f) => f.flag_id === r.flag_id);
      if (flag && flag.quote) q.push(flag.quote);
      const m = r.milestone_id && (this.c.milestones || []).find((x) => x.id === r.milestone_id);
      if (m && m.quote) q.push(m.quote);
      return q;
    },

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
    msStatus(m) {
      if (m.status === 'reached') {
        return `Reached ${Ui.fmtDate(m.reached_date)}` + (m.level ? `: ${m.level}` : '') + (m.self_reported ? ' (self-reported)' : '');
      }
      return m.status === 'no_evidence' ? 'No evidence' : 'Not due yet';
    },

    // ---------- readiness and technical-owner validation ----------
    get readiness() { return this.c.readiness || null; },
    get validated() { return this.readiness && this.readiness.validated ? this.readiness.validated : null; },
    get techRoles() { return this.meta.technical_owner_roles || []; },
    get levels() { return this.meta.readiness_levels || []; },
    // Only this person's evidence from a Technical Lead or Technical Manager can be the receipt of a validation.
    get techEvidence() {
      return this.timeline.filter((e) => this.techRoles.includes(e.from_role));
    },
    techOptionLabel(e) { return `${e.evidence_id} · ${e.from_role} · ${Ui.fmtDate(e.date)}`; },
    get valUnavailable() {
      if (!this.hasForecast || !this.levels.length || !this.techRoles.length) return 'Not available with the offline sample data.';
      if (!this.techEvidence.length) return NO_TECH_OWNER;
      return '';
    },
    openValidation() {
      this.val = { open: true, level: '', source_id: '', note: '', error: '' };
      this.$nextTick(() => { const el = document.getElementById('val-level'); if (el) el.focus(); });
    },
    get valReady() { return !!(this.val.level && this.val.source_id); },
    async submitValidation() {
      if (!this.valReady) return;
      this.busy = true;
      this.val.error = '';
      try {
        const c = await PixelClient.recordValidation(this.id, { level: this.val.level, source_id: this.val.source_id, note: this.val.note.trim() });
        const e = this.ev(this.val.source_id);
        this.val.open = false;
        await this.showUpdated(c);
        this.message = `Validation recorded: ${this.val.level}, by the ${e ? e.from_role : 'technical owner'}.`;
      } catch (e) { this.val.error = e.message; }
      finally { this.busy = false; }
    },

    // ---------- adjust target ----------
    // "Use this date" only pre-fills the form: the user still gives a reason and saves.
    openAdjust(suggestion) {
      this.adj = { open: true, date: suggestion ? suggestion.new_date : (this.c.target_date || ''), reason: '', error: '', fromSuggestion: !!suggestion };
      this.$nextTick(() => { const el = document.getElementById(suggestion ? 'adj-reason' : 'adj-date'); if (el) el.focus(); });
    },
    async submitAdjust() {
      // The backend checks the date and the reason; its message is shown here as is.
      this.busy = true;
      this.adj.error = '';
      try {
        const c = await PixelClient.setTarget(this.id, { new_date: this.adj.date || null, reason: this.adj.reason.trim() });
        this.adj.open = false;
        await this.showUpdated(c);
        this.message = `Target set to ${Ui.fmtDate(c.target_date || this.adj.date)}.`;
      } catch (e) { this.adj.error = e.message; }
      finally { this.busy = false; }
    },

    // ---------- follow-ups ----------
    get openCount() { return (this.c.actions || []).filter((a) => a.state === 'proposed' && a.still_needed !== false).length; },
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
        await PixelClient.decideAction(a.action_id, body);
        delete this.edited[a.action_id];
        const label = a.action;
        await this.load();   // the backend stores the decision; show its state
        this.message = decision === 'approve'
          ? `Follow-up approved: "${label}". It is ready for you to send; nothing is sent automatically.`
          : `Follow-up rejected: "${label}".`;
      } catch (e) { this.message = 'Could not save the decision: ' + e.message; }
      finally { this.busy = false; }
    },

    // ---------- history (server audit log) ----------
    get history() {
      return [...(this.audit || [])].sort((x, y) => (x.at < y.at ? 1 : x.at > y.at ? -1 : 0));
    },
    eventLabel(e) { return EVENT_LABEL[e] || String(e || '').replace(/_/g, ' '); },
    // Audit details use ISO dates and "->"; show them in the page's date style.
    detailText(d) {
      return String(d || '').replace(/\b\d{4}-\d{2}-\d{2}\b/g, (x) => Ui.fmtDate(x)).replace(/ -> /g, ' to ');
    },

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
        Object.assign(this.add, { open: false, text: '', facts: null, error: '' });
        await this.showUpdated(res.case || res);
        this.message = 'Evidence saved. Pace, milestones and follow-ups were recalculated.';
      } catch (e) { a.error = e.message; }
      finally { this.busy = false; }
    },
  };
}
