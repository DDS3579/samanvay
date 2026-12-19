import {
  ChartLine,
  Gauge,
  Network,
  LayoutDashboard,
  Lightbulb,
  ListChecks,
  Settings,
  SlidersHorizontal,
  Sprout,
} from "lucide-react";

import type { TranslationKey } from "@/i18n";

type IconComponent = typeof LayoutDashboard;

export interface NavItem {
  key: TranslationKey;
  icon: IconComponent;
  /** Present only when the destination page exists. */
  href?: string;
}

/**
 * Pages that do not exist yet carry no href, so the shell renders them as a
 * disabled control with a reason instead of a link that would 404.
 */
export const PRIMARY_NAV: readonly NavItem[] = [
  { key: "nav.overview", icon: LayoutDashboard, href: "/" },
  { key: "nav.farms", icon: Sprout, href: "/farms" },
  { key: "nav.decisions", icon: ListChecks },
  { key: "nav.advice", icon: Lightbulb },
  { key: "nav.control", icon: SlidersHorizontal, href: "/control" },
];

export const SECONDARY_NAV: readonly NavItem[] = [
  { key: "nav.agents", icon: Network, href: "/agents" },
  { key: "nav.analytics", icon: ChartLine, href: "/analytics" },
  { key: "nav.benchmark", icon: Gauge, href: "/benchmark" },
  { key: "nav.settings", icon: Settings },
];

/** Mobile bottom navigation keeps the five primary destinations. */
export const BOTTOM_NAV: readonly NavItem[] = PRIMARY_NAV;
