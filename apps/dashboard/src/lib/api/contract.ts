// What the dashboard screens (PRD FR-26) rely on from each response. A field renamed, removed or
// retyped in the API fails `npm run typecheck` here. Type-only: nothing of this reaches the
// bundle. The P5 pages take over this job as they use the client.
import type { Schemas } from "./client";

type Expect<T extends true> = T;
type Fits<Actual, Needed> = [Actual] extends [Needed] ? true : false;

export type Contract = [
  Expect<Fits<Schemas["Me"], { id: number; login: string; avatar_url: string | null }>>,
  Expect<Fits<Schemas["TokenOut"], { token: string; expires_in: number }>>,
  Expect<Fits<Schemas["InstallationOut"], { id: number; account_login: string; status: string }>>,
  Expect<
    Fits<
      Schemas["RepositoryOut"],
      { id: number; full_name: string; enabled: boolean; can_admin: boolean }
    >
  >,
  Expect<Fits<Schemas["SettingsBody"], { enabled: boolean; settings: Record<string, unknown> }>>,
  Expect<Fits<Schemas["ReviewPage"], { items: Schemas["ReviewOut"][]; next_cursor: string | null }>>,
  Expect<
    Fits<
      Schemas["ReviewOut"],
      {
        id: number;
        pr_number: number;
        head_sha: string;
        run: number;
        status: string;
        counts: Record<string, number>;
        created_at: string;
      }
    >
  >,
  Expect<
    Fits<
      Schemas["FindingOut"],
      { file: string; line: number | null; rule_id: string; severity: string; message: string }
    >
  >,
  Expect<Fits<Schemas["ReviewDetail"], { full_name: string; findings: Schemas["FindingOut"][] }>>,
  Expect<
    Fits<
      Schemas["UsageDay"],
      {
        day: string;
        reviews: number;
        findings_by_severity: Record<string, number>;
        findings_by_rule: Record<string, number>;
      }
    >
  >,
  Expect<Fits<Schemas["Usage"], { days: Schemas["UsageDay"][]; reviews: number }>>,
];
