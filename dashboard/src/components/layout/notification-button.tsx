"use client";

import { Bell } from "lucide-react";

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

export function NotificationButton() {
  const { t } = useT();

  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button type="button" variant="ghost" size="icon" className="size-9">
          <Bell aria-hidden="true" className="size-4" />
          <span className="sr-only">{t("topbar.notifications")}</span>
        </Button>
      </SheetTrigger>
      <SheetContent side="right" className="w-full max-w-sm">
        <SheetHeader>
          <SheetTitle>{t("notifications.title")}</SheetTitle>
          <SheetDescription>{t("notifications.description")}</SheetDescription>
        </SheetHeader>
        <div className="px-4 pb-4">
          {/* No alerts endpoint exists, so this is an unavailable state, not an all-clear. */}
          <Alert
            severity="info"
            title={t("notifications.unavailable_title")}
            description={t("notifications.unavailable_body")}
            source={null}
          />
        </div>
      </SheetContent>
    </Sheet>
  );
}
