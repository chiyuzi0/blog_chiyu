// 全站轻交互与手账动效：
// 1. 长文阅读进度细线
// 2. 吸顶导航滚落阴影 + 悬浮回顶部纸签
// 3. 滚动轻浮入场（渐进增强，尊重 prefers-reduced-motion）
// 4. 首页四栏目卡片纸面微倾
// 5. 友链小木牌阻尼钟摆晃动
// 6. 大橘猫轻戳弹跳与小气泡彩蛋
// 7. 全站正文数据表格自适应包裹与横向滚动提示

function prefersReducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

function initReadingProgress() {
  const bar = document.querySelector<HTMLElement>('[data-reading-progress]');
  if (!bar) return;

  let ticking = false;
  function update() {
    ticking = false;
    const scrollTop = window.scrollY;
    const maxScroll = document.documentElement.scrollHeight - window.innerHeight;
    const ratio = maxScroll > 0 ? Math.min(1, Math.max(0, scrollTop / maxScroll)) : 0;
    bar!.style.transform = `scaleX(${ratio})`;
  }

  window.addEventListener(
    'scroll',
    () => {
      if (!ticking) {
        ticking = true;
        requestAnimationFrame(update);
      }
    },
    { passive: true },
  );
  window.addEventListener('resize', update, { passive: true });
  update();
}

function initScrollChrome() {
  const header = document.querySelector<HTMLElement>('.header-shell');
  const backBtn = document.querySelector<HTMLButtonElement>('[data-back-to-top]');
  if (!header && !backBtn) return;

  if (backBtn) {
    backBtn.hidden = false;
    backBtn.addEventListener('click', () => {
      window.scrollTo({
        top: 0,
        behavior: prefersReducedMotion() ? 'auto' : 'smooth',
      });
    });
  }

  let ticking = false;
  function update() {
    ticking = false;
    const y = window.scrollY;
    header?.classList.toggle('is-scrolled', y > 18);
    backBtn?.classList.toggle('is-visible', y > 380);
  }

  window.addEventListener(
    'scroll',
    () => {
      if (!ticking) {
        ticking = true;
        requestAnimationFrame(update);
      }
    },
    { passive: true },
  );
  update();
}

function initScrollReveal() {
  if (prefersReducedMotion() || !('IntersectionObserver' in window)) return;

  const targets = Array.from(
    document.querySelectorAll<HTMLElement>(
      '[data-reveal], .latest, .museum-mini, .kitchen-mini, .recipe-card, .museum-card, .note-slip',
    ),
  );
  if (!targets.length) return;

  const vh = window.innerHeight;
  const pending: HTMLElement[] = [];

  targets.forEach((el, idx) => {
    const rect = el.getBoundingClientRect();
    // 首屏已在视口内的元素直接保持可见，避免闪烁
    if (rect.top < vh * 0.92) {
      el.classList.add('is-revealed');
      return;
    }
    el.setAttribute('data-reveal', '');
    el.style.setProperty('--reveal-delay', `${(idx % 4) * 55}ms`);
    pending.push(el);
  });

  if (!pending.length) return;
  document.documentElement.classList.add('has-reveal');

  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('is-revealed');
        observer.unobserve(entry.target);
      }
    },
    { threshold: 0.08, rootMargin: '0px 0px -24px 0px' },
  );

  pending.forEach((el) => observer.observe(el));
}

function initCardTilt() {
  if (prefersReducedMotion()) return;
  if (!window.matchMedia('(hover: hover) and (pointer: fine)').matches) return;

  const cards = document.querySelectorAll<HTMLElement>('.home-map .entry');
  cards.forEach((card) => {
    card.addEventListener('pointermove', (e) => {
      const rect = card.getBoundingClientRect();
      const px = (e.clientX - rect.left) / rect.width - 0.5;
      const py = (e.clientY - rect.top) / rect.height - 0.5;
      card.style.setProperty('--tilt-x', `${(-py * 6).toFixed(2)}deg`);
      card.style.setProperty('--tilt-y', `${(px * 6).toFixed(2)}deg`);
    });
    card.addEventListener('pointerleave', () => {
      card.style.removeProperty('--tilt-x');
      card.style.removeProperty('--tilt-y');
    });
  });
}

function initWoodPlaques() {
  if (prefersReducedMotion()) return;
  const plaques = document.querySelectorAll<HTMLElement>('[data-wood-plaque]');
  plaques.forEach((plaque) => {
    let timer: number | undefined;
    const triggerSwing = () => {
      plaque.classList.remove('is-swinging');
      void plaque.offsetWidth;
      plaque.classList.add('is-swinging');
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        plaque.classList.remove('is-swinging');
      }, 1080);
    };
    plaque.addEventListener('pointerenter', triggerSwing);
    plaque.addEventListener('focusin', triggerSwing);
  });
}

function initCatPoke() {
  const linesByMode: Record<string, string[]> = {
    rock: ['请坐，满饮此杯～', '摇啊摇，慢慢来～', '喵～歇会儿再看'],
    work: ['在写代码呢，别催～', '先跑一遍测试！', '喵，键盘暖和～'],
    chef: ['火候正好，马上出锅！', '今天吃点啥好呢～', '香迷糊了～'],
    curator: ['且容我端详一番～', '好物件，细品慢看', '先喝口茶再鉴赏～'],
  };

  const scenes = document.querySelectorAll<HTMLElement>('.cat-scene[data-cat-mode]');
  scenes.forEach((scene) => {
    const mode = scene.dataset.catMode;
    if (!mode || mode === 'journey') return;
    // 首页摇椅猫外层覆有「我来也」关于页跳转链接，保持直跳不抢点击
    if (scene.closest('.home-about')) return;

    scene.classList.add('is-interactive');
    let count = 0;
    let pokeTimer: number | undefined;

    scene.addEventListener('click', () => {
      const pool = linesByMode[mode] ?? ['喵～'];
      const text = pool[count % pool.length];
      count += 1;

      if (!prefersReducedMotion()) {
        scene.classList.remove('is-poked');
        void scene.offsetWidth;
        scene.classList.add('is-poked');
        window.clearTimeout(pokeTimer);
        pokeTimer = window.setTimeout(() => scene.classList.remove('is-poked'), 460);
      }

      scene.querySelector('.cat-bubble')?.remove();
      const bubble = document.createElement('span');
      bubble.className = 'cat-bubble';
      bubble.setAttribute('role', 'status');
      bubble.textContent = text;
      scene.appendChild(bubble);
      window.setTimeout(() => bubble.remove(), 1600);
    });
  });
}

function initResponsiveTables() {
  const tables = Array.from(document.querySelectorAll<HTMLTableElement>('.prose table'));
  if (tables.length === 0) return;

  type TableState = {
    block: HTMLElement;
    wrap: HTMLElement;
    bar: HTMLElement | null;
  };

  const states: TableState[] = [];

  for (const table of tables) {
    if (table.closest('.table-block')) continue;

    const firstRow = table.tHead?.rows[0] ?? table.rows[0];
    const cols = firstRow ? firstRow.cells.length : 0;
    const isWide = cols >= 6;

    // 统计各列最大字符长度，辅助区分短指标列与长说明列
    const maxColLen = new Array<number>(cols).fill(0);
    for (const row of Array.from(table.rows)) {
      Array.from(row.cells).forEach((cell, idx) => {
        const len = (cell.textContent ?? '').trim().length;
        if (idx < cols && len > maxColLen[idx]) maxColLen[idx] = len;
      });
    }

    const bodyRows = table.tBodies.length
      ? Array.from(table.tBodies).flatMap((tb) => Array.from(tb.rows))
      : Array.from(table.rows).slice(table.tHead ? 0 : 1);

    for (const row of bodyRows) {
      Array.from(row.cells).forEach((cell, idx) => {
        const text = (cell.textContent ?? '').trim();
        if (isWide) {
          if (text.length > 36) cell.classList.add('cell-wrap');
        } else {
          const shortLimit = idx === 0 ? 22 : 14;
          if (idx < cols && maxColLen[idx] <= shortLimit) {
            cell.classList.add('cell-nowrap');
          } else if (text.length > 24) {
            cell.classList.add('cell-prose');
          }
        }
      });
    }

    const block = document.createElement('div');
    block.className = isWide ? 'table-block is-wide' : 'table-block';
    block.dataset.cols = String(cols);

    const wrap = document.createElement('div');
    wrap.className = 'table-wrap';
    wrap.tabIndex = 0;

    table.parentNode?.insertBefore(block, table);
    wrap.appendChild(table);
    block.appendChild(wrap);

    states.push({ block, wrap, bar: null });
  }

  function sync(item: TableState) {
    const { block, wrap } = item;
    const maxScroll = wrap.scrollWidth - wrap.clientWidth;
    const scrollable = maxScroll > 4;
    block.classList.toggle('is-scrollable', scrollable);

    if (scrollable) {
      if (!item.bar) {
        const cols = block.dataset.cols;
        const bar = document.createElement('div');
        bar.className = 'table-scroll-bar';
        bar.innerHTML = `<span>${cols ? `共 ${cols} 列数据表` : '宽数据表'}</span><span>← 左右滑动查看完整内容 →</span>`;
        block.insertBefore(bar, wrap);
        item.bar = bar;
      }
      item.bar.hidden = false;
      block.classList.toggle('is-at-start', wrap.scrollLeft <= 2);
      block.classList.toggle('is-at-end', wrap.scrollLeft >= maxScroll - 2);
    } else {
      if (item.bar) item.bar.hidden = true;
      block.classList.add('is-at-start', 'is-at-end');
    }
  }

  for (const item of states) {
    item.wrap.addEventListener('scroll', () => sync(item), { passive: true });
    sync(item);
  }

  let resizeTimer: number | undefined;
  window.addEventListener(
    'resize',
    () => {
      window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(() => {
        for (const item of states) sync(item);
      }, 100);
    },
    { passive: true },
  );
}

initReadingProgress();
initScrollChrome();
initScrollReveal();
initCardTilt();
initWoodPlaques();
initCatPoke();
initResponsiveTables();
