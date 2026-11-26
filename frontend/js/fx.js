/* fx.js - cinematic 3D layer: warp starfield, 3D card entrance, mouse tilt, count-up numbers.
   Purely visual; it never touches data. Respects "reduce motion" OS settings. */
(function () {
  const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ---------- 3D starfield behind the page ----------
  function starfield() {
    const cv = document.createElement('canvas');
    cv.id = 'fx-stars';
    document.body.prepend(cv);
    const ctx = cv.getContext('2d');
    let w, h, stars;
    const N = 260, SPEED = reduce ? 0 : 0.0016;
    const mouse = { x: 0, y: 0 };
    const reset = (s) => { s.x = (Math.random() - 0.5) * 2; s.y = (Math.random() - 0.5) * 2; s.z = Math.random() * 0.9 + 0.1; return s; };
    function size() {
      w = cv.width = innerWidth * devicePixelRatio; h = cv.height = innerHeight * devicePixelRatio;
      cv.style.width = innerWidth + 'px'; cv.style.height = innerHeight + 'px';
    }
    size(); addEventListener('resize', size);
    addEventListener('mousemove', (e) => { mouse.x = (e.clientX / innerWidth - 0.5); mouse.y = (e.clientY / innerHeight - 0.5); });
    stars = Array.from({ length: N }, () => reset({}));
    const colors = ['#a5b4fc', '#c4b5fd', '#e0e7ff', '#93c5fd', '#ffffff'];
    stars.forEach((s, i) => { s.c = colors[i % colors.length]; });
    (function frame() {
      ctx.clearRect(0, 0, w, h);
      const cx = w / 2 - mouse.x * 60 * devicePixelRatio, cy = h / 2 - mouse.y * 60 * devicePixelRatio;
      for (const s of stars) {
        s.z -= SPEED;
        if (s.z <= 0.02) reset(s), (s.z = 1);
        const k = 0.5 / s.z;
        const x = cx + s.x * k * w * 0.5, y = cy + s.y * k * h * 0.5;
        if (x < 0 || x > w || y < 0 || y > h) { reset(s); s.z = 1; continue; }
        const r = Math.max(0.4, (1 - s.z) * 2.4) * devicePixelRatio;
        ctx.globalAlpha = Math.min(1, (1 - s.z) * 1.4);
        ctx.fillStyle = s.c;
        ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
      }
      ctx.globalAlpha = 1;
      if (!reduce) requestAnimationFrame(frame);
    })();
  }

  // ---------- mouse tilt on .tilt elements (event delegation, works for Alpine-rendered nodes) ----------
  function tilt() {
    if (reduce) return;
    let current = null;
    document.addEventListener('mousemove', (e) => {
      const el = e.target.closest && e.target.closest('.tilt');
      if (current && current !== el) { current.style.transform = ''; current.style.setProperty('--gx', '50%'); current = null; }
      if (!el) return;
      current = el;
      const r = el.getBoundingClientRect();
      const px = (e.clientX - r.left) / r.width, py = (e.clientY - r.top) / r.height;
      const max = parseFloat(el.dataset.tilt || 5);
      el.style.transform = `perspective(900px) rotateX(${(0.5 - py) * max}deg) rotateY(${(px - 0.5) * max}deg) translateZ(6px)`;
      el.style.setProperty('--gx', `${px * 100}%`);
      el.style.setProperty('--gy', `${py * 100}%`);
    });
    document.addEventListener('mouseleave', () => { if (current) current.style.transform = ''; });
  }

  // ---------- count-up for [data-count] when the number changes ----------
  window.countUp = function (el, to) {
    if (reduce) { el.textContent = to; return; }
    const from = parseInt(el.dataset.shown || '0', 10), start = performance.now(), dur = 900;
    el.dataset.shown = to;
    (function step(t) {
      const p = Math.min(1, (t - start) / dur), e = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.round(from + (to - from) * e);
      if (p < 1) requestAnimationFrame(step);
    })(start);
  };

  document.addEventListener('DOMContentLoaded', () => {
    document.body.classList.add('cinema');
    starfield();
    tilt();
  });
})();
