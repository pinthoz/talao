// The shapes the site's /api routes answer (src/app/api; the readings come from
// the model's computer, app/engine.py, through src/server/model.ts).

export type FieldKey =
  | "company" | "nif_seller" | "nif_buyer" | "invoice_number"
  | "date" | "total" | "iva_amount" | "address";

export interface ModelInfo {
  id: string;
  name: string;
  note: string;
  available: boolean;
}

export interface ServerStatus {
  server_running: boolean;
  served: string | null;
  switching: string | null;
  busy: boolean;
  models: ModelInfo[];
  can_switch?: boolean;
  /** Site only: false when the computer that runs the model cannot be reached. */
  reachable?: boolean;
}

export interface Item {
  description: string;
  quantity: string;
  amount: string;
  category: string;
  section: string;
}

export interface ItemsCheck {
  items_sum: string;
  total: string;
  missing_amounts?: number;
  matches_total: boolean | null;
}

export interface ReadResult {
  model: { id: string; name: string };
  fields: Record<FieldKey, string>;
  nif_valid: Partial<Record<"nif_seller" | "nif_buyer", boolean | null>>;
  items: Item[] | null;
  items_check: ItemsCheck | null;
  receipt_category: string | null;
  rotation: number;
  orientation?: { method?: string };
  seconds: { orientation?: number; fields?: number; total: number };
}

/** A reading as the page keeps it (and the archive stores it). */
export interface Reading extends ReadResult {
  id: string;
  when: string;
  name: string;
  thumb: string;
  edited?: boolean;
  /** Set by the server: the upright photo is kept (GET /api/readings/{id}/photo). */
  has_photo?: boolean;
  /** Set by the server in lists, whose rows leave `thumb` empty: GET /api/readings/{id}/thumb. */
  has_thumb?: boolean;
  /** Set by the server when this invoice was already in the history: the lists leave it out. */
  duplicate?: boolean;
  updated_at?: string;
}

export interface ReadingsPage { total: number; sum: number; readings: Reading[] }

export interface HistoryFilters {
  q?: string;
  category?: string;
  date_from?: string;
  date_to?: string;
  sort?: "date" | "read_at" | "total" | "company";
  order?: "asc" | "desc";
}

export interface Stats {
  count: number;
  total: number;
  iva: number;
  average: number;
  first_date: string | null;
  last_date: string | null;
  by_category: { category: string; total: number; count: number }[];
  by_month: { month: string; total: number; count: number }[];
  by_day: { day: string; total: number; count: number }[];
  top_companies: { company: string; total: number; count: number }[];
}

export interface Storage { path: string; bytes: number; readings: number }

export interface Health {
  status: string;
  api_version: string;
  model_server: "up" | "down";
  served_model: string | null;
  api_key_required: boolean;
}

export type ReadState = "empty" | "reading" | "done" | "error";
