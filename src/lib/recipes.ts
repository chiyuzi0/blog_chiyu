import { getCollection, type CollectionEntry } from 'astro:content';

export const recipeSection = {
  title: '食单',
  description: '人生在世，吃喝二字～',
  route: '/recipes/',
} as const;

export async function getRecipes(): Promise<CollectionEntry<'recipes'>[]> {
  const recipes = await getCollection('recipes', ({ data }) => !data.draft);

  return recipes.sort(
    (a, b) => b.data.date.getTime() - a.data.date.getTime() || a.id.localeCompare(b.id),
  );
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
