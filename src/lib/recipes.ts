import { getCollection, type CollectionEntry } from 'astro:content';

export const recipeSection = {
  title: '食单',
  description: '人生在世，吃喝二字～',
  route: '/recipes/',
} as const;

export interface RecipeSeriesMeta {
  id: string;
  order: number;
  title: string;
  shortTitle: string;
  region: string;
  era: string;
  publisher: string;
  description: string;
  cover: string;
  coverAlt: string;
  tags: string[];
  complete?: boolean;
}

export const RECIPE_SERIES: RecipeSeriesMeta[] = [
  {
    id: 'vol01',
    order: 1,
    title: '《中国名菜谱》第一辑 · 北京特殊风味',
    shortTitle: '第一辑 · 北京特殊风味',
    region: '北京',
    era: '1958 / 1963 年版',
    publisher: '商业部饮食服务业管理局编 · 中国财政经济出版社',
    description: '收录全聚德挂炉烤鸭、东来顺涮羊肉、烤肉、沙锅居全猪席、仿膳清宫点心，以及白魁、灶温、金生隆、焦圈、灌肠、炒肝、豆汁等老字号绝活。',
    cover: '/recipes/collections/vol01/cover.webp',
    coverAlt: '《中国名菜谱》第一辑北京特殊风味原书封面书影',
    tags: ['京菜', '中国名菜谱'],
    complete: true,
  },
  {
    id: 'vol02',
    order: 2,
    title: '《中国名菜谱》第二辑 · 北京名菜名点之一',
    shortTitle: '第二辑 · 北京名菜名点',
    region: '北京',
    era: '1957 年版',
    publisher: '城市服务部饮食业管理局编 · 食品工业出版社',
    description: '完整收录北海公园仿膳清宫名菜、又一顺清真名菜、瑞增厚煨牛肉、名厨赵常斌拿手菜，以及奶油炸糕、油酥萝卜丝饼等京城名点。',
    cover: '/recipes/collections/vol02/cover.webp',
    coverAlt: '《中国名菜谱》第二辑北京名菜名点之一原书封面书影',
    tags: ['京菜', '中国名菜谱'],
    complete: true,
  },
  {
    id: 'vol04',
    order: 4,
    title: '《中国名菜谱》第四辑 · 广东',
    shortTitle: '第四辑 · 广东',
    region: '广东',
    era: '1959 年版',
    publisher: '商业部饮食业管理局编 · 轻工业出版社',
    description: '广州大同酒家、北园酒家、广州酒家、愉园菜馆、东山食堂名菜五十四种，及大同、莲香、陶陶居、成珠茶楼等广式名点心二十七种全本收录。',
    cover: '/recipes/collections/vol04/cover.webp',
    coverAlt: '《中国名菜谱》第四辑广东原书封面书影',
    tags: ['粤菜', '中国名菜谱'],
    complete: true,
  },
  {
    id: 'vol05',
    order: 5,
    title: '《中国名菜谱》第五辑 · 广东',
    shortTitle: '第五辑 · 广东',
    region: '广东',
    era: '1959 年版',
    publisher: '商业部饮食服务局编 · 轻工业出版社',
    description: '收录广州利口福海鲜店、菜根香素菜、南昌饭店东江客家菜、华侨大厦、清真食堂名菜，以及烧乳猪、明炉叉烧、双皮奶、艇仔粥、肠粉等广府风味。',
    cover: '/recipes/collections/vol05/cover.webp',
    coverAlt: '《中国名菜谱》第五辑广东原书封面书影',
    tags: ['粤菜', '中国名菜谱'],
    complete: true,
  },
  {
    id: 'vol06',
    order: 6,
    title: '《中国名菜谱》第六辑 · 山东',
    shortTitle: '第六辑 · 山东',
    region: '山东',
    era: '1959 年版',
    publisher: '商业部饮食服务局编 · 轻工业出版社',
    description: '鲁菜济南与胶东两帮全本，开篇详述燕喜堂清汤与奶汤绝技，涵括九转大肠、汤爆双脆、油爆海螺、糖醋大虾及糖酥煎饼、扒鸡、牛肉糁等小吃。',
    cover: '/recipes/collections/vol06/cover.webp',
    coverAlt: '《中国名菜谱》第六辑山东原书封面书影',
    tags: ['鲁菜', '中国名菜谱'],
    complete: true,
  },
  {
    id: 'vol07',
    order: 7,
    title: '《中国名菜谱》第七辑 · 四川',
    shortTitle: '第七辑 · 四川',
    region: '四川',
    era: '1960 年版',
    publisher: '商业部饮食服务局编 · 轻工业出版社',
    description: '成渝正宗川菜专辑，涵盖烤酥方、樟茶肥鸭、回锅肉、鸡豆花、鱼香肉丝、农村「三蒸九扣」宴席，以及陈麻婆豆腐、龙抄手、夫妻肺片、担担面、毛肚火锅。',
    cover: '/recipes/collections/vol07/cover.webp',
    coverAlt: '《中国名菜谱》第七辑四川原书封面书影',
    tags: ['川渝', '中国名菜谱'],
    complete: true,
  },
  {
    id: 'vol08',
    order: 8,
    title: '《中国名菜谱》第八辑 · 江苏、浙江',
    shortTitle: '第八辑 · 江苏、浙江',
    region: '江苏 / 浙江',
    era: '1960 年版',
    publisher: '商业部饮食服务局编 · 轻工业出版社',
    description: '涵盖南京、扬州、镇江、苏州与杭州（楼外楼、知味观、奎元馆等）名菜八十八种及黄桥烧饼、蟹黄汤包、片儿川面、宁波汤团等名小吃二十九种全本收录。',
    cover: '/recipes/collections/vol08/cover.webp',
    coverAlt: '《中国名菜谱》第八辑江苏浙江原书封面书影',
    tags: ['苏菜', '中国名菜谱'],
    complete: true,
  },
  {
    id: 'vol09',
    order: 9,
    title: '《中国名菜谱》第九辑 · 上海',
    shortTitle: '第九辑 · 上海',
    region: '上海',
    era: '1960 年版',
    publisher: '商业部饮食服务局编 · 轻工业出版社',
    description: '汇集德兴馆、老正兴、功德林等上海四十余家名馆，完整收录鸡骨酱、虾子大乌参、清炒鳝糊、素烧鸭，及蟹壳黄、生煎馒头、排骨年糕、南翔馒头。',
    cover: '/recipes/collections/vol09/cover.webp',
    coverAlt: '《中国名菜谱》第九辑上海原书封面书影',
    tags: ['沪菜', '中国名菜谱'],
    complete: true,
  },
  {
    id: 'vol10',
    order: 10,
    title: '《中国名菜谱》第十辑 · 福建、江西、安徽',
    shortTitle: '第十辑 · 闽赣徽',
    region: '福建 / 江西 / 安徽',
    era: '1960 年版',
    publisher: '商业部饮食业管理局编 · 轻工业出版社',
    description: '全本收录福州聚春园佛跳墙、荔枝肉、肉燕、蚵煎等闽菜，南昌三杯鸡、米粉肉等赣菜，以及符离集烧鸡、葫芦鸡、黄山炖鸽、臭鳜鱼系等徽菜名点共一百四十五种。',
    cover: '/recipes/collections/vol10/cover.webp',
    coverAlt: '《中国名菜谱》第十辑福建江西安徽原书封面书影',
    tags: ['闽菜', '徽菜', '中国名菜谱'],
    complete: true,
  },
  {
    id: 'vol11',
    order: 11,
    title: '《中国名菜谱》第十一辑 · 云南、贵州、广西',
    shortTitle: '第十一辑 · 滇黔桂',
    region: '云南 / 贵州 / 广西',
    era: '1965 年版',
    publisher: '商业部饮食服务局编 · 轻工业出版社',
    description: '西南三省全本收录：云南汽锅鸡、炒干巴菌、过桥米线等滇菜滇点，广西去骨全鱼、酿豆腐等桂菜，以及贵州宫保鸡、盐酸鱼、肠旺面、雷家豆腐圆子等黔菜黔点共一百二十七种。',
    cover: '/recipes/collections/vol11/cover.webp',
    coverAlt: '《中国名菜谱》第十一辑云南贵州广西原书封面书影',
    tags: ['滇菜', '桂菜', '中国名菜谱'],
    complete: true,
  },
];

const SERIES_MAP = new Map(RECIPE_SERIES.map((s) => [s.id, s]));

export function getSeriesMeta(seriesId?: string): RecipeSeriesMeta | undefined {
  return seriesId ? SERIES_MAP.get(seriesId) : undefined;
}

export async function getRecipes(): Promise<CollectionEntry<'recipes'>[]> {
  const recipes = await getCollection('recipes', ({ data }) => !data.draft);

  return recipes.sort(
    (a, b) => b.data.date.getTime() - a.data.date.getTime() || a.id.localeCompare(b.id),
  );
}

export function getStandaloneRecipes(recipes: CollectionEntry<'recipes'>[]): CollectionEntry<'recipes'>[] {
  return recipes.filter((r) => !r.data.series);
}

export interface RecipeSeriesGroup {
  meta: RecipeSeriesMeta;
  recipes: CollectionEntry<'recipes'>[];
  sections: string[];
  categories: string[];
}

export function getSeriesGroups(recipes: CollectionEntry<'recipes'>[]): RecipeSeriesGroup[] {
  const bucket = new Map<string, CollectionEntry<'recipes'>[]>();
  for (const r of recipes) {
    if (!r.data.series) continue;
    const list = bucket.get(r.data.series) ?? [];
    list.push(r);
    bucket.set(r.data.series, list);
  }

  const groups: RecipeSeriesGroup[] = [];
  for (const meta of RECIPE_SERIES) {
    const list = bucket.get(meta.id);
    if (!list || list.length === 0) continue;
    list.sort(
      (a, b) =>
        (a.data.seriesOrder ?? 9999) - (b.data.seriesOrder ?? 9999) ||
        a.id.localeCompare(b.id),
    );
    const sections: string[] = [];
    const seenSec = new Set<string>();
    const categories: string[] = [];
    const seenCat = new Set<string>();
    for (const item of list) {
      if (item.data.seriesSection && !seenSec.has(item.data.seriesSection)) {
        seenSec.add(item.data.seriesSection);
        sections.push(item.data.seriesSection);
      }
      if (!seenCat.has(item.data.category)) {
        seenCat.add(item.data.category);
        categories.push(item.data.category);
      }
    }
    groups.push({ meta, recipes: list, sections, categories });
  }
  return groups;
}

export function getRecipeCategories(recipes: CollectionEntry<'recipes'>[]): string[] {
  const seen = new Set<string>();
  for (const recipe of recipes) {
    seen.add(recipe.data.category);
  }
  return Array.from(seen);
}

export function getRecipeTags(recipes: CollectionEntry<'recipes'>[]): string[] {
  const counts = new Map<string, number>();
  for (const recipe of recipes) {
    for (const tag of recipe.data.tags) {
      counts.set(tag, (counts.get(tag) ?? 0) + 1);
    }
  }
  return Array.from(counts.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh-CN'))
    .map(([tag]) => tag);
}
