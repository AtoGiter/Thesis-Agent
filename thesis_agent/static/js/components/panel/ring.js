// The state ring around the talk button: one <canvas>, 96 ticks. Colours come from the panel tokens (accent and
// edge), read on every frame so a theme switch applies at once. States: ready (breathing), listening (waveform
// ripple), thinking (rotating comet), speaking (outward ripple), confirm (full ring, slow pulse), error (dashed
// outline, slow blink). With prefers-reduced-motion the ring is drawn once per state change and stays still;
// the state then shows by the symbol in the button only. `data-state` and `data-animating` are set for tests.
const TICKS = 96;
const DESIGN = 600;  // the drawing is laid out on a 600-unit square and scaled to the canvas

export function mountRing(canvas) {
  const ctx = canvas.getContext("2d");
  const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const t0 = performance.now();
  let state = "ready";
  let raf = 0;

  function token(name) { return getComputedStyle(canvas).getPropertyValue(name).trim(); }

  function fit() {
    const box = canvas.getBoundingClientRect();
    const px = Math.round((box.width || DESIGN / 2) * (window.devicePixelRatio || 1));
    if (canvas.width !== px || canvas.height !== px) { canvas.width = px; canvas.height = px; }
    return px;
  }

  function draw(now) {
    const size = fit();
    const k = size / DESIGN, c = size / 2, t = (now - t0) / 1000;
    const acc = token("--panel-accent"), dim = token("--panel-edge");
    ctx.clearRect(0, 0, size, size);
    ctx.save();
    // soft accent glow behind the ring, stronger while active
    const glow = ctx.createRadialGradient(c, c, 90 * k, c, c, 290 * k);
    glow.addColorStop(0, acc);
    glow.addColorStop(1, "transparent");
    ctx.globalAlpha = state === "ready" || state === "error" ? 0.06 : 0.18;
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, size, size);
    const blink = state === "error" ? 0.55 + 0.45 * Math.cos(t * Math.PI) : 1;  // a slow blink (2 s)
    for (let i = 0; i < TICKS; i++) {
      const a = (i / TICKS) * Math.PI * 2 - Math.PI / 2;
      let len = 14, lit = false, alpha = 0.55;
      if (state === "ready") { len = 12 + 2 * Math.sin(t * 1.2 + i * 0.3); alpha = 0.5 + 0.15 * Math.sin(t + i * 0.1); }
      else if (state === "listening") { len = 12 + 30 * Math.abs(Math.sin(t * 4 + i * 0.55) * Math.sin(t * 1.7 + i * 0.21)); lit = true; alpha = 0.9; }
      else if (state === "thinking") {
        const head = ((t * 0.9) % 1) * TICKS, d = (i - head + TICKS) % TICKS;
        lit = d < 26; len = lit ? 12 + (26 - d) * 0.9 : 10; alpha = lit ? 1 - d / 30 : 0.35;
      } else if (state === "speaking") { len = 12 + 26 * Math.abs(Math.sin(t * 5 + i * 0.8) * Math.cos(t * 2.3 + i * 0.35)); lit = true; alpha = 0.9; }
      else if (state === "confirm") { len = 16; lit = true; alpha = 0.65 + 0.3 * Math.sin(t * 2); }
      else if (state === "error") { len = 10; alpha = 0.6 * blink; }
      ctx.globalAlpha = Math.max(0, Math.min(1, alpha));
      ctx.strokeStyle = lit ? acc : dim;
      ctx.lineWidth = 3 * k;
      ctx.lineCap = "round";
      ctx.shadowColor = acc;
      ctx.shadowBlur = lit ? 10 * k : 0;
      const r0 = 152 * k;
      ctx.beginPath();
      ctx.moveTo(c + Math.cos(a) * r0, c + Math.sin(a) * r0);
      ctx.lineTo(c + Math.cos(a) * (r0 + len * k), c + Math.sin(a) * (r0 + len * k));
      ctx.stroke();
    }
    if (state === "error") {  // a dashed outline: the error is a shape, not a third colour
      ctx.globalAlpha = blink;
      ctx.shadowBlur = 0;
      ctx.strokeStyle = dim;
      ctx.lineWidth = 2 * k;
      ctx.setLineDash([10 * k, 8 * k]);
      ctx.beginPath();
      ctx.arc(c, c, 182 * k, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.restore();
  }

  function frame(now) { draw(now); raf = requestAnimationFrame(frame); }

  function schedule() {
    cancelAnimationFrame(raf);
    raf = 0;
    if (motion.matches) { canvas.dataset.animating = "0"; draw(t0); }
    else { canvas.dataset.animating = "1"; raf = requestAnimationFrame(frame); }
  }
  motion.addEventListener("change", schedule);
  canvas.dataset.state = state;
  schedule();
  return {
    set(next) {
      if (next === state) return;
      state = next;
      canvas.dataset.state = next;
      schedule();
    },
    redraw: schedule,  // after a theme change (a still ring must pick up the new colours)
    destroy() { cancelAnimationFrame(raf); raf = 0; motion.removeEventListener("change", schedule); },
  };
}
