import { ref } from "vue";
import type { A2UIManifest } from "../types/a2ui";
import { useCurrency } from "./useCurrency";

export interface RunItem {
  id: string;
  name?: string | null;
  label: string;
  timestamp: string;
  isCurrent: boolean;
}

export interface FileItem {
  name: string;
  size: number;
  mtime: string;
  type: "csv" | "markdown" | "html" | "other";
}

const runs = ref<RunItem[]>([]);
const currentRunId = ref<string>("current");
const runManifest = ref<A2UIManifest | null>(null);
const runFiles = ref<FileItem[]>([]);
const isLoading = ref<boolean>(false);
const error = ref<string | null>(null);

let loadController: AbortController | null = null;

/** Build an API URL for a run, encoding the run id path segment. */
export function runApiUrl(runId: string, suffix: string): string {
  return `/api/runs/${encodeURIComponent(runId)}/${suffix}`;
}

function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

async function readError(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { error?: unknown };
    if (typeof body.error === "string") return body.error;
  } catch {
    // fall through
  }
  return `${res.status} ${res.statusText}`;
}

export function useRuns() {
  const { applyFxRates } = useCurrency();

  async function fetchRuns() {
    try {
      isLoading.value = true;
      error.value = null;
      const res = await fetch("/api/runs");
      if (!res.ok) throw new Error(`Failed to fetch runs: ${res.statusText}`);
      const data = (await res.json()) as { runs?: RunItem[] };
      runs.value = data.runs || [];
      if (!runs.value.some((r) => r.id === currentRunId.value) && runs.value.length > 0) {
        currentRunId.value = runs.value[0].id;
      }
    } catch (e) {
      error.value = errorMessage(e);
    } finally {
      isLoading.value = false;
    }
  }

  async function loadRunData(runId: string) {
    // Cancel any in-flight load so a slow earlier response can't overwrite this run's data.
    loadController?.abort();
    const controller = new AbortController();
    loadController = controller;
    const { signal } = controller;

    currentRunId.value = runId;
    isLoading.value = true;
    error.value = null;
    runManifest.value = null;
    runFiles.value = [];
    try {
      const [manifestRes, filesRes] = await Promise.all([
        fetch(runApiUrl(runId, "manifest"), { signal }),
        fetch(runApiUrl(runId, "files"), { signal }),
      ]);

      const manifest = manifestRes.ok ? ((await manifestRes.json()) as A2UIManifest) : null;
      const manifestError = manifestRes.ok ? null : await readError(manifestRes);
      const files = filesRes.ok
        ? (((await filesRes.json()) as { files?: FileItem[] }).files ?? [])
        : [];
      if (signal.aborted) return;

      runManifest.value = manifest;
      runFiles.value = files;
      applyFxRates(manifest?.fxRates);
      if (manifestError && manifestRes.status !== 404) error.value = manifestError;
    } catch (e) {
      if (signal.aborted) return;
      error.value = errorMessage(e);
      runManifest.value = null;
      runFiles.value = [];
      applyFxRates(null);
    } finally {
      if (loadController === controller) {
        isLoading.value = false;
        loadController = null;
      }
    }
  }

  async function selectRun(runId: string) {
    await loadRunData(runId);
  }

  return {
    runs,
    currentRunId,
    runManifest,
    runFiles,
    isLoading,
    error,
    fetchRuns,
    loadRunData,
    selectRun,
  };
}
