// 技术手记与碎碎念专属轻交互：
// 1. 技术手记：极简文字标签筛选、侧边目录滚动高亮、代码块复制、示意图点击放大
// 2. 碎碎念：「随手抽一张」趣味茶签

function initTechFilter() {
  const root = document.querySelector<HTMLElement>('[data-tech-filter-root]');
  if (!root) return;

  const buttons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-tech-tag]'));
  const rows = Array.from(root.querySelectorAll<HTMLElement>('[data-tech-row]'));
  let active = 'all';

  function apply() {
    for (const row of rows) {
      const tags = (row.dataset.tags ?? '').split('|').filter(Boolean);
      row.hidden = active !== 'all' && !tags.includes(active);
    }
    for (const btn of buttons) {
      btn.setAttribute('aria-pressed', String((btn.dataset.techTag ?? 'all') === active));
    }
  }

  for (const btn of buttons) {
    btn.addEventListener('click', () => {
      const next = btn.dataset.techTag ?? 'all';
      active = next === active && next !== 'all' ? 'all' : next;
      apply();
    });
  }
}

function initTechTocSpy() {
  const toc = document.querySelector<HTMLElement>('[data-tech-toc]');
  if (!toc) return;

  const links = Array.from(toc.querySelectorAll<HTMLAnchorElement>('[data-toc-link]'));
  const targets = links
    .map((link) => {
      const id = link.dataset.tocLink;
      const el = id ? document.getElementById(id) : null;
      return el ? { link, el } : null;
    })
    .filter((item): item is { link: HTMLAnchorElement; el: HTMLElement } => item !== null);

  if (targets.length === 0) return;

  function setActive(activeLink: HTMLAnchorElement) {
    for (const { link } of targets) {
      link.classList.toggle('is-active', link === activeLink);
    }
  }

  let ticking = false;
  function onScroll() {
    ticking = false;
    const threshold = 132;
    let current = targets[0];
    for (const item of targets) {
      if (item.el.getBoundingClientRect().top <= threshold) {
        current = item;
      } else {
        break;
      }
    }
    setActive(current.link);
  }

  window.addEventListener(
    'scroll',
    () => {
      if (!ticking) {
        ticking = true;
        requestAnimationFrame(onScroll);
      }
    },
    { passive: true },
  );
  onScroll();
}

function initCodeCopyButtons() {
  const article = document.querySelector<HTMLElement>('[data-tech-article]');
  if (!article) return;

  const blocks = Array.from(article.querySelectorAll<HTMLPreElement>('.prose pre'));
  for (const pre of blocks) {
    const wrapper = document.createElement('div');
    wrapper.className = 'code-block-wrap';
    pre.parentNode?.insertBefore(wrapper, pre);
    wrapper.appendChild(pre);

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'code-copy-btn';
    btn.textContent = '复制';
    btn.addEventListener('click', async () => {
      const text = pre.innerText ?? pre.textContent ?? '';
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = '已复制';
        setTimeout(() => {
          btn.textContent = '复制';
        }, 1600);
      } catch {
        btn.textContent = '复制失败';
        setTimeout(() => {
          btn.textContent = '复制';
        }, 1600);
      }
    });
    wrapper.appendChild(btn);
  }
}

function initTechFigureLightbox() {
  const article = document.querySelector<HTMLElement>('[data-tech-article]');
  const dialog = document.querySelector<HTMLDialogElement>('[data-tech-lightbox]');
  if (!article || !dialog) return;

  const imgEl = dialog.querySelector<HTMLImageElement>('[data-tech-lb-img]');
  const captionEl = dialog.querySelector<HTMLElement>('[data-tech-lb-caption]');
  const closeBtn = dialog.querySelector<HTMLButtonElement>('[data-tech-lb-close]');
  if (!imgEl || !captionEl) return;

  const images = Array.from(article.querySelectorAll<HTMLImageElement>('.prose img'));
  for (const img of images) {
    img.classList.add('is-zoomable');
    img.setAttribute('tabindex', '0');
    img.setAttribute('role', 'button');
    img.setAttribute('aria-label', img.alt ? `放大查看：${img.alt}` : '放大查看示意图');
    const open = () => {
      imgEl.src = img.currentSrc || img.src;
      imgEl.alt = img.alt || '';
      captionEl.textContent = img.alt || '';
      captionEl.hidden = !img.alt;
      if (!dialog.open) dialog.showModal();
    };
    img.addEventListener('click', open);
    img.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        open();
      }
    });
  }

  closeBtn?.addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', (event) => {
    if (event.target === dialog) dialog.close();
  });
}

function initTeaDraw() {
  const wall = document.querySelector<HTMLElement>('[data-notes-wall]');
  if (!wall) return;

  const items = Array.from(wall.querySelectorAll<HTMLElement>('[data-note-item]'));
  const drawButtons = Array.from(wall.querySelectorAll<HTMLButtonElement>('[data-tea-draw]'));
  const fortuneBox = wall.querySelector<HTMLElement>('[data-tea-fortune]');
  const closeBtn = wall.querySelector<HTMLButtonElement>('[data-tea-close]');
  const linkEl = wall.querySelector<HTMLAnchorElement>('[data-tea-link]');
  const titleEl = wall.querySelector<HTMLElement>('[data-tea-title]');
  const excerptEl = wall.querySelector<HTMLElement>('[data-tea-excerpt]');

  if (items.length === 0 || !fortuneBox || !linkEl || !titleEl || !excerptEl) return;

  let lastIndex = -1;

  function drawOne() {
    let idx = Math.floor(Math.random() * items.length);
    if (items.length > 1 && idx === lastIndex) {
      idx = (idx + 1) % items.length;
    }
    lastIndex = idx;

    const chosen = items[idx];
    titleEl!.textContent = chosen.dataset.noteTitle ?? '';
    excerptEl!.textContent = chosen.dataset.noteExcerpt ?? '';
    linkEl!.href = chosen.dataset.noteHref ?? '#';
    fortuneBox!.hidden = false;
    fortuneBox!.classList.remove('is-pop');
    void fortuneBox!.offsetWidth;
    fortuneBox!.classList.add('is-pop');
  }

  for (const btn of drawButtons) {
    btn.addEventListener('click', drawOne);
  }
  closeBtn?.addEventListener('click', () => {
    fortuneBox.hidden = true;
  });
}

initTechFilter();
initTechTocSpy();
initCodeCopyButtons();
initTechFigureLightbox();
initTeaDraw();
