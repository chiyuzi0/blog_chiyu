// 博物志交互脚本：列表页品类/标签筛选 + 详情页高清全屏灯箱（支持图注、键盘左右翻页与 Esc 关闭）

function initMuseumFilters() {
  const root = document.querySelector<HTMLElement>('[data-museum-filter-root]');
  if (!root) return;

  const categoryButtons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-filter-category]'));
  const tagButtons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-filter-tag]'));
  const cards = Array.from(root.querySelectorAll<HTMLElement>('[data-museum-card]'));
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
      countNode.textContent = `共 ${visible} 件图录`;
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

interface LightboxSlide {
  src: string;
  alt: string;
  caption: string;
}

function initMuseumLightbox() {
  const article = document.querySelector<HTMLElement>('[data-museum-article]');
  const dialog = document.querySelector<HTMLDialogElement>('[data-museum-lightbox]');
  if (!article || !dialog) return;

  const imgEl = dialog.querySelector<HTMLImageElement>('[data-lb-img]');
  const captionEl = dialog.querySelector<HTMLElement>('[data-lb-caption]');
  const counterEl = dialog.querySelector<HTMLElement>('[data-lb-counter]');
  const prevBtn = dialog.querySelector<HTMLButtonElement>('[data-lb-prev]');
  const nextBtn = dialog.querySelector<HTMLButtonElement>('[data-lb-next]');
  const closeBtn = dialog.querySelector<HTMLButtonElement>('[data-lb-close]');
  if (!imgEl || !captionEl || !counterEl) return;

  // 收集封面图、图集与正文中的所有图片，统一纳入灯箱
  const triggers: HTMLElement[] = [];
  const slides: LightboxSlide[] = [];
  const seenImages = new Set<HTMLImageElement>();

  const explicitButtons = Array.from(article.querySelectorAll<HTMLButtonElement>('[data-lightbox-trigger]'));
  for (const btn of explicitButtons) {
    const innerImg = btn.querySelector<HTMLImageElement>('img');
    const src = btn.dataset.src || innerImg?.currentSrc || innerImg?.src || '';
    if (!src) continue;
    if (innerImg) seenImages.add(innerImg);
    const index = slides.length;
    slides.push({
      src,
      alt: btn.dataset.alt || innerImg?.alt || '',
      caption: btn.dataset.caption || innerImg?.alt || '',
    });
    triggers.push(btn);
    btn.addEventListener('click', () => openAt(index));
  }

  const proseImages = Array.from(article.querySelectorAll<HTMLImageElement>('.prose img'));
  for (const pImg of proseImages) {
    if (seenImages.has(pImg)) continue;
    seenImages.add(pImg);
    const index = slides.length;
    slides.push({
      src: pImg.currentSrc || pImg.src,
      alt: pImg.alt || '',
      caption: pImg.title || pImg.alt || '',
    });
    pImg.classList.add('is-zoomable');
    pImg.setAttribute('tabindex', '0');
    pImg.setAttribute('role', 'button');
    pImg.setAttribute('aria-label', pImg.alt ? `放大查看：${pImg.alt}` : '放大查看图片');
    pImg.addEventListener('click', () => openAt(index));
    pImg.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openAt(index);
      }
    });
    triggers.push(pImg);
  }

  if (slides.length === 0) return;

  let currentIndex = 0;

  function renderSlide() {
    const slide = slides[currentIndex];
    if (!slide || !imgEl || !captionEl || !counterEl) return;
    imgEl.src = slide.src;
    imgEl.alt = slide.alt;
    captionEl.textContent = slide.caption;
    captionEl.hidden = !slide.caption;
    counterEl.textContent = `${currentIndex + 1} / ${slides.length}`;

    const multiple = slides.length > 1;
    if (prevBtn) prevBtn.hidden = !multiple;
    if (nextBtn) nextBtn.hidden = !multiple;
  }

  function openAt(index: number) {
    currentIndex = ((index % slides.length) + slides.length) % slides.length;
    renderSlide();
    if (!dialog!.open) {
      dialog!.showModal();
    }
  }

  function step(delta: number) {
    if (slides.length <= 1) return;
    currentIndex = ((currentIndex + delta) % slides.length + slides.length) % slides.length;
    renderSlide();
  }

  prevBtn?.addEventListener('click', () => step(-1));
  nextBtn?.addEventListener('click', () => step(1));
  closeBtn?.addEventListener('click', () => dialog.close());

  dialog.addEventListener('click', (event) => {
    if (event.target === dialog) {
      dialog.close();
    }
  });

  dialog.addEventListener('keydown', (event) => {
    if (event.key === 'ArrowLeft') {
      event.preventDefault();
      step(-1);
    } else if (event.key === 'ArrowRight') {
      event.preventDefault();
      step(1);
    }
  });
}

initMuseumFilters();
initMuseumLightbox();
