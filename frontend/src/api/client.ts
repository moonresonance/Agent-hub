export const API_BASE_URL = '/api';

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly raw?: unknown;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
    raw?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
    this.raw = raw;
  }
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  query?: Record<string, unknown>;
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  baseUrl?: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function isAbortError(err: unknown, signal?: AbortSignal): boolean {
  if (signal?.aborted) {
    return true;
  }
  return (
    (err instanceof DOMException && err.name === 'AbortError') ||
    (err instanceof Error && err.name === 'AbortError')
  );
}

export function toAbortError(reason?: unknown): DOMException | Error {
  if (isAbortError(reason)) {
    return reason as DOMException | Error;
  }
  const message =
    typeof reason === 'string' && reason.trim()
      ? reason
      : reason instanceof Error && reason.message
        ? reason.message
        : 'Aborted';
  return new DOMException(message, 'AbortError');
}

export function buildUrl(
  path: string,
  query?: Record<string, unknown>,
  baseUrl: string = API_BASE_URL,
): string {
  let basePath: string;
  if (/^https?:\/\//i.test(path)) {
    basePath = path;
  } else {
    const cleanBase = baseUrl.replace(/\/+$/, '');
    const cleanPath = path.startsWith('/') ? path : `/${path}`;
    if (
      cleanBase &&
      (cleanPath === cleanBase || cleanPath.startsWith(`${cleanBase}/`))
    ) {
      basePath = cleanPath;
    } else {
      basePath = `${cleanBase}${cleanPath}`;
    }
  }

  if (!query) {
    return basePath;
  }

  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') {
      continue;
    }
    if (Array.isArray(value)) {
      for (const item of value) {
        if (item !== undefined && item !== null && item !== '') {
          params.append(key, String(item));
        }
      }
    } else {
      params.append(key, String(value));
    }
  }

  const qs = params.toString();
  if (!qs) {
    return basePath;
  }
  return basePath.includes('?') ? `${basePath}&${qs}` : `${basePath}?${qs}`;
}

export async function parseErrorResponse(response: Response): Promise<ApiError> {
  let rawText = '';
  try {
    rawText = await response.text();
  } catch {
    return new ApiError(
      response.status,
      `http_${response.status}`,
      response.statusText || `HTTP ${response.status}`,
    );
  }

  if (rawText) {
    try {
      const parsed: unknown = JSON.parse(rawText);
      if (isRecord(parsed) && isRecord(parsed.error)) {
        const errObj = parsed.error;
        const code =
          typeof errObj.code === 'string' && errObj.code.length > 0
            ? errObj.code
            : `http_${response.status}`;
        const message =
          typeof errObj.message === 'string' && errObj.message.length > 0
            ? errObj.message
            : response.statusText || `HTTP ${response.status}`;
        const details = isRecord(errObj.details) ? errObj.details : {};
        return new ApiError(response.status, code, message, details, parsed);
      }
    } catch {
      // Non-JSON proxy/HTML error falls through cleanly
    }
  }

  const fallbackMessage =
    rawText.trim() || response.statusText || `HTTP ${response.status}`;
  return new ApiError(
    response.status,
    `http_${response.status}`,
    fallbackMessage,
    {},
    rawText,
  );
}

export async function request<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const {
    method = 'GET',
    query,
    body,
    headers: customHeaders,
    signal,
    baseUrl,
  } = options;

  const url = buildUrl(path, query, baseUrl);
  if (signal?.aborted) {
    throw toAbortError(signal.reason);
  }

  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...customHeaders,
  };

  let serializedBody: BodyInit | undefined;
  if (typeof FormData !== 'undefined' && body instanceof FormData) {
    serializedBody = body;
    for (const key of Object.keys(headers)) {
      if (key.toLowerCase() === 'content-type') {
        delete headers[key];
      }
    }
  } else if (body !== undefined) {
    serializedBody = JSON.stringify(body);
    const hasContentType = Object.keys(headers).some(
      (key) => key.toLowerCase() === 'content-type',
    );
    if (!hasContentType) {
      headers['Content-Type'] = 'application/json';
    }
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers,
      body: serializedBody,
      signal,
    });
  } catch (err) {
    if (isAbortError(err, signal)) {
      throw isAbortError(err) ? err : toAbortError(signal?.reason ?? err);
    }
    const message =
      err instanceof Error && err.message ? err.message : 'Network request failed';
    throw new ApiError(0, 'network_error', message, {}, err);
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  let text: string;
  try {
    text = await response.text();
  } catch (err) {
    if (isAbortError(err, signal)) {
      throw isAbortError(err) ? err : toAbortError(signal?.reason ?? err);
    }
    const message =
      err instanceof Error && err.message ? err.message : 'Failed to read response body';
    throw new ApiError(response.status, 'network_error', message, {}, err);
  }
  if (!text.trim()) {
    return undefined as T;
  }

  try {
    return JSON.parse(text) as T;
  } catch (err) {
    throw new ApiError(
      response.status,
      'invalid_json',
      'Invalid JSON response from server',
      {},
      err,
    );
  }
}

export function get<T>(
  path: string,
  query?: Record<string, unknown>,
  init?: Omit<RequestOptions, 'method' | 'query' | 'body'>,
): Promise<T> {
  return request<T>(path, { ...init, method: 'GET', query });
}

export function post<T>(
  path: string,
  body?: unknown,
  init?: Omit<RequestOptions, 'method' | 'body'>,
): Promise<T> {
  return request<T>(path, { ...init, method: 'POST', body });
}

export function put<T>(
  path: string,
  body?: unknown,
  init?: Omit<RequestOptions, 'method' | 'body'>,
): Promise<T> {
  return request<T>(path, { ...init, method: 'PUT', body });
}

export function patch<T>(
  path: string,
  body?: unknown,
  init?: Omit<RequestOptions, 'method' | 'body'>,
): Promise<T> {
  return request<T>(path, { ...init, method: 'PATCH', body });
}

export function del<T = void>(
  path: string,
  init?: Omit<RequestOptions, 'method'>,
): Promise<T> {
  return request<T>(path, { ...init, method: 'DELETE' });
}

export function upload<T>(
  path: string,
  formData: FormData,
  init?: Omit<RequestOptions, 'method' | 'body'>,
): Promise<T> {
  return request<T>(path, { ...init, method: 'POST', body: formData });
}
