<script setup lang="ts">
import { ref, watch, onMounted, onBeforeUnmount, nextTick } from "vue";
import { marked } from "marked";
import katex from "katex";
import markedKatex from "marked-katex-extension";
import DOMPurify from "dompurify";
import "katex/dist/katex.min.css";
import type { A2UIMarkdownWidget } from "../../types/a2ui";
import { maskSensitiveHtml, maskSensitiveText, usePrivacy } from "../../composables/usePrivacy";
import { runApiUrl } from "../../composables/useRuns";
import { sanitizeSvg } from "../../utils/sanitize";
import DiagramModal from "./DiagramModal.vue";
import { FileText, Copy, Check } from "lucide-vue-next";

const props = defineProps<{
  widget: A2UIMarkdownWidget;
  runId: string;
}>();

const { isPrivacyMode } = usePrivacy();

type PeleRender = typeof import("pele").render;
let peleRenderPromise: Promise<PeleRender> | null = null;
function loadPeleRender(): Promise<PeleRender> {
  peleRenderPromise ??= import("pele").then((m) => m.render);
  return peleRenderPromise;
}

const rawContent = ref<string>("");
const renderedHtml = ref<string>("");
const isLoading = ref<boolean>(false);
const copied = ref<boolean>(false);
const markdownContainer = ref<HTMLElement | null>(null);

// Diagram zoom modal state
const isModalOpen = ref<boolean>(false);
const activeSvgHtml = ref<string>("");
let activeContainerEl: HTMLElement | null = null;

let loadController: AbortController | null = null;

function escapeHtml(str: string): string {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

// Configure custom renderer for Marked to isolate Mermaid diagram blocks and Math blocks
const renderer = new marked.Renderer();
renderer.code = function (token: any, langParam?: string) {
  const text = typeof token === "string" ? token : token?.text || "";
  const lang = (typeof token === "object" && token?.lang ? token.lang : langParam || "")
    .trim()
    .toLowerCase();

  if (lang === "mermaid" || lang.startsWith("mermaid")) {
    const safeCode = encodeURIComponent(text.trim());
    return `<div class="diagram-block-wrapper relative group my-8">
      <div class="diagram-container not-prose p-4 rounded-2xl bg-base-300/60 border border-base-300 flex justify-center overflow-x-auto cursor-zoom-in transition-colors hover:border-primary/40" data-diagram-code="${safeCode}" title="Click to zoom and pan diagram"></div>
      <button
        type="button"
        class="diagram-zoom-btn absolute top-3 right-3 btn btn-xs sm:btn-sm btn-neutral/90 hover:btn-primary backdrop-blur-md shadow-md border border-base-content/10 gap-1.5 opacity-90 sm:opacity-0 sm:group-hover:opacity-100 focus:opacity-100 transition-all duration-200 z-10 text-base-content hover:text-primary-content"
        title="Expand & Pan Diagram"
      >
        <svg xmlns="http://www.w3.org/2000/svg" class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6"/><path d="M9 21H3v-6"/><path d="M21 3l-7 7"/><path d="M3 21l7-7"/></svg>
        <span class="text-xs font-semibold">Expand</span>
      </button>
    </div>`;
  }
  if (lang === "math" || lang === "latex" || lang === "katex") {
    try {
      const rendered = katex.renderToString(text.trim(), {
        displayMode: true,
        throwOnError: false,
      });
      return `<div class="katex-block not-prose my-4 overflow-x-auto flex justify-center">${rendered}</div>`;
    } catch (e) {
      console.warn("KaTeX code block render error:", e);
    }
  }
  const escaped = typeof token === "object" && token?.escaped ? text : escapeHtml(text);
  return `<pre class="bg-base-300 p-4 rounded-xl overflow-x-auto text-xs font-mono text-base-content my-4"><code>${escaped}</code></pre>`;
};

marked.use(
  markedKatex({
    throwOnError: false,
    nonStandard: true,
  }),
);
marked.use({ renderer });

async function renderDiagrams() {
  if (!markdownContainer.value) return;

  if (document.fonts) {
    await document.fonts.ready;
  }

  const containers = markdownContainer.value.querySelectorAll<HTMLElement>(".diagram-container");
  if (containers.length === 0) return;

  const renderPele = await loadPeleRender();

  for (const el of containers) {
    const code = decodeURIComponent(el.getAttribute("data-diagram-code") || "");
    if (!code) continue;
    try {
      const { svg } = renderPele(code);
      el.innerHTML = sanitizeSvg(svg);
      if (isPrivacyMode.value) maskTextNodes(el);
    } catch (err) {
      console.warn("Pele render error:", err);
      el.innerHTML = `<pre class="text-xs font-mono text-rose-400 bg-base-300 p-4 rounded-xl overflow-x-auto">${escapeHtml(isPrivacyMode.value ? maskSensitiveText(code) : code)}</pre>`;
    }
  }

  if (isModalOpen.value && activeContainerEl) {
    const activeSvg = activeContainerEl.querySelector("svg");
    if (activeSvg) {
      activeSvgHtml.value = activeSvg.outerHTML;
    }
  }
}

function openModalForContainer(container: HTMLElement) {
  const svgEl = container.querySelector("svg");
  if (svgEl) {
    activeContainerEl = container;
    activeSvgHtml.value = svgEl.outerHTML;
    isModalOpen.value = true;
  }
}

function handleMarkdownClick(e: MouseEvent) {
  const target = e.target as HTMLElement | null;
  if (!target) return;

  const zoomBtn = target.closest<HTMLElement>(".diagram-zoom-btn");
  if (zoomBtn) {
    e.preventDefault();
    e.stopPropagation();
    const wrapper = zoomBtn.closest<HTMLElement>(".diagram-block-wrapper");
    const container = wrapper?.querySelector<HTMLElement>(".diagram-container");
    if (container) {
      openModalForContainer(container);
    }
    return;
  }

  const container = target.closest<HTMLElement>(".diagram-container");
  if (container && !target.closest("a, button, input, textarea, select")) {
    openModalForContainer(container);
  }
}

function maskTextNodes(root: Node) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.nodeValue) n.nodeValue = maskSensitiveText(n.nodeValue);
  }
}

async function renderMarkdown() {
  let html = marked.parse(rawContent.value) as string;
  if (isPrivacyMode.value) html = maskSensitiveHtml(html);
  // Sanitize last so nothing after it can reintroduce markup.
  renderedHtml.value = DOMPurify.sanitize(html);
  await nextTick();
  await renderDiagrams();
}

async function loadMarkdownContent() {
  if (props.widget.content) {
    loadController?.abort();
    rawContent.value = props.widget.content;
    isLoading.value = false;
    await renderMarkdown();
    return;
  }

  if (props.widget.sourceMd) {
    loadController?.abort();
    const ctrl = new AbortController();
    loadController = ctrl;
    isLoading.value = true;
    try {
      const res = await fetch(
        `${runApiUrl(props.runId, "file")}?name=${encodeURIComponent(props.widget.sourceMd)}`,
        { signal: ctrl.signal },
      );
      if (ctrl.signal.aborted) return;
      if (res.ok) {
        rawContent.value = await res.text();
      }
    } catch (e) {
      if (ctrl.signal.aborted) return;
      console.error(e);
    } finally {
      if (loadController === ctrl) {
        isLoading.value = false;
        loadController = null;
      }
    }
    if (ctrl.signal.aborted) return;
    await renderMarkdown();
  }
}

function copyContent() {
  const text = isPrivacyMode.value ? maskSensitiveText(rawContent.value) : rawContent.value;
  navigator.clipboard.writeText(text);
  copied.value = true;
  setTimeout(() => {
    copied.value = false;
  }, 2000);
}

onMounted(() => {
  loadMarkdownContent();
});

onBeforeUnmount(() => {
  loadController?.abort();
});

watch(
  () => [props.widget, props.runId],
  () => {
    loadMarkdownContent();
  },
  { deep: true },
);

watch(isPrivacyMode, () => {
  renderMarkdown();
});
</script>

<template>
  <div class="card bg-base-200 border border-base-300 p-6 sm:p-8 shadow-sm min-h-[400px] space-y-4">
    <div class="flex items-center justify-between pb-3 border-b border-base-300">
      <div class="flex items-center gap-2">
        <FileText class="w-5 h-5 text-primary" />
        <h3 class="text-base font-bold text-base-content">
          {{ widget.title || widget.sourceMd || "Markdown Document" }}
        </h3>
      </div>
      <button
        @click="copyContent"
        class="btn btn-sm btn-outline border-base-300 gap-1.5 text-xs text-base-content/80 hover:text-base-content"
      >
        <component :is="copied ? Check : Copy" class="w-4 h-4 text-primary" />
        <span>{{ copied ? "Copied" : "Copy Markdown" }}</span>
      </button>
    </div>

    <div v-if="isLoading" class="flex justify-center items-center py-20">
      <span class="loading loading-spinner text-primary loading-lg"></span>
    </div>
    <div
      v-else
      ref="markdownContainer"
      @click="handleMarkdownClick"
      class="prose max-w-none text-base-content prose-headings:text-base-content prose-p:text-base-content/90 prose-strong:text-base-content prose-table:border-base-300 prose-th:bg-base-300/60 prose-th:text-base-content prose-td:text-base-content/90 prose-th:p-2.5 prose-td:p-2.5 prose-th:text-xs prose-td:text-xs prose-td:font-mono text-sm leading-relaxed"
      v-html="renderedHtml"
    ></div>

    <!-- Diagram Pan & Zoom Lightbox Modal -->
    <DiagramModal
      :is-open="isModalOpen"
      :svg-html="activeSvgHtml"
      :title="widget.title || 'Diagram Preview'"
      @close="isModalOpen = false"
    />
  </div>
</template>
