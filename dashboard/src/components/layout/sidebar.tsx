"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronsLeft, ChevronsRight } from "lucide-react";

import { PRIMARY_NAV, SECONDARY_NAV, type NavItem } from "@/components/layout/nav-items";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import { useUiStore } from "@/store/useUiStore";
import { cn } from "@/lib/utils";

function NavRow({ item, collapsed }: { item: NavItem; collapsed: boolean }) {
  const { t } = useT();
  const pathname = usePathname();
  const Icon = item.icon;
  const label = t(item.key);
  const active = item.href !== undefined && pathname === item.href;

  const inner = (
    <>
      <Icon aria-hidden="true" className="size-4 shrink-0" />
      <span className={cn("truncate", collapsed && "sr-only")}>{label}</span>
    </>
  );

  const rowClass = cn(
    "flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-sm font-medium transition-colors duration-150",
    collapsed && "justify-center px-0",
  );

  if (item.href === undefined) {
    return (
      <li>
        <Tooltip>
          <TooltipTrigger asChild>
            <span className="inline-flex w-full">
              <button
                type="button"
                aria-disabled="true"
                aria-label={`${label}. ${t("nav.unavailable")}`}
                className={cn(
                  rowClass,
                  "cursor-not-allowed text-muted-foreground/70 opacity-60",
                )}
              >
                {inner}
              </button>
            </span>
          </TooltipTrigger>
          <TooltipContent side="right">{t("nav.unavailable")}</TooltipContent>
        </Tooltip>
      </li>
    );
  }

  return (
    <li>
      <Link
        href={item.href}
        aria-current={active ? "page" : undefined}
        title={collapsed ? label : undefined}
        className={cn(
          rowClass,
          active
            ? "bg-brand-soft text-foreground"
            : "text-ink-secondary hover:bg-surface-hover",
        )}
      >
        {inner}
      </Link>
    </li>
  );
}

export function Sidebar() {
  const { t } = useT();
  const collapsed = useUiStore((state) => state.sidebarCollapsed);
  const toggleSidebar = useUiStore((state) => state.toggleSidebar);

  return (
    <aside
      className={cn(
        "sticky top-0 hidden h-dvh shrink-0 flex-col border-r border-line bg-surface-card md:flex",
        collapsed ? "w-16" : "w-60",
      )}
    >
      <div className={cn("flex items-center gap-2 px-3 py-3", collapsed && "justify-center px-0")}>
        <span aria-hidden="true" className="size-2.5 rounded-full bg-brand" />
        <span className={cn("text-sm font-semibold tracking-tight", collapsed && "sr-only")}>
          {t("app.name")}
        </span>
      </div>

      <nav aria-label={t("nav.main_landmark")} className="flex-1 overflow-y-auto px-2 pb-2">
        <p
          className={cn(
            "px-1.5 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground",
            collapsed && "sr-only",
          )}
        >
          {t("nav.primary")}
        </p>
        <ul className="flex flex-col gap-0.5">
          {PRIMARY_NAV.map((item) => (
            <NavRow key={item.key} item={item} collapsed={collapsed} />
          ))}
        </ul>

        <p
          className={cn(
            "px-1.5 pb-1 pt-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground",
            collapsed && "sr-only",
          )}
        >
          {t("nav.secondary")}
        </p>
        <ul className="flex flex-col gap-0.5">
          {SECONDARY_NAV.map((item) => (
            <NavRow key={item.key} item={item} collapsed={collapsed} />
          ))}
        </ul>
      </nav>

      <div className="border-t border-line p-2">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={toggleSidebar}
          className={cn("w-full justify-start gap-2 text-muted-foreground", collapsed && "justify-center px-0")}
          aria-label={collapsed ? t("nav.expand") : t("nav.collapse")}
        >
          {collapsed ? (
            <ChevronsRight aria-hidden="true" className="size-4" />
          ) : (
            <ChevronsLeft aria-hidden="true" className="size-4" />
          )}
          <span className={cn(collapsed && "sr-only")}>
            {collapsed ? t("nav.expand") : t("nav.collapse")}
          </span>
        </Button>
      </div>
    </aside>
  );
}
