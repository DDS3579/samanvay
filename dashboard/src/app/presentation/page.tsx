"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

import { useUiStore } from "@/store/useUiStore";

/**
 * Dedicated Presentation route. The shell renders the guided flow whenever the
 * View is Presentation, so this page only moves the browser to the canonical
 * URL (`/?view=presentation`) and sets the View state.
 */
export default function PresentationRoute() {
  const router = useRouter();
  const setView = useUiStore((state) => state.setView);

  useEffect(() => {
    setView("presentation");
    router.replace("/?view=presentation");
  }, [router, setView]);

  return null;
}
