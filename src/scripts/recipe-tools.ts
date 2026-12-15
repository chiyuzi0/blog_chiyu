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

const TRAD_TO_SIMP: Record<string, string> = {
  '鷄': '鸡', '雞': '鸡', '鴨': '鸭', '鵝': '鹅', '鴿': '鸽', '鵪': '鹌', '鶉': '鹑', '鷓': '鹧', '鴣': '鸪', '雛': '雏',
  '魚': '鱼', '蝦': '虾', '鮑': '鲍', '鱔': '鳝', '鰻': '鳗', '鱸': '鲈', '鱖': '鳜', '鯽': '鲫', '鯿': '鳊', '鯉': '鲤',
  '鯧': '鲳', '鰱': '鲢', '鰍': '鳅', '鮰': '鮰', '鱘': '鲟', '魴': '鲂', '鯪': '鲮', '蟶': '蛏', '蠔': '蚝', '貝': '贝',
  '豬': '猪', '腸': '肠', '腦': '脑', '腳': '脚', '頭': '头', '頸': '颈', '腰': '腰', '臟': '脏', '臘': '腊', '燻': '熏',
  '燉': '炖', '燒': '烧', '燜': '焖', '燴': '烩', '熘': '溜', '釀': '酿', '滷': '卤', '燙': '烫', '燻': '熏', '凍': '冻',
  '湯': '汤', '麵': '面', '餃': '饺', '鍋': '锅', '蔥': '葱', '薑': '姜', '醬': '酱', '鹽': '盐', '醋': '醋', '糖': '糖',
  '筍': '笋', '蘿': '萝', '蔔': '卜', '蓮': '莲', '銀': '银', '參': '参', '絲': '丝', '塊': '块', '捲': '卷', '餅': '饼',
  '糰': '团', '飽': '包', '餛': '馄', '飩': '饨', '賣': '卖', '齋': '斋', '麩': '麸', '雙': '双', '寶': '宝', '鳳': '凤',
  '龍': '龙', '萬': '万', '雜': '杂', '錦': '锦', '鮮': '鲜', '鹹': '咸', '廣': '广', '東': '东', '蘇': '苏', '魯': '鲁',
  '粵': '粤', '滬': '沪', '蘭': '兰', '蘋': '苹', '棗': '枣', '櫻': '樱', '陳': '陈', '發': '发', '乾': '干', '點': '点',
  '窩': '窝', '盞': '盏', '盤': '盘', '鉢': '钵', '罈': '坛', '爐': '炉', '廚': '厨', '館': '馆', '園': '园', '藥': '药',
  '菜': '菜', '葉': '叶', '蔥': '葱', '蒜': '蒜', '椒': '椒', '紅': '红', '黃': '黄', '綠': '绿', '藍': '蓝', '烏': '乌',
  '圓': '圆', '條': '条', '個': '个', '隻': '只', '兩': '两', '錢': '钱', '熱': '热', '溫': '温', '涼': '凉', '爛': '烂',
  '軟': '软', '脆': '脆', '嫩': '嫩', '滑': '滑', '酥': '酥', '甜': '甜', '酸': '酸', '辣': '辣', '鹹': '咸', '濃': '浓',
  '清': '清', '白': '白', '黑': '黑', '金': '金', '玉': '玉', '壽': '寿', '福': '福', '祿': '禄', '華': '华', '僑': '侨',
  '廈': '厦', '國': '国', '護': '护', '遠': '远', '慶': '庆', '陽': '阳', '雲': '云', '貴': '贵', '閩': '闽', '贛': '赣',
  '漢': '汉', '羅': '罗', '興': '兴', '順': '顺', '發': '发', '達': '达', '進': '进', '過': '过', '還': '还', '連': '连',
  '裡': '里', '裏': '里', '邊': '边', '製': '制', '調': '调', '味': '味', '料': '料', '備': '备', '選': '选', '斬': '斩',
  '剝': '剥', '刮': '刮', '貼': '贴', '捲': '卷', '夾': '夹', '壓': '压', '掛': '挂', '擺': '摆', '裝': '装', '蓋': '盖',
  '罉': '撑', '燉': '炖', '燜': '焖', '焗': '焗', '氽': '汆', '焯': '焯', '醃': '腌', '醬': '酱', '糟': '糟', '醉': '醉',
  '藠': '荞', '蕎': '荞', '麥': '麦', '穀': '谷', '澱': '淀', '粉': '粉', '漿': '浆', '餡': '馅', '餃': '饺', '饅': '馒',
  '饃': '馍', '饊': '馓', '糍': '糍', '粑': '粑', '粽': '粽', '棗': '枣', '藕': '藕', '薺': '荠', '菰': '菇', '蕈': '菌',
  '葦': '苇', '蒲': '蒲', '蓴': '莼', '蔞': '蒌', '莧': '苋', '萵': '莴', '苣': '苣', '莢': '荚', '殼': '壳', '核': '核',
  '鴨': '鸭', '雞': '鸡', '馬': '马', '驢': '驴', '駝': '驼', '熊': '熊', '鹿': '鹿', '龜': '龟', '鱉': '鳖', '蛙': '蛙',
  '蟲': '虫', '蠶': '蚕', '蟬': '蝉', '蝦': '虾', '蟹': '蟹', '螺': '螺', '蠣': '蛎', '蛤': '蛤', '蜆': '蚬', '蚶': '蚶',
  '魷': '鱿', '墨': '墨', '鯨': '鲸', '鯊': '鲨', '鰩': '鳐', '鱔': '鳝', '鰻': '鳗', '鰣': '鲥', '鱭': '鲚', '鰳': '鳓',
  '頭': '头', '尾': '尾', '翅': '翅', '肚': '肚', '肺': '肺', '肝': '肝', '腎': '肾', '膽': '胆', '筋': '筋', '髓': '髓',
  '臉': '脸', '舌': '舌', '掌': '掌', '爪': '爪', '蹄': '蹄', '肘': '肘', '腿': '腿', '脯': '脯', '脊': '脊', '排': '排',
  '劃': '划', '線': '线', '網': '网', '細': '细', '粗': '粗', '長': '长', '短': '短', '寬': '宽', '厚': '厚', '薄': '薄',
  '圓': '圆', '方': '方', '扁': '扁', '尖': '尖', '滿': '满', '空': '空', '全': '全', '半': '半', '雙': '双', '單': '单',
  '幾': '几', '無': '无', '開': '开', '關': '关', '門': '门', '間': '间', '時': '时', '鐘': '钟', '鍾': '钟', '點': '点', '刻': '刻',
  '飯': '饭', '賴': '赖', '趙': '赵', '鄭': '郑', '張': '张', '劉': '刘', '楊': '杨', '孫': '孙', '吳': '吴', '許': '许',
  '謝': '谢', '鄧': '邓', '盧': '卢', '蔣': '蒋', '賈': '贾', '鄔': '邬', '譚': '谭', '顧': '顾', '齊': '齐', '濟': '济',
  '島': '岛', '煙': '烟', '寧': '宁', '錫': '锡', '揚': '扬', '鎮': '镇', '紹': '绍', '籠': '笼', '屜': '屉', '樓': '楼',
  '棧': '栈', '號': '号', '記': '记', '軒': '轩', '閣': '阁', '莊': '庄', '鋪': '铺', '廠': '厂', '歸': '归', '當': '当',
  '舊': '旧', '鄉': '乡', '農': '农', '橋': '桥', '灣': '湾', '後': '后', '帶': '带', '節': '节', '鮎': '鲶', '鏞': '鳙',
  '炰': '煸', '鑲': '镶', '宮': '宫', '廳': '厅', '鍋': '锅', '湯': '汤', '麵': '面', '餅': '饼', '饃': '馍', '餡': '馅',
};

function normalizeQuery(input: string): string {
  let out = '';
  for (const ch of input.trim().toLowerCase()) {
    out += TRAD_TO_SIMP[ch] ?? ch;
  }
  return out.replace(/\s+/g, '');
}

function initCollectionIndex() {
  const root = document.querySelector<HTMLElement>('[data-collection-index]');
  if (!root) return;

  const input = root.querySelector<HTMLInputElement>('[data-collection-search]');
  const clearBtn = root.querySelector<HTMLButtonElement>('[data-collection-clear]');
  const countNode = root.querySelector<HTMLElement>('[data-collection-count]');
  const emptyNode = root.querySelector<HTMLElement>('[data-collection-empty]');
  const items = Array.from(root.querySelectorAll<HTMLElement>('[data-collection-item]'));
  const body = document.querySelector<HTMLElement>('[data-collection-body="true"]');

  // 为每道菜采集正文搜索文本，并在 h2 旁挂一个轻巧的“↑ 菜目”链接
  const sectionTextBySlug = new Map<string, string>();
  if (body) {
    const headings = Array.from(body.querySelectorAll<HTMLHeadingElement>('h2[id]'));
    for (let i = 0; i < headings.length; i += 1) {
      const h2 = headings[i];
      const slug = h2.id;
      let text = h2.textContent ?? '';
      let el = h2.nextElementSibling;
      while (el && el.tagName !== 'H2') {
        text += ' ' + (el.textContent ?? '');
        el = el.nextElementSibling;
      }
      sectionTextBySlug.set(slug, normalizeQuery(text));

      const back = document.createElement('a');
      back.href = '#collection-index';
      back.className = 'collection-back-link';
      back.textContent = '↑ 菜目';
      back.setAttribute('aria-label', '返回本册菜目速查');
      h2.appendChild(back);
    }
  }

  const indexed = items.map((el) => {
    const slug = el.dataset.targetSlug ?? '';
    const titleNorm = normalizeQuery(el.dataset.title ?? el.textContent ?? '');
    const fullNorm = sectionTextBySlug.get(slug) ?? titleNorm;
    return { el, titleNorm, fullNorm };
  });

  const total = indexed.length;

  function applySearch() {
    const raw = input?.value ?? '';
    const q = normalizeQuery(raw);
    if (clearBtn) clearBtn.hidden = raw.length === 0;

    let visible = 0;
    for (const entry of indexed) {
      const match = q.length === 0 || entry.titleNorm.includes(q) || entry.fullNorm.includes(q);
      entry.el.hidden = !match;
      entry.el.classList.toggle('is-body-match', q.length > 0 && match && !entry.titleNorm.includes(q));
      if (match) visible += 1;
    }

    if (countNode) {
      countNode.textContent = q.length === 0 ? `共 ${total} 道` : `匹配 ${visible} / ${total} 道`;
    }
    if (emptyNode) {
      emptyNode.hidden = visible > 0;
    }
  }

  input?.addEventListener('input', applySearch);
  clearBtn?.addEventListener('click', () => {
    if (input) {
      input.value = '';
      input.focus();
    }
    applySearch();
  });

  applySearch();
}

function initSeriesShelf() {
  const root = document.querySelector<HTMLElement>('[data-series-shelf]');
  if (!root) return;

  const buttons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-series-tag]'));
  const cards = Array.from(root.querySelectorAll<HTMLElement>('[data-series-card]'));
  const countNode = root.querySelector<HTMLElement>('[data-series-count]');
  const totalSeries = cards.length;
  let activeTag = 'all';

  function apply() {
    let visible = 0;
    for (const card of cards) {
      const tags = (card.dataset.tags ?? '').split('|').filter(Boolean);
      const show = activeTag === 'all' || tags.includes(activeTag);
      card.hidden = !show;
      if (show) visible += 1;
    }
    for (const btn of buttons) {
      btn.setAttribute('aria-pressed', String((btn.dataset.seriesTag ?? 'all') === activeTag));
    }
    if (countNode && activeTag !== 'all') {
      countNode.textContent = `筛选出 ${visible} / ${totalSeries} 辑`;
    } else if (countNode) {
      countNode.textContent = countNode.dataset.defaultText ?? countNode.textContent ?? '';
    }
  }

  if (countNode && !countNode.dataset.defaultText) {
    countNode.dataset.defaultText = countNode.textContent ?? '';
  }

  for (const btn of buttons) {
    btn.addEventListener('click', () => {
      activeTag = btn.dataset.seriesTag ?? 'all';
      apply();
    });
  }
}

function initBookDirectory() {
  const root = document.querySelector<HTMLElement>('[data-book-directory]');
  if (!root) return;

  const input = root.querySelector<HTMLInputElement>('[data-book-search]');
  const clearBtn = root.querySelector<HTMLButtonElement>('[data-book-clear]');
  const countNode = root.querySelector<HTMLElement>('[data-book-count]');
  const noteNode = root.querySelector<HTMLElement>('[data-book-match-note]');
  const emptyNode = root.querySelector<HTMLElement>('[data-book-empty]');
  const resetBtn = root.querySelector<HTMLButtonElement>('[data-book-reset]');
  const secButtons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-book-section]'));
  const catButtons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-book-category]'));
  const cards = Array.from(root.querySelectorAll<HTMLElement>('[data-book-dish]')).map((el) => ({
    el,
    section: el.dataset.section ?? '',
    category: el.dataset.category ?? '',
    searchNorm: normalizeQuery(el.dataset.search ?? el.textContent ?? ''),
  }));

  const total = cards.length;
  let activeSection = 'all';
  let activeCategory = 'all';

  function apply() {
    const raw = input?.value ?? '';
    const q = normalizeQuery(raw);
    if (clearBtn) clearBtn.hidden = raw.length === 0;

    let visible = 0;
    for (const item of cards) {
      const matchSec = activeSection === 'all' || item.section === activeSection;
      const matchCat = activeCategory === 'all' || item.category === activeCategory;
      const matchQ = q.length === 0 || item.searchNorm.includes(q);
      const show = matchSec && matchCat && matchQ;
      item.el.hidden = !show;
      if (show) visible += 1;
    }

    for (const btn of secButtons) {
      btn.setAttribute('aria-pressed', String((btn.dataset.bookSection ?? 'all') === activeSection));
    }
    for (const btn of catButtons) {
      btn.setAttribute('aria-pressed', String((btn.dataset.bookCategory ?? 'all') === activeCategory));
    }

    if (countNode) {
      countNode.textContent = visible === total ? `共 ${total} 道菜谱` : `匹配 ${visible} / ${total} 道菜谱`;
    }
    if (noteNode) {
      noteNode.textContent =
        q.length > 0 || activeSection !== 'all' || activeCategory !== 'all'
          ? `当前显示 ${visible} 道 · 点击查看独立菜谱`
          : '点任意菜目进入独立菜谱页';
    }
    if (emptyNode) {
      emptyNode.hidden = visible > 0;
    }
  }

  input?.addEventListener('input', apply);
  clearBtn?.addEventListener('click', () => {
    if (input) {
      input.value = '';
      input.focus();
    }
    apply();
  });
  for (const btn of secButtons) {
    btn.addEventListener('click', () => {
      activeSection = btn.dataset.bookSection ?? 'all';
      apply();
    });
  }
  for (const btn of catButtons) {
    btn.addEventListener('click', () => {
      const next = btn.dataset.bookCategory ?? 'all';
      activeCategory = activeCategory === next ? 'all' : next;
      apply();
    });
  }
  resetBtn?.addEventListener('click', () => {
    if (input) input.value = '';
    activeSection = 'all';
    activeCategory = 'all';
    apply();
  });

  apply();
}

initRecipeFilters();
initSeriesShelf();
initBookDirectory();
initIngredientChecklist();
initCollectionIndex();
initWakeLockToggle();
