/* employee.js - Screen 5: the employee's own onboarding page. */
function employeeView() {
  return {
    id: Ui.param('id'),
    meta: {},
    c: null,
    error: '',
    copied: null,

    async init() {
      if (!this.id) { this.error = 'No case id in the address (employee.html?id=ONB-002).'; return; }
      try {
        this.meta = await PixelClient.getMeta();
        this.c = await PixelClient.getCase(this.id);
      } catch (e) {
        this.error = 'Could not load your onboarding: ' + e.message;
      }
    },

    get firstName() { return (this.c.record.employee || '').split(' ')[0]; },
    get contactRows() {
      const k = this.c.contacts || {};
      return [
        { label: 'Role', value: this.c.role },
        { label: 'Project', value: this.c.record.project },
        { label: 'Line Manager', value: k.line_manager || this.c.record.manager },
        { label: 'Technical Lead', value: k.technical_lead },
        { label: 'KT Owner', value: k.kt_owner },
      ];
    },
    // Employee's own actions first, then what they are waiting on.
    get pending() {
      return this.c.actions
        .filter((a) => a.state !== 'rejected')
        .sort((a, b) => (a.owner_role === 'Employee' ? -1 : 0) - (b.owner_role === 'Employee' ? -1 : 0));
    },

    async copyPath(path) {
      try { await navigator.clipboard.writeText(path); } catch (e) { /* clipboard blocked */ }
      this.copied = path;
      setTimeout(() => { this.copied = null; }, 1500);
    },
  };
}
