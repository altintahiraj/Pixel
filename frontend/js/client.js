/*
 * client.js - the single data gateway used by every Pixel screen.
 *
 * Order of preference for each call:
 *   1. The real REST endpoint (backend, DATA_SOURCE=pipeline). Every forecast value, target change,
 *      validation and decision comes from and is stored by the backend.
 *   2. Offline sample data (frontend/mock/mock_api.json) only when there is no backend. It has no forecast
 *      fields, so the screens show those parts as "Not available"; nothing is computed here.
 *
 * Load order on every page: js/common.js (Ui date helpers), then this file.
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

  // FastAPI error detail: a string, or a list of {msg} for request validation errors (422).
  function detailText(d) {
    if (!d) return '';
    if (typeof d === 'string') return d;
    if (Array.isArray(d)) return d.map((x) => (x && x.msg) || String(x)).join('; ');
    return d.msg || JSON.stringify(d);
  }

  async function rest(method, path, body) {
    const r = await fetch(path, {
      method,
      headers: { 'content-type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    const type = r.headers.get('content-type') || '';
    const json = type.includes('json') ? await r.json().catch(() => null) : null;
    if (!r.ok || !json) {
      const detail = detailText(json && json.detail);
      const err = new Error(detail || `HTTP ${r.status} on ${method} ${path}`);
      err.status = r.status;
      err.detail = detail;
      // No such route (no backend, or an older one): FastAPI says "Not Found"; a static server sends HTML.
      err.noRoute = r.status === 405 || (r.status === 404 && (!json || detail === 'Not Found'));
      throw err;
    }
    return json;
  }

  // Try REST; when the backend is not there (network error or no such route), use the mock.
  async function call(fnName, args, method, path, body, mockFn) {
    if (!usingMock) {
      try { return await rest(method, path, body); }
      catch (e) {
        // Real errors from the backend (400 detail, unknown case) must reach the user, not be hidden by the mock.
        if (e.status && !e.noRoute) throw e;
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

  // normalizeCase(case): translate the backend shape once. Forecast fields (pace, milestones, reasons, target...)
  // come only from the API. The offline sample data (frontend/mock) has none: `forecast_available` is then false
  // and the screens show "Not available" instead of computing anything.
  function normalizeCase(c) {
    if (!c || (!c.record && !c.case_id)) return c;
    const out = c.record ? clone(c) : translateCase(c);
    out.forecast_available = hasForecast(out);
    return out;
  }
  const hasForecast = (c) => c.pace !== undefined && c.pace !== null;

  function translateCase(c) {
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
    out.milestones = c.milestones || null;
    out.reasons = c.reasons || null;
    return out;
  }

  // A save-evidence response from the backend is the updated case (+ `changed`); the screens expect {case, changed}.
  function normalizeSaved(res) {
    if (res && res.case_id && !res.case) return { case: normalizeCase(res), changed: res.changed || [] };
    if (res && res.case) return Object.assign({}, res, { case: normalizeCase(res.case) });
    return res;
  }

  const offline = (what) => () => { throw new Error(`${what} needs the live backend; not available with the offline sample data.`); };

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

    // Portfolio rows. `asOf` (YYYY-MM-DD) is sent as ?as_of= only when given; without it the backend uses the
    // scenario date, or the latest evidence date when newer. Offline rows have no forecast: forecast_available false.
    getCases: async (asOf) => {
      const q = asOf ? `?as_of=${encodeURIComponent(asOf)}` : '';
      const rows = await call('getCases', [asOf], 'GET', `/api/cases${q}`, null, () => clone(mock['GET /api/cases']));
      return rows.map((r) => Object.assign({}, r, { forecast_available: hasForecast(r) }));
    },

    // One page of people, filtered, sorted and counted by the backend.
    // params: { as_of, limit, offset, project, manager, pace, q, synthetic, sort, order } (empty values are left out;
    // project / manager "-" = not recorded; pace also accepts "slightly" / "clearly").
    // Returns { rows, total, totals: { by_pace, by_project: [{ project, count, by_pace }] } } from the
    // X-Total-Count and X-Totals headers. Offline sample data: the 10 cases, no forecast, no totals.
    getCasePage: async (params) => {
      const qs = new URLSearchParams();
      Object.entries(params || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') qs.set(k, v); });
      if (!usingMock) {
        let r = null;
        try { r = await fetch(`/api/cases?${qs}`); } catch (e) { r = null; }      // network error: no backend
        if (r) {
          const json = await r.json().catch(() => null);
          if (r.ok && Array.isArray(json)) {
            return {
              rows: json.map((row) => Object.assign({}, row, { forecast_available: hasForecast(row) })),
              total: Number(r.headers.get('X-Total-Count') || json.length),
              totals: JSON.parse(r.headers.get('X-Totals') || 'null'),
            };
          }
          const detail = detailText(json && json.detail);
          const noRoute = r.ok || r.status === 405 || (r.status === 404 && (!json || detail === 'Not Found'));
          if (!noRoute) throw new Error(detail || `HTTP ${r.status} on GET /api/cases`);
        }
        usingMock = true;
      }
      await loadMock();
      const rows = clone(mock['GET /api/cases']).map((row) => Object.assign({}, row, { forecast_available: false }));
      return { rows, total: rows.length, totals: null };
    },

    getCase: (id, asOf) => call('getCase', [id, asOf], 'GET', `/api/cases/${id}${asOf ? `?as_of=${encodeURIComponent(asOf)}` : ''}`, null, () => {
      const c = mock[caseKey(id)];
      if (!c) throw new Error(`Case ${id} not found`);
      return clone(c);
    }).then((c) => normalizeCase(c)),

    normalizeCase: (c) => normalizeCase(c),

    // Change the target date: only the user does this, always with a reason. The backend checks the reason and
    // the date (400 with a detail otherwise), stores and audits the change, and returns the updated case.
    setTarget: (id, body) => call('setTarget', [id, body], 'POST', `/api/cases/${id}/target`, body,
      offline('Changing the target date')).then((c) => normalizeCase(c)),

    // Record a technical-owner validation {level, source_id, note}. The backend checks that the source is this
    // person's evidence from a Technical Lead or Technical Manager (400 with a detail otherwise) and returns the case.
    recordValidation: (id, body) => call('recordValidation', [id, body], 'POST', `/api/cases/${id}/validation`, body,
      offline('Recording a validation')).then((c) => normalizeCase(c)),

    // Progress brief: cited paragraphs about this person ({paragraphs: [{text, source_ids}], generated_by, as_of}).
    // Offline sample data has none: null.
    getBrief: (id) => call('getBrief', [id], 'GET', `/api/cases/${id}/brief`, null, () => null),

    // Ask about this person: {answer, source_ids, generated_by}. Read-only. Offline sample data: not available.
    ask: (id, question) => call('ask', [id, question], 'POST', `/api/cases/${id}/ask`, { question },
      offline('Asking a question')),

    // Upload a message file (.pdf, .txt, .eml, .md) as the raw body. Returns the updated case (with `changed`).
    uploadEvidence: async (id, file, fromRole, date) => {
      const qs = new URLSearchParams({ filename: file.name, from_role: fromRole, date });
      const r = await fetch(`/api/cases/${id}/evidence/upload?${qs}`, { method: 'POST', body: file });
      const json = await r.json().catch(() => null);
      if (!r.ok || !json) throw new Error(detailText(json && json.detail) || `Upload failed (HTTP ${r.status})`);
      return normalizeCase(json);
    },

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
    }).then((res) => normalizeSaved(res)),

    // Approve or reject a follow-up. The backend stores the decision and the edited draft (never sends anything).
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

    // Offline sample data only: forget changes made in this tab (the backend keeps its own state).
    resetMock: () => { try { sessionStorage.removeItem(STORE_KEY); } catch (e) { /* ignore */ } mock = null; },
  };

  window.PixelClient = Client;
})();
