"use client";

import { Activity } from "lucide-react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { useT } from "@/i18n";
import { useUiStore } from "@/store/useUiStore";

/** Diagnostics drawer. Visible only in Engineer View. */
export function EngineerDrawer() {
  const { t } = useT();
  const view = useUiStore((state) => state.view);

  if (view !== "engineer") {
    return null;
  }

  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button type="button" variant="outline" size="sm" className="gap-1.5">
          <Activity aria-hidden="true" className="size-4" />
          <span className="hidden sm:inline">{t("engineer.open")}</span>
          <span className="sr-only sm:hidden">{t("engineer.open")}</span>
        </Button>
      </SheetTrigger>
      <SheetContent side="right" className="w-full max-w-sm">
        <SheetHeader>
          <SheetTitle>{t("engineer.title")}</SheetTitle>
          <SheetDescription>{t("engineer.description")}</SheetDescription>
        </SheetHeader>
        <div className="px-4 pb-4">
          <Alert
            severity="info"
            title={t("engineer.title")}
            description={t("engineer.unavailable")}
            source={null}
          />
        </div>
      </SheetContent>
    </Sheet>
  );
}
