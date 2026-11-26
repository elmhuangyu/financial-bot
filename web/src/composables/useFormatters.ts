import { useCurrency, parseNumeric } from "./useCurrency";
import { usePrivacy, MASK, maskSensitiveText } from "./usePrivacy";
import type { A2UIDataTableColumn, A2UIValueFormat } from "../types/a2ui";

export type NumericFormat = "currency" | "percent" | "number";

/** Placeholder for missing / non-numeric values in numeric columns. */
export const EMPTY = "—";

/** Column keys that represent shares/weights: shown without a leading "+". */
const WEIGHT_KEY_RE = /(^pct$|pct_of|weight|allocation|share|portion|ratio)/i;

/** Whether a percent value should carry an explicit "+" sign for positive numbers. */
export function isSignedPercent(col: Pick<A2UIDataTableColumn, "key" | "signed">): boolean {
  if (typeof col.signed === "boolean") return col.signed;
  return !WEIGHT_KEY_RE.test(col.key);
}

/**
 * Privacy- and currency-aware formatters. Every monetary, numeric and percentage figure
 * is masked when privacy mode is on.
 */
export function useFormatters() {
  const { convert, currencyPrefix } = useCurrency();
  const { isPrivacyMode } = usePrivacy();

  function invalid(value: unknown): string {
    if (value === null || value === undefined) return EMPTY;
    const s = String(value).trim();
    return s === "" ? EMPTY : s;
  }

  /** Full-precision money in the active display currency. Input is USD base. */
  function formatMoney(value: unknown): string {
    const num = parseNumeric(value);
    if (Number.isNaN(num)) return invalid(value);
    if (isPrivacyMode.value) return MASK;
    const converted = convert(num);
    const sign = converted < 0 ? "-" : "";
    return (
      sign +
      currencyPrefix.value +
      Math.abs(converted).toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    );
  }

  /** Compact money for axis ticks ($1.2M, C$350k). Input is USD base. */
  function formatCompactMoney(value: unknown): string {
    const num = parseNumeric(value);
    if (Number.isNaN(num)) return invalid(value);
    if (isPrivacyMode.value) return MASK;
    const converted = convert(num);
    const sign = converted < 0 ? "-" : "";
    return sign + currencyPrefix.value + compact(Math.abs(converted));
  }

  function formatPercent(value: unknown, signed = true): string {
    const num = parseNumeric(value);
    if (Number.isNaN(num)) return invalid(value);
    if (isPrivacyMode.value) return MASK;
    return `${signed && num > 0 ? "+" : ""}${num.toFixed(2)}%`;
  }

  function formatNumber(value: unknown): string {
    const num = parseNumeric(value);
    if (Number.isNaN(num)) return invalid(value);
    if (isPrivacyMode.value) return MASK;
    return num.toLocaleString("en-US");
  }

  function formatCompactNumber(value: unknown): string {
    const num = parseNumeric(value);
    if (Number.isNaN(num)) return invalid(value);
    if (isPrivacyMode.value) return MASK;
    return (num < 0 ? "-" : "") + compact(Math.abs(num));
  }

  /** Format a value according to a schema format. Strings are passed through (masked text). */
  function formatValue(value: unknown, format?: A2UIValueFormat | string, signed = true): string {
    switch (format) {
      case "currency":
        return formatMoney(value);
      case "percent":
        return formatPercent(value, signed);
      case "number":
        return formatNumber(value);
      default:
        return formatText(value);
    }
  }

  /** Free text: masks money/percent-looking substrings in privacy mode. */
  function formatText(value: unknown): string {
    if (value === null || value === undefined) return "";
    const s = String(value);
    return isPrivacyMode.value ? maskSensitiveText(s) : s;
  }

  /** Compact axis tick formatter for the given series format. */
  function formatTick(value: unknown, format: NumericFormat): string {
    if (format === "currency") return formatCompactMoney(value);
    if (format === "percent") {
      const num = parseNumeric(value);
      if (Number.isNaN(num)) return invalid(value);
      return isPrivacyMode.value ? MASK : `${num}%`;
    }
    return formatCompactNumber(value);
  }

  return {
    formatMoney,
    formatCompactMoney,
    formatPercent,
    formatNumber,
    formatValue,
    formatText,
    formatTick,
  };
}

function compact(abs: number): string {
  if (abs >= 1e9) return `${trim(abs / 1e9)}B`;
  if (abs >= 1e6) return `${trim(abs / 1e6)}M`;
  if (abs >= 1e3) return `${trim(abs / 1e3)}k`;
  return trim(abs);
}

function trim(n: number): string {
  return Number(n.toFixed(n >= 100 ? 0 : n >= 10 ? 1 : 2)).toString();
}
