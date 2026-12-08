"use client";

import * as React from "react";
import { Plus } from "lucide-react";

import { DatasetDialog } from "@/components/evaluation/dataset-dialog";
import { MetricsDashboard } from "@/components/evaluation/metrics-dashboard";
import { DatasetsTable, RunDetailSheet, RunDialog, RunsTable } from "@/components/evaluation/runs";
import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useSession } from "@/hooks/use-session";
import type { EvalDatasetOut } from "@/lib/types";

export default function EvaluationPage() {
  const { canEdit } = useSession();
  const [datasetOpen, setDatasetOpen] = React.useState(false);
  const [runTarget, setRunTarget] = React.useState<EvalDatasetOut | null>(null);
  const [runId, setRunId] = React.useState<string | null>(null);
  const [tab, setTab] = React.useState("runs");

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-4 md:p-6">
      <PageHeader
        title="Evaluation"
        description="Benchmark retrieval quality, groundedness and operational cost on curated question sets."
        actions={
          canEdit && (
            <Button onClick={() => setDatasetOpen(true)}>
              <Plus /> New dataset
            </Button>
          )
        }
      />

      <section aria-labelledby="metrics-heading" className="space-y-3">
        <h2 id="metrics-heading" className="text-lg font-semibold">
          Latest metrics
        </h2>
        <MetricsDashboard />
      </section>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="runs">Runs</TabsTrigger>
          <TabsTrigger value="datasets">Datasets</TabsTrigger>
        </TabsList>
        <TabsContent value="runs">
          <Card className="py-2">
            <CardContent className="px-2">
              <RunsTable onOpen={setRunId} />
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="datasets">
          <Card className="py-2">
            <CardContent className="px-2">
              <DatasetsTable onRun={setRunTarget} canRun={canEdit} />
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      <DatasetDialog open={datasetOpen} onOpenChange={setDatasetOpen} />
      <RunDialog
        dataset={runTarget}
        onOpenChange={(o) => {
          if (!o) {
            setRunTarget(null);
            setTab("runs");
          }
        }}
      />
      <RunDetailSheet runId={runId} onOpenChange={(o) => !o && setRunId(null)} />
    </div>
  );
}
