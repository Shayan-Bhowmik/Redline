"use client";
import { useCallback, useId, useState } from "react";
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { EmptyState, ErrorState, Loading, Skeleton } from "@/components/states";
import { Button } from "@/components/ui/button";
import {
  describeDays,
  findingsPerDay,
  RANGES,
  reviewsPerDay,
  TOP_RULES,
  topRules,
  type DayCount,
  type Range,
  type RuleCount,
  type SeveritySeries,
} from "@/lib/analytics";
import { api, type Schemas } from "@/lib/api/client";
import { must, useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";

type Loaded = { usage: Schemas["Usage"]; rules: Schemas["RuleOut"][] };

// Marks use the design tokens; text stays in text tokens, never a series color.
const ACCENT = "var(--rl-accent)";
const SEVERITY_FILL = {
  critical: "var(--rl-sev-critical)",
  high: "var(--rl-sev-high)",
  medium: "var(--rl-sev-medium)",
  low: "var(--rl-sev-low)",
  info: "var(--rl-sev-low)", // as on the chips; each severity has its own labeled chart
} as const;
const GRID = "rgb(255 255 255 / 0.08)";
const TICK = { fill: "rgb(255 255 255 / 0.65)", fontSize: 12 };
const BAR = { maxBarSize: 24, radius: [4, 4, 0, 0] as [number, number, number, number], isAnimationActive: false };

export default function AnalyticsPage() {
  const [range, setRange] = useState<Range>("7d");
  return (
    <>
      <h1 className="title-fade font-display text-[36px]/[40px] tracking-[-0.4px] sm:text-page">Analytics</h1>
      <p className="mt-1.5 mb-6 text-muted-foreground">Posted reviews and their findings, per UTC day, across your repositories.</p>
      <RangeControl range={range} onChange={setRange} />
      <Charts key={range} range={range} />
    </>
  );
}

function RangeControl({ range, onChange }: { range: Range; onChange: (r: Range) => void }) {
  const name = useId();
  return (
    <fieldset className="mb-6">
      <legend className="sr-only">Period</legend>
      <div className="inline-flex rounded-[12px] border border-border bg-surface-2 p-1">
        {(Object.keys(RANGES) as Range[]).map((r) => (
          <label
            key={r}
            className={cn(
              "flex h-11 cursor-pointer items-center rounded-[9px] px-4 text-muted-foreground has-[:checked]:bg-white/10 has-[:checked]:text-foreground has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring",
            )}
          >
            <input type="radio" name={name} value={r} checked={range === r} onChange={() => onChange(r)} className="sr-only" />
            Last {RANGES[r]}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Charts({ range }: { range: Range }) {
  const loaded = useLoad(
    useCallback(async (): Promise<Loaded> => {
      const client = api();
      const [usage, rules] = await Promise.all([
        client.GET("/usage", { params: { query: { range } } }).then(must),
        client.GET("/rules").then(must),
      ]);
      return { usage, rules };
    }, [range]),
  );
  if (loaded.status === "loading") return <ChartsSkeleton />;
  if (loaded.status === "error") return <ErrorState message={loaded.message} onRetry={loaded.retry} />;
  const { usage, rules } = loaded.data;
  if (usage.reviews === 0) {
    return (
      <EmptyState title={`No reviews in the last ${RANGES[range]}`}>
        Charts appear once Redline has posted a review in one of your repositories.
      </EmptyState>
    );
  }
  const reviews = reviewsPerDay(usage);
  const severities = findingsPerDay(usage);
  const top = topRules(usage, rules);
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4.5 xl:grid-cols-2">
      <Panel
        title="Reviews per day"
        note={`${usage.reviews} posted`}
        description={describeDays("Reviews per day", reviews)}
        table={<DayTable rows={reviews} what="Reviews" />}
      >
        <ResponsiveContainer width="100%" height={240}>
          <BarChart data={reviews} title="Reviews per day" desc={describeDays("Reviews per day", reviews)} margin={{ top: 8, right: 4, bottom: 0, left: -16 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey="label" tick={TICK} tickLine={false} axisLine={{ stroke: GRID }} minTickGap={12} />
            <YAxis allowDecimals={false} tick={TICK} tickLine={false} axisLine={false} width={44} />
            <Tooltip cursor={{ fill: "rgb(255 255 255 / 0.04)" }} content={<Tip unit="reviews" />} />
            <Bar dataKey="count" name="Reviews" fill={ACCENT} {...BAR} />
          </BarChart>
        </ResponsiveContainer>
      </Panel>

      <Panel
        title="Findings by severity"
        note={`${severities.reduce((sum, s) => sum + s.total, 0)} findings`}
        description={severities.map((s) => describeDays(`${s.severity} findings per day`, s.days)).join(" ")}
        table={<SeverityTable series={severities} />}
      >
        <SeverityMultiples series={severities} />
      </Panel>

      <Panel
        title="Top rules"
        note={top.length === TOP_RULES ? `top ${TOP_RULES}` : `${top.length} rules`}
        description={
          top.length
            ? `Rules by findings: ${top.map((r) => `${r.id} ${r.title}, ${r.count}`).join("; ")}.`
            : "No findings in this period."
        }
        table={<RuleTable rows={top} />}
        wide
      >
        {top.length === 0 ? (
          <p className="py-6 text-center text-muted-foreground">No findings in this period.</p>
        ) : (
          <ResponsiveContainer width="100%" height={top.length * 36 + 16}>
            <BarChart data={top} layout="vertical" title="Top rules by findings" margin={{ top: 0, right: 40, bottom: 0, left: 0 }}>
              <XAxis type="number" hide allowDecimals={false} />
              <YAxis type="category" dataKey="id" tick={{ ...TICK, fontFamily: "var(--font-mono)" }} tickLine={false} axisLine={false} width={72} />
              <Tooltip cursor={{ fill: "rgb(255 255 255 / 0.04)" }} content={<RuleTip />} />
              <Bar dataKey="count" name="Findings" fill={ACCENT} maxBarSize={20} radius={[0, 4, 4, 0]} isAnimationActive={false}>
                <LabelList dataKey="count" position="right" fill="rgb(255 255 255 / 0.65)" fontSize={12} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </Panel>
    </div>
  );
}

/** One small chart per severity on a shared scale, so no chart relies on telling colors apart. */
function SeverityMultiples({ series }: { series: SeveritySeries[] }) {
  const max = Math.max(1, ...series.flatMap((s) => s.days.map((d) => d.count)));
  const last = (i: number) => i === series.length - 1;
  return (
    <div className="flex flex-col gap-1.5">
      {series.map((s, i) => (
        <div key={s.severity} className="grid grid-cols-[96px_minmax(0,1fr)] items-end gap-3">
          <div className={cn("text-sm", last(i) ? "pb-7" : "pb-0.5")}>
            <span aria-hidden className="mr-2 inline-block size-2.5 rounded-full" style={{ background: SEVERITY_FILL[s.severity] }} />
            <span className="capitalize">{s.severity}</span>
            <span className="ml-1.5 text-faint">{s.total}</span>
          </div>
          <ResponsiveContainer width="100%" height={last(i) ? 76 : 52}>
            <BarChart data={s.days} title={`${s.severity} findings per day`} desc={describeDays(`${s.severity} findings per day`, s.days)} margin={{ top: 4, right: 4, bottom: 0, left: 4 }}>
              <YAxis hide domain={[0, max]} />
              <XAxis
                dataKey="label"
                tick={last(i) ? TICK : false}
                height={last(i) ? 24 : 1}
                tickLine={false}
                axisLine={{ stroke: "rgb(255 255 255 / 0.16)" }}
                minTickGap={12}
              />
              <Tooltip cursor={{ fill: "rgb(255 255 255 / 0.04)" }} content={<Tip unit={`${s.severity} findings`} />} />
              <Bar dataKey="count" name={s.severity} fill={SEVERITY_FILL[s.severity]} {...BAR} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      ))}
    </div>
  );
}

type TipProps = { active?: boolean; payload?: Array<{ payload: DayCount }> };

function Tip({ active, payload, unit }: TipProps & { unit: string }) {
  const row = payload?.[0]?.payload;
  if (!active || !row) return null;
  return (
    <div className="rounded-[10px] border border-border bg-surface-2 px-3 py-2 text-sm shadow-lg">
      <div className="text-muted-foreground">{row.label}</div>
      <div>
        {row.count} {unit}
      </div>
    </div>
  );
}

function RuleTip({ active, payload }: { active?: boolean; payload?: Array<{ payload: RuleCount }> }) {
  const row = payload?.[0]?.payload;
  if (!active || !row) return null;
  return (
    <div className="max-w-64 rounded-[10px] border border-border bg-surface-2 px-3 py-2 text-sm shadow-lg">
      <div className="font-mono">{row.id}</div>
      <div className="text-muted-foreground">{row.title}</div>
      <div>{row.count} findings</div>
    </div>
  );
}

type PanelProps = {
  title: string;
  note: string;
  description: string;
  table: React.ReactNode;
  children: React.ReactNode;
  wide?: boolean;
};

function Panel({ title, note, description, table, children, wide }: PanelProps) {
  const id = useId();
  const [asTable, setAsTable] = useState(false);
  return (
    <section aria-labelledby={`${id}-title`} className={cn("rounded-tile border border-white/5 bg-card p-5 sm:p-6", wide && "xl:col-span-2")}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 id={`${id}-title`} className="font-display text-xl font-medium">
          {title} <span className="ml-1 text-base font-normal text-faint">{note}</span>
        </h2>
        <Button variant="outline" size="sm" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}>
          {asTable ? "Show chart" : "Show table"}
        </Button>
      </div>
      {asTable ? (
        table
      ) : (
        <figure>
          {children}
          <figcaption className="sr-only">{description} The same numbers are in the table view.</figcaption>
        </figure>
      )}
    </section>
  );
}

const th = "py-2 pr-4 text-left font-normal text-muted-foreground";
const td = "border-t border-border py-2 pr-4 tabular-nums";

function DayTable({ rows, what }: { rows: DayCount[]; what: string }) {
  return (
    <div tabIndex={0} role="region" aria-label={`${what} per day, table`} className="max-h-80 overflow-auto">
      <table className="w-full text-sm">
        <thead>
          <tr>
            <th scope="col" className={th}>Day (UTC)</th>
            <th scope="col" className={th}>{what}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.day}>
              <th scope="row" className={cn(td, "text-left font-normal")}>{r.label}</th>
              <td className={td}>{r.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SeverityTable({ series }: { series: SeveritySeries[] }) {
  return (
    <div tabIndex={0} role="region" aria-label="Findings by severity per day, table" className="max-h-80 overflow-auto">
      <table className="w-full text-sm">
        <thead>
          <tr>
            <th scope="col" className={th}>Day (UTC)</th>
            {series.map((s) => (
              <th key={s.severity} scope="col" className={cn(th, "capitalize")}>{s.severity}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {series[0].days.map((d, i) => (
            <tr key={d.day}>
              <th scope="row" className={cn(td, "text-left font-normal")}>{d.label}</th>
              {series.map((s) => (
                <td key={s.severity} className={td}>{s.days[i].count}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RuleTable({ rows }: { rows: RuleCount[] }) {
  if (rows.length === 0) return <p className="py-6 text-center text-muted-foreground">No findings in this period.</p>;
  return (
    <table className="w-full text-sm">
      <thead>
        <tr>
          <th scope="col" className={th}>Rule</th>
          <th scope="col" className={th}>Title</th>
          <th scope="col" className={th}>Findings</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.id}>
            <th scope="row" className={cn(td, "text-left font-mono font-normal")}>{r.id}</th>
            <td className={td}>{r.title}</td>
            <td className={td}>{r.count}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ChartsSkeleton() {
  return (
    <Loading>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4.5 xl:grid-cols-2">
        <Skeleton className="h-[320px]" />
        <Skeleton className="h-[320px]" />
        <Skeleton className="h-[260px] xl:col-span-2" />
      </div>
    </Loading>
  );
}
