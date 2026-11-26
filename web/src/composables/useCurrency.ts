import { computed, ref } from "vue";
import type { A2UIFxRates } from "../types/a2ui";

export type Currency = "USD" | "CAD";

/**
 * Fallback USD->CAD rate used only when the run's ui_manifest.json does not declare
 * `fxRates.usdCad`. The header shows when this fallback is in effect.
 */
export const DEFAULT_FX_USD_CAD = 1.3767;

export type FxSource = "manifest" | "default";

const currentCurrency = ref<Currency>("USD");
const fxRateUsdCad = ref<number>(DEFAULT_FX_USD_CAD);
const fxSource = ref<FxSource>("default");
const fxAsOfDate = ref<string | null>(null);
const fxProvenance = ref<string | null>(null);

/** Parse a numeric-looking value ("1,234.5", 1234.5, " $12 "). Returns NaN when invalid/empty. */
export function parseNumeric(value: unknown): number {
  if (typeof value === "number") return value;
  if (value === null || value === undefined || typeof value === "boolean") return NaN;
  const s = String(value)
    .trim()
    .replace(/[,$\s]/g, "");
  if (s === "") return NaN;
  return Number(s);
}

export function useCurrency() {
  function setCurrency(curr: Currency) {
    currentCurrency.value = curr;
  }

  /** Apply FX rates from a run manifest, falling back to the default when absent/invalid. */
  function applyFxRates(rates: A2UIFxRates | undefined | null) {
    const r = rates?.usdCad;
    if (typeof r === "number" && Number.isFinite(r) && r > 0) {
      fxRateUsdCad.value = r;
      fxSource.value = "manifest";
      fxAsOfDate.value = rates?.asOfDate ?? null;
      fxProvenance.value = rates?.source ?? null;
    } else {
      fxRateUsdCad.value = DEFAULT_FX_USD_CAD;
      fxSource.value = "default";
      fxAsOfDate.value = null;
      fxProvenance.value = null;
    }
  }

  /** Convert a USD-base amount to the active display currency. */
  function convert(usd: number): number {
    return currentCurrency.value === "CAD" ? usd * fxRateUsdCad.value : usd;
  }

  const currencyPrefix = computed(() => (currentCurrency.value === "CAD" ? "C$" : "$"));

  const fxLabel = computed(() => {
    const rate = fxRateUsdCad.value.toFixed(4);
    if (fxSource.value === "default") return `USD/CAD ${rate} (default, not from run)`;
    const parts = [`USD/CAD ${rate}`];
    if (fxAsOfDate.value) parts.push(`as of ${fxAsOfDate.value}`);
    if (fxProvenance.value) parts.push(fxProvenance.value);
    return parts.join(" · ");
  });

  return {
    currentCurrency,
    fxRateUsdCad,
    fxSource,
    fxLabel,
    currencyPrefix,
    setCurrency,
    applyFxRates,
    convert,
  };
}
