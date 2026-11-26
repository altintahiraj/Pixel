/* galaxy.js - "Evidence galaxy": every case is a star on a rotating 3D sphere, coloured by its
   evidence status; every flag is a satellite orbiting it. Drag to rotate, hover for details,
   click to open the case. Pure canvas, no libraries. */
(function () {
  const STATUS_COLOR = { 'Blocked': '#ef4444', "Can't judge yet": '#94a3b8', 'Ready': '#10b981', 'Independent': '#10b981' };
  const FLAG_COLOR = { BLOCKED: '#ef4444', UNANSWERED: '#f87171', CONFLICT: '#fbbf24', STALE: '#fb923c', MISSING: '#cbd5e1' };
  const colorOf = (s) => STATUS_COLOR[s] || '#f59e0b';

  function hexToRgb(h) { const n = parseInt(h.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
  const rgba = (h, a) => { const [r, g, b] = hexToRgb(h); return `rgba(${r},${g},${b},${a})`; };

  function mount(canvas, tooltip, cases, onOpen) {
    const ctx = canvas.getContext('2d');
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const N = cases.length, golden = Math.PI * (3 - Math.sqrt(5));
    const nodes = cases.map((c, i) => {
      const y = N === 1 ? 0 : 1 - (i / (N - 1)) * 2, r = Math.sqrt(1 - y * y), th = golden * i;
      return { c, x: Math.cos(th) * r, y, z: Math.sin(th) * r, color: colorOf(c.evidence_status),
        urgent: (c.flags || []).some((f) => f.type === 'BLOCKED' || f.type === 'UNANSWERED'), dim: 0, p: null };
    });
    let rotY = 0.6, rotX = -0.25, velY = reduce ? 0 : 0.0025, drag = null, hover = null, t = 0, dpr = 1, W = 0, H = 0;
    let dimFn = () => false;

    function size() {
      dpr = devicePixelRatio || 1;
      W = canvas.clientWidth; H = canvas.clientHeight;
      canvas.width = W * dpr; canvas.height = H * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    size(); addEventListener('resize', size);

    function project(x, y, z) {
      // rotate around Y, then X
      const cy = Math.cos(rotY), sy = Math.sin(rotY), cx = Math.cos(rotX), sx = Math.sin(rotX);
      let X = x * cy + z * sy, Z = -x * sy + z * cy;
      let Y = y * cx - Z * sx; Z = y * sx + Z * cx;
      const R = Math.min(W, H) * 0.36, f = 2.6, s = f / (f + Z);
      return { x: W / 2 + X * R * s, y: H / 2 + Y * R * s, z: Z, s };
    }

    function draw() {
      t += 1;
      if (!drag) rotY += velY;
      ctx.clearRect(0, 0, W, H);

      // core glow
      const g = ctx.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, Math.min(W, H) * 0.45);
      g.addColorStop(0, 'rgba(129,140,248,.28)'); g.addColorStop(1, 'rgba(129,140,248,0)');
      ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);

      // orbit rings
      ctx.lineWidth = 1;
      for (let k = 0; k < 3; k++) {
        ctx.beginPath();
        for (let a = 0; a <= 64; a++) {
          const ang = (a / 64) * Math.PI * 2;
          const tilt = k * 1.05;
          const p = project(Math.cos(ang), Math.sin(ang) * Math.sin(tilt), Math.sin(ang) * Math.cos(tilt));
          a ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y);
        }
        ctx.strokeStyle = 'rgba(165,180,252,.12)'; ctx.stroke();
      }

      nodes.forEach((n) => { n.p = project(n.x, n.y, n.z); n.dim += ((dimFn(n.c) ? 1 : 0) - n.dim) * 0.12; });
      const order = [...nodes].sort((a, b) => b.p.z - a.p.z);

      // spokes from core
      order.forEach((n) => {
        ctx.beginPath(); ctx.moveTo(W / 2, H / 2); ctx.lineTo(n.p.x, n.p.y);
        ctx.strokeStyle = rgba(n.color, (0.18 - n.p.z * 0.08) * (1 - n.dim * 0.8)); ctx.stroke();
      });

      order.forEach((n) => {
        const a = (0.55 + (1 - n.p.z) * 0.25) * (1 - n.dim * 0.8);
        const pulse = n.urgent && !reduce ? 1 + Math.sin(t / 12) * 0.25 : 1;
        const rad = (7 + (n === hover ? 4 : 0)) * n.p.s * pulse;
        // halo
        const h = ctx.createRadialGradient(n.p.x, n.p.y, 0, n.p.x, n.p.y, rad * 4);
        h.addColorStop(0, rgba(n.color, 0.55 * a)); h.addColorStop(1, rgba(n.color, 0));
        ctx.fillStyle = h; ctx.beginPath(); ctx.arc(n.p.x, n.p.y, rad * 4, 0, Math.PI * 2); ctx.fill();
        // star
        ctx.fillStyle = rgba(n.color, Math.min(1, a + 0.2));
        ctx.beginPath(); ctx.arc(n.p.x, n.p.y, rad, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = `rgba(255,255,255,${0.8 * a})`;
        ctx.beginPath(); ctx.arc(n.p.x - rad * 0.3, n.p.y - rad * 0.3, rad * 0.35, 0, Math.PI * 2); ctx.fill();
        // satellites = flags
        const flags = n.c.flags || [];
        flags.forEach((f, j) => {
          const ang = (reduce ? 0 : t / (40 + j * 7)) + (j / flags.length) * Math.PI * 2;
          const orbit = (rad * 2.1 + j * 2.2);
          const sx = n.p.x + Math.cos(ang) * orbit, sy = n.p.y + Math.sin(ang) * orbit * 0.45;
          ctx.fillStyle = rgba(FLAG_COLOR[f.type] || '#cbd5e1', 0.95 * a);
          ctx.beginPath(); ctx.arc(sx, sy, (f.type === 'BLOCKED' || f.type === 'UNANSWERED' ? 2.6 : 1.8) * n.p.s, 0, Math.PI * 2); ctx.fill();
        });
        // label for front-facing stars
        if (n.p.z < 0.1 || n === hover) {
          ctx.font = `${n === hover ? 600 : 500} ${Math.round(11 * n.p.s)}px Inter, system-ui, sans-serif`;
          ctx.fillStyle = `rgba(224,231,255,${(n === hover ? 1 : 0.75) * a})`;
          ctx.textAlign = 'center';
          ctx.fillText(n.c.employee.split(' ')[0], n.p.x, n.p.y + rad + 16 * n.p.s);
        }
      });

      requestAnimationFrame(draw);
    }

    function pick(e) {
      const r = canvas.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      let best = null, bd = 22;
      nodes.forEach((n) => { if (!n.p) return; const d = Math.hypot(n.p.x - mx, n.p.y - my); if (d < bd && n.p.z < 0.6) { bd = d; best = n; } });
      return { node: best, mx, my };
    }

    canvas.addEventListener('pointerdown', (e) => { drag = { x: e.clientX, y: e.clientY, moved: 0 }; canvas.setPointerCapture(e.pointerId); });
    canvas.addEventListener('pointermove', (e) => {
      if (drag) {
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        drag.moved += Math.abs(dx) + Math.abs(dy);
        rotY += dx * 0.008; rotX = Math.max(-1.2, Math.min(1.2, rotX + dy * 0.006));
        drag.x = e.clientX; drag.y = e.clientY;
        return;
      }
      const { node, mx, my } = pick(e);
      hover = node;
      canvas.style.cursor = node ? 'pointer' : 'grab';
      if (node) {
        const c = node.c, flags = [...new Set((c.flags || []).map((f) => f.type))];
        tooltip.innerHTML = `<div class="font-semibold">${Ui.escape(c.employee)}</div>
          <div class="text-[11px] text-slate-500">${Ui.escape(c.case_id)} · ${Ui.escape(c.project || 'no project')}</div>
          <div class="mt-1 text-[11px]">Evidence says <b style="color:${node.color}">${Ui.escape(c.evidence_status)}</b></div>
          <div class="text-[11px] text-slate-500">${flags.map(Ui.escape).join(' · ')}</div>`;
        tooltip.style.left = `${mx + 14}px`; tooltip.style.top = `${my + 14}px`; tooltip.style.opacity = 1;
      } else tooltip.style.opacity = 0;
    });
    canvas.addEventListener('pointerup', (e) => {
      const wasClick = drag && drag.moved < 6; drag = null;
      if (wasClick) { const { node } = pick(e); if (node) onOpen(node.c); }
    });
    canvas.addEventListener('pointerleave', () => { hover = null; tooltip.style.opacity = 0; });

    requestAnimationFrame(draw);
    return { setDim(fn) { dimFn = fn || (() => false); } };
  }

  window.Galaxy = { mount };
})();
