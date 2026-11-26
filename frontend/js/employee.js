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
    get doneCount() { return this.c.checklist.filter((i) => i.state === 'done').length; },
    // Simple journey derived from the checklist (ids from the brief's 11-item checklist).
    get journey() {
      const st = (ids) => {
        const items = this.c.checklist.filter((i) => ids.includes(i.id));
        if (items.some((i) => i.state === 'blocked')) return 'blocked';
        if (items.length && items.every((i) => i.state === 'done')) return 'done';
        return 'todo';
      };
      const steps = [
        { label: 'Start confirmed', hint: 'date and movement', state: st([1]) },
        { label: 'Role and team', hint: 'project, contacts', state: st([2, 3]) },
        { label: 'Access', hint: 'accounts usable', state: st([4, 5]) },
        { label: 'Learning', hint: 'KT and practice', state: st([6, 7]) },
        { label: 'Readiness review', hint: 'technical owner', state: st([8, 9]) },
      ];
      const firstOpen = steps.findIndex((s) => s.state !== 'done');
      if (firstOpen >= 0 && steps[firstOpen].state === 'todo') steps[firstOpen].state = 'now';
      return steps;
    },
    // Employee's own actions first, then what they are waiting on.
    get pending() {
      return this.c.actions
        .filter((a) => a.state !== 'rejected')
        .sort((a, b) => (a.owner_role === 'Employee' ? -1 : 0) - (b.owner_role === 'Employee' ? -1 : 0));
    },

    stateLabel(s) { return { done: 'Done', now: 'In progress', blocked: 'Blocked', todo: 'Not started' }[s] || s; },
    stateClass(s) { return { done: 'pace-good', now: 'badge-plain', blocked: 'pace-bad', todo: 'pace-none' }[s] || 'pace-none'; },

    async copyPath(path) {
      try { await navigator.clipboard.writeText(path); } catch (e) { /* clipboard blocked */ }
      this.copied = path;
      setTimeout(() => { this.copied = null; }, 1500);
    },
  };
}
