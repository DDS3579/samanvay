"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { BOTTOM_NAV } from "@/components/layout/nav-items";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

export function BottomNav() {
  const { t } = useT();
  const pathname = usePathname();

  return (
    <nav
      aria-label={t("nav.main_landmark")}
      className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-surface-card md:hidden"
    >
      <ul className="grid grid-cols-5">
        {BOTTOM_NAV.map((item) => {
          const Icon = item.icon;
          const label = t(item.key);
          const active = item.href !== undefined && pathname === item.href;

          if (item.href === undefined) {
            return (
              <li key={item.key}>
                <button
                  type="button"
                  aria-disabled="true"
                  aria-label={`${label}. ${t("nav.unavailable")}`}
                  className="flex w-full cursor-not-allowed flex-col items-center gap-1 px-1 py-2 text-[11px] font-medium text-muted-foreground/60"
                >
                  <Icon aria-hidden="true" className="size-5" />
                  <span className="w-full truncate text-center leading-tight">{label}</span>
                </button>
              </li>
            );
          }

          return (
            <li key={item.key}>
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex w-full flex-col items-center gap-1 px-1 py-2 text-[11px] font-medium",
                  active ? "text-brand" : "text-ink-secondary",
                )}
              >
                <Icon aria-hidden="true" className="size-5" />
                <span className="w-full truncate text-center leading-tight">{label}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
