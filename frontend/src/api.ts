export class ApiError extends Error {
  constructor(message: string, public code: string, public fields: Record<string, string>) {
    super(message);
  }
}

export async function api<T = any>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method,
    headers: { "X-Requested-With": "vmcreator", ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && path !== "/auth/login") window.dispatchEvent(new Event("unauthenticated"));
    const fields = Object.fromEntries((data?.errors ?? []).map((e: any) => [e.field, e.message]));
    throw new ApiError(data?.message ?? `Błąd serwera (${response.status}).`, data?.code ?? "error", fields);
  }
  return data as T;
}

/** XHR is used because it reports upload progress. */
export function uploadIso(file: File, onProgress: (percent: number) => void) {
  const request = new XMLHttpRequest();
  const promise = new Promise<void>((resolve, reject) => {
    request.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.floor((e.loaded * 100) / e.total));
    request.onload = () => {
      if (request.status < 300) return resolve();
      let message = `Błąd przesyłania (${request.status}).`;
      try { message = JSON.parse(request.responseText).message ?? message; } catch { /* keep default */ }
      reject(new Error(message));
    };
    request.onerror = () => reject(new Error("Przerwane połączenie podczas przesyłania."));
    request.onabort = () => reject(new Error("Przesyłanie anulowano."));
    request.open("POST", "/api/isos");
    request.setRequestHeader("X-Requested-With", "vmcreator");
    request.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
    request.send(file);
  });
  return { promise, abort: () => request.abort() };
}
