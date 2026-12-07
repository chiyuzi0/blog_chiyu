/**
 * 全站节日装饰总控（可插拔架构）
 *
 * 逢年过节换装指南：
 * 1. 把下方 ACTIVE_SEASON 改成对应节日 id（节后改回 "none" 即可零残留撤除）。
 * 2. 新增其他节日（如 "spring-festival" / "mid-autumn"）时：
 *    - 在 SeasonId 与 SEASONS 中登记元信息；
 *    - 在 src/components/seasons/<id>/ 下实现需要的挂件槽位；
 *    - 在 src/components/SeasonSlot.astro 中挂载对应分支；
 *    - 新建 src/styles/seasons/<id>.css（作用域全部写在 html[data-season="<id>"] 下）。
 */
export type SeasonId = "none" | "christmas";

export const ACTIVE_SEASON: SeasonId = "christmas";

export interface SeasonMeta {
  id: Exclude<SeasonId, "none">;
  label: string;
  toggleOnLabel: string;
  toggleOffLabel: string;
  storageKey: string;
}

export const SEASONS: Record<Exclude<SeasonId, "none">, SeasonMeta> = {
  christmas: {
    id: "christmas",
    label: "圣诞氛围",
    toggleOnLabel: "打开圣诞氛围",
    toggleOffLabel: "收起圣诞氛围",
    storageKey: "chiyu:season:christmas:muted",
  },
};

export function getActiveSeason(): SeasonMeta | null {
  return ACTIVE_SEASON === "none" ? null : SEASONS[ACTIVE_SEASON];
}
