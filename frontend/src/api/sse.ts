import {
  ApiError,
  buildUrl,
  isAbortError,
  parseErrorResponse,
  toAbortError,
} from './client';
import type {
  ChatSendRequest,
  ChatSseEventMap,
  WorkflowSseEventMap,
} from './types';

export interface SseEvent<T = unknown> {
  event: string;
  data: T;
  raw: string;
  id?: string;
}

export type SseEventHandlers<TEventMap extends object> = {
  [K in keyof TEventMap]?: (
    payload: TEventMap[K],
    evt: SseEvent<TEventMap[K]>,
  ) => void;
};

export interface StreamSseOptions<TEventMap extends object = Record<string, unknown>> {
  method?: 'GET' | 'POST';
  query?: Record<string, unknown>;
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  baseUrl?: string;
  onEvent?: (evt: SseEvent) => void;
  handlers?: SseEventHandlers<TEventMap>;
  onParseError?: (rawData: string, err: unknown) => void;
}

export async function streamSse<TEventMap extends object = Record<string, unknown>>(
  path: string,
  options: StreamSseOptions<TEventMap> = {},
): Promise<void> {
  const {
    body,
    method = body !== undefined ? 'POST' : 'GET',
    query,
    headers: customHeaders,
    signal,
    baseUrl,
    onEvent,
    handlers,
    onParseError,
  } = options;

  const url = buildUrl(path, query, baseUrl);
  if (signal?.aborted) {
    throw toAbortError(signal.reason);
  }

  const headers: Record<string, string> = {
    Accept: 'text/event-stream',
    ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
    ...customHeaders,
  };

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (err) {
    if (isAbortError(err, signal)) {
      throw isAbortError(err) ? err : toAbortError(signal?.reason ?? err);
    }
    const message =
      err instanceof Error && err.message ? err.message : 'SSE network request failed';
    throw new ApiError(0, 'network_error', message, {}, err);
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  if (!response.body) {
    throw new ApiError(
      response.status,
      'stream_unavailable',
      'Response body stream is not available',
    );
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8');

  let buffer = '';
  let currentEvent = 'message';
  let currentId: string | undefined;
  let dataLines: string[] = [];
  let finishedSentinel = false;

  const dispatchBuffered = () => {
    if (dataLines.length === 0) {
      currentEvent = 'message';
      currentId = undefined;
      return;
    }

    const raw = dataLines.join('\n');
    const eventName = currentEvent || 'message';
    const eventId = currentId;

    currentEvent = 'message';
    currentId = undefined;
    dataLines = [];

    if (raw === '[DONE]') {
      finishedSentinel = true;
      return;
    }

    let parsed: unknown = raw;
    try {
      parsed = JSON.parse(raw);
    } catch (err) {
      onParseError?.(raw, err);
    }

    const evt: SseEvent = {
      event: eventName,
      data: parsed,
      raw,
      id: eventId,
    };

    const handlersMap = handlers as
      | Record<string, ((payload: unknown, evt: SseEvent) => void) | undefined>
      | undefined;
    const handler = handlersMap?.[eventName];
    if (typeof handler === 'function') {
      handler(parsed, evt);
    }
    onEvent?.(evt);
  };

  const processLine = (line: string) => {
    if (finishedSentinel) {
      return;
    }
    if (line === '') {
      dispatchBuffered();
      return;
    }
    if (line.startsWith(':')) {
      return;
    }

    const colonIdx = line.indexOf(':');
    const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
    let value = colonIdx === -1 ? '' : line.slice(colonIdx + 1);
    if (value.startsWith(' ')) {
      value = value.slice(1);
    }

    if (field === 'event') {
      currentEvent = value;
    } else if (field === 'data') {
      dataLines.push(value);
    } else if (field === 'id' && !value.includes('\0')) {
      currentId = value;
    }
  };

  let readerCancelled = false;
  const cancelReader = async () => {
    if (readerCancelled) return;
    readerCancelled = true;
    try {
      await reader.cancel();
    } catch {
      // ignore if stream already closed/cancelled
    }
  };

  const onAbort = () => {
    void cancelReader();
  };
  signal?.addEventListener('abort', onAbort, { once: true });

  try {
    while (true) {
      if (signal?.aborted) {
        await cancelReader();
        throw toAbortError(signal.reason);
      }

      const { value, done } = await reader.read();

      if (signal?.aborted) {
        await cancelReader();
        throw toAbortError(signal.reason);
      }

      const decoded = value ? decoder.decode(value, { stream: !done }) : '';

      if (decoded) {
        buffer += decoded;
      }

      if (done) {
        const flushed = decoder.decode();
        if (flushed) {
          buffer += flushed;
        }
        buffer = buffer.replace(/\r\n|\r/g, '\n');
        const lines = buffer.split('\n');
        buffer = '';
        for (const line of lines) {
          processLine(line);
          if (signal?.aborted) {
            await cancelReader();
            throw toAbortError(signal.reason);
          }
          if (finishedSentinel) {
            break;
          }
        }
        if (!finishedSentinel) {
          dispatchBuffered();
        }
        if (signal?.aborted) {
          await cancelReader();
          throw toAbortError(signal.reason);
        }
        if (finishedSentinel) {
          await cancelReader();
        }
        break;
      }

      // Normalize complete CRLF and non-trailing CR; preserve trailing CR in case LF arrives next chunk.
      buffer = buffer.replace(/\r\n/g, '\n').replace(/\r(?!$)/g, '\n');
      const lastNewline = buffer.lastIndexOf('\n');
      if (lastNewline !== -1) {
        const completeBlock = buffer.slice(0, lastNewline);
        buffer = buffer.slice(lastNewline + 1);
        const lines = completeBlock.split('\n');
        for (const line of lines) {
          processLine(line);
          if (signal?.aborted) {
            await cancelReader();
            throw toAbortError(signal.reason);
          }
          if (finishedSentinel) {
            break;
          }
        }
      }

      if (finishedSentinel) {
        await cancelReader();
        break;
      }
    }
  } catch (err) {
    if (isAbortError(err, signal)) {
      await cancelReader();
      throw isAbortError(err) ? err : toAbortError(signal?.reason ?? err);
    }
    throw err;
  } finally {
    signal?.removeEventListener('abort', onAbort);
    try {
      reader.releaseLock();
    } catch {
      // ignore if stream already closed/released
    }
  }
}

export function streamChat(
  payload: ChatSendRequest,
  options: Omit<StreamSseOptions<ChatSseEventMap>, 'method' | 'body'> = {},
): Promise<void> {
  return streamSse<ChatSseEventMap>('/chat/stream', {
    ...options,
    method: 'POST',
    body: payload,
  });
}

export function streamWorkflowRun(
  runId: string,
  options: Omit<StreamSseOptions<WorkflowSseEventMap>, 'method' | 'body'> = {},
): Promise<void> {
  return streamSse<WorkflowSseEventMap>(
    `/workflow-runs/${encodeURIComponent(runId)}/stream`,
    {
      ...options,
      method: 'GET',
    },
  );
}
