"use client";

import * as React from "react";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { useCreateDataset } from "@/hooks/use-evaluation";
import { errorMessage } from "@/lib/api";
import type { EvalItem } from "@/lib/types";

interface Row {
  id: number;
  question: string;
  ground_truth: string;
  expected_sources: string;
  expect_abstain: boolean;
}

const emptyRow = (id: number): Row => ({ id, question: "", ground_truth: "", expected_sources: "", expect_abstain: false });

const JSON_EXAMPLE = `[
  {
    "question": "What is the refund window for annual plans?",
    "ground_truth": "30 days from purchase.",
    "expected_sources": ["billing-policy.pdf"],
    "expect_abstain": false
  },
  {
    "question": "What is the CEO's favourite colour?",
    "expect_abstain": true
  }
]`;

/** Parse pasted JSON: either an array of items or an object with an `items` array. */
function parseJsonItems(text: string): { items: EvalItem[]; name?: string; description?: string } {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch (e) {
    throw new Error(`Invalid JSON: ${(e as Error).message}`);
  }
  let rawItems: unknown;
  let name: string | undefined;
  let description: string | undefined;
  if (Array.isArray(data)) rawItems = data;
  else if (data && typeof data === "object" && Array.isArray((data as { items?: unknown }).items)) {
    const obj = data as { items: unknown[]; name?: unknown; description?: unknown };
    rawItems = obj.items;
    if (typeof obj.name === "string") name = obj.name;
    if (typeof obj.description === "string") description = obj.description;
  } else throw new Error("Expected an array of items or an object with an `items` array.");

  const items = (rawItems as unknown[]).map((raw, i): EvalItem => {
    if (!raw || typeof raw !== "object") throw new Error(`Item ${i + 1} is not an object.`);
    const r = raw as Record<string, unknown>;
    if (typeof r.question !== "string" || !r.question.trim()) throw new Error(`Item ${i + 1} is missing "question".`);
    const sources = r.expected_sources;
    if (sources !== undefined && !(Array.isArray(sources) && sources.every((s) => typeof s === "string"))) {
      throw new Error(`Item ${i + 1}: "expected_sources" must be an array of filenames.`);
    }
    return {
      question: r.question.trim(),
      ground_truth: typeof r.ground_truth === "string" && r.ground_truth.trim() ? r.ground_truth : null,
      expected_sources: (sources as string[] | undefined) ?? [],
      expect_abstain: r.expect_abstain === true,
    };
  });
  if (items.length === 0) throw new Error("Add at least one item.");
  if (items.length > 500) throw new Error("A dataset can contain at most 500 items.");
  return { items, name, description };
}

export function DatasetDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const create = useCreateDataset();
  const [name, setName] = React.useState("");
  const [description, setDescription] = React.useState("");
  const [mode, setMode] = React.useState<"rows" | "json">("rows");
  const [rows, setRows] = React.useState<Row[]>([emptyRow(1)]);
  const [json, setJson] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const nextId = React.useRef(2);

  const updateRow = (id: number, patch: Partial<Row>) =>
    setRows((prev) => prev.map((r) => (r.id === id ? { ...r, ...patch } : r)));

  const reset = () => {
    setName("");
    setDescription("");
    setRows([emptyRow(1)]);
    setJson("");
    setError(null);
    nextId.current = 2;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    let items: EvalItem[];
    let finalName = name.trim();
    let finalDescription = description.trim();
    try {
      if (mode === "json") {
        const parsed = parseJsonItems(json);
        items = parsed.items;
        if (!finalName && parsed.name) finalName = parsed.name;
        if (!finalDescription && parsed.description) finalDescription = parsed.description;
      } else {
        items = rows
          .filter((r) => r.question.trim())
          .map((r) => ({
            question: r.question.trim(),
            ground_truth: r.ground_truth.trim() || null,
            expected_sources: r.expected_sources
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean),
            expect_abstain: r.expect_abstain,
          }));
        if (items.length === 0) throw new Error("Add at least one question.");
      }
      if (!finalName) throw new Error("Dataset name is required.");
    } catch (err) {
      setError((err as Error).message);
      return;
    }
    create.mutate(
      { name: finalName, description: finalDescription || null, items },
      {
        onSuccess: (ds) => {
          toast.success(`Dataset "${ds.name}" created with ${ds.items.length} items`);
          reset();
          onOpenChange(false);
        },
        onError: (err) => setError(errorMessage(err)),
      },
    );
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>New evaluation dataset</DialogTitle>
          <DialogDescription>Questions with optional ground truth and the filenames that should be retrieved.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="ds-name">Name</Label>
              <Input id="ds-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="ds-desc">Description</Label>
              <Input id="ds-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
            </div>
          </div>
          <Tabs value={mode} onValueChange={(v) => setMode(v as "rows" | "json")}>
            <TabsList>
              <TabsTrigger value="rows">Row editor</TabsTrigger>
              <TabsTrigger value="json">Paste JSON</TabsTrigger>
            </TabsList>
            <TabsContent value="rows" className="space-y-3 pt-2">
              {rows.map((r, i) => (
                <fieldset key={r.id} className="space-y-2 rounded-md border p-3">
                  <legend className="text-muted-foreground px-1 text-xs">Item {i + 1}</legend>
                  <div className="flex gap-2">
                    <Input
                      aria-label={`Question ${i + 1}`}
                      placeholder="Question"
                      value={r.question}
                      onChange={(e) => updateRow(r.id, { question: e.target.value })}
                    />
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      aria-label={`Remove item ${i + 1}`}
                      disabled={rows.length === 1}
                      onClick={() => setRows((prev) => prev.filter((x) => x.id !== r.id))}
                    >
                      <Trash2 />
                    </Button>
                  </div>
                  <Textarea
                    aria-label={`Ground truth ${i + 1}`}
                    placeholder="Ground truth answer (optional)"
                    className="min-h-12"
                    value={r.ground_truth}
                    onChange={(e) => updateRow(r.id, { ground_truth: e.target.value })}
                  />
                  <div className="flex flex-wrap items-center gap-3">
                    <Input
                      aria-label={`Expected sources ${i + 1}`}
                      placeholder="Expected source filenames, comma-separated"
                      className="min-w-0 flex-1"
                      value={r.expected_sources}
                      onChange={(e) => updateRow(r.id, { expected_sources: e.target.value })}
                    />
                    <label className="flex items-center gap-2 text-sm">
                      <Checkbox
                        checked={r.expect_abstain}
                        onCheckedChange={(c) => updateRow(r.id, { expect_abstain: c === true })}
                      />
                      Expect abstain
                    </label>
                  </div>
                </fieldset>
              ))}
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setRows((prev) => [...prev, emptyRow(nextId.current++)])}
              >
                <Plus /> Add item
              </Button>
            </TabsContent>
            <TabsContent value="json" className="space-y-2 pt-2">
              <Textarea
                aria-label="Dataset JSON"
                value={json}
                onChange={(e) => setJson(e.target.value)}
                placeholder={JSON_EXAMPLE}
                className="min-h-64 font-mono text-xs"
              />
              <p className="text-muted-foreground text-xs">
                An array of items, or <code>{"{ name, description, items: [...] }"}</code>. Fields: question, ground_truth,
                expected_sources (filenames), expect_abstain.
              </p>
            </TabsContent>
          </Tabs>
          {error && (
            <p role="alert" className="text-destructive text-sm">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending && <Loader2 className="animate-spin" />}
              Create dataset
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
