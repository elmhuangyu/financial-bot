import { Hono } from "hono";
import { serve } from "@hono/node-server";
import { serveStatic } from "@hono/node-server/serve-static";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import Papa from "papaparse";
import type { A2UIManifest, A2UITab } from "../src/types/a2ui";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT_DIR = path.resolve(__dirname, "../../");
const DATA_DIR = path.join(ROOT_DIR, "data");
const ARCHIVED_DIR = path.join(ROOT_DIR, "archived");

// Bind to loopback by default; only listen elsewhere when HOST is explicitly set.
const HOST = process.env.HOST || "127.0.0.1";
const PORT = Number(process.env.PORT) || 3000;

// Host header allowlist (DNS rebinding protection). Extra hosts may be added via
// ALLOWED_HOSTS (comma-separated) or implicitly via an explicit, non-wildcard HOST.
const ALLOWED_HOSTS = new Set<string>(["localhost", "127.0.0.1", "[::1]"]);
if (process.env.HOST && !["0.0.0.0", "::"].includes(process.env.HOST)) {
  ALLOWED_HOSTS.add(process.env.HOST.toLowerCase());
}
for (const h of (process.env.ALLOWED_HOSTS || "").split(",")) {
  if (h.trim()) ALLOWED_HOSTS.add(h.trim().toLowerCase());
}

function hostnameFromHeader(hostHeader: string): string {
  const h = hostHeader.trim().toLowerCase();
  if (h.startsWith("[")) {
    const end = h.indexOf("]");
    return end === -1 ? h : h.slice(0, end + 1);
  }
  return h.split(":")[0];
}

const app = new Hono();

// No CORS middleware: the Vite dev server proxies /api, so the API is same-origin only.
app.use("*", async (c, next) => {
  const host = c.req.header("host");
  if (!host || !ALLOWED_HOSTS.has(hostnameFromHeader(host))) {
    return c.text("Forbidden: invalid Host header", 403);
  }
  await next();
});

const RUN_ID_RE = /^[\w.-]+$/;

/** True when `child` is `parent` itself or lives beneath it. */
function isWithin(parent: string, child: string): boolean {
  const rel = path.relative(parent, child);
  return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
}

function realpathOrNull(p: string): string | null {
  try {
    return fs.realpathSync(p);
  } catch {
    return null;
  }
}

function isDirectory(p: string): boolean {
  try {
    return fs.statSync(p).isDirectory();
  } catch {
    return false;
  }
}

/**
 * Resolve the base directory for a run. Accepts only "current" or the name of an
 * existing directory directly inside archived/ (validated against a directory listing).
 */
function getRunBaseDir(runId: string): string | null {
  if (runId === "current") return DATA_DIR;
  if (!RUN_ID_RE.test(runId) || runId.includes("..") || runId.startsWith(".")) return null;
  if (!isDirectory(ARCHIVED_DIR)) return null;

  const exists = fs
    .readdirSync(ARCHIVED_DIR, { withFileTypes: true })
    .some((d) => d.isDirectory() && d.name === runId);
  if (!exists) return null;

  const candidate = path.resolve(ARCHIVED_DIR, runId);
  return isWithin(ARCHIVED_DIR, candidate) && candidate !== ARCHIVED_DIR ? candidate : null;
}

/** Resolve (symlink-free) output directory for a run, contained in its allowed root. */
function getOutputDirForRun(runId: string): string | null {
  const base = getRunBaseDir(runId);
  if (!base) return null;

  const allowedRoot = realpathOrNull(runId === "current" ? DATA_DIR : ARCHIVED_DIR);
  if (!allowedRoot) return null;

  const candidates =
    runId === "current" ? [path.join(base, "output")] : [path.join(base, "output"), base];
  for (const candidate of candidates) {
    const real = realpathOrNull(candidate);
    if (real && isDirectory(real) && isWithin(allowedRoot, real) && real !== allowedRoot) {
      return real;
    }
  }
  return null;
}

type ResolvedFile = { ok: true; path: string } | { ok: false; status: 400 | 404; error: string };

/**
 * Resolve a file name inside a run's output directory. Rejects anything that is not a
 * plain file name, and asserts the resolved (symlink-free) path stays inside `dir`.
 */
function resolveRunFile(dir: string, name: string): ResolvedFile {
  if (!name || name !== path.basename(name) || /[/\\\0]/.test(name) || name.startsWith(".")) {
    return { ok: false, status: 400, error: "Invalid file name" };
  }
  const real = realpathOrNull(path.join(dir, name));
  if (!real) return { ok: false, status: 404, error: `File ${name} not found` };
  if (!isWithin(dir, real) || real === dir) {
    return { ok: false, status: 400, error: "Invalid file name" };
  }
  try {
    if (!fs.statSync(real).isFile()) {
      return { ok: false, status: 404, error: `File ${name} not found` };
    }
  } catch {
    return { ok: false, status: 404, error: `File ${name} not found` };
  }
  return { ok: true, path: real };
}

const WIDGET_TYPES = new Set(["chart", "data-table", "holdings-table", "markdown", "key-val-list"]);

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** Minimal structural validation of ui_manifest.json. Returns an error string or null. */
function validateManifest(m: unknown): string | null {
  if (!isRecord(m)) return "manifest must be a JSON object";
  if (typeof m.title !== "string") return '"title" must be a string';
  if (m.kpis !== undefined && !Array.isArray(m.kpis)) return '"kpis" must be an array';
  if (!Array.isArray(m.tabs)) return '"tabs" must be an array';
  for (const [i, tab] of m.tabs.entries()) {
    if (!isRecord(tab)) return `tabs[${i}] must be an object`;
    if (typeof tab.id !== "string") return `tabs[${i}].id must be a string`;
    if (!Array.isArray(tab.widgets)) return `tabs[${i}].widgets must be an array`;
    for (const [j, w] of tab.widgets.entries()) {
      if (!isRecord(w)) return `tabs[${i}].widgets[${j}] must be an object`;
      if (typeof w.id !== "string") return `tabs[${i}].widgets[${j}].id must be a string`;
      if (typeof w.type !== "string" || !WIDGET_TYPES.has(w.type)) {
        return `tabs[${i}].widgets[${j}].type must be one of: ${[...WIDGET_TYPES].join(", ")}`;
      }
    }
  }
  if (m.fxRates !== undefined) {
    if (!isRecord(m.fxRates)) return '"fxRates" must be an object';
    const r = m.fxRates.usdCad;
    if (r !== undefined && (typeof r !== "number" || !Number.isFinite(r) || r <= 0)) {
      return '"fxRates.usdCad" must be a positive number';
    }
  }
  return null;
}

function getRunName(runDir: string): string | null {
  const candidates = [path.join(runDir, "name.txt"), path.join(runDir, "output", "name.txt")];
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      try {
        const content = fs.readFileSync(candidate, "utf-8").trim();
        if (content) return content;
      } catch {
        // Ignore read errors
      }
    }
  }
  return null;
}

// 1. List all available runs
app.get("/api/runs", (c) => {
  const runs: Array<{
    id: string;
    name: string | null;
    label: string;
    timestamp: string;
    isCurrent: boolean;
  }> = [];

  const currentOutputDir = path.join(DATA_DIR, "output");
  if (fs.existsSync(currentOutputDir) || fs.existsSync(DATA_DIR)) {
    const stats = fs.existsSync(currentOutputDir)
      ? fs.statSync(currentOutputDir)
      : fs.statSync(DATA_DIR);
    const customName = getRunName(DATA_DIR);
    runs.push({
      id: "current",
      name: customName,
      label: customName ? `Current: ${customName}` : "Current Session Run",
      timestamp: stats.mtime.toISOString(),
      isCurrent: true,
    });
  }

  if (isDirectory(ARCHIVED_DIR)) {
    const dirs = fs.readdirSync(ARCHIVED_DIR, { withFileTypes: true });
    for (const d of dirs) {
      if (d.isDirectory() && !d.name.startsWith(".") && RUN_ID_RE.test(d.name)) {
        const dirPath = path.join(ARCHIVED_DIR, d.name);
        const stats = fs.statSync(dirPath);
        const customName = getRunName(dirPath);
        runs.push({
          id: d.name,
          name: customName,
          label: customName || d.name,
          timestamp: stats.mtime.toISOString(),
          isCurrent: false,
        });
      }
    }
  }

  runs.sort((a, b) => {
    if (a.isCurrent) return -1;
    if (b.isCurrent) return 1;
    return b.id.localeCompare(a.id);
  });

  return c.json({ runs });
});

// 2. Get all files for a run
app.get("/api/runs/:runId/files", (c) => {
  const runId = c.req.param("runId");
  const dir = getOutputDirForRun(runId);
  if (!dir) {
    return c.json({ error: "Run not found" }, 404);
  }

  const files = fs
    .readdirSync(dir, { withFileTypes: true })
    .filter((d) => d.isFile() && !d.name.startsWith("."))
    .map((d) => {
      const filename = d.name;
      const stat = fs.statSync(path.join(dir, filename));
      const ext = path.extname(filename).toLowerCase();
      return {
        name: filename,
        size: stat.size,
        mtime: stat.mtime.toISOString(),
        type:
          ext === ".csv" ? "csv" : ext === ".md" ? "markdown" : ext === ".html" ? "html" : "other",
      };
    });

  return c.json({ runId, files });
});

// 3. Get file content
app.get("/api/runs/:runId/file", (c) => {
  const runId = c.req.param("runId");
  const filename = c.req.query("name");
  if (!filename) {
    return c.json({ error: 'Query parameter "name" is required' }, 400);
  }

  const dir = getOutputDirForRun(runId);
  if (!dir) {
    return c.json({ error: "Run not found" }, 404);
  }

  const resolved = resolveRunFile(dir, filename);
  if (!resolved.ok) {
    return c.json({ error: resolved.error }, resolved.status);
  }

  const content = fs.readFileSync(resolved.path, "utf-8");
  if (filename.toLowerCase().endsWith(".csv")) {
    const parsed = Papa.parse(content, { header: true, skipEmptyLines: true });
    return c.json({
      filename,
      headers: parsed.meta.fields || [],
      rows: parsed.data,
    });
  }

  return c.text(content);
});

// 4. A2UI Declarative Manifest Endpoint (/api/runs/:runId/manifest)
app.get("/api/runs/:runId/manifest", (c) => {
  const runId = c.req.param("runId");
  const dir = getOutputDirForRun(runId);
  if (!dir) {
    return c.json({ error: "Run not found" }, 404);
  }

  // 1. Check if a pre-generated ui_manifest.json exists
  const manifestFile = resolveRunFile(dir, "ui_manifest.json");
  if (manifestFile.ok) {
    let manifest: unknown;
    try {
      manifest = JSON.parse(fs.readFileSync(manifestFile.path, "utf-8"));
    } catch (err) {
      console.error("Error parsing ui_manifest.json:", err);
      return c.json({ error: "ui_manifest.json is not valid JSON" }, 422);
    }
    const problem = validateManifest(manifest);
    if (problem) {
      return c.json({ error: `Invalid ui_manifest.json: ${problem}` }, 422);
    }
    const m = manifest as A2UIManifest;
    return c.json({ ...m, kpis: m.kpis ?? [] });
  }

  // 2. Generic zero-assumption fallback for Markdown and CSV files present in run directory
  const files = fs
    .readdirSync(dir, { withFileTypes: true })
    .filter((d) => d.isFile() && !d.name.startsWith("."))
    .map((d) => d.name);
  const mdFiles = files.filter((f) => f.endsWith(".md")).sort();
  const csvFiles = files.filter((f) => f.endsWith(".csv")).sort();

  if (mdFiles.length === 0 && csvFiles.length === 0) {
    return c.json({ error: "No deliverables found in this run" }, 404);
  }

  const tabs: A2UITab[] = [];

  // Generic Markdown Tabs
  for (let i = 0; i < mdFiles.length; i++) {
    const mdFile = mdFiles[i];
    const title = mdFile.replace(/_/g, " ").replace(/\.md$/i, "");
    tabs.push({
      id: `report-${i}`,
      label: title.toUpperCase(),
      icon: "file-text",
      layout: "stacked",
      widgets: [
        {
          id: `doc-${i}`,
          type: "markdown",
          title: title.toUpperCase(),
          sourceMd: mdFile,
        },
      ],
    });
  }

  // Generic CSV Data Table Tabs
  for (let i = 0; i < csvFiles.length; i++) {
    const csvFile = csvFiles[i];
    const title = csvFile.replace(/_/g, " ").replace(/\.csv$/i, "");
    tabs.push({
      id: `csv-${i}`,
      label: title,
      icon: "table",
      layout: "stacked",
      widgets: [
        {
          id: `table-${i}`,
          type: "data-table",
          title: csvFile,
          sourceCsv: csvFile,
          features: {
            search: true,
            sort: true,
            exportCsv: true,
          },
        },
      ],
    });
  }

  const customName = getRunName(getRunBaseDir(runId) ?? dir);

  const manifest: A2UIManifest = {
    schemaVersion: "1.0",
    title: customName || (runId === "current" ? "Current Session Deliverables" : `Run: ${runId}`),
    asOfDate: new Date().toISOString().split("T")[0],
    kpis: [],
    tabs,
  };

  return c.json(manifest);
});

app.all("/api/*", (c) => c.json({ error: "Not found" }, 404));

// 5. Serve static web app if dist directory exists. serveStatic rejects traversal
// and sets MIME types (including fonts); unknown paths fall back to index.html (SPA).
const distDir = path.join(__dirname, "../dist");
if (fs.existsSync(distDir)) {
  // serveStatic expects a root relative to the process working directory.
  const staticRoot = path.relative(process.cwd(), distDir) || ".";
  app.use("/*", serveStatic({ root: staticRoot }));
  app.get("/*", serveStatic({ root: staticRoot, path: "index.html" }));
}

console.log(`Financial Bot Hono Server running on http://${HOST}:${PORT}`);
serve({
  fetch: app.fetch,
  port: PORT,
  hostname: HOST,
});
