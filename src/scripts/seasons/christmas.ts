// 圣诞节日交互控制：访客一键开关、首页圣诞树点击亮灯、轻量奶油飘雪

const TREE_LIT_KEY = "chiyu:season:christmas:tree-lit";

function isMuted(): boolean {
  return document.documentElement.dataset.seasonMuted === "true";
}

function prefersReducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** 访客手动开/关圣诞氛围（记住在 localStorage，跨页同步） */
function initSeasonToggle(onMuteChange: () => void) {
  const btn = document.querySelector<HTMLButtonElement>("[data-season-toggle]");
  if (!btn) return;

  const storageKey = btn.dataset.storageKey || "chiyu:season:christmas:muted";
  const textEl = btn.querySelector<HTMLElement>("[data-season-toggle-text]");

  function syncUI() {
    const muted = isMuted();
    btn!.setAttribute("aria-pressed", muted ? "false" : "true");
    btn!.setAttribute(
      "aria-label",
      muted ? (btn!.dataset.labelOff || "打开圣诞氛围") : (btn!.dataset.labelOn || "收起圣诞氛围"),
    );
    if (textEl) {
      textEl.textContent = muted ? "圣诞氛围 · 关" : "圣诞氛围 · 开";
    }
  }

  btn.addEventListener("click", () => {
    const nextMuted = !isMuted();
    if (nextMuted) {
      document.documentElement.dataset.seasonMuted = "true";
    } else {
      delete document.documentElement.dataset.seasonMuted;
    }
    try {
      localStorage.setItem(storageKey, nextMuted ? "1" : "0");
    } catch {
      // 隐私模式下忽略写入失败
    }
    syncUI();
    onMuteChange();
  });

  syncUI();
}

/** 首页手绘圣诞树：点击切换暖光灯串 + 轻微星芒彩蛋 */
function initTreeLights() {
  const treeBtn = document.querySelector<HTMLButtonElement>("[data-xmas-tree]");
  if (!treeBtn) return;

  const hintEl = treeBtn.querySelector<HTMLElement>("[data-xmas-tree-hint]");

  let lit = true;
  try {
    const saved = localStorage.getItem(TREE_LIT_KEY);
    if (saved === "0") lit = false;
  } catch {
    // 忽略存储读取异常
  }

  let sparkleTimer: number | undefined;

  function applyState(triggerSparkle: boolean) {
    treeBtn!.dataset.lit = lit ? "true" : "false";
    treeBtn!.setAttribute("aria-pressed", lit ? "true" : "false");
    if (hintEl) {
      hintEl.textContent = lit ? "暖灯已亮 · 点我切换" : "暖灯已关 · 点我点亮";
    }

    if (triggerSparkle && lit && !prefersReducedMotion()) {
      delete treeBtn!.dataset.sparkle;
      void treeBtn!.offsetWidth; // 重新触发轻量关键帧
      treeBtn!.dataset.sparkle = "true";
      window.clearTimeout(sparkleTimer);
      sparkleTimer = window.setTimeout(() => {
        delete treeBtn!.dataset.sparkle;
      }, 720);
    }
  }

  treeBtn.addEventListener("click", () => {
    lit = !lit;
    try {
      localStorage.setItem(TREE_LIT_KEY, lit ? "1" : "0");
    } catch {
      // 忽略存储写入异常
    }
    applyState(true);
  });

  applyState(false);
}

interface Flake {
  x: number;
  y: number;
  r: number;
  speedY: number;
  driftAmp: number;
  driftFreq: number;
  phase: number;
  alpha: number;
  warm: boolean;
}

/** 极克制的奶油色慢落飘雪：不遮挡正文，隐藏标签页或静音时自动停跑 */
function initSnowfall() {
  const canvas = document.querySelector<HTMLCanvasElement>("[data-xmas-snow]");
  if (!canvas) return () => {};

  const ctx = canvas.getContext("2d");
  if (!ctx) return () => {};

  let rafId = 0;
  let width = 0;
  let height = 0;
  let flakes: Flake[] = [];
  let running = false;

  function targetCount(): number {
    return window.innerWidth < 640 ? 12 : 22;
  }

  function createFlake(randomY: boolean): Flake {
    return {
      x: Math.random() * width,
      y: randomY ? Math.random() * height : -10 - Math.random() * 40,
      r: 1.7 + Math.random() * 2.5,
      speedY: 0.28 + Math.random() * 0.44,
      driftAmp: 0.22 + Math.random() * 0.42,
      driftFreq: 0.006 + Math.random() * 0.008,
      phase: Math.random() * Math.PI * 2,
      alpha: 0.38 + Math.random() * 0.36,
      warm: Math.random() < 0.28,
    };
  }

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas!.width = Math.round(width * dpr);
    canvas!.height = Math.round(height * dpr);
    ctx!.setTransform(dpr, 0, 0, dpr, 0, 0);

    const desired = targetCount();
    while (flakes.length < desired) flakes.push(createFlake(true));
    if (flakes.length > desired) flakes.length = desired;
  }

  function clear() {
    ctx!.clearRect(0, 0, width, height);
  }

  let tick = 0;
  function step() {
    if (!running) return;
    tick += 1;
    clear();

    for (const f of flakes) {
      f.y += f.speedY;
      f.x += Math.sin(tick * f.driftFreq + f.phase) * f.driftAmp;

      if (f.y > height + 12) {
        f.y = -8;
        f.x = Math.random() * width;
      } else if (f.x < -12) {
        f.x = width + 8;
      } else if (f.x > width + 12) {
        f.x = -8;
      }

      // 奶油白 / 淡暖金柔光雪点，贴合牛皮纸暖底
      const grad = ctx!.createRadialGradient(f.x, f.y, 0, f.x, f.y, f.r * 1.9);
      if (f.warm) {
        grad.addColorStop(0, `rgba(255, 241, 198, ${f.alpha})`);
        grad.addColorStop(1, "rgba(255, 241, 198, 0)");
      } else {
        grad.addColorStop(0, `rgba(255, 250, 238, ${f.alpha})`);
        grad.addColorStop(1, "rgba(255, 250, 238, 0)");
      }

      ctx!.beginPath();
      ctx!.fillStyle = grad;
      ctx!.arc(f.x, f.y, f.r * 1.9, 0, Math.PI * 2);
      ctx!.fill();
    }

    rafId = window.requestAnimationFrame(step);
  }

  function syncRunning() {
    const shouldRun =
      document.documentElement.dataset.season === "christmas" &&
      !isMuted() &&
      !prefersReducedMotion() &&
      document.visibilityState === "visible";

    if (shouldRun && !running) {
      running = true;
      resize();
      rafId = window.requestAnimationFrame(step);
    } else if (!shouldRun && running) {
      running = false;
      window.cancelAnimationFrame(rafId);
      clear();
    }
  }

  window.addEventListener("resize", () => {
    if (running) resize();
  }, { passive: true });
  document.addEventListener("visibilitychange", syncRunning);

  const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
  motionQuery.addEventListener("change", syncRunning);

  syncRunning();
  return syncRunning;
}

if (document.documentElement.dataset.season === "christmas") {
  const syncSnow = initSnowfall();
  initSeasonToggle(syncSnow);
  initTreeLights();
}
