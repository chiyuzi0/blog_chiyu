import { defineCollection } from 'astro:content';
import { glob } from 'astro/loaders';
import { z } from 'astro/zod';

const blog = defineCollection({
  loader: glob({ base: './src/content/blog', pattern: '**/*.md' }),
  schema: z.object({
    title: z.string().min(1),
    description: z.string().min(1),
    date: z.coerce.date(),
    category: z.enum(['tech', 'notes']),
    tags: z.array(z.string().min(1)).default([]),
    draft: z.boolean().default(false),
    example: z.boolean().default(false),
  }),
});

const ingredientGroup = z.object({
  group: z.string().min(1),
  items: z.array(z.string().min(1)).min(1),
});

const recipes = defineCollection({
  // 目录.md 是给人和其它 Agent 看的状态表，不是菜谱条目，排除掉
  loader: glob({ base: './src/content/recipes', pattern: ['**/*.md', '!目录.md'] }),
  schema: z.object({
    title: z.string().min(1),
    description: z.string().min(1),
    date: z.coerce.date(),
    category: z.string().min(1).default('快手菜'),
    tags: z.array(z.string().min(1)).default([]),
    prepTime: z.string().min(1),
    cookTime: z.string().min(1),
    servings: z.string().min(1).default('2 人份'),
    difficulty: z.string().min(1).default('零失败'),
    cookware: z.array(z.string().min(1)).default([]),
    cover: z.string().optional(),
    coverAlt: z.string().optional(),
    ingredients: z.array(ingredientGroup).default([]),
    tips: z.array(z.string().min(1)).default([]),
    series: z.string().min(1).optional(),
    seriesSection: z.string().min(1).optional(),
    seriesOrder: z.number().int().optional(),
    draft: z.boolean().default(false),
    example: z.boolean().default(false),
  }),
});

const museumSpec = z.object({
  label: z.string().min(1),
  value: z.string().min(1),
});

const museumImage = z.object({
  src: z.string().min(1),
  caption: z.string().optional(),
  alt: z.string().optional(),
});

const museum = defineCollection({
  loader: glob({ base: './src/content/museum', pattern: '**/*.md' }),
  schema: z.object({
    title: z.string().min(1),
    subtitle: z.string().optional(),
    description: z.string().min(1),
    date: z.coerce.date(),
    category: z.string().min(1).default('博物馆藏'),
    tags: z.array(z.string().min(1)).default([]),
    era: z.string().optional(),
    origin: z.string().optional(),
    cover: z.string().optional(),
    coverAlt: z.string().optional(),
    specs: z.array(museumSpec).default([]),
    gallery: z.array(museumImage).default([]),
    draft: z.boolean().default(false),
  }),
});

export const collections = { blog, recipes, museum };
