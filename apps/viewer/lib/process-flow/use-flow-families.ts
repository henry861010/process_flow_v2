"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/process-flow-api";

export function useFlowFamilies(refreshKey?: unknown) {
  const [names, setNames] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    apiFetch<string[]>("/api/flow-families", { signal: controller.signal, cache: "no-store" })
      .then((result) => { if (!controller.signal.aborted) setNames(result); })
      .catch((cause: Error) => { if (!controller.signal.aborted) setError(cause.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [revision, refreshKey]);
  return { names, loading, error, refresh: () => setRevision((previous) => previous + 1) };
}
