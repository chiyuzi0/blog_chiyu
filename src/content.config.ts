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

export const collections = { blog };
