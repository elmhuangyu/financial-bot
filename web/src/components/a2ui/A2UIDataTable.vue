<script setup lang="ts">
import { computed } from "vue";
import type { A2UIDataTableWidget } from "../../types/a2ui";
import { useTableData } from "../../composables/useTableData";
import { resolveBadgeClass } from "../../utils/badgeHelper";
import { Search, RotateCcw, Download, Table2 } from "lucide-vue-next";

const props = defineProps<{
  widget: A2UIDataTableWidget;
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

const processedRows = computed(() => sortRows(filterRows(rawRows.value)));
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

    <!-- Controls Toolbar -->
    <div
      v-if="widget.features?.search !== false || widget.features?.filters?.length"
      class="flex flex-wrap items-center gap-2 pt-1 pb-3 border-b border-base-300"
    >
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
              :class="[
                col.align === 'right'
                  ? 'text-right'
                  : col.align === 'center'
                    ? 'text-center'
                    : 'text-left',
                col.align === 'center' ? 'text-center' : '',
              ]"
            >
              <!-- Badge format -->
              <div
                v-if="col.format === 'badge'"
                class="flex flex-wrap gap-1 items-center"
                :class="
                  col.align === 'center'
                    ? 'justify-center'
                    : col.align === 'right'
                      ? 'justify-end'
                      : 'justify-start'
                "
              >
                <span
                  v-for="b in getBadgeList(row, col)"
                  :key="b"
                  class="badge badge-xs font-semibold whitespace-nowrap px-2 py-0.5"
                  :class="resolveBadgeClass(b, col)"
                >
                  {{ b }}
                </span>
              </div>
              <!-- Standard cell -->
              <span v-else>
                {{ formatCell(row, col) }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Table Footer / Count -->
    <div class="flex justify-between items-center text-xs text-base-content/60 font-sans pt-1">
      <span>Showing {{ processedRows.length }} rows</span>
    </div>
  </div>
</template>
