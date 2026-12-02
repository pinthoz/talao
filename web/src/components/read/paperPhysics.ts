// Paper physics for the sample receipts on the empty page.
//
// Each receipt is a rigid body on the table. Dragging pulls the point you
// grabbed towards the pointer with a damped spring, so the force acts off
// centre and turns the paper (grab a corner and it swings round). Let go and
// it slides on with its momentum until the table's friction stops it, and it
// bounces softly off the screen edges. A double click crumples it into a ball
// (lighter on friction, it rolls and bounces more); another smooths it out,
// keeping the folds. This works on the DOM directly, at 240 steps a second,
// outside React's rendering.
import { sound } from "../../lib/sound";

export interface ScrapSpec { x: string; y: string; r: string }

interface Body {
  node: HTMLElement; paper: HTMLElement; width: number; height: number;
  x: number; y: number; angle: number; vx: number; vy: number; va: number;
  held: { lx: number; ly: number; px: number; py: number; id: number } | null;
  crumpled: boolean; creased: boolean; inertia: number; ballRadius: number;
  folds?: string[]; unfoldTimer?: number;
}

const SPRING = 900;            // 1/s², pointer spring
const SPRING_DAMPING = 42;     // 1/s, on the grabbed point's velocity
const FLAT = { linear: 5.5, angular: 6, bounce: 0.35 };
const BALL = { linear: 1.7, angular: 1.5, bounce: 0.62 };
const HEADER = 70;

/** Start the physics on a .table element; returns a cleanup function. */
export function startTablePhysics(table: HTMLElement, specs: ScrapSpec[], isActive: () => boolean, still: boolean): () => void {
  let topZ = 1;
  let running = false;
  let last = 0;
  let stopped = false;
  const cleanups: (() => void)[] = [];

  const bodies: Body[] = [...table.querySelectorAll<HTMLElement>(".scrap")].map((node) => {
    const spec = specs[Number(node.dataset.index)];
    const paper = node.querySelector<HTMLElement>(".scrap-paper")!;
    const width = paper.offsetWidth || 190;
    const height = (paper.offsetHeight || 220) + 9; // with the torn edge
    const body: Body = {
      node, paper, width, height,
      x: (parseFloat(spec.x) / 100) * window.innerWidth + width / 2, // centre, px
      y: (parseFloat(spec.y) / 100) * window.innerHeight + height / 2,
      angle: (parseFloat(spec.r) * Math.PI) / 180,
      vx: 0, vy: 0, va: 0, held: null, crumpled: false, creased: false,
      inertia: (width * width + height * height) / 12, ballRadius: 40,
    };
    shapePaper(body);
    const dealt = () => paper.classList.add("dealt");
    paper.addEventListener("animationend", dealt, { once: true });
    return body;
  });

  function place(b: Body) {
    b.node.style.transform =
      `translate(${(b.x - b.width / 2).toFixed(1)}px, ${(b.y - b.height / 2).toFixed(1)}px) rotate(${b.angle.toFixed(4)}rad)`;
  }
  bodies.forEach(place);

  // One outline per state, all with the same angles, so clip-path morphs between
  // them: the flat sheet (the four corners are among the angles, so it stays
  // square), the crumpled ball, and the sheet smoothed out again, whose edges
  // keep small dents.
  function shapePaper(b: Body) {
    if (!b.paper.offsetWidth) return; // hidden (a phone)
    const w = b.paper.offsetWidth;
    const h = b.paper.offsetHeight + 9;
    const cx = w / 2;
    const cy = h / 2;
    const corners = [[w, h], [0, h], [0, 0], [w, 0]].map(([px, py]) => Math.atan2(py - cy, px - cx));
    const count = 56;
    const angles = [...Array.from({ length: count }, (_, i) => -Math.PI + (i / count) * 2 * Math.PI), ...corners]
      .sort((a, c) => a - c);
    const radius = 0.4 * Math.min(w, h);
    // big lumps, small irregularity, and now and then a corner where a fold sticks out
    const phase = Array.from({ length: 3 }, () => Math.random() * Math.PI * 2);
    const rough = angles.map(() => (Math.random() < 0.14 ? 1.07 + Math.random() * 0.05 : 0.96 + Math.random() * 0.05));
    const smooth = rough.map((value, i) => (rough[(i + rough.length - 1) % rough.length] + 2 * value + rough[(i + 1) % rough.length]) / 4);
    const flat: string[] = [];
    const ball: string[] = [];
    const dented: string[] = [];
    angles.forEach((theta, i) => {
      const cos = Math.cos(theta);
      const sin = Math.sin(theta);
      const reach = Math.min(Math.abs(cos) > 1e-6 ? cx / Math.abs(cos) : Infinity,
                             Math.abs(sin) > 1e-6 ? cy / Math.abs(sin) : Infinity);
      flat.push(`${(cx + cos * reach).toFixed(1)}px ${(cy + sin * reach).toFixed(1)}px`);
      const lumps = 1 + 0.07 * Math.sin(2 * theta + phase[0]) + 0.045 * Math.sin(3 * theta + phase[1])
        + 0.025 * Math.sin(5 * theta + phase[2]);
      const r = radius * lumps * (rough[i] > 1.06 ? rough[i] : smooth[i]);
      ball.push(`${(cx + cos * r).toFixed(1)}px ${(cy + sin * r).toFixed(1)}px`);
      const dent = reach * (1 - Math.random() * 0.025) - Math.random() * 1.5;
      dented.push(`${(cx + cos * dent).toFixed(1)}px ${(cy + sin * dent).toFixed(1)}px`);
    });
    b.paper.style.setProperty("--flat-shape", `polygon(${flat.join(",")})`);
    b.paper.style.setProperty("--ball-shape", `polygon(${ball.join(",")})`);
    b.paper.style.setProperty("--dented-shape", `polygon(${dented.join(",")})`);
    b.ballRadius = radius * 0.55;
  }

  // Folds: long lines, dark on one side and catching the light on the other;
  // some fan out from a point. Facets: overlapping half-planes a touch darker or
  // lighter, so the paper breaks into flat polygons that take the light differently.
  function addFolds(b: Body) {
    const fold = (angle: number, at: string, strength: number) =>
      `linear-gradient(${angle}deg, transparent calc(${at}% - 1.6px), rgba(0,0,0,${(0.12 * strength).toFixed(3)}) ${at}%, ` +
      `rgba(255,255,255,${(0.32 * strength).toFixed(3)}) calc(${at}% + .9px), transparent calc(${at}% + 3px))`;
    const added: string[] = [];
    for (let i = 0; i < 9; i += 1) added.push(fold(Math.round(Math.random() * 180), (8 + Math.random() * 84).toFixed(1), 0.7 + Math.random() * 0.6));
    const fan = Math.random() * 180;
    for (let i = 0; i < 4; i += 1) added.push(fold(Math.round(fan + i * (14 + Math.random() * 10)), (40 + Math.random() * 20).toFixed(1), 0.6));
    b.folds = [...(b.folds ?? []), ...added].slice(-30);
    const facets = (alpha: number) => Array.from({ length: 9 }, () => {
      const angle = Math.round(Math.random() * 360);
      const at = (25 + Math.random() * 50).toFixed(1);
      const tone = Math.random() < 0.55
        ? `rgba(0,0,0,${(alpha * (0.5 + Math.random() * 0.5)).toFixed(3)})`
        : `rgba(255,255,255,${(alpha * 1.5 * (0.5 + Math.random() * 0.5)).toFixed(3)})`;
      return `linear-gradient(${angle}deg, ${tone} ${at}%, transparent calc(${at}% + .5px))`;
    });
    b.paper.style.setProperty("--creases", b.folds.join(","));
    b.paper.style.setProperty("--facets", facets(0.12).join(","));
    b.paper.style.setProperty("--facets-soft", facets(0.035).join(","));
    b.paper.style.setProperty("--ball-turn", `${Math.round(Math.random() * 50 - 25)}deg`);
  }

  function crumple(b: Body) {
    b.crumpled = !b.crumpled;
    window.clearTimeout(b.unfoldTimer);
    if (b.crumpled) {
      shapePaper(b); // a new ball every time
      addFolds(b);
      b.creased = true;
      b.va += (Math.random() < 0.5 ? -1 : 1) * 9;
      sound.crumple();
      b.paper.classList.remove("unfolding");
    } else {
      b.va *= 0.2;
      sound.unfold();
      b.paper.classList.add("unfolding");
      b.unfoldTimer = window.setTimeout(() => b.paper.classList.remove("unfolding"), 700);
    }
    b.paper.classList.toggle("crumpled", b.crumpled);
    b.paper.classList.toggle("creased", b.creased && !b.crumpled);
    wake();
  }

  function step(dt: number): boolean {
    const width = window.innerWidth;
    const height = window.innerHeight;
    let moving = false;
    for (const b of bodies) {
      const kind = b.crumpled ? BALL : FLAT;
      let ax = 0;
      let ay = 0;
      let aa = 0;
      if (b.held) {
        const cos = Math.cos(b.angle);
        const sin = Math.sin(b.angle);
        const rx = b.held.lx * cos - b.held.ly * sin;
        const ry = b.held.lx * sin + b.held.ly * cos;
        // velocity of the grabbed point = centre velocity + spin × arm
        const pvx = b.vx - b.va * ry;
        const pvy = b.vy + b.va * rx;
        const fx = SPRING * (b.held.px - (b.x + rx)) - SPRING_DAMPING * pvx;
        const fy = SPRING * (b.held.py - (b.y + ry)) - SPRING_DAMPING * pvy;
        ax += fx;
        ay += fy;
        // a ball has no lever arm worth the name; a sheet turns about the grab
        if (!b.crumpled) aa += (rx * fy - ry * fx) / b.inertia;
        aa -= 4 * b.va; // the hand steadies it
      }
      b.vx += ax * dt;
      b.vy += ay * dt;
      b.va += aa * dt;
      const linear = Math.exp(-kind.linear * dt);
      b.vx *= linear;
      b.vy *= linear;
      if (b.crumpled && !b.held) {
        const roll = b.vx / Math.max(20, b.ballRadius); // rolling: spin follows speed
        b.va += (roll - b.va) * Math.min(1, 6 * dt);
      }
      b.va *= Math.exp(-kind.angular * dt);
      b.x += b.vx * dt;
      b.y += b.vy * dt;
      b.angle += b.va * dt;
      // the screen edges: the centre stays on screen, below the header
      const margin = b.crumpled ? b.ballRadius : 24;
      if (b.x < margin) { b.x = margin; b.vx = Math.abs(b.vx) * kind.bounce; }
      if (b.x > width - margin) { b.x = width - margin; b.vx = -Math.abs(b.vx) * kind.bounce; }
      if (b.y < HEADER + margin) { b.y = HEADER + margin; b.vy = Math.abs(b.vy) * kind.bounce; }
      if (b.y > height - margin) { b.y = height - margin; b.vy = -Math.abs(b.vy) * kind.bounce; }
      if (b.held || Math.hypot(b.vx, b.vy) > 1.5 || Math.abs(b.va) > 0.01) moving = true;
    }
    return moving;
  }

  function frame(now: number) {
    if (stopped || !isActive()) { running = false; return; }
    // A frame's timestamp can be a little earlier than the performance.now() taken
    // when the loop was woken; such a frame has nothing to simulate yet.
    if (now <= last) { requestAnimationFrame(frame); return; }
    let elapsed = Math.min(0.05, (now - last) / 1000);
    last = now;
    let moving = false;
    while (elapsed > 0) {
      const dt = Math.min(1 / 240, elapsed);
      moving = step(dt) || moving;
      elapsed -= dt;
    }
    bodies.forEach(place);
    if (moving) requestAnimationFrame(frame);
    else running = false;
  }

  function wake() {
    if (running || still || stopped) return;
    running = true;
    last = performance.now();
    requestAnimationFrame(frame);
  }

  bodies.forEach((b) => {
    const down = (event: PointerEvent) => {
      if (event.button !== 0 || still) return;
      event.preventDefault();
      try { b.paper.setPointerCapture(event.pointerId); } catch { /* synthetic pointer */ }
      // where the paper was grabbed, in its own (unrotated) frame
      const dx = event.clientX - b.x;
      const dy = event.clientY - b.y;
      const cos = Math.cos(-b.angle);
      const sin = Math.sin(-b.angle);
      b.held = { lx: dx * cos - dy * sin, ly: dx * sin + dy * cos, px: event.clientX, py: event.clientY, id: event.pointerId };
      if (b.crumpled) { b.held.lx = 0; b.held.ly = 0; }
      b.node.style.zIndex = String(++topZ);
      b.node.classList.add("held", "touched");
      wake();
    };
    const move = (event: PointerEvent) => {
      if (!b.held || event.pointerId !== b.held.id) return;
      b.held.px = event.clientX;
      b.held.py = event.clientY;
    };
    const release = (event: PointerEvent) => {
      if (!b.held || event.pointerId !== b.held.id) return;
      b.held = null;
      b.node.classList.remove("held");
      wake();
    };
    const doubleClick = (event: MouseEvent) => { event.preventDefault(); crumple(b); };
    b.paper.addEventListener("pointerdown", down);
    b.paper.addEventListener("pointermove", move);
    b.paper.addEventListener("pointerup", release);
    b.paper.addEventListener("pointercancel", release);
    b.paper.addEventListener("dblclick", doubleClick);
    cleanups.push(() => {
      b.paper.removeEventListener("pointerdown", down);
      b.paper.removeEventListener("pointermove", move);
      b.paper.removeEventListener("pointerup", release);
      b.paper.removeEventListener("pointercancel", release);
      b.paper.removeEventListener("dblclick", doubleClick);
      window.clearTimeout(b.unfoldTimer);
    });
  });

  const resize = () => { bodies.forEach((b) => { b.held = null; }); wake(); };
  window.addEventListener("resize", resize);
  cleanups.push(() => window.removeEventListener("resize", resize));

  // The outline (clip-path) is in pixels, and it also decides where a click lands:
  // measure again when the paper's size changes, e.g. once the web fonts arrive.
  const remeasure = (b: Body) => {
    const width = b.paper.offsetWidth;
    const height = b.paper.offsetHeight + 9;
    if (!width || (width === b.width && height === b.height)) return;
    b.x += (width - b.width) / 2; // keep the top-left corner where it was
    b.y += (height - b.height) / 2;
    b.width = width;
    b.height = height;
    b.inertia = (width * width + height * height) / 12;
    if (!b.crumpled) shapePaper(b);
    place(b);
  };
  const observer = new ResizeObserver(() => bodies.forEach(remeasure));
  bodies.forEach((b) => observer.observe(b.paper));
  void document.fonts?.ready.then(() => { if (!stopped) bodies.forEach(remeasure); });
  cleanups.push(() => observer.disconnect());

  return () => {
    stopped = true;
    cleanups.forEach((cleanup) => cleanup());
  };
}
