<script setup lang="ts">
import { ref, onMounted, watch, onBeforeUnmount, nextTick } from "vue";
import { Chart, registerables, type ChartConfiguration, type TooltipItem } from "chart.js";
import type { A2UIChartWidget } from "../../types/a2ui";
import { useCurrency } from "../../composables/useCurrency";
import { usePrivacy } from "../../composables/usePrivacy";
import { useFormatters, type NumericFormat } from "../../composables/useFormatters";
import { deepMerge } from "../../utils/deepMerge";

Chart.register(...registerables);

const props = defineProps<{
  widget: A2UIChartWidget;
}>();

const { currentCurrency, fxRateUsdCad } = useCurrency();
const { isPrivacyMode } = usePrivacy();
const { formatValue, formatTick } = useFormatters();

const canvasRef = ref<HTMLCanvasElement | null>(null);
let chartInstance: Chart | null = null;

function asRecord(v: unknown): Record<string, unknown> {
  return typeof v === "object" && v !== null ? (v as Record<string, unknown>) : {};
}

/** Ensure obj[key] is an object and return it (used to re-attach callbacks after merge). */
function child(obj: Record<string, unknown>, key: string): Record<string, unknown> {
  if (typeof obj[key] !== "object" || obj[key] === null) obj[key] = {};
  return obj[key] as Record<string, unknown>;
}

function renderChart() {
  if (!canvasRef.value) return;
  if (chartInstance) {
    chartInstance.destroy();
    chartInstance = null;
  }

  const rawType = props.widget.chartType || "doughnut";
  const isHorizontal = rawType === "horizontal-bar";
  // Chart.js uses 'doughnut', normalize 'donut' to 'doughnut'
  const chartType = isHorizontal ? "bar" : rawType === "donut" ? "doughnut" : rawType;
  const isDonutOrPie = chartType === "doughnut" || chartType === "pie";
  // Values are only treated as money when the schema says so.
  const widgetFormat: NumericFormat = props.widget.valueFormat ?? "number";
  const valueAxis = isHorizontal ? "x" : "y";

  const defaultColors = [
    "#22c55e",
    "#0ea5e9",
    "#f59e0b",
    "#8b5cf6",
    "#ec4899",
    "#14b8a6",
    "#f97316",
    "#64748b",
  ];

  const datasets = (props.widget.datasets || []).map((ds) => ({
    ...ds,
    backgroundColor: ds.backgroundColor || defaultColors,
    borderColor:
      ds.borderColor ||
      (isDonutOrPie ? "#0f172a" : chartType === "line" ? "#3b82f6" : "transparent"),
    borderWidth:
      ds.borderWidth !== undefined
        ? ds.borderWidth
        : isDonutOrPie
          ? 2
          : chartType === "line"
            ? 2
            : 0,
    borderRadius: ds.borderRadius ?? (isDonutOrPie ? 0 : 6),
    pointRadius: ds.pointRadius ?? (chartType === "line" ? 2 : undefined),
    pointHoverRadius: ds.pointHoverRadius ?? (chartType === "line" ? 5 : undefined),
  }));

  // Privacy- and currency-aware callbacks. Re-attached after merging manifest options so
  // they can never be dropped by a user-supplied `options.plugins` / `options.scales`.
  const tooltipLabel = (context: TooltipItem<"bar">) => {
    const ds = props.widget.datasets?.[context.datasetIndex];
    const label = context.dataset.label || context.label || "";
    const val = isDonutOrPie ? context.raw : (asRecord(context.parsed)[valueAxis] ?? context.raw);
    return ` ${label}: ${formatValue(val, ds?.format ?? widgetFormat)}`;
  };
  const tickLabel = (value: string | number) => formatTick(value, widgetFormat);

  const userOptions = asRecord(props.widget.options);
  const baseOptions: Record<string, unknown> = {
    responsive: true,
    maintainAspectRatio: false,
    indexAxis: isHorizontal ? "y" : "x",
    plugins: {
      legend: {
        display:
          asRecord(asRecord(userOptions.plugins).legend).display ??
          (isDonutOrPie || chartType === "line"),
        position: isDonutOrPie ? "right" : "top",
        labels: {
          color: "#94a3b8",
          font: { family: "Inter, system-ui, sans-serif", size: 11 },
          boxWidth: 12,
          boxHeight: 12,
          padding: 10,
        },
      },
      tooltip: {
        backgroundColor: "#0f172a",
        titleColor: "#f8fafc",
        bodyColor: "#cbd5e1",
        borderColor: "#334155",
        borderWidth: 1,
        padding: 10,
        boxPadding: 4,
        usePointStyle: true,
      },
    },
  };

  if (!isDonutOrPie) {
    baseOptions.scales = {
      x: {
        grid: { color: "rgba(100, 116, 139, 0.15)" },
        ticks: { color: "#64748b", font: { size: 10 } },
      },
      y: {
        grid: { color: "rgba(100, 116, 139, 0.15)" },
        ticks: { color: "#64748b", font: { size: 10 } },
      },
    };
  } else {
    baseOptions.cutout = "65%";
  }

  const options = deepMerge(baseOptions, userOptions);
  child(child(child(options, "plugins"), "tooltip"), "callbacks").label = tooltipLabel;
  if (!isDonutOrPie) {
    child(child(child(options, "scales"), valueAxis), "ticks").callback = tickLabel;
  }

  try {
    chartInstance = new Chart(canvasRef.value, {
      type: chartType,
      data: {
        labels: props.widget.labels || [],
        datasets,
      },
      options,
    } as unknown as ChartConfiguration);
  } catch (err) {
    console.error("Failed to create Chart.js instance:", err);
  }
}

onMounted(() => {
  nextTick(() => {
    renderChart();
  });
});

watch(
  () => [props.widget, isPrivacyMode.value, currentCurrency.value, fxRateUsdCad.value],
  () => {
    nextTick(() => {
      renderChart();
    });
  },
  { deep: true },
);

onBeforeUnmount(() => {
  if (chartInstance) {
    chartInstance.destroy();
    chartInstance = null;
  }
});
</script>

<template>
  <div class="card bg-base-200 border border-base-300 p-6 shadow-sm flex flex-col min-h-[340px]">
    <div v-if="widget.title" class="pb-3 mb-4 border-b border-base-300">
      <h3 class="text-base font-bold text-base-content">{{ widget.title }}</h3>
      <p v-if="widget.description" class="text-xs text-base-content/60 mt-0.5">
        {{ widget.description }}
      </p>
    </div>

    <div class="relative w-full flex-1 min-h-[240px]">
      <canvas ref="canvasRef"></canvas>
    </div>
  </div>
</template>
