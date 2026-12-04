type Rect = readonly [number, number, number, number];
type Sheets = Record<'props' | 'gait' | 'arrival' | 'seated', HTMLImageElement>;
type Brush = CanvasRenderingContext2D;

const rockers = [[29, 46, 406, 413], [515, 46, 392, 414], [31, 522, 429, 404]] as const;
const desk = [547, 589, 342, 311] as const;
const gait = [[29, 60, 394, 370], [509, 60, 394, 372], [27, 540, 405, 367], [507, 540, 411, 370]] as const;
const arrival = [[153, 188, 184, 224], [485, 80, 434, 332], [82, 517, 306, 398], [547, 517, 320, 398]] as const;
const seated = [[68, 33, 333, 410], [548, 33, 327, 410], [68, 524, 361, 399], [548, 514, 330, 409]] as const;
const beats = [0, 2, 1, 2, 3, 1];
const ground = 352;
const step = 900;
const reachDesk = 4400;
const releaseSeat = 4720;
const startSitting = 5270;
const startTyping = 5600;
const duration = 6500;
const parkedSeat = 719;
const workSeat = 690;

function cel(ctx: Brush, sheet: HTMLImageElement, rect: Rect, x: number, y: number, scale: number, angle = 0, pivot = rect[2] / 2) {
  const [sx, sy, w, h] = rect;
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(angle);
  ctx.drawImage(sheet, sx, sy, w, h, -pivot * scale, -h * scale, w * scale, h * scale);
  ctx.restore();
}

function pace(p: number) {
  const ramp = .12;
  if (p < ramp) return p * p / (2 * ramp * (1 - ramp));
  if (p > 1 - ramp) return 1 - (1 - p) ** 2 / (2 * ramp * (1 - ramp));
  return (p - ramp / 2) / (1 - ramp);
}

function walk(ctx: Brush, sheets: Sheets, x: number, stride: number) {
  const pose = Math.floor(stride) % gait.length;
  const rise = 3 * Math.abs(Math.sin(stride * Math.PI / 2));
  cel(ctx, sheets.gait, gait[pose], x, ground - rise, .535);
}

function draw(ctx: Brush, sheets: Sheets, t: number) {
  ctx.clearRect(0, 0, 960, 400);
  if (t < 340) {
    cel(ctx, sheets.props, rockers[0], 207, ground, .595);
    ctx.save();
    ctx.globalAlpha = .55 * (1 - t / 340);
    ctx.strokeStyle = '#855438';
    ctx.lineWidth = 1.7;
    ctx.lineCap = 'round';
    for (let i = 0; i < 2; i++) {
      const x = 232 + i * 6, y = 175 - i * 2;
      const wave = Math.sin(t / 300 + i * 1.6) * 2;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.bezierCurveTo(x + 5 + wave, y - 5, x - 4, y - 8, x + wave, y - 14);
      ctx.stroke();
    }
    ctx.restore();
  } else if (t < step) {
    const p = (t - 340) / (step - 340);
    cel(ctx, sheets.props, rockers[2], 213 + p * 5, ground, .595, -.035 * Math.sin(p * Math.PI));
  } else {
    const rebound = t - step;
    cel(ctx, sheets.props, rockers[1], 200, ground, .595, .045 * Math.exp(-rebound / 300) * Math.sin(rebound / 85));
  }

  cel(ctx, sheets.props, desk, 768, ground + 1, .505);
  if (t < reachDesk) {
    cel(ctx, sheets.arrival, arrival[0], parkedSeat, ground, .58);
    if (t >= step) {
      const p = pace((t - step) / (reachDesk - step));
      walk(ctx, sheets, 275 + 327 * p, 12 * p);
    }
  } else if (t < releaseSeat) {
    const p = pace((t - reachDesk) / (releaseSeat - reachDesk));
    cel(ctx, sheets.arrival, arrival[1], parkedSeat + (workSeat - parkedSeat) * p, ground, .58, 0, 347);
  } else if (t < startSitting) {
    const p = pace((t - releaseSeat) / (startSitting - releaseSeat));
    cel(ctx, sheets.arrival, arrival[0], workSeat, ground, .58);
    walk(ctx, sheets, 573 + 129 * p, .5 + 3.4 * p);
  } else if (t < startTyping) {
    const firstPose = (t - startSitting) / (startTyping - startSitting) < .58;
    cel(ctx, sheets.arrival, arrival[firstPose ? 2 : 3], workSeat, ground, .535, 0, firstPose ? 145 : 137);
  } else {
    const beat = Math.floor((t - startTyping) / 165) % beats.length;
    cel(ctx, sheets.seated, seated[beats[beat]], workSeat, ground, .525, 0, 150);
  }
}

const atlasCache = new Map<string, Promise<Sheets>>();

function loadSheets(folder: string): Promise<Sheets> {
  const cached = atlasCache.get(folder);
  if (cached) return cached;
  const names = ['props', 'gait', 'arrival', 'seated'] as const;
  const loading = Promise.all(names.map(async name => {
    const img = new Image();
    img.src = folder + name + '.webp';
    await img.decode();
    return [name, img] as const;
  })).then(entries => Object.fromEntries(entries) as Sheets).catch(error => {
    atlasCache.delete(folder);
    throw error;
  });
  atlasCache.set(folder, loading);
  return loading;
}

interface Trip {
  dialog: HTMLDialogElement;
  href: string;
  timer: number;
  frame: number;
  departing: boolean;
}

const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
let active: Trip | undefined;

function finish(trip: Trip) {
  if (active !== trip || trip.departing) return;
  trip.departing = true;
  clearTimeout(trip.timer);
  cancelAnimationFrame(trip.frame);
  window.location.assign(trip.href);
}

async function play(trip: Trip, ctx: Brush, folder: string) {
  try {
    const sheets = await loadSheets(folder);
    if (active !== trip || trip.departing) return;
    clearTimeout(trip.timer);
    trip.timer = window.setTimeout(() => finish(trip), duration + 1750);
    const start = performance.now();
    function tick(now: number) {
      if (active !== trip || trip.departing) return;
      const time = Math.min(Math.max(0, now - start), duration);
      draw(ctx, sheets, time);
      if (time >= duration) finish(trip);
      else trip.frame = requestAnimationFrame(tick);
    }
    tick(start);
  } catch {
    finish(trip);
  }
}

document.addEventListener('click', event => {
  if (!(event.target instanceof Element) || event.defaultPrevented) return;
  if (active && event.target.closest('[data-cat-skip]') && active.dialog.contains(event.target)) {
    event.preventDefault();
    finish(active);
    return;
  }
  const link = event.target.closest<HTMLAnchorElement>('a[data-tech-transition]');
  if (!link || link.dataset.techTransition === 'false' || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey ||
      link.hasAttribute('download') || (link.target && link.target !== '_self') ||
      link.origin !== location.origin || (link.pathname === location.pathname && link.search === location.search) ||
      reducedMotion.matches) return;
  if (active) { event.preventDefault(); return; }
  const dialog = document.querySelector<HTMLDialogElement>('dialog[data-cat-journey]');
  const canvas = dialog?.querySelector<HTMLCanvasElement>('canvas[data-cat-assets]');
  const ctx = canvas?.getContext('2d');
  const folder = canvas?.dataset.catAssets;
  if (!dialog || dialog.open || typeof dialog.showModal !== 'function' || !ctx || !folder) return;
  try {
    dialog.showModal();
  } catch {
    return;
  }
  event.preventDefault();
  ctx.clearRect(0, 0, 960, 400);
  const trip: Trip = { dialog, href: link.href, timer: 0, frame: 0, departing: false };
  active = trip;
  trip.timer = window.setTimeout(() => finish(trip), 4000);
  void play(trip, ctx, folder);
});

document.addEventListener('cancel', event => {
  if (!active || event.target !== active.dialog) return;
  event.preventDefault();
  finish(active);
}, true);

reducedMotion.addEventListener('change', () => {
  if (reducedMotion.matches && active) finish(active);
});

window.addEventListener('pagehide', () => {
  if (!active) return;
  clearTimeout(active.timer);
  cancelAnimationFrame(active.frame);
  if (active.dialog.open) active.dialog.close();
  active = undefined;
});
