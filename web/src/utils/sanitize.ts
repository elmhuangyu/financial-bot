import DOMPurify from "dompurify";

/**
 * Sanitize an SVG string (e.g. Mermaid output) before inserting it with innerHTML/v-html.
 * Keeps SVG + filters, the inline <style> Mermaid emits, and foreignObject HTML labels;
 * strips scripts, event handlers and javascript: URLs.
 */
export function sanitizeSvg(svg: string): string {
  return DOMPurify.sanitize(svg, {
    USE_PROFILES: { svg: true, svgFilters: true, html: true },
    ADD_TAGS: ["foreignObject", "style"],
    HTML_INTEGRATION_POINTS: { foreignobject: true },
  });
}
