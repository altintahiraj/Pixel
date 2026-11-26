/*
 * client.js - the single data gateway used by every Pixel screen.
 *
 * Order of preference for each call:
 *   1. The team's frontend/js/api.js (window.api.<fn>) when it is loaded and has the function.
 *   2. The real REST endpoint from the API contract (Team Design Doc).
 *   3. Local mock data (frontend/mock/mock_api.json), so the UI works before the backend exists.
 *
 * When the backend team ships api.js, add <script src="js/api.js"></script> before this file
 * on each page. Nothing else in the screens needs to change.
 */
(function () {
  const MOCK_URL = 'mock/mock_api.json';
  const STORE_KEY = 'pixel-mock-state-v1';
  let mock = null;           // in-memory mock state (persisted in sessionStorage between pages)
  let usingMock = false;

  const clone = (o) => JSON.parse(JSON.stringify(o));
  const save = () => { try { sessionStorage.setItem(STORE_KEY, JSON.stringify(mock)); } catch (e) { /* storage blocked */ } };

  async function loadMock() {
    if (mock) return mock;
    try { const s = sessionStorage.getItem(STORE_KEY); if (s) { mock = JSON.parse(s); return mock; } } catch (e) { /* ignore */ }
    const r = await fetch(MOCK_URL);
    mock = await r.json();
    save();
    return mock;
  }

  async function rest(method, path, body) {
    const r = await fetch(path, {
      method,
      headers: { 'content-type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    const type = r.headers.get('content-type') || '';
    if (!r.ok || !type.includes('json')) {
      const err = new Error(`HTTP ${r.status} on ${method} ${path}`);
      err.status = r.status;
      throw err;
    }
    return r.json();
  }

  // Try team api.js, then REST; on network/404 failure, use mock.
  async function call(fnName, args, method, path, body, mockFn) {
    if (window.api && typeof window.api[fnName] === 'function') return window.api[fnName](...args);
    if (!usingMock) {
      try { return await rest(method, path, body); }
      catch (e) {
        // Real validation errors from the backend must reach the user, not be hidden by the mock.
        if (e.status && e.status !== 404 && e.status !== 405) throw e;
        usingMock = true;
      }
    }
    await loadMock();
    return mockFn();
  }

  // ---------- backend -> screen shape ----------
  // The backend sends the API-contract shape (data/mock_api.json): case fields at the top level,
  // access as {state}, checklist as {item_id, label}. The screens were built on frontend/mock, which
  // nests fields under `record`, uses access booleans and numbered checklist items. This converts
  // the backend shape once, here, so no screen has to change. Already-converted data passes through.
  const RECORD_FIELDS = ['case_id', 'employee', 'start_date', 'movement', 'project', 'manager', 'tracker_status', 'last_update'];
  const ACCESS_LABEL = { requested: 'Requested, not yet approved', approved: 'Approved, not yet usable', usable: 'Usable', expected: 'Expected, not confirmed' };

  function normalizeCase(c) {
    if (!c || c.record || !c.case_id) return c;
    const out = clone(c);
    out.record = {};
    RECORD_FIELDS.forEach((k) => { out.record[k] = c[k]; });
    out.role = c.role || null;
    out.contacts = Object.assign({ pmo_coordinator: 'PMO Coordinator' }, c.contacts || {});
    out.access = (c.access || []).map((a) => {
      const s = a.state;
      return Object.assign({}, a, {
        requested: ['requested', 'approved', 'usable'].includes(s),
        approved: ['approved', 'usable'].includes(s),
        usable: s === 'usable',
        label: ACCESS_LABEL[s] || s,
        fact_id: a.fact_id || null,
      });
    });
    out.checklist = (c.checklist || []).map((i, n) => Object.assign({}, i, { id: n + 1, item: i.label }));
    out.facts = (c.facts || []).map((f) => Object.assign({ case_id: c.case_id }, f));
    out.actions = (c.actions || []).map((a) => Object.assign({ case_id: c.case_id }, a, {
      source_ids: a.source_ids || ((c.flags || []).filter((f) => (a.flag_ids || []).includes(f.flag_id))
        .flatMap((f) => f.source_ids || [])),
    }));
    return out;
  }

  // A save-evidence response from the backend is the updated case (+ `changed`); the screens expect {case, changed}.
  function normalizeSaved(res) {
    if (res && res.case_id && !res.case) return { case: normalizeCase(res), changed: res.changed || [] };
    if (res && res.case) return Object.assign({}, res, { case: normalizeCase(res.case) });
    return res;
  }

  // ---------- mock helpers ----------
  const caseKey = (id) => `GET /api/cases/${id}`;

  function summaryFrom(c) {
    return {
      case_id: c.record.case_id, employee: c.record.employee, project: c.record.project,
      start_date: c.record.start_date, movement: c.record.movement,
      tracker_status: c.record.tracker_status, evidence_status: c.evidence_status,
      confidence: c.confidence, flags: c.flags, days_since_update: c.days_since_update,
      open_actions: c.actions.filter((a) => a.state === 'proposed').length,
    };
  }
  function putCase(c) {
    mock[caseKey(c.record.case_id)] = c;
    mock['GET /api/cases'] = mock['GET /api/cases'].map((s) => (s.case_id === c.record.case_id ? summaryFrom(c) : s));
    save();
  }
  const today = () => (mock['GET /api/meta'] || {}).reference_date || new Date().toISOString().slice(0, 10);

  function audit(caseId, actor, event, detail) {
    const key = `GET /api/cases/${caseId}/audit`;
    mock[key] = mock[key] || [];
    mock[key].unshift({ at: new Date().toISOString(), actor, event, detail });
  }

  function genericFacts(caseId, text) {
    // Very small offline extractor: one fact per sentence. The real one is the backend's LLM agent.
    return text.split(/(?<=[.!?])\s+/).filter((s) => s.trim().length > 3).map((s, i) => ({
      fact_id: `F-NEW-${i + 1}`, case_id: caseId, source_id: 'EV-NEW', type: 'note',
      subject: 'Note', value: s.replace(/[.!?]$/, ''), quote: s.replace(/[.!?]$/, ''), date: today(),
    }));
  }

  // ---------- public API ----------
  const Client = {
    isMock: () => usingMock,

    getMeta: () => call('getMeta', [], 'GET', '/api/meta', null,
      () => clone(mock['GET /api/meta'])),

    getCases: () => call('getCases', [], 'GET', '/api/cases', null,
      () => clone(mock['GET /api/cases'])),

    getCase: (id) => call('getCase', [id], 'GET', `/api/cases/${id}`, null, () => {
      const c = mock[caseKey(id)];
      if (!c) throw new Error(`Case ${id} not found`);
      return clone(c);
    }).then(normalizeCase),

    getAudit: (id) => call('getAudit', [id], 'GET', `/api/cases/${id}/audit`, null,
      () => clone(mock[`GET /api/cases/${id}/audit`] || [])),

    previewEvidence: (id, body) => call('previewEvidence', [id, body], 'POST', `/api/cases/${id}/evidence/preview`, body, () => {
      const canned = mock[`POST /api/cases/${id}/evidence/preview`];
      if (canned && /orion/i.test(body.text)) return clone(canned);
      return { facts: genericFacts(id, body.text), rejected: [] };
    }),

    saveEvidence: (id, body) => call('saveEvidence', [id, body], 'POST', `/api/cases/${id}/evidence`, body, () => {
      const canned = mock[`POST /api/cases/${id}/evidence`];
      let result;
      if (canned && /orion/i.test(body.text)) {
        result = clone(canned);
        result.case.evidence[result.case.evidence.length - 1].from_role = body.from_role;
        result.case.evidence[result.case.evidence.length - 1].date = body.date;
      } else {
        const c = clone(mock[caseKey(id)]);
        const evId = `EV-U${c.evidence.length + 1}`;
        c.evidence.push({ evidence_id: evId, case_id: id, type: 'note', from_role: body.from_role, to_role: null,
          date: body.date, subject: 'Added evidence', text: body.text });
        (body.facts || genericFacts(id, body.text)).forEach((f, i) =>
          c.facts.push({ ...f, fact_id: `F-${evId}-${i + 1}`, source_id: evId }));
        result = { case: c, changed: [`evidence:${evId}`] };
      }
      putCase(result.case);
      audit(id, body.from_role || 'PMO Coordinator', 'evidence_added', body.text.slice(0, 80));
      save();
      return result;
    }).then(normalizeSaved),

    decideAction: (actionId, body) => call('decideAction', [actionId, body], 'POST', `/api/actions/${actionId}/decision`, body, () => {
      for (const k of Object.keys(mock)) {
        if (!k.startsWith('GET /api/cases/') || k.endsWith('/audit')) continue;
        const c = mock[k];
        const a = c.actions && c.actions.find((x) => x.action_id === actionId);
        if (!a) continue;
        a.state = body.decision === 'approve' ? 'approved' : 'rejected';
        if (body.edited_text) a.draft_text = body.edited_text;
        putCase(c);
        audit(c.record.case_id, 'PMO Coordinator', `action_${a.state}`, a.action);
        save();
        return clone(c);
      }
      throw new Error(`Action ${actionId} not found`);
    }),

    decideReadiness: (id, body) => call('decideReadiness', [id, body], 'POST', `/api/cases/${id}/readiness`, body, () => {
      const c = mock[caseKey(id)];
      if (!c || !c.readiness) throw new Error('This case has no readiness suggestion');
      if (body.decision === 'override' && (!body.level || !body.reason || body.reason.trim().length < 5)) {
        throw new Error('An override needs a level and a reason');
      }
      const level = body.decision === 'confirm' ? c.readiness.suggested_level : body.level;
      const evId = `EV-TL${c.evidence.length + 1}`;
      const text = body.decision === 'confirm'
        ? `Technical Lead confirms readiness level: ${level}.${body.reason ? ' ' + body.reason : ''}`
        : `Technical Lead overrides suggestion (${c.readiness.suggested_level}) with ${level}. Reason: ${body.reason}`;
      c.evidence.push({ evidence_id: evId, case_id: id, type: 'decision', from_role: 'Technical Lead', to_role: null,
        date: today(), subject: 'Readiness decision', text });
      c.readiness.decision = { decision: body.decision, level, reason: body.reason || null, by: 'Technical Lead', date: today(), source_id: evId };
      c.evidence_status = level;
      c.confidence = 'high';
      c.status_explanation = `${level}: ${body.decision === 'confirm' ? 'confirmed' : 'set'} by the Technical Lead on ${today()}.`;
      c.flags = c.flags.filter((f) => f.type !== 'CONFLICT');
      const item = c.checklist.find((x) => x.id === 9);
      if (item) Object.assign(item, { state: 'done', note: `Validated by the Technical Lead: ${level}.`, source_ids: [evId] });
      putCase(c);
      audit(id, 'Technical Lead', `readiness_${body.decision}`, level);
      save();
      return clone(c);
    }),

    resetMock: () => { try { sessionStorage.removeItem(STORE_KEY); } catch (e) { /* ignore */ } mock = null; },
  };

  window.PixelClient = Client;
})();
