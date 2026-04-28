const PREFILL_LIMIT = 1200;

export function truncatePrefill(value: string, limit = PREFILL_LIMIT) {
  const normalized = value.trim();
  if (normalized.length <= limit) {
    return normalized;
  }
  return `${normalized.slice(0, limit).trim()}\n\n[Truncated for handoff. Review source output before reuse.]`;
}

export function encodePrefill(value: string, limit = PREFILL_LIMIT) {
  return encodeURIComponent(truncatePrefill(value, limit));
}
