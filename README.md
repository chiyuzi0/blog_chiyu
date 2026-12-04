# Chiyu 手记

用 Astro 和 Markdown 搭建的静态个人博客。技术手记里，大橘猫走向电脑，坐下开始工作。碎碎念里，它留在摇椅上慢慢晃。

## 本地预览

安装 Node.js 24 或更高受支持的版本，然后在项目目录运行下面两条命令。

```sh
npm install
npm run dev
```

打开终端显示的地址，默认是 `http://localhost:4321`。端口 `7897` 用于本机代理。运行 `npm run build` 生成 `dist/`，运行 `npm run preview` 可预览构建结果。

## 写文章

在 `src/content/blog/` 新建 Markdown 文件。文件名用短横线连接的英文单词，例如 `my-first-note.md`。分类用 `tech` 或 `notes`，文章会出现在相应栏目。

```markdown
---
title: "我的第一篇碎碎念"
description: "给列表看的文章摘要。"
date: "2026-12-04"
category: notes
tags: ["随笔"]
---

从这里开始写正文。
```

`draft: true` 会隐藏文章列表项和对应的文章页。要在浏览器里预览这篇文章，可以临时移除该字段。三版原画保留在本机的 `design/orange-cat/originals/`，网站使用的动画素材在 `public/cat/`。

## 发布到 GitHub Pages

1. 将项目提交并推送到自己的 GitHub 仓库，提交中带上 `package-lock.json`。工作流默认跟踪 `main`，如果仓库的默认分支用别的名字，在 `.github/workflows/pages.yml` 里改成对应的分支。
2. 在仓库的 **Settings → Pages** 中，把 **Source** 设为 **GitHub Actions**。首次推送时如果 Pages 还没启用，设置完再到 **Actions** 手动运行 **Deploy blog to GitHub Pages**。
3. 部署成功后，从工作流的 `github-pages` 部署记录打开站点。工作流会读取 Pages 给出的域名和路径前缀，供 Astro 生成链接和资源地址。

[GitHub Pages 发布来源设置](https://docs.github.com/zh/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

## 文章评论

评论通过 giscus 存在 GitHub Discussions。给公开仓库启用 Discussions，并把 giscus 安装到博客仓库。在 **Settings → Secrets and variables → Actions → Variables** 设置 `PUBLIC_GISCUS_REPO`、`PUBLIC_GISCUS_REPO_ID`、`PUBLIC_GISCUS_CATEGORY`、`PUBLIC_GISCUS_CATEGORY_ID`，取值可通过 giscus 配置页获取。下一次构建时，正式文章末尾会显示评论。文章改标题时会沿用原讨论，移动栏目或更改 Markdown 文件名时会得到新的讨论标识。

[giscus 配置页](https://giscus.app/zh-CN)
