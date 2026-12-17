"use client";

import { AllocationList } from "@/components/allocation/allocation-list";
import { NodeHealthList } from "@/components/farms/node-health-list";
import { ResourceMap } from "@/components/farms/resource-map";
import { SafetyBlockNotice } from "@/components/farms/safety-block-notice";
import { UrgencyList } from "@/components/urgency/urgency-list";
import { ConnectionBanner } from "@/components/overview/connection-banner";
import { useEntities } from "@/hooks/use-entities";
import { useT } from "@/i18n";
import { LoadingState } from "@/components/ui/loading-state";

export default function FarmsPage() {
  const { t } = useT();
  const { snapshot, pack } = useEntities();

  return (
    <section className="mx-auto flex w-full max-w-6xl flex-col gap-3">
      <h1 className="text-lg font-semibold tracking-tight">
        {t("map.title", { consumer: t(pack.consumerLabelKey) })}
      </h1>

      <ConnectionBanner />

      {snapshot === null ? (
        <LoadingState rows={4} />
      ) : (
        <>
          <ResourceMap />
          <SafetyBlockNotice />
          <UrgencyList />
          <AllocationList />
          <NodeHealthList />
        </>
      )}
    </section>
  );
}
