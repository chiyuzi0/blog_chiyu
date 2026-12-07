import { getCollection, type CollectionEntry } from 'astro:content';

export const recipeSection = {
  title: '私厨',
  description: '人生在世，吃喝二字~',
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
  const seen = new Set<string>();
  for (const recipe of recipes) {
    for (const tag of recipe.data.tags) {
      seen.add(tag);
    }
  }
  return Array.from(seen);
}
