import { GOAL_CATALOG, GOAL_CATEGORY_ORDER } from "./goalCatalog";
import type { GoalCategoryId, GoalDefinition } from "./goalTypes";

export interface GoalCategoryView {
  id: GoalCategoryId;
  goals: GoalDefinition[];
}

export function visibleGoalCategories(
  powerPlantSelected: boolean
): GoalCategoryView[] {
  return GOAL_CATEGORY_ORDER.flatMap((category) => {
    if (category === "power_bop" && !powerPlantSelected) {
      return [];
    }
    const goals = GOAL_CATALOG.filter((goal) => goal.category === category);
    if (goals.length === 0) {
      return [];
    }
    return [{ id: category, goals }];
  });
}
