# Chiyu 手记

用 Astro 和 Markdown 搭建的静态个人博客。全站分为四个栏目：**技术手记**（极简工程笔记，大橘猫走向电脑开工）、**碎碎念**（茶余便笺与生活随笔，大橘猫摇椅喝茶）、**chiyu私厨**（好菜谱收集库，围裙大橘猫颠勺）和**博物志**（馆藏、器物与茶品图录）。

## 本地预览

安装 Node.js 24 或更高受支持的版本，然后在项目目录运行下面两条命令：

```sh
npm install
npm run dev
```

打开终端显示的地址，默认是 `http://127.0.0.1:4321`。运行 `npm run build` 生成 `dist/`，运行 `npm run preview` 可预览构建结果。

## 各栏目内容更新规范

所有页面的目录位置、命名规则、Frontmatter 字段、图片管理与 Git 提交约定已统一沉淀在仓库 `docs/` 目录：

- **全站四栏目更新总规范**（含技术手记与碎碎念详细要求）：[docs/content-guide.md](./docs/content-guide.md)
- **chiyu私厨菜谱收集规范与模板**：[docs/recipes-guide.md](./docs/recipes-guide.md)
- **博物志图录与多图灯箱规范与模板**：[docs/museum-guide.md](./docs/museum-guide.md)

| 栏目 | 路径 | Markdown 目录 |
| --- | --- | --- |
| 技术手记 | `/tech/` | `src/content/blog/`（`category: tech`） |
| 碎碎念 | `/notes/` | `src/content/blog/`（`category: notes`） |
| chiyu私厨 | `/recipes/` | `src/content/recipes/` |
| 博物志 | `/museum/` | `src/content/museum/` |

三版大橘猫原画保留在本机的 `design/orange-cat/originals/`，网站使用的插画与动画素材位于 `public/art/` 和 `public/cat/`。

## 发布到 GitHub Pages

1. 将项目提交并推送到 `main` 分支（提交中务必包含 `package-lock.json`）。工作流文件在 `.github/workflows/pages.yml`。
2. 在仓库的 **设置（Settings）→ Pages** 中，把 **Source** 设为 **GitHub Actions**。首次推送时如 Pages 尚未启用，设置完再到 **Actions** 手动运行 **Deploy blog to GitHub Pages**。
3. 部署成功后，从工作流的 `github-pages` 部署记录即可打开站点。

[GitHub Pages 发布来源设置](https://docs.github.com/zh/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

## 文章评论

评论通过 giscus 存在 GitHub Discussions。给公开仓库启用 Discussions，并把 giscus 安装到博客仓库。在 **设置（Settings）→ Secrets and variables → Actions → Variables** 设置 `PUBLIC_GISCUS_REPO`、`PUBLIC_GISCUS_REPO_ID`、`PUBLIC_GISCUS_CATEGORY`、`PUBLIC_GISCUS_CATEGORY_ID`，取值可通过 giscus 配置页获取。下一次构建时，文章、菜谱与博物志详情页末尾会自动显示评论。

[giscus 配置页](https://giscus.app/zh-CN)
