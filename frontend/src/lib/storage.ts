/**
 * localStorage-backed session values (JWT + selected workspace) with a tiny
 * subscription mechanism so React can read them via useSyncExternalStore.
 */

const TOKEN_KEY = "grounded-rag.token";
const WORKSPACE_KEY = "grounded-rag.workspace";

const isBrowser = () => typeof window !== "undefined";

type Listener = () => void;
const listeners = new Set<Listener>();

function emit(): void {
  for (const l of listeners) l();
}

export function subscribeStorage(listener: Listener): () => void {
  listeners.add(listener);
  const onStorage = (e: StorageEvent) => {
    if (e.key === TOKEN_KEY || e.key === WORKSPACE_KEY) listener();
  };
  if (isBrowser()) window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    if (isBrowser()) window.removeEventListener("storage", onStorage);
  };
}

export function getToken(): string | null {
  return isBrowser() ? window.localStorage.getItem(TOKEN_KEY) : null;
}

export function setToken(token: string): void {
  if (!isBrowser()) return;
  window.localStorage.setItem(TOKEN_KEY, token);
  emit();
}

export function clearToken(): void {
  if (!isBrowser()) return;
  window.localStorage.removeItem(TOKEN_KEY);
  emit();
}

export function getWorkspaceId(): string | null {
  return isBrowser() ? window.localStorage.getItem(WORKSPACE_KEY) : null;
}

export function setWorkspaceId(id: string | null): void {
  if (!isBrowser()) return;
  if (id) window.localStorage.setItem(WORKSPACE_KEY, id);
  else window.localStorage.removeItem(WORKSPACE_KEY);
  emit();
}
