import { ref } from "vue";

const isPrivacyMode = ref<boolean>(false);

/** Placeholder shown in place of any masked figure. */
export const MASK = "••••••";

/**
 * Matches figures that should be hidden in privacy mode inside free text:
 * currency-prefixed/suffixed amounts ($1,234, C$12.5k, USD 1000, 1,000 CAD),
 * percentages (12.5%, -3%) and comma-grouped numbers (881,462.02).
 */
const SENSITIVE_FIGURE_RE = new RegExp(
  [
    // Prefixed currency amounts: $1,234.56 | C$12k | US$ 3.2M | USD 1,000 | CAD -50
    String.raw`(?:(?:US|CA|C|A)?\$|\b(?:USD|CAD)\s?)[-−]?\s?\d+(?:,\d{3})*(?:\.\d+)?(?:\s?(?:[kKmMbB]|bn|mm)\b)?`,
    // Suffixed currency amounts: 1,000 USD | 12.5k CAD
    String.raw`[-−]?\d+(?:,\d{3})*(?:\.\d+)?\s?(?:[kKmMbB]\s?)?(?:USD|CAD)\b`,
    // Percentages: 12.5% | -3 %
    String.raw`[-+−]?\d+(?:[.,]\d+)?\s?%`,
    // Comma-grouped numbers: 881,462.02
    String.raw`\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b`,
  ].join("|"),
  "g",
);

/** Mask monetary figures, percentages and grouped numbers in a plain-text string. */
export function maskSensitiveText(text: string): string {
  return text.replace(SENSITIVE_FIGURE_RE, MASK);
}

/** Mask sensitive figures in every text node of an HTML fragment (markup is preserved). */
export function maskSensitiveHtml(html: string): string {
  const tpl = document.createElement("template");
  tpl.innerHTML = html;
  const walker = document.createTreeWalker(tpl.content, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.nodeValue) n.nodeValue = maskSensitiveText(n.nodeValue);
  }
  return tpl.innerHTML;
}

export function usePrivacy() {
  function togglePrivacy() {
    isPrivacyMode.value = !isPrivacyMode.value;
  }

  return {
    isPrivacyMode,
    togglePrivacy,
  };
}
