// 私厨页面交互脚本：列表页分类/口味标签筛选、详情页备料清单勾选与持久化、厨房防息屏（Wake Lock API）

function initRecipeFilters() {
  const root = document.querySelector<HTMLElement>('[data-recipe-filter-root]');
  if (!root) return;

  const categoryButtons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-filter-category]'));
  const tagButtons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-filter-tag]'));
  const cards = Array.from(root.querySelectorAll<HTMLElement>('[data-recipe-card]'));
  const countNode = root.querySelector<HTMLElement>('[data-filter-count]');
  const emptyNode = root.querySelector<HTMLElement>('[data-filter-empty]');
  const resetButton = root.querySelector<HTMLButtonElement>('[data-filter-reset]');

  let activeCategory = 'all';
  let activeTag = 'all';

  function applyFilter() {
    let visible = 0;

    for (const card of cards) {
      const cardCategory = card.dataset.category ?? '';
      const cardTags = (card.dataset.tags ?? '').split('|').filter(Boolean);
      const matchCategory = activeCategory === 'all' || cardCategory === activeCategory;
      const matchTag = activeTag === 'all' || cardTags.includes(activeTag);
      const show = matchCategory && matchTag;
      card.hidden = !show;
      if (show) visible += 1;
    }

    for (const btn of categoryButtons) {
      btn.setAttribute('aria-pressed', String((btn.dataset.filterCategory ?? 'all') === activeCategory));
    }
    for (const btn of tagButtons) {
      btn.setAttribute('aria-pressed', String((btn.dataset.filterTag ?? 'all') === activeTag));
    }

    if (countNode) {
      countNode.textContent = `共 ${visible} 道菜谱`;
    }
    if (emptyNode) {
      emptyNode.hidden = visible > 0;
    }
  }

  for (const btn of categoryButtons) {
    btn.addEventListener('click', () => {
      activeCategory = btn.dataset.filterCategory ?? 'all';
      applyFilter();
    });
  }

  for (const btn of tagButtons) {
    btn.addEventListener('click', () => {
      const next = btn.dataset.filterTag ?? 'all';
      activeTag = activeTag === next ? 'all' : next;
      applyFilter();
    });
  }

  resetButton?.addEventListener('click', () => {
    activeCategory = 'all';
    activeTag = 'all';
    applyFilter();
  });

  applyFilter();
}

function initIngredientChecklist() {
  const container = document.querySelector<HTMLElement>('[data-ingredient-checklist]');
  if (!container) return;

  const recipeKey = container.dataset.recipeKey;
  const storageKey = recipeKey ? `chiyu-kitchen-checked:${recipeKey}` : '';
  const checkboxes = Array.from(container.querySelectorAll<HTMLInputElement>('input[type="checkbox"][data-item-key]'));
  const progressNode = container.querySelector<HTMLElement>('[data-checklist-progress]');
  const clearButton = container.querySelector<HTMLButtonElement>('[data-checklist-clear]');

  function loadSaved(): Set<string> {
    if (!storageKey) return new Set();
    try {
      const raw = localStorage.getItem(storageKey);
      if (!raw) return new Set();
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? new Set(parsed.filter((v): v is string => typeof v === 'string')) : new Set();
    } catch {
      return new Set();
    }
  }

  function saveCurrent() {
    if (!storageKey) return;
    try {
      const checkedKeys = checkboxes.filter((cb) => cb.checked).map((cb) => cb.dataset.itemKey ?? '');
      if (checkedKeys.length === 0) {
        localStorage.removeItem(storageKey);
      } else {
        localStorage.setItem(storageKey, JSON.stringify(checkedKeys));
      }
    } catch {
      // 忽略隐私模式下 localStorage 限制
    }
  }

  function syncUI() {
    const total = checkboxes.length;
    const done = checkboxes.filter((cb) => cb.checked).length;
    if (progressNode) {
      progressNode.textContent = `已备好 ${done} / ${total}`;
    }
    if (clearButton) {
      clearButton.hidden = done === 0;
    }
  }

  const saved = loadSaved();
  for (const cb of checkboxes) {
    const key = cb.dataset.itemKey ?? '';
    if (saved.has(key)) {
      cb.checked = true;
    }
    cb.addEventListener('change', () => {
      saveCurrent();
      syncUI();
    });
  }

  clearButton?.addEventListener('click', () => {
    for (const cb of checkboxes) {
      cb.checked = false;
    }
    saveCurrent();
    syncUI();
  });

  syncUI();
}

interface WakeLockSentinelLike extends EventTarget {
  released: boolean;
  release(): Promise<void>;
}

interface NavigatorWithWakeLock extends Navigator {
  wakeLock?: {
    request(type: 'screen'): Promise<WakeLockSentinelLike>;
  };
}

function initWakeLockToggle() {
  const button = document.querySelector<HTMLButtonElement>('[data-wake-lock]');
  if (!button) return;

  const nav = navigator as NavigatorWithWakeLock;
  if (!nav.wakeLock || typeof nav.wakeLock.request !== 'function') {
    button.hidden = true;
    return;
  }

  button.hidden = false;
  const labelNode = button.querySelector<HTMLElement>('[data-wake-lock-label]');
  let desired = false;
  let sentinel: WakeLockSentinelLike | null = null;

  function renderState(active: boolean, note?: string) {
    button.setAttribute('aria-pressed', String(active));
    button.classList.toggle('is-active', active);
    if (labelNode) {
      labelNode.textContent = note ?? (active ? '防息屏已开启' : '做饭防息屏');
    }
  }

  async function acquire() {
    if (!nav.wakeLock) return;
    try {
      const lock = await nav.wakeLock.request('screen');
      sentinel = lock;
      renderState(true);
      lock.addEventListener('release', () => {
        if (sentinel === lock) {
          sentinel = null;
          if (!desired) {
            renderState(false);
          }
        }
      });
    } catch {
      desired = false;
      renderState(false, '当前环境不支持常亮');
    }
  }

  async function release() {
    desired = false;
    const current = sentinel;
    sentinel = null;
    renderState(false);
    if (current && !current.released) {
      try {
        await current.release();
      } catch {
        // 忽略释放异常
      }
    }
  }

  button.addEventListener('click', () => {
    if (desired) {
      void release();
    } else {
      desired = true;
      void acquire();
    }
  });

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible' && desired && !sentinel) {
      void acquire();
    }
  });

  window.addEventListener('pagehide', () => {
    if (sentinel) {
      void release();
    }
  });
}

initRecipeFilters();
initIngredientChecklist();
initWakeLockToggle();
