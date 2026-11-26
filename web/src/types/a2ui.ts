/** Display formats understood by the dashboard formatters. */
export type A2UIValueFormat = "currency" | "percent" | "number" | "string";

/** Primitive cell value as delivered by CSV parsing or inline manifest rows. */
export type A2UICellValue = string | number | boolean | null | undefined | string[];

/** One table row. Keys are column keys. */
export type A2UIRow = Record<string, A2UICellValue>;

/** JSON-compatible value (manifests are plain JSON; no functions). */
export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };

export interface A2UIKpi {
  id: string;
  label: string;
  value: number | string;
  format?: A2UIValueFormat;
  change?: string;
  changeType?: "positive" | "negative" | "neutral";
  subtext?: string;
  icon?: string;
  color?: "primary" | "secondary" | "accent" | "emerald" | "amber" | "purple" | "sky" | "rose";
}

export type A2UIWidget =
  | A2UIChartWidget
  | A2UIDataTableWidget
  | A2UIHoldingsTableWidget
  | A2UIMarkdownWidget
  | A2UIKeyValListWidget;

export interface A2UIBaseWidget {
  id: string;
  title?: string;
  description?: string;
  colSpan?: 1 | 2 | 3 | 4;
}

export interface A2UIChartDataset {
  label?: string;
  data: number[];
  /** Value format for this series (tooltips). Falls back to the widget's `valueFormat`. */
  format?: Exclude<A2UIValueFormat, "string">;
  backgroundColor?: string | string[];
  borderColor?: string;
  borderWidth?: number;
  borderDash?: number[];
  borderRadius?: number;
  pointRadius?: number;
  pointHoverRadius?: number;
  [key: string]: JsonValue | undefined;
}

export interface A2UIChartWidget extends A2UIBaseWidget {
  type: "chart";
  chartType: "donut" | "doughnut" | "pie" | "bar" | "horizontal-bar" | "line";
  labels: string[];
  datasets: A2UIChartDataset[];
  /**
   * Value format for the value axis and tooltips. Values are only treated as money
   * (converted + currency-prefixed) when this (or the dataset `format`) is "currency".
   * Defaults to "number".
   */
  valueFormat?: Exclude<A2UIValueFormat, "string">;
  /** Extra Chart.js options (plain JSON), deep-merged over the defaults. */
  options?: { [key: string]: JsonValue };
}

export interface A2UIDataTableColumn {
  key: string;
  label: string;
  align?: "left" | "center" | "right";
  format?: "currency" | "percent" | "number" | "badge" | "text" | "date";
  /** For percent columns: show a leading "+" on positive values. Defaults by column key. */
  signed?: boolean;
  badgeColorMap?: Record<string, string>;
  sortable?: boolean;
}

export interface A2UITableFilter {
  key: string;
  label: string;
  options?: string[];
}

export interface A2UIDataTableWidget extends A2UIBaseWidget {
  type: "data-table";
  sourceCsv?: string;
  headers?: string[];
  rows?: A2UIRow[];
  columns?: A2UIDataTableColumn[];
  features?: {
    search?: boolean;
    sort?: boolean;
    filters?: A2UITableFilter[];
    pagination?: boolean;
    exportCsv?: boolean;
    showTotals?: boolean;
  };
}

export interface A2UIHoldingsTableWidget extends A2UIBaseWidget {
  type: "holdings-table";
  sourceCsv?: string;
  headers?: string[];
  rows?: A2UIRow[];
  columns?: A2UIDataTableColumn[];
  features?: {
    search?: boolean;
    sort?: boolean;
    aggregateBy?: string;
    filters?: A2UITableFilter[];
    exportCsv?: boolean;
  };
}

export interface A2UIMarkdownWidget extends A2UIBaseWidget {
  type: "markdown";
  sourceMd?: string;
  content?: string;
}

export interface A2UIKeyValItem {
  label: string;
  value: number | string;
  format?: A2UIValueFormat;
  subtext?: string;
  color?: string;
  progressPct?: number;
}

export interface A2UIKeyValListWidget extends A2UIBaseWidget {
  type: "key-val-list";
  items: A2UIKeyValItem[];
}

export interface A2UITab {
  id: string;
  label: string;
  icon?: string;
  layout?: "grid-2" | "grid-3" | "stacked";
  widgets: A2UIWidget[];
}

export interface A2UIFxRates {
  /** CAD per 1 USD, used by the USD/CAD currency toggle. */
  usdCad?: number;
  /** Date the rate was observed (ISO yyyy-mm-dd). */
  asOfDate?: string;
  /** Free-text provenance, e.g. "Bank of Canada daily rate". */
  source?: string;
}

export interface A2UIManifest {
  schemaVersion: "1.0";
  title: string;
  asOfDate?: string;
  subtitle?: string;
  /** FX rates used to convert USD-base values for display. */
  fxRates?: A2UIFxRates;
  kpis: A2UIKpi[];
  tabs: A2UITab[];
}
