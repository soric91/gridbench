import { useEffect, useRef, useState } from 'react';
import { api, wsUrl } from './client';
import type { Catalog, PlantState } from './types';

const RECONNECT_MS = 2000;

/** Live plant snapshot over /ws/state with automatic reconnection. */
export function useLiveState(): { state: PlantState | null; connected: boolean } {
  const [state, setState] = useState<PlantState | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | undefined;
    let closed = false;

    const open = () => {
      ws = new WebSocket(wsUrl('/ws/state'));
      ws.onopen = () => setConnected(true);
      ws.onmessage = (ev) => setState(JSON.parse(ev.data) as PlantState);
      ws.onclose = () => {
        setConnected(false);
        if (!closed) timer = window.setTimeout(open, RECONNECT_MS);
      };
    };
    open();
    return () => {
      closed = true;
      window.clearTimeout(timer);
      ws?.close();
    };
  }, []);

  return { state, connected };
}

export function useCatalog(): Catalog | null {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  useEffect(() => {
    api.catalog().then(setCatalog).catch(() => setCatalog(null));
  }, []);
  return catalog;
}

/** Last N messages of the energy link (/ws/link), optionally filtered by bus. */
export function useLinkFeed(enabled: boolean, limit = 40) {
  const [messages, setMessages] = useState<Record<string, unknown>[]>([]);
  const buffer = useRef<Record<string, unknown>[]>([]);

  useEffect(() => {
    if (!enabled) return undefined;
    const ws = new WebSocket(wsUrl('/ws/link'));
    ws.onmessage = (ev) => {
      buffer.current = [JSON.parse(ev.data), ...buffer.current].slice(0, limit);
    };
    const flush = window.setInterval(() => setMessages(buffer.current), 500);
    return () => {
      window.clearInterval(flush);
      ws.close();
    };
  }, [enabled, limit]);

  return messages;
}

export function usePolling<T>(fn: () => Promise<T>, ms: number, deps: unknown[] = []): T | null {
  const [data, setData] = useState<T | null>(null);
  useEffect(() => {
    let alive = true;
    const run = () =>
      fn()
        .then((d) => alive && setData(d))
        .catch(() => undefined);
    run();
    const id = window.setInterval(run, ms);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return data;
}
