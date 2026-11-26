const FORBIDDEN_KEYS = new Set(["__proto__", "constructor", "prototype"]);

function isPlainObject(v: unknown): v is Record<string, unknown> {
  if (typeof v !== "object" || v === null || Array.isArray(v)) return false;
  const proto = Object.getPrototypeOf(v);
  return proto === Object.prototype || proto === null;
}

/**
 * Recursively merge `override` into a copy of `base`. Plain objects are merged key by key;
 * arrays and primitives in `override` replace the base value. Prototype-polluting keys
 * are ignored. Neither input is mutated.
 */
export function deepMerge(
  base: Record<string, unknown>,
  override: Record<string, unknown>,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(base)) {
    out[key] = isPlainObject(value) ? deepMerge(value, {}) : value;
  }
  for (const [key, value] of Object.entries(override)) {
    if (FORBIDDEN_KEYS.has(key) || value === undefined) continue;
    const existing = out[key];
    if (isPlainObject(value)) {
      out[key] = deepMerge(isPlainObject(existing) ? existing : {}, value);
    } else {
      out[key] = value;
    }
  }
  return out;
}
