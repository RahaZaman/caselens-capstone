import { useCallback, useEffect, useRef, useState } from "react";

import { errorMessage } from "../api/client";

/** Fetch `load` immediately, then every `intervalMs` while `shouldPoll(data)` is true. */
export function usePolling<T>(load: () => Promise<T>, intervalMs: number, shouldPoll: (data: T | null) => boolean) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const loadRef = useRef(load);
  const shouldRef = useRef(shouldPoll);
  loadRef.current = load;
  shouldRef.current = shouldPoll;

  const refresh = useCallback(async () => {
    try {
      const next = await loadRef.current();
      setData(next);
      setError(null);
      return next;
    } catch (err) {
      setError(errorMessage(err));
      return null;
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      const next = await refresh();
      if (!cancelled && shouldRef.current(next)) timer = setTimeout(tick, intervalMs);
    };
    void tick();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [refresh, intervalMs]);

  return { data, error, refresh };
}
