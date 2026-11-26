/* case.js - Screens 2 (case detail), 3 (add evidence modal) and 4 (Technical Lead review). */
const ROLES = ['Access Support', 'Technical Lead', 'Technical Manager', 'KT Owner', 'Line Manager',
  'Project Manager', 'PMO Coordinator', 'HR', 'Employee'];
const DEMO_EMAIL = 'Orion Portal access approved. Leo logged in successfully today. Helix still pending, ticket HX-221.';

function caseView() {
  return {
    id: Ui.param('id'),
    meta: {},
    c: null,
    audit: [],
    error: '',
    toast: '',
    activeEv: null,
    activeQuote: null,
    roles: ROLES,
    levels: Ui.LEVELS,
    // action card UI state: { [action_id]: { mode: 'approve'|'edit', text } }
    editing: {},
    busy: false,
    // add evidence modal
    modal: { open: false, step: 'input', text: '', from_role: 'Access Support', date: '', facts: [], keep: {}, rejected: [], error: '' },
    // technical lead review
    tl: { mode: null, level: '', reason: '', error: '' },

    async init() {
      if (!this.id) { this.error = 'No case id in the address (case.html?id=ONB-002).'; return; }
      try {
        this.meta = await PixelClient.getMeta();
        this.c = await PixelClient.getCase(this.id);
        this.modal.date = this.meta.reference_date || '';
        this.loadAudit();
        const src = Ui.param('src');
        if (src) this.$nextTick(() => this.focus(src, null));
      } catch (e) {
        this.error = 'Could not load case: ' + e.message;
      }
    },
    async loadAudit() { try { this.audit = await PixelClient.getAudit(this.id); } catch (e) { this.audit = []; } },

    // ---------- derived ----------
    get timeline() { return [...this.c.evidence].sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0)); },
    factsFor(evId) { return this.c.facts.filter((f) => f.source_id === evId); },
    quotesFor(evId) {
      const q = this.factsFor(evId).map((f) => f.quote);
      this.c.flags.forEach((f) => { if (f.quote && (f.source_ids || []).includes(evId)) q.push(f.quote); });
      return q;
    },
    evHtml(ev) { return Ui.highlight(ev.text, this.quotesFor(ev.evidence_id), this.activeEv === ev.evidence_id ? this.activeQuote : null); },
    fact(id) { return this.c.facts.find((f) => f.fact_id === id); },
    get openActions() { return this.c.actions.filter((a) => a.state === 'proposed').length; },
    get statusSources() {
      if (this.c.readiness) return this.c.readiness.source_ids || [];
      const ids = [];
      this.c.flags.forEach((f) => ids.push(...(f.source_ids || [])));
      return [...new Set(ids)];
    },
    checklistCount(state) { return this.c.checklist.filter((i) => i.state === state).length; },
    get evIdx() { return Ui.levelIndex(this.c.evidence_status); },
    get trIdx() { return Ui.levelIndex(Ui.TRACKER_LEVEL[this.c.record.tracker_status]); },
    get ladderNote() {
      if (this.evIdx >= 0) return this.trIdx >= 0 && this.trIdx !== this.evIdx ? 'Tracker and evidence disagree' : '';
      return this.c.evidence_status === 'Blocked' ? 'Blocked: cannot progress until the blocker is removed' : 'Not enough evidence to place on the ladder';
    },
    ladderFill(i) {
      if (this.evIdx < 0) return this.c.evidence_status === 'Blocked' ? 'bg-red-200' : 'bg-slate-200';
      if (i > this.evIdx) return 'bg-slate-200';
      return this.c.evidence_status === 'Ready' ? 'bg-emerald-500' : 'bg-gradient-to-r from-amber-400 to-amber-500 shadow-[0_0_12px_rgba(245,158,11,.6)]';
    },
    accessStep(a) { return a.usable ? 3 : a.approved ? 2 : a.requested ? 1 : 0; },

    // ---------- receipts ----------
    focus(evId, quote) {
      if (!evId) return;
      this.activeEv = evId;
      this.activeQuote = quote || (this.quotesFor(evId)[0] || null);
      this.$nextTick(() => {
        const el = document.getElementById('ev-' + evId);
        if (!el) return;
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        el.classList.remove('evidence-focus'); void el.offsetWidth; el.classList.add('evidence-focus');
        setTimeout(() => el.classList.remove('evidence-focus'), 2500);
        setTimeout(() => window.fxBeam && fxBeam(el.querySelector('mark.receipt-active') || el), 520);
      });
    },
    // Receipt for a flag/check/action: first source, quote of the flag or of a fact from that source.
    focusSources(ids, quote) { if (ids && ids.length) this.focus(ids[ids.length - 1], quote); },
    focusFact(factId) { const f = this.fact(factId); if (f) this.focus(f.source_id, f.quote); },

    // ---------- actions ----------
    startApprove(a) { this.editing[a.action_id] = { mode: 'approve', text: a.draft_text || '' }; },
    startEdit(a) { this.editing[a.action_id] = { mode: 'edit', text: a.draft_text || '' }; },
    cancelEdit(a) { delete this.editing[a.action_id]; },
    async decide(a, decision) {
      this.busy = true;
      try {
        const ed = this.editing[a.action_id];
        const body = { decision };
        if (ed && ed.text !== a.draft_text) body.edited_text = ed.text;
        const res = await PixelClient.decideAction(a.action_id, body);
        if (res && res.record) this.c = res; else this.c = await PixelClient.getCase(this.id);
        delete this.editing[a.action_id];
        this.say(decision === 'approve' ? 'Action approved. Message is ready to send (not sent automatically).' : 'Action rejected.');
        this.loadAudit();
      } catch (e) { this.say('Error: ' + e.message); }
      finally { this.busy = false; }
    },
    saveEdit(a) {
      a.draft_text = this.editing[a.action_id].text;
      this.editing[a.action_id].mode = 'approve';
    },

    // ---------- add evidence (screen 3) ----------
    openModal() {
      Object.assign(this.modal, { open: true, step: 'input', text: '', facts: [], keep: {}, rejected: [], error: '' });
    },
    fillDemo() { this.modal.text = DEMO_EMAIL; this.modal.from_role = 'Access Support'; this.modal.date = '2026-10-15'; },
    async analyse() {
      const m = this.modal;
      m.error = '';
      if (m.text.trim().length < 10) { m.error = 'Paste the email or note first.'; return; }
      if (/password|passwd|token:/i.test(m.text)) { m.error = 'This looks like it contains credentials. Remove them before saving.'; return; }
      this.busy = true;
      try {
        // Keep the scan visible for at least a moment so people can see the AI reading the text.
        const [res] = await Promise.all([
          PixelClient.previewEvidence(this.id, { text: m.text, from_role: m.from_role, date: m.date }),
          new Promise((r) => setTimeout(r, 1300)),
        ]);
        m.facts = res.facts || [];
        m.rejected = res.rejected || [];
        m.keep = {};
        m.facts.forEach((f) => { m.keep[f.fact_id] = true; });
        m.step = 'review';
      } catch (e) { m.error = e.message; }
      finally { this.busy = false; }
    },
    async saveEvidence() {
      const m = this.modal;
      this.busy = true;
      try {
        const facts = m.facts.filter((f) => m.keep[f.fact_id]);
        const res = await PixelClient.saveEvidence(this.id, { text: m.text, from_role: m.from_role, date: m.date, facts });
        this.c = res.case || res;
        m.open = false;
        this.say('Evidence saved. Status, flags and actions were recalculated.');
        this.flashChanged([...(res.changed || []), 'status']);
        this.loadAudit();
      } catch (e) { m.error = e.message; }
      finally { this.busy = false; }
    },
    flashChanged(changed) {
      this.$nextTick(() => {
        changed.forEach((key) => {
          document.querySelectorAll(`[data-key="${CSS.escape(key)}"]`).forEach((el) => {
            el.classList.remove('changed-flash'); void el.offsetWidth; el.classList.add('changed-flash');
          });
          if (key === 'status') {
            const b = document.getElementById('status-badge');
            if (b) { b.classList.remove('flip'); void b.offsetWidth; b.classList.add('flip'); }
          }
          if (key.startsWith('evidence:')) this.focus(key.slice(9), null);
        });
      });
    },

    // ---------- technical lead review (screen 4) ----------
    async decideReadiness(decision) {
      const t = this.tl;
      t.error = '';
      if (decision === 'override' && !t.level) { t.error = 'Choose the level you observed.'; return; }
      if (decision === 'override' && t.reason.trim().length < 5) { t.error = 'A reason is required for an override.'; return; }
      this.busy = true;
      try {
        const body = decision === 'confirm' ? { decision } : { decision, level: t.level, reason: t.reason.trim() };
        const res = await PixelClient.decideReadiness(this.id, body);
        this.c = res && res.record ? res : (res.case || await PixelClient.getCase(this.id));
        t.mode = null;
        this.say(decision === 'confirm' ? 'Readiness confirmed by the Technical Lead.' : 'Readiness overridden by the Technical Lead.');
        this.flashChanged(['status', 'readiness', 'checklist:9']);
        this.loadAudit();
      } catch (e) { t.error = e.message; }
      finally { this.busy = false; }
    },

    say(msg) { this.toast = msg; clearTimeout(this._t); this._t = setTimeout(() => { this.toast = ''; }, 3500); },
  };
}
