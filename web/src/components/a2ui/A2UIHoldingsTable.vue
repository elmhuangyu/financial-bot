<script setup lang="ts">
import { ref, computed } from "vue";
import type { A2UIDataTableColumn, A2UIHoldingsTableWidget } from "../../types/a2ui";
import { parseNumeric } from "../../composables/useCurrency";
import { useTableData, type TableRow } from "../../composables/useTableData";
import { resolveBadgeClass } from "../../utils/badgeHelper";
import { Search, Combine, RotateCcw, Download, Table2 } from "lucide-vue-next";

const props = defineProps<{
  widget: A2UIHoldingsTableWidget;
  runId: string;
}>();

const {
  rawRows,
  isLoading,
  searchQuery,
  activeFilters,
  columns,
  filterOptionsMap,
  resetFilters,
  toggleSort,
  filterRows,
  sortRows,
  formatCell,
  getBadgeList,
  exportCsv,
} = useTableData(
  () => props.widget,
  () => props.runId,
);

const isAggregateMode = ref<boolean>(false);

interface HoldingRow extends TableRow {
  _is_aggregated?: boolean;
  account_label?: string;
  accounts_list?: string[];
  account_count?: number;
}

interface GroupAccumulator {
  row: TableRow;
  accounts: Set<string>;
  tax: Set<string>;
  owners: Set<string>;
}

function num(v: unknown): number {
  const n = parseNumeric(v);
  return Number.isNaN(n) ? 0 : n;
}

const totalPortfolioValue = computed(() =>
  rawRows.value.reduce((sum, r) => sum + num(r.market_value_usd), 0),
);

function pctOf(row: TableRow, total: number): number {
  return total > 0 ? (num(row.market_value_usd) / total) * 100 : 0;
}

// Processed Rows (Filtered + Aggregated + Sorted)
const processedRows = computed<HoldingRow[]>(() => {
  const total = totalPortfolioValue.value;
  const filtered = filterRows<TableRow>(rawRows.value);
  const aggKey = props.widget.features?.aggregateBy;

  let list: HoldingRow[] = filtered.map((r) => ({
    ...r,
    pct_of_portfolio: r.pct_of_portfolio !== undefined ? r.pct_of_portfolio : pctOf(r, total),
  }));

  if (isAggregateMode.value && aggKey) {
    const sumCols = columns.value.filter(
      (col: A2UIDataTableColumn) =>
        ["currency", "number", "percent"].includes(col.format || "") &&
        col.key !== aggKey &&
        col.key !== "pct_of_portfolio",
    );
    const groups = new Map<string, GroupAccumulator>();
    for (const row of filtered) {
      const primary = String(row[aggKey] || "OTHER");
      const account = String(row.account_label || row.account || "Default");
      const tax = String(row.tax_treatment || "Taxable");
      const owner = String(row.owner || "Primary");
      const g = groups.get(primary);
      if (!g) {
        groups.set(primary, {
          row: { ...row },
          accounts: new Set([account]),
          tax: new Set([tax]),
          owners: new Set([owner]),
        });
        continue;
      }
      g.accounts.add(account);
      g.tax.add(tax);
      g.owners.add(owner);
      for (const col of sumCols) {
        const a = parseNumeric(g.row[col.key] ?? 0);
        const b = parseNumeric(row[col.key] ?? 0);
        if (!Number.isNaN(a) && !Number.isNaN(b)) g.row[col.key] = a + b;
      }
    }

    list = Array.from(groups.values()).map((g) => {
      const accounts = Array.from(g.accounts);
      return {
        ...g.row,
        _is_aggregated: true,
        pct_of_portfolio: pctOf(g.row, total),
        account_label: accounts.join(", "),
        accounts_list: accounts,
        account_count: accounts.length,
        tax_treatment: Array.from(g.tax).join(", "),
        tax_treatments_list: Array.from(g.tax),
        owner: Array.from(g.owners).join(", "),
        owners_list: Array.from(g.owners),
      };
    });
  }

  return sortRows(list);
});

function formatBadgeLabel(badgeText: string, col?: A2UIDataTableColumn): string {
  if (!badgeText) return "";
  const key = col?.key?.toLowerCase() || "";
  if (key.includes("tax") || badgeText.toLowerCase().startsWith("tax-")) {
    if (badgeText.includes("-")) {
      const parts = badgeText.split("-");
      return parts[parts.length - 1].trim();
    }
  }
  return badgeText;
}
</script>

<template>
  <div class="card bg-base-200 border border-base-300 shadow-sm p-5 space-y-3">
    <!-- Header Block (Title & Description + Export) -->
    <div
      v-if="widget.title || widget.description || widget.features?.exportCsv !== false"
      class="flex flex-col sm:flex-row sm:items-center justify-between gap-2"
    >
      <div>
        <h3
          v-if="widget.title"
          class="text-base font-bold text-base-content flex items-center gap-2"
        >
          <Table2 class="w-5 h-5 text-primary" /> {{ widget.title }}
        </h3>
        <p v-if="widget.description" class="text-xs text-base-content/60 mt-0.5">
          {{ widget.description }}
        </p>
      </div>

      <!-- Export CSV Button -->
      <button
        v-if="widget.features?.exportCsv !== false"
        @click="exportCsv(processedRows)"
        class="btn btn-sm btn-outline border-base-300 text-base-content/80 hover:text-base-content gap-1 text-xs self-start sm:self-auto shrink-0"
      >
        <Download class="w-3.5 h-3.5 text-primary" />
        <span>Export CSV</span>
      </button>
    </div>

    <!-- Controls Toolbar (Stacked below title) -->
    <div
      v-if="
        widget.features?.aggregateBy ||
        widget.features?.search !== false ||
        widget.features?.filters?.length
      "
      class="flex flex-wrap items-center gap-2 pt-1 pb-3 border-b border-base-300"
    >
      <!-- Cross-Account Aggregate Assets Button -->
      <button
        v-if="widget.features?.aggregateBy"
        @click="isAggregateMode = !isAggregateMode"
        class="btn btn-sm gap-1.5 text-xs font-semibold rounded-lg transition-all"
        :class="
          isAggregateMode
            ? 'bg-primary text-white border-primary shadow-sm hover:bg-primary/90'
            : 'btn-outline border-base-300 text-base-content/70 hover:bg-base-300 hover:text-base-content'
        "
        title="Consolidate positions with identical symbols across all accounts"
      >
        <Combine class="w-4 h-4" :class="isAggregateMode ? 'text-white' : 'text-primary'" />
        <span>{{ isAggregateMode ? "Aggregated" : "Aggregate Assets" }}</span>
      </button>

      <!-- Search Input -->
      <div v-if="widget.features?.search !== false" class="relative w-full sm:w-48">
        <Search class="w-4 h-4 absolute left-3 top-2.5 text-base-content/50" />
        <input
          v-model="searchQuery"
          type="text"
          :placeholder="columns[0] ? `Search ${columns[0].label}...` : 'Search...'"
          class="input input-sm input-bordered w-full pl-9 rounded-lg bg-base-300 border-base-300 text-xs text-base-content placeholder:text-base-content/40"
        />
      </div>

      <!-- Filter Dropdowns -->
      <template v-if="widget.features?.filters">
        <select
          v-for="f in widget.features.filters"
          :key="f.key"
          :value="activeFilters[f.key] || ''"
          @change="activeFilters[f.key] = ($event.target as HTMLSelectElement).value"
          class="select select-sm select-bordered bg-base-300 text-xs rounded-lg text-base-content transition-colors"
          :class="activeFilters[f.key] ? 'border-primary/60 font-semibold' : 'border-base-300'"
        >
          <option value="">All {{ f.label || f.key }}</option>
          <option v-for="opt in filterOptionsMap[f.key] || []" :key="opt" :value="opt">
            {{ opt }}
          </option>
        </select>
      </template>

      <!-- Reset Button -->
      <button
        @click="resetFilters"
        class="btn btn-sm btn-ghost text-base-content/60 hover:text-base-content"
        title="Reset Filters"
      >
        <RotateCcw class="w-3.5 h-3.5" />
      </button>
    </div>

    <!-- Table -->
    <div class="overflow-x-auto rounded-xl border border-base-300">
      <div v-if="isLoading" class="flex justify-center items-center py-16">
        <span class="loading loading-spinner text-primary loading-md"></span>
      </div>
      <table v-else class="table table-xs w-full font-mono">
        <thead class="text-base-content/70 bg-base-300/80 uppercase select-none font-sans">
          <tr>
            <th
              v-for="col in columns"
              :key="col.key"
              @click="col.sortable !== false ? toggleSort(col.key) : null"
              class="hover:text-base-content"
              :class="[
                col.align === 'right'
                  ? 'text-right'
                  : col.align === 'center'
                    ? 'text-center'
                    : 'text-left',
                col.sortable !== false ? 'cursor-pointer' : '',
              ]"
            >
              {{ col.label }}
            </th>
          </tr>
        </thead>
        <tbody class="divide-y divide-base-300/60 text-base-content/90">
          <tr
            v-for="(row, idx) in processedRows"
            :key="idx"
            class="hover:bg-base-300/40 transition-all"
          >
            <td
              v-for="col in columns"
              :key="col.key"
              :class="
                col.align === 'right'
                  ? 'text-right'
                  : col.align === 'center'
                    ? 'text-center'
                    : 'text-left'
              "
            >
              <!-- Multi-account multi-line list for aggregated positions -->
              <div
                v-if="
                  col.key === 'account_label' && row._is_aggregated && (row.account_count ?? 0) > 1
                "
                class="flex flex-col gap-1 font-sans py-1 min-w-[140px]"
              >
                <div class="flex items-center gap-1.5">
                  <span class="badge badge-xs badge-tag-sky font-bold shrink-0 px-2 py-0.5"
                    >{{ row.account_count }} Accounts</span
                  >
                </div>
                <div class="flex flex-col gap-0.5 text-[11px] text-base-content/80 leading-tight">
                  <span
                    v-for="acc in row.accounts_list || (row.account_label || '').split(', ')"
                    :key="acc"
                    class="truncate max-w-[220px]"
                    :title="acc"
                  >
                    • {{ acc }}
                  </span>
                </div>
              </div>
              <!-- Badge format (split multi-badge & multi-line wrap) -->
              <div
                v-else-if="col.format === 'badge'"
                class="flex flex-wrap gap-1 items-center max-w-[240px]"
              >
                <span
                  v-for="b in getBadgeList(row, col)"
                  :key="b"
                  class="badge badge-xs font-semibold whitespace-nowrap px-2 py-0.5"
                  :class="resolveBadgeClass(b, col)"
                  :title="b"
                >
                  {{ formatBadgeLabel(b, col) }}
                </span>
              </div>
              <!-- Standard cell -->
              <span v-else :class="col.key === 'symbol' ? 'font-bold text-base-content' : ''">
                {{ formatCell(row, col) }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Table Footer / Count -->
    <div class="flex justify-between items-center text-xs text-base-content/60 font-sans pt-1">
      <span
        >Showing {{ processedRows.length }}
        {{ isAggregateMode ? "consolidated items" : "rows" }}</span
      >
    </div>
  </div>
</template>
