/**
 * Minimal spec-compliant Server-Sent Events parser for fetch() response bodies.
 * (EventSource cannot send Authorization headers or POST bodies.)
 */

export interface SSEMessage {
  event: string;
  data: string;
  id?: string;
  retry?: number;
}

/** Incremental parser: feed it decoded text chunks, it returns completed messages. */
export class SSEParser {
  private buffer = "";
  private eventName = "";
  private dataLines: string[] = [];
  private lastId: string | undefined;
  private retry: number | undefined;

  feed(chunk: string): SSEMessage[] {
    let text = this.buffer + chunk;
    const out: SSEMessage[] = [];
    // A trailing lone "\r" may be the first half of a "\r\n" split across chunks: hold it back.
    let carry = "";
    if (text.endsWith("\r")) {
      carry = "\r";
      text = text.slice(0, -1);
    }
    // Split on any line terminator (CRLF, LF, CR). Keep the trailing partial line in the buffer.
    const lines = text.split(/\r\n|\n|\r/);
    this.buffer = (lines.pop() ?? "") + carry;
    for (const line of lines) {
      const msg = this.processLine(line);
      if (msg) out.push(msg);
    }
    return out;
  }

  /** Flush any pending event at end of stream. */
  end(): SSEMessage[] {
    const out: SSEMessage[] = [];
    const rest = this.buffer.replace(/\r$/, "");
    if (rest) {
      const msg = this.processLine(rest);
      if (msg) out.push(msg);
      this.buffer = "";
    }
    const msg = this.dispatch();
    if (msg) out.push(msg);
    return out;
  }

  private processLine(line: string): SSEMessage | null {
    if (line === "") return this.dispatch();
    if (line.startsWith(":")) return null; // comment / keep-alive
    const idx = line.indexOf(":");
    const field = idx === -1 ? line : line.slice(0, idx);
    let value = idx === -1 ? "" : line.slice(idx + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    switch (field) {
      case "event":
        this.eventName = value;
        break;
      case "data":
        this.dataLines.push(value);
        break;
      case "id":
        if (!value.includes("\0")) this.lastId = value;
        break;
      case "retry": {
        const n = Number.parseInt(value, 10);
        if (!Number.isNaN(n)) this.retry = n;
        break;
      }
      default:
        break;
    }
    return null;
  }

  private dispatch(): SSEMessage | null {
    if (this.dataLines.length === 0 && !this.eventName) return null;
    const msg: SSEMessage = {
      event: this.eventName || "message",
      data: this.dataLines.join("\n"),
      id: this.lastId,
      retry: this.retry,
    };
    this.eventName = "";
    this.dataLines = [];
    return msg;
  }
}

/** Async-iterate SSE messages from a ReadableStream of bytes. */
export async function* parseSSEStream(
  stream: ReadableStream<Uint8Array>,
  signal?: AbortSignal,
): AsyncGenerator<SSEMessage> {
  const reader = stream.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = new SSEParser();
  const onAbort = () => {
    reader.cancel().catch(() => undefined);
  };
  signal?.addEventListener("abort", onAbort);
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      for (const msg of parser.feed(decoder.decode(value, { stream: true }))) yield msg;
    }
    const tail = decoder.decode();
    if (tail) for (const msg of parser.feed(tail)) yield msg;
    for (const msg of parser.end()) yield msg;
  } finally {
    signal?.removeEventListener("abort", onAbort);
    reader.releaseLock();
  }
}
