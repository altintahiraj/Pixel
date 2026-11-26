// Thin API client. All pages call the backend through this file.
const api = {
  async _get(path) { const r = await fetch(path); if (!r.ok) throw new Error(path + " " + r.status); return r.json(); },
  async _post(path, body) {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error(path + " " + r.status); return r.json();
  },
  meta: () => api._get("/api/meta"),
  cases: () => api._get("/api/cases"),
  caseDetail: (id) => api._get(`/api/cases/${id}`),
  audit: (id) => api._get(`/api/cases/${id}/audit`),
  previewEvidence: (id, body) => api._post(`/api/cases/${id}/evidence/preview`, body),   // {text, from_role, date}
  saveEvidence: (id, body) => api._post(`/api/cases/${id}/evidence`, body),
  decideAction: (actionId, body) => api._post(`/api/actions/${actionId}/decision`, body), // {decision, edited_text?}
  decideReadiness: (id, body) => api._post(`/api/cases/${id}/readiness`, body),          // {decision, level?, reason?}
};
