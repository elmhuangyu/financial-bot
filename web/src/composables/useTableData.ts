import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import type {
  A2UICellValue,
  A2UIDataTableColumn,
  A2UIDataTableWidget,
  A2UIHoldingsTableWidget,
  A2UIRow,
} from "../types/a2ui";
import { parseNumeric } from "./useCurrency";
import { isSignedPercent, useFormatters } from "./useFormatters";
import { usePrivacy } from "./usePrivacy";
import { runApiUrl } from "./useRuns";

export type TableWidget = A2UIDataTableWidget | A2UIHoldingsTableWidget;

/** Row shape used during rendering; may carry derived/aggregation fields. */
export type TableRow = Record<string, unknown>;

/**
 * Shared state and behavior for the data-table and holdings-table widgets:
 * loading (with stale-request cancellation), column derivation, filtering, sorting,
 * cell formatting, badge splitting and privacy-aware CSV export.
 */
export function useTableData(getWidget: () => TableWidget, getRunId: () => string) {
  const { formatValue, formatText } = useFormatters();
  const { isPrivacyMode } = usePrivacy();

  const rawRows = ref<A2UIRow[]>([]);
  const headers = ref<string[]>([]);
  const isLoading = ref<boolean>(false);
  const searchQuery = ref<string>("");
  const activeFilters = ref<Record<string, string>>({});
  const sortKey = ref<string>("");
  const sortAsc = ref<boolean>(false);

  let controller: AbortController | null = null;

  async function loadData() {
    controller?.abort();
    const widget = getWidget();
    if (widget.rows && widget.rows.length > 0) {
      rawRows.value = widget.rows;
      headers.value = widget.headers || Object.keys(widget.rows[0] || {});
      isLoading.value = false;
      return;
    }
    if (!widget.sourceCsv) return;

    const ctrl = new AbortController();
    controller = ctrl;
    isLoading.value = true;
    try {
      const res = await fetch(
        `${runApiUrl(getRunId(), "file")}?name=${encodeURIComponent(widget.sourceCsv)}`,
        { signal: ctrl.signal },
      );
      if (res.ok) {
        const data = (await res.json()) as { headers?: string[]; rows?: A2UIRow[] };
        if (ctrl.signal.aborted) return;
        headers.value = data.headers || [];
        rawRows.value = data.rows || [];
      } else {
        headers.value = [];
        rawRows.value = [];
      }
    } catch (e) {
      if (!ctrl.signal.aborted) console.error(e);
    } finally {
      if (controller === ctrl) {
        isLoading.value = false;
        controller = null;
      }
    }
  }

  onMounted(loadData);
  onBeforeUnmount(() => controller?.abort());
  watch(() => [getWidget(), getRunId()], loadData, { deep: true });

  const columns = computed<A2UIDataTableColumn[]>(() => {
    const widget = getWidget();
    if (widget.columns && widget.columns.length > 0) return widget.columns;
    return headers.value.map((h) => ({
      key: h,
      label: h.replace(/_/g, " ").toUpperCase(),
      align: "left" as const,
      format: "text" as const,
      sortable: true,
    }));
  });

  const filterOptionsMap = computed(() => {
    const map: Record<string, string[]> = {};
    for (const f of getWidget().features?.filters || []) {
      if (f.options && f.options.length > 0) {
        map[f.key] = f.options;
      } else {
        const s = new Set<string>();
        for (const r of rawRows.value) {
          if (r[f.key]) s.add(String(r[f.key]));
        }
        map[f.key] = Array.from(s);
      }
    }
    return map;
  });

  function resetFilters() {
    searchQuery.value = "";
    activeFilters.value = {};
  }

  function toggleSort(key: string) {
    if (sortKey.value === key) {
      sortAsc.value = !sortAsc.value;
    } else {
      sortKey.value = key;
      sortAsc.value = true;
    }
  }

  /** Apply declared filters and the search box (matches the first column). */
  function filterRows<T extends TableRow>(rows: T[]): T[] {
    const q = searchQuery.value.trim().toLowerCase();
    const targetKey = columns.value[0]?.key;
    return rows.filter((row) => {
      for (const [k, val] of Object.entries(activeFilters.value)) {
        if (val && String(row[k]) !== val) return false;
      }
      if (q) {
        const key = targetKey || Object.keys(row)[0];
        if (
          key &&
          !String(row[key] ?? "")
            .toLowerCase()
            .includes(q)
        )
          return false;
      }
      return true;
    });
  }

  function sortRows<T extends TableRow>(rows: T[]): T[] {
    const key = sortKey.value;
    if (!key) return rows;
    const dir = sortAsc.value ? 1 : -1;
    return [...rows].sort((a, b) => {
      const numA = parseNumeric(a[key]);
      const numB = parseNumeric(b[key]);
      if (!Number.isNaN(numA) && !Number.isNaN(numB)) return (numA - numB) * dir;
      const strA = String(a[key] ?? "").toLowerCase();
      const strB = String(b[key] ?? "").toLowerCase();
      return strA < strB ? -dir : strA > strB ? dir : 0;
    });
  }

  function formatCell(row: TableRow, col: A2UIDataTableColumn): string {
    const val = row[col.key];
    if (col.format === "currency" || col.format === "number" || col.format === "percent") {
      return formatValue(val, col.format, isSignedPercent(col));
    }
    return formatText(val);
  }

  function getBadgeList(row: TableRow, col: A2UIDataTableColumn): string[] {
    const val = row[col.key] as A2UICellValue;
    if (val === undefined || val === null || val === "") return [];
    if (Array.isArray(val)) return val.map((v) => String(v).trim()).filter(Boolean);
    for (const listKey of [`${col.key}s_list`, `${col.key}_list`]) {
      const list = row[listKey];
      if (Array.isArray(list)) return list.map((v) => String(v).trim()).filter(Boolean);
    }
    const strVal = String(val);
    if (strVal.includes(",")) {
      return strVal
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    }
    return [strVal];
  }

  /** Export visible rows. In privacy mode, figures are exported masked (as displayed). */
  function exportCsv(rows: TableRow[]) {
    if (!rows.length) return;
    const cols = columns.value;
    const quote = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const cell = (r: TableRow, c: A2UIDataTableColumn) => {
      if (!isPrivacyMode.value) return r[c.key];
      return c.format === "badge" ? r[c.key] : formatCell(r, c);
    };
    const csvContent = [
      cols.map((c) => quote(c.label)).join(","),
      ...rows.map((r) => cols.map((c) => quote(cell(r, c))).join(",")),
    ].join("\n");

    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${getWidget().title || "export"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return {
    rawRows,
    headers,
    isLoading,
    searchQuery,
    activeFilters,
    sortKey,
    sortAsc,
    columns,
    filterOptionsMap,
    resetFilters,
    toggleSort,
    filterRows,
    sortRows,
    formatCell,
    getBadgeList,
    exportCsv,
  };
}
