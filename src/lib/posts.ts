import { getCollection, type CollectionEntry } from 'astro:content';

export const categories = {
  tech: {
    title: '技术手记',
    description: '代码、工具和做项目时值得记下的细节。',
    route: '/tech/',
  },
  notes: {
    title: '碎碎念',
    description: '随手写几句，留给慢慢喝茶的时候。',
    route: '/notes/',
  },
} as const;

export type Category = keyof typeof categories;

export async function getPosts(category?: Category): Promise<CollectionEntry<'blog'>[]> {
  const posts = await getCollection('blog', ({ data }) =>
    !data.draft && (category === undefined || data.category === category));

  return posts.sort((a, b) =>
    b.data.date.getTime() - a.data.date.getTime() || a.id.localeCompare(b.id));
}
