"use client";

import * as React from "react";
import { Filter, X } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { ScrollArea } from "@/components/ui/scroll-area";
import { useIndexedDocuments } from "@/hooks/use-documents";

export function DocumentFilter({
  value,
  onChange,
}: {
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  const docs = useIndexedDocuments();
  const [query, setQuery] = React.useState("");
  const items = (docs.data?.items ?? []).filter((d) => d.filename.toLowerCase().includes(query.toLowerCase()));
  const selected = new Set(value);

  const toggle = (id: string, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(id);
    else next.delete(id);
    onChange([...next]);
  };

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" aria-label="Filter by documents">
          <Filter />
          {value.length > 0 ? (
            <>
              Documents <Badge variant="info">{value.length}</Badge>
            </>
          ) : (
            "All documents"
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 p-0">
        <div className="space-y-2 border-b p-3">
          <p className="text-sm font-medium">Restrict answers to documents</p>
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search documents…"
            aria-label="Search documents"
            className="h-8"
          />
        </div>
        <ScrollArea className="max-h-64">
          <ul className="p-2">
            {docs.isPending && <li className="text-muted-foreground p-2 text-xs">Loading…</li>}
            {docs.data && items.length === 0 && <li className="text-muted-foreground p-2 text-xs">No indexed documents.</li>}
            {items.map((d) => {
              const id = `doc-filter-${d.id}`;
              return (
                <li key={d.id}>
                  <label htmlFor={id} className="hover:bg-accent flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm">
                    <Checkbox id={id} checked={selected.has(d.id)} onCheckedChange={(c) => toggle(d.id, c === true)} />
                    <span className="truncate">{d.filename}</span>
                  </label>
                </li>
              );
            })}
          </ul>
        </ScrollArea>
        {value.length > 0 && (
          <div className="border-t p-2">
            <Button variant="ghost" size="sm" className="w-full" onClick={() => onChange([])}>
              <X /> Clear filter
            </Button>
          </div>
        )}
      </PopoverContent>
    </Popover>
  );
}
