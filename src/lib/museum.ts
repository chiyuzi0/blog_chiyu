import { getCollection, type CollectionEntry } from 'astro:content';

export const museumSection = {
  title: '博物志',
  description: '看过的博物馆馆藏、收来的文玩瓷玉，还有偶遇的好茶，慢慢端详，留一页图录。',
  route: '/museum/',
} as const;

export async function getMuseumItems(): Promise<CollectionEntry<'museum'>[]> {
  const items = await getCollection('museum', ({ data }) => !data.draft);

  return items.sort(
    (a, b) => b.data.date.getTime() - a.data.date.getTime() || a.id.localeCompare(b.id),
  );
}

export function getMuseumCategories(items: CollectionEntry<'museum'>[]): string[] {
  const seen = new Set<string>();
  for (const item of items) {
    seen.add(item.data.category);
  }
  return Array.from(seen);
}

export function getMuseumTags(items: CollectionEntry<'museum'>[]): string[] {
  const seen = new Set<string>();
  for (const item of items) {
    for (const tag of item.data.tags) {
      seen.add(tag);
    }
  }
  return Array.from(seen);
}
