# 博物志：馆藏、器物与茶品鉴赏规范

本文档用于约定「博物志」（`/museum/`）栏目的文件组织、展签字段、多图画廊配置与提交规范，兼容博物馆观展记录、个人收藏（陶瓷、玉石、文玩）与茶叶品鉴。

---

## 一、目录结构与文件命名

1. **鉴赏 Markdown 文件**：统一存放在 `src/content/museum/<slug>.md`
   - 使用全小写英文/拼音短横线命名（kebab-case），不加数字序号前缀，如：
     - `kangxi-twelve-flower-cups.md`（清康熙青花五彩十二花卉杯）
     - `wuyi-rougui-2025.md`（武夷岩茶肉桂品鉴）
2. **高清照片目录**：统一存放在 `public/museum/<slug>/`
   - 例如：`public/museum/kangxi-twelve-flower-cups/cover.webp`、`01-narcissus.webp`、`mark.webp`。
   - 推荐压缩为 `WebP` 或高质 `JPG`（长边 1400~1800px，兼顾加载速度与灯箱放大看釉面/款识细节）。

---

## 二、Frontmatter 字段规范

所有档案字段均支持按品类灵活增减，由 `src/content.config.ts` 校验：

| 字段 | 必填 | 类型 | 说明 |
| --- | --- | --- | --- |
| `title` | 是 | `string` | 藏品/茶品名称，如 `"清康熙青花五彩十二花卉杯"` |
| `subtitle` | 否 | `string` | 副标题或观展场次说明 |
| `description` | 是 | `string` | 一两句核心看点或赏评，显示在图录卡片中 |
| `date` | 是 | `string` | 记录日期（`YYYY-MM-DD` 或带时间戳） |
| `category` | 是 | `string` | 主分类，推荐收敛在：`博物馆藏` / `陶瓷玉石` / `文玩杂项` / `茶叶品鉴` |
| `tags` | 否 | `string[]` | 关键词标签（如 `["清康熙", "景德镇窑", "青花五彩", "故宫博物院"]`） |
| `era` | 否 | `string` | 年代或年份（如 `"清康熙"` / `"2025 春"`），显示在列表卡片展签角标 |
| `origin` | 否 | `string` | 馆藏地、产地或来源（如 `"故宫博物院藏"` / `"私人收藏"` / `"武夷山正岩"`） |
| `cover` | 否 | `string` | 封面主图路径（`/museum/<slug>/...`） |
| `coverAlt` | 否 | `string` | 封面图说明文字 |
| `specs` | 否 | `Array<{ label, value }>` | 灵活「展签档案卡」条目，不同品类自由定义键值 |
| `gallery` | 否 | `Array<{ src, caption?, alt? }>` | 多图图集，自动渲染为画廊展板，点击任意图支持全屏灯箱放大与键盘左右翻图 |
| `draft` | 否 | `boolean` | 默认 `false`，设为 `true` 可暂存草稿 |

---

## 三、标准模板示例

### 1. 博物馆藏 / 陶瓷玉石模板

```markdown
---
title: "清康熙青花五彩十二花卉杯"
subtitle: "故宫博物院陶瓷馆观展记录"
description: "胎薄如纸、青花勾勒五彩点染，一月一花一诗，把康熙官窑的清雅写到了极致。"
date: "2026-12-06"
category: "博物馆藏"
tags: ["清康熙", "青花五彩", "景德镇窑", "故宫博物院"]
era: "清康熙"
origin: "故宫博物院藏"
cover: "/museum/kangxi-twelve-flower-cups/cover.webp"
specs:
  - label: "年代"
    value: "清康熙"
  - label: "品类"
    value: "景德镇窑青花五彩瓷"
  - label: "尺寸"
    value: "高约 4.9 cm · 口径约 6.6 cm"
  - label: "款识"
    value: "青花双圈「大清康熙年制」六字楷书款"
  - label: "馆藏"
    value: "故宫博物院"
gallery:
  - src: "/museum/kangxi-twelve-flower-cups/01.webp"
    caption: "正月水仙 · 迎春清供"
  - src: "/museum/kangxi-twelve-flower-cups/02.webp"
    caption: "背面题诗与釉面细节"
---

> 春风弄玉来清昼，夜月凌波上大堤。

正文可自由记录观展感受、釉色胎质细节、题诗赏析或历史背景；正文中插入的普通 Markdown 图片同样支持点击全屏灯箱放大。
```

### 2. 茶叶品鉴模板

```markdown
---
title: "武夷正岩老枞水仙"
description: "木质枞味沉稳，汤水醇厚带兰底，七泡之后依然清甜有余韵。"
date: "2026-12-06"
category: "茶叶品鉴"
tags: ["乌龙茶", "武夷岩茶", "老枞水仙", "正岩"]
era: "2025 春"
origin: "武夷山慧苑坑"
specs:
  - label: "茶类"
    value: "武夷岩茶 · 中足火"
  - label: "投茶"
    value: "8g / 110ml 白瓷盖碗"
  - label: "汤色"
    value: "橙红清澈"
  - label: "香气"
    value: "青苔木质香 · 淡兰花尾韵"
---
```

---

## 四、Git 提交约定

建议按单件藏品或单次观展独立提交，使用 `museum:` 前缀：

- `museum: 新增清康熙青花五彩十二花卉杯图录`
- `museum: 补充十二花卉杯局部款识照片`
- `museum: 新增武夷老枞水仙品鉴记录`
