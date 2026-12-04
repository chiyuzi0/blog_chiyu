import { defineConfig } from "astro/config";

export default defineConfig({
  site: process.env.PAGES_SITE || undefined,
  base: process.env.PAGES_BASE || "/",
  trailingSlash: "always",
});
