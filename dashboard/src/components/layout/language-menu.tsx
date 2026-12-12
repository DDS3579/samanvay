"use client";

import { Languages } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useT } from "@/i18n";
import { LANGS, useUiStore, type Lang } from "@/store/useUiStore";

const LANG_KEYS = { en: "lang.en", ne: "lang.ne" } as const;

export function LanguageMenu() {
  const { t } = useT();
  const lang = useUiStore((state) => state.lang);
  const setLang = useUiStore((state) => state.setLang);

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="ghost" size="icon" className="size-9">
          <Languages aria-hidden="true" className="size-4" />
          <span className="sr-only">{t("language.menu_label")}</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-40">
        <DropdownMenuRadioGroup value={lang} onValueChange={(value) => setLang(value as Lang)}>
          {LANGS.map((option) => (
            <DropdownMenuRadioItem key={option} value={option} lang={option}>
              {t(LANG_KEYS[option])}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
