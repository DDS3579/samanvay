"use client";

import { useSyncExternalStore } from "react";
import { useTheme } from "next-themes";
import { Monitor, Moon, Sun } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useT } from "@/i18n";

const THEME_KEYS = {
  light: "theme.light",
  dark: "theme.dark",
  system: "theme.system",
} as const;

type ThemeChoice = keyof typeof THEME_KEYS;

const ICONS = { light: Sun, dark: Moon, system: Monitor } as const;

/** Mount detection without setState in an effect: false on the server, true on the client. */
const subscribeNoop = () => () => {};
const getClientSnapshot = () => true;
const getServerSnapshot = () => false;

export function ThemeMenu() {
  const { t } = useT();
  const { theme, setTheme } = useTheme();
  const mounted = useSyncExternalStore(subscribeNoop, getClientSnapshot, getServerSnapshot);

  const current = (mounted && theme ? theme : "system") as ThemeChoice;
  const Icon = ICONS[current] ?? Monitor;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="ghost" size="icon" className="size-9">
          <Icon aria-hidden="true" className="size-4" />
          <span className="sr-only">{t("theme.menu_label")}</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-40">
        <DropdownMenuRadioGroup value={current} onValueChange={(value) => setTheme(value)}>
          {(Object.keys(THEME_KEYS) as ThemeChoice[]).map((choice) => {
            const ChoiceIcon = ICONS[choice];
            return (
              <DropdownMenuRadioItem key={choice} value={choice} className="gap-2">
                <ChoiceIcon aria-hidden="true" className="size-4" />
                {t(THEME_KEYS[choice])}
              </DropdownMenuRadioItem>
            );
          })}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
