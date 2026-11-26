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
 *
 * Load order on every page: js/common.js (Ui date helpers), then this file.
 */
(function () {
  const MOCK_URL = 'mock/mock_api.json';
  const STORE_KEY = 'pixel-mock-state-v1';
  let mock = null;           // in-memory mock state (persisted in sessionStorage between pages)
  let usingMock = false;
  let refDate = null;        // scenario 'today' from /api/meta (reference_date)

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

  // normalizeCase(case, asOf): translate the backend shape (once), apply decisions saved in this browser,
  // then fill the Progress Forecaster fields that the backend does not send yet (see addForecast below).
  function normalizeCase(c, asOf) {
    if (!c || (!c.record && !c.case_id)) return c;
    const out = c.record ? clone(c) : translateCase(c);
    applyLocalDecisions(out);
    addForecast(out, asOf);
    return out;
  }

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
    return out;
  }

  // A save-evidence response from the backend is the updated case (+ `changed`); the screens expect {case, changed}.
  function normalizeSaved(res, asOf) {
    if (res && res.case_id && !res.case) return { case: normalizeCase(res, asOf), changed: res.changed || [] };
    if (res && res.case) return Object.assign({}, res, { case: normalizeCase(res.case, asOf) });
    return res;
  }

  // ---------- decisions saved in this browser ----------
  // PLACEHOLDER until the backend persists decisions (data/state.json, CLAUDE.md "Orchestrator"):
  // the mock backend accepts action decisions but does not remember them, and POST /api/cases/{id}/target
  // does not exist yet. These are kept in localStorage and labelled in the UI as
  // "saved in this browser only (prototype)". Backend values always win when the backend has them.
  const LOCAL_KEY = 'pixel-local-decisions-v1';
  function readLocal() {
    try { return Object.assign({ targets: {}, actions: {}, history: {} }, JSON.parse(localStorage.getItem(LOCAL_KEY) || '{}')); }
    catch (e) { return { targets: {}, actions: {}, history: {} }; }
  }
  function writeLocal(l) { try { localStorage.setItem(LOCAL_KEY, JSON.stringify(l)); } catch (e) { /* storage blocked */ } }
  function localHistory(l, caseId, event, detail) {
    (l.history[caseId] = l.history[caseId] || []).unshift({ at: new Date().toISOString(), actor: 'You (Business Owner)', event, detail, local: true });
  }
  function applyLocalDecisions(c) {
    const l = readLocal();
    (c.actions || []).forEach((a) => {
      const d = l.actions[a.action_id];
      if (!d || a.state !== 'proposed') return;
      a.state = d.state;
      if (d.edited_text) a.draft_text = d.edited_text;
      a.decided_locally = true;
    });
  }

  // ---------- Progress Forecaster placeholder ----------
  // PLACEHOLDER until the Progress Forecaster ships (CLAUDE.md "Progress Forecaster", config/agents.yaml F1-F8):
  // when the API response has no `pace`, `progress`, `target_date`, `projected_ready_date`, `milestones`,
  // `why` or `suggested_adjustment`, they are computed here from the case data. Each field is filled ONLY
  // when it is missing, so real backend values win automatically. Rules, kept simple and deterministic:
  //   - Default plan: start date + 40 working days (PLAN.workdays), target_source "default".
  //     A user adjustment (saved in this browser) wins, then an expected readiness date fact, then the default.
  //   - Expected milestone dates: start + 2 working days (M1), then 15% / 40% / 75% / 100% of the plan (M2-M5).
  //   - A milestone is reached only with a fact that has source_id + quote, dated on or before the as-of date:
  //       M1 access usable: every system's latest access_state fact is "usable" (if no access facts exist, M1 is
  //          implied by a later execution milestone, using that milestone's receipt);
  //       M2 shadowing / M3 supported / M4 independent: kt_progress facts ("shadow", "support", "independent");
  //          a later execution milestone implies the earlier ones; M4 needs no remaining supported/open item;
  //       M5 technical-owner validation: a readiness_claim from the Technical Lead or Technical Manager whose
  //          level is "Ready" (not "Ready with Support"). Line Manager and self-reported claims never reach it.
  //   - Pace: cant_tell if STALE, project or start date missing, or only tracker rows as evidence.
  //       Behind days = working days from the expected date of the earliest overdue, unreached milestone to as-of.
  //       Any BLOCKED flag -> behind, clearly. Behind days > 2 -> behind (slightly up to 5, clearly beyond).
  //       Ahead when the latest reached milestone came more than 2 working days before its expected date.
  //       Otherwise on_track. Projected ready date = target + behind days (or - days ahead), in working days.
  //   - suggested_adjustment: proposed only when the projection is more than 2 working days after the target.
  const PLAN = { workdays: 40, m1Workdays: 2, shares: [null, 0.15, 0.40, 0.75, 1.0], tolerance: 2, slightlyMax: 5 };
  const MILESTONES = [
    ['M1', 'Access usable'], ['M2', 'Shadowing'], ['M3', 'Supported execution'],
    ['M4', 'Independent execution'], ['M5', 'Technical-owner validation'],
  ];
  const TECH_OWNERS = ['Technical Lead', 'Technical Manager'];
  const uniq = (a) => [...new Set(a.filter(Boolean))];
  const maxDate = (ds) => ds.filter(Boolean).sort().slice(-1)[0] || null;

  function computeMilestones(c, start, asOf) {
    const ev = {};
    (c.evidence || []).forEach((e) => { ev[e.evidence_id] = e; });
    const facts = (c.facts || []).filter((f) => f.source_id && f.quote && (!f.date || f.date <= asOf));
    const receipt = (fs) => ({
      reached_date: maxDate(fs.map((f) => f.date)), source_ids: uniq(fs.map((f) => f.source_id)),
      quote: fs.length ? fs[fs.length - 1].quote : null, quotes: fs.map((f) => f.quote),
    });
    const kt = facts.filter((f) => f.type === 'kt_progress');
    const has = (f, re) => re.test(`${f.value} ${f.subject}`);
    const shadow = kt.filter((f) => has(f, /shadow/i));
    const supported = kt.filter((f) => /support/i.test(f.value));
    const independent = kt.filter((f) => /independent/i.test(f.value));
    const openItems = kt.filter((f) => /open|remaining|still/i.test(`${f.value}`));
    const indepDate = maxDate(independent.map((f) => f.date));
    const stillSupported = [...supported, ...openItems].some((f) => !indepDate || f.date >= indepDate);

    // Latest access_state per system (later date wins; for equal dates the later fact wins).
    const latest = {};
    facts.filter((f) => f.type === 'access_state').forEach((f) => {
      if (!latest[f.subject] || (f.date || '') >= (latest[f.subject].date || '')) latest[f.subject] = f;
    });
    const access = Object.values(latest);
    const tech = facts.filter((f) => f.type === 'readiness_claim' && TECH_OWNERS.includes((ev[f.source_id] || {}).from_role)
      && /^(ready|independent)$/i.test(String(f.value).trim()));

    const r = [null, null, null, null, null];
    if (access.length && access.every((f) => f.value === 'usable')) r[0] = receipt(access);
    if (shadow.length) r[1] = receipt(shadow);
    if (supported.length) r[2] = receipt(supported);
    if (independent.length && !stillSupported) r[3] = receipt(independent);
    if (tech.length) r[4] = receipt(tech);
    // A later execution milestone implies the earlier ones (M4 -> M3 -> M2), with the later receipt.
    for (let i = 2; i >= 1; i -= 1) if (!r[i] && r[i + 1] && i + 1 <= 3) r[i] = Object.assign({ implied_by: MILESTONES[i + 1][0] }, r[i + 1]);
    // M1 is implied by execution (M3/M4) only when no access fact says otherwise.
    if (!r[0] && !access.length && (r[2] || r[3])) {
      const by = r[3] && !r[3].implied_by ? 3 : 2;
      r[0] = Object.assign({}, r[by], { implied_by: MILESTONES[by][0] });
    }

    return MILESTONES.map(([id, name], i) => {
      const expected = !start ? null
        : i === 0 ? Ui.addWorkdays(start, PLAN.m1Workdays) : Ui.addWorkdays(start, Math.round(PLAN.workdays * PLAN.shares[i]));
      const got = r[i] || {};
      return {
        milestone_id: id, name, expected_date: expected,
        reached_date: got.reached_date || null, source_ids: got.source_ids || [],
        quote: got.quote || null, quotes: got.quotes || [], implied_by: got.implied_by || null,
      };
    });
  }

  function addForecast(c, asOfIn) {
    const rec = c.record || c;
    const start = rec.start_date;
    const flags = c.flags || [];
    // Scenario today; for a case with newer evidence, the latest evidence date (CLAUDE.md "Reference data").
    let asOf = asOfIn || refDate || Ui.todayIso();
    const lastEv = maxDate((c.evidence || []).map((e) => e.date));
    if ((!asOfIn || asOfIn === refDate) && lastEv && lastEv > asOf) asOf = lastEv;
    const placeholder = [];
    const fill = (k, v) => { if (c[k] === undefined) { c[k] = v; placeholder.push(k); } };
    fill('as_of', asOf);

    const milestones = c.milestones || computeMilestones(c, start, asOf);
    fill('milestones', milestones);
    fill('progress', { reached: milestones.filter((m) => m.reached_date).length, total: milestones.length });

    // Target date (F3): user adjustment, else a recorded expected readiness date, else the default plan.
    const adj = (readLocal().targets[rec.case_id] || [])[0];
    const dateFact = (c.facts || []).find((f) => /readiness_date|expected_readiness/i.test(f.type) && /^\d{4}-\d{2}-\d{2}$/.test(f.value));
    let target = null; let source = null;
    if (adj) { target = adj.date; source = 'adjusted'; }
    else if (dateFact) { target = dateFact.value; source = 'evidence'; }
    else if (start) { target = Ui.addWorkdays(start, PLAN.workdays); source = 'default'; }
    fill('target_date', target);
    fill('target_source', source);
    if (adj && placeholder.includes('target_source')) c.target_adjusted_locally = true;

    // Pace (F5, F6) and why (F7).
    const why = [];
    const srcOf = (types) => uniq(flags.filter((f) => types.includes(f.type)).flatMap((f) => f.source_ids || []));
    const trackerIds = (c.evidence || []).filter((e) => e.type === 'tracker').map((e) => e.evidence_id);
    const known = (c.evidence || []).filter((e) => !e.date || e.date <= asOf);
    const cantTell = [];
    flags.filter((f) => f.type === 'STALE').forEach((f) => cantTell.push({ text: f.reason, source_ids: f.source_ids || [] }));
    // Use the Validator's own flag as the reason when it says the same thing (avoids repeating it).
    const flagAbout = (re) => flags.find((f) => f.type === 'MISSING' && re.test(f.reason));
    const reasonFrom = (flag, text, ids) => (flag ? { text: flag.reason, source_ids: flag.source_ids || [] } : { text, source_ids: ids });
    if (!rec.project) cantTell.push(reasonFrom(flagAbout(/project/i), 'Project not recorded, so there is no plan to measure against', trackerIds));
    if (!start) cantTell.push(reasonFrom(flagAbout(/start/i), 'Start date not recorded', trackerIds));
    if (known.length && known.every((e) => e.type === 'tracker')) {
      cantTell.push({ text: 'Only the tracker reports progress; no email or check-in confirms it', source_ids: trackerIds });
    }

    let pace; let severity = null; let days = null; let shift = 0;
    if (cantTell.length) {
      pace = 'cant_tell';
      why.push(...cantTell);
    } else {
      const overdue = milestones.find((m) => !m.reached_date && m.expected_date && m.expected_date < asOf);
      const behind = overdue ? Ui.workdaysBetween(overdue.expected_date, asOf) : 0;
      const blocked = flags.filter((f) => f.type === 'BLOCKED');
      const lastReached = [...milestones].reverse().find((m) => m.reached_date && !m.implied_by);
      const early = lastReached && lastReached.expected_date ? Ui.workdaysBetween(lastReached.reached_date, lastReached.expected_date) : 0;
      blocked.forEach((f) => why.push({ text: f.reason, source_ids: f.source_ids || [] }));
      if (overdue) {
        why.push({ text: `${overdue.name} was expected by ${Ui.fmtDate(overdue.expected_date)} and has no receipt yet (${Ui.plural(behind, 'working day')} overdue)`,
          source_ids: overdue.milestone_id === 'M1' ? uniq((c.facts || []).filter((f) => f.type === 'access_state').map((f) => f.source_id)) : [] });
      }
      if (blocked.length || behind > PLAN.tolerance) {
        pace = 'behind'; days = behind; shift = behind;
        severity = blocked.length || behind > PLAN.slightlyMax ? 'clearly' : 'slightly';
      } else if (early > PLAN.tolerance) {
        pace = 'ahead'; days = early; shift = -early;
        why.push({ text: `${lastReached.name} reached ${Ui.fmtDate(lastReached.reached_date)}, ${Ui.plural(early, 'working day')} before the plan (${Ui.fmtDate(lastReached.expected_date)})`,
          source_ids: lastReached.source_ids, quote: lastReached.quote });
      } else {
        pace = 'on_track'; days = 0; shift = behind || -Math.max(early, 0);
        if (lastReached) {
          why.push({ text: `${lastReached.name} reached ${Ui.fmtDate(lastReached.reached_date)} (plan: ${Ui.fmtDate(lastReached.expected_date)})`,
            source_ids: lastReached.source_ids, quote: lastReached.quote });
        } else {
          why.push({ text: 'No milestone is overdue yet', source_ids: [] });
        }
      }
      if (c.readiness && /employee|self/i.test(`${c.readiness.authority || ''} ${c.readiness.basis || ''}`)) {
        why.push({ text: 'Progress is self-reported by the employee and not yet validated by the technical owner', source_ids: c.readiness.source_ids || [] });
      }
    }
    // Remaining flags give context (missing dates, conflicts, unanswered requests).
    flags.filter((f) => !['BLOCKED', 'STALE'].includes(f.type) && !why.some((w) => w.text === f.reason))
      .forEach((f) => why.push({ text: f.reason, source_ids: f.source_ids || [], flag_type: f.type }));
    if (source === 'default') {
      why.push({ text: `No expected readiness date recorded: the target is a default plan (start date + ${PLAN.workdays} working days)`, source_ids: [] });
    }

    fill('pace', pace);
    fill('pace_severity', severity);
    fill('pace_days', days);
    fill('projected_ready_date', pace === 'cant_tell' || !target ? null : Ui.addWorkdays(target, shift));
    fill('why', why);
    const late = c.projected_ready_date && c.target_date ? Ui.workdaysBetween(c.target_date, c.projected_ready_date) : 0;
    fill('suggested_adjustment', pace === 'behind' && late > PLAN.tolerance
      ? { date: c.projected_ready_date, reason: `Projected ${Ui.plural(late, 'working day')} after the target: ${why[0] ? why[0].text : 'behind plan'}`, state: 'proposed' }
      : null);
    if (placeholder.length) c.placeholder_fields = placeholder;
    return c;
  }

  // Forecast fields copied onto the portfolio rows (the list endpoint has no facts to compute them from).
  const FORECAST_FIELDS = ['pace', 'pace_severity', 'pace_days', 'progress', 'target_date', 'target_source',
    'projected_ready_date', 'why', 'suggested_adjustment', 'placeholder_fields', 'manager', 'as_of'];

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
      () => clone(mock['GET /api/meta'])).then((m) => { refDate = (m && m.reference_date) || refDate; return m; }),

    // Portfolio rows. `asOf` (YYYY-MM-DD) is passed as ?as_of= (the backend may ignore it for now).
    // When the rows have no forecast fields yet, each case is loaded and forecast here (PLACEHOLDER, see addForecast).
    getCases: async (asOf) => {
      const q = asOf ? `?as_of=${encodeURIComponent(asOf)}` : '';
      const rows = await call('getCases', [asOf], 'GET', `/api/cases${q}`, null, () => clone(mock['GET /api/cases']));
      if (rows.every((r) => r.pace !== undefined && r.manager !== undefined)) return rows;
      const details = await Promise.all(rows.map((r) => Client.getCase(r.case_id, asOf).catch(() => null)));
      return rows.map((r, i) => {
        const d = details[i];
        if (!d) return r;
        const extra = {};
        FORECAST_FIELDS.forEach((k) => { if (r[k] === undefined) extra[k] = k === 'manager' ? (d.record || d).manager : d[k]; });
        return Object.assign({}, r, extra);
      });
    },

    getCase: (id, asOf) => call('getCase', [id, asOf], 'GET', `/api/cases/${id}${asOf ? `?as_of=${encodeURIComponent(asOf)}` : ''}`, null, () => {
      const c = mock[caseKey(id)];
      if (!c) throw new Error(`Case ${id} not found`);
      return clone(c);
    }).then((c) => normalizeCase(c, asOf)),

    normalizeCase: (c, asOf) => normalizeCase(c, asOf),
    // Recompute the forecast of an already loaded case (after saving evidence or a local target change):
    // drops only the fields computed here (placeholder_fields), so backend values are kept.
    recompute: (c, asOf) => {
      const base = clone(c);
      (base.placeholder_fields || []).forEach((k) => { delete base[k]; });
      delete base.placeholder_fields;
      delete base.target_adjusted_locally;
      return normalizeCase(base, asOf);
    },

    // Change the target date: only the user does this, always with a reason (CLAUDE.md hard rule 5).
    // PLACEHOLDER: POST /api/cases/{id}/target does not exist yet. On 404/405 the change is kept in this browser.
    setTarget: async (id, body) => {
      if (!body || !body.date || !body.reason || !body.reason.trim()) throw new Error('A new date and a reason are both required.');
      try {
        const res = await rest('POST', `/api/cases/${id}/target`, body);
        return Object.assign({ local: false }, res);
      } catch (e) {
        if (e.status && e.status !== 404 && e.status !== 405) throw e;
        const l = readLocal();
        (l.targets[id] = l.targets[id] || []).unshift({ date: body.date, reason: body.reason.trim(), at: new Date().toISOString() });
        localHistory(l, id, 'target_adjusted', `Target set to ${Ui.fmtDate(body.date)}. Reason: ${body.reason.trim()}`);
        writeLocal(l);
        return { local: true, date: body.date, reason: body.reason };
      }
    },

    // Decisions and target changes recorded in this browser (shown in the History tab).
    getLocalHistory: (id) => clone(readLocal().history[id] || []),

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

    decideAction: (actionId, body, caseId) => call('decideAction', [actionId, body], 'POST', `/api/actions/${actionId}/decision`, body, () => {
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
    }).then((res) => {
      // PLACEHOLDER: remember the decision in this browser until the backend persists it (see applyLocalDecisions).
      const l = readLocal();
      const state = (res && res.state) || (body.decision === 'approve' ? 'approved' : 'rejected');
      l.actions[actionId] = { state, edited_text: body.edited_text || null, at: new Date().toISOString() };
      if (caseId) localHistory(l, caseId, `action_${state}`, `${actionId}${body.edited_text ? ' (draft edited)' : ''}: ${state}, not sent automatically`);
      writeLocal(l);
      return res;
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

    resetMock: () => { try { sessionStorage.removeItem(STORE_KEY); localStorage.removeItem(LOCAL_KEY); } catch (e) { /* ignore */ } mock = null; },
  };

  window.PixelClient = Client;
})();
