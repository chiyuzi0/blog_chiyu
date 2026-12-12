import { getCollection, type CollectionEntry } from 'astro:content';

export const categories = {
  tech: {
    title: '技术手记',
    badge: '01 · TECH',
    description: '技术类的笔记归档整理，一点浅薄见解。',
    route: '/tech/',
  },
  notes: {
    title: '随笔',
    badge: '02 · NOTES',
    description: '日日深杯酒满，朝朝小圃花开～\n自歌自舞自徘徊，且喜无拘无碍～',
    route: '/notes/',
  },
} as const;

export type Category = keyof typeof categories;

export async function getPosts(category?: Category): Promise<CollectionEntry<'blog'>[]> {
  const posts = await getCollection('blog', ({ data }) =>
    !data.draft && (category === undefined || data.category === category));

  return posts.sort((a, b) =>
    b.data.date.getTime() - a.data.date.getTime() || b.id.localeCompare(a.id, undefined, { numeric: true }));
}

export function getPostTags(posts: CollectionEntry<'blog'>[]): string[] {
  const seen = new Set<string>();
  for (const post of posts) {
    for (const tag of post.data.tags) {
      seen.add(tag);
    }
  }
  return Array.from(seen);
}

export function estimateReadingMinutes(markdownBody?: string): number {
  if (!markdownBody) return 1;
  const plain = markdownBody
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/[#>*_`[\]()-]/g, ' ')
    .trim();
  const cjkCount = (plain.match(/[\u4e00-\u9fff]/g) ?? []).length;
  const wordCount = (plain.replace(/[\u4e00-\u9fff]/g, ' ').match(/[A-Za-z0-9]+/g) ?? []).length;
  return Math.max(1, Math.round(cjkCount / 360 + wordCount / 220));
}

export interface NotePreview {
  isShort: boolean;
  paragraphs: string[];
  truncated: boolean;
}

export function getNotePreview(markdownBody?: string, fallback?: string): NotePreview {
  const raw = (markdownBody ?? '').trim();
  if (!raw) {
    return { isShort: true, paragraphs: fallback ? [fallback] : [], truncated: false };
  }

  const cleaned = raw
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/[*_`>]/g, '')
    .trim();

  const blocks = cleaned
    .split(/\r?\n\s*\r?\n/)
    .map((b) => b.replace(/\r?\n/g, ' ').replace(/\s+/g, ' ').trim())
    .filter(Boolean);

  const totalChars = blocks.join('').length;
  if (totalChars <= 135 && blocks.length <= 3) {
    return { isShort: true, paragraphs: blocks, truncated: false };
  }

  const preview: string[] = [];
  let count = 0;
  for (const block of blocks) {
    if (preview.length >= 2 || count >= 115) break;
    const remain = 128 - count;
    if (block.length > remain) {
      preview.push(block.slice(0, remain).trimEnd() + '……');
      count = 128;
      break;
    }
    preview.push(block);
    count += block.length;
  }

  return {
    isShort: false,
    paragraphs: preview.length ? preview : fallback ? [fallback] : [],
    truncated: true,
  };
}
