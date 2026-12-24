"""A multi-package TypeScript fixture with history: one lost-job bug among sound modules."""

BASE = {
    "README.md": """# jobs

Background jobs for the shop. Producers enqueue, workers run handlers.

- A job stays in the queue until its handler succeeds. Failed jobs are retried, and after five attempts moved to the dead-letter list.
- Handlers may run more than once and must be idempotent.
- One worker process per queue file.

Run tests with `node --test`.
""",
    "package.json": '{"name": "jobs", "private": true, "type": "module", "engines": {"node": ">=22.18"}}\n',
    "packages/queue/types.ts": """export type JobKind = "mail" | "thumbnail" | "webhook";

export interface Job {
  id: string;
  kind: JobKind;
  payload: Record<string, unknown>;
  attempts: number;
  /** Epoch milliseconds before which the job must not run. */
  notBefore: number;
}
""",
    "packages/queue/storage.ts": """import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import type { Job } from "./types.ts";

export interface QueueState {
  waiting: Job[];
  dead: Job[];
}

export interface Storage {
  read(): QueueState;
  /** Replace the state completely, or throw and keep the old one. */
  write(state: QueueState): void;
}

export class FileStorage implements Storage {
  private readonly file: string;

  constructor(file: string) {
    this.file = file;
  }

  read(): QueueState {
    if (!existsSync(this.file)) return { waiting: [], dead: [] };
    return JSON.parse(readFileSync(this.file, "utf8")) as QueueState;
  }

  write(state: QueueState): void {
    writeFileSync(`${this.file}.new`, JSON.stringify(state));
    renameSync(`${this.file}.new`, this.file);
  }
}

/** Keeps the state in memory. For tests. */
export class MemoryStorage implements Storage {
  private state = JSON.stringify({ waiting: [], dead: [] });

  read(): QueueState {
    return JSON.parse(this.state) as QueueState;
  }

  write(state: QueueState): void {
    this.state = JSON.stringify(state);
  }
}
""",
    "packages/queue/queue.ts": """import { randomUUID } from "node:crypto";
import type { Storage } from "./storage.ts";
import type { Job, JobKind } from "./types.ts";

const MAX_ATTEMPTS = 5;

export class Queue {
  private readonly storage: Storage;
  private readonly now: () => number;

  constructor(storage: Storage, now: () => number = Date.now) {
    this.storage = storage;
    this.now = now;
  }

  add(kind: JobKind, payload: Record<string, unknown>): string {
    const job: Job = { id: randomUUID(), kind, payload, attempts: 0, notBefore: 0 };
    const state = this.storage.read();
    state.waiting.push(job);
    this.storage.write(state);
    return job.id;
  }

  /** The oldest job that may run now. The job stays in the queue. */
  peek(): Job | undefined {
    return this.storage.read().waiting.find((job) => job.notBefore <= this.now());
  }

  /** Forget a job. Does nothing if it is gone already. */
  remove(id: string): void {
    const state = this.storage.read();
    state.waiting = state.waiting.filter((job) => job.id !== id);
    this.storage.write(state);
  }

  /** Record a failed attempt: schedule the next one, or give up after the last. */
  retryLater(id: string): void {
    const state = this.storage.read();
    const job = state.waiting.find((candidate) => candidate.id === id);
    if (!job) return;
    job.attempts += 1;
    job.notBefore = this.now() + 1000 * 2 ** job.attempts;
    if (job.attempts >= MAX_ATTEMPTS) {
      state.waiting = state.waiting.filter((candidate) => candidate.id !== id);
      state.dead.push(job);
    }
    this.storage.write(state);
  }

  counts(): { waiting: number; dead: number } {
    const state = this.storage.read();
    return { waiting: state.waiting.length, dead: state.dead.length };
  }
}
""",
    "packages/worker/runner.ts": """import type { Queue } from "../queue/queue.ts";
import type { Handlers } from "./handlers.ts";

/** Run the next due job. Returns false when nothing is due. */
export async function runNext(queue: Queue, handlers: Handlers): Promise<boolean> {
  const job = queue.peek();
  if (!job) return false;
  try {
    await handlers[job.kind](job.payload);
    queue.remove(job.id);
  } catch (error) {
    console.error(`job ${job.id} (${job.kind}) failed`, error);
    queue.retryLater(job.id);
  }
  return true;
}
""",
    "packages/worker/handlers.ts": """import type { JobKind } from "../queue/types.ts";
import { sendMail, type MailTransport } from "./mail.ts";
import { makeThumbnail, type ImageTool } from "./thumbnail.ts";
import { callWebhook } from "./webhook.ts";

export type Handlers = Record<JobKind, (payload: Record<string, unknown>) => Promise<void>>;

export function createHandlers(mail: MailTransport, images: ImageTool, request: typeof fetch): Handlers {
  return {
    mail: (payload) => sendMail(mail, payload),
    thumbnail: (payload) => makeThumbnail(images, payload),
    webhook: (payload) => callWebhook(request, payload),
  };
}
""",
    "packages/worker/payload.ts": """/** Read a required text field of a job payload. */
export function text(payload: Record<string, unknown>, field: string): string {
  const value = payload[field];
  if (typeof value !== "string" || value === "") throw new Error(`payload field "${field}" must be a non-empty string`);
  return value;
}
""",
    "packages/worker/mail.ts": """import { text } from "./payload.ts";

export interface MailTransport {
  /** Rejects when the server did not accept the mail. */
  send(to: string, subject: string, body: string): Promise<void>;
}

export async function sendMail(transport: MailTransport, payload: Record<string, unknown>): Promise<void> {
  await transport.send(text(payload, "to"), text(payload, "subject"), text(payload, "body"));
}
""",
    "packages/worker/thumbnail.ts": """import { text } from "./payload.ts";

export interface ImageTool {
  /** Write a scaled copy, replacing an existing target. Rejects on failure. */
  resize(source: string, target: string, width: number): Promise<void>;
}

const WIDTH = 320;

export async function makeThumbnail(images: ImageTool, payload: Record<string, unknown>): Promise<void> {
  await images.resize(text(payload, "source"), text(payload, "target"), WIDTH);
}
""",
    "packages/worker/webhook.ts": """import { text } from "./payload.ts";

const TIMEOUT_MS = 10_000;

/** Deliver an event. Any answer other than 2xx counts as a failure. */
export async function callWebhook(request: typeof fetch, payload: Record<string, unknown>): Promise<void> {
  const response = await request(text(payload, "url"), {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: text(payload, "body"),
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  if (!response.ok) throw new Error(`webhook answered ${response.status}`);
}
""",
    "packages/worker/loop.ts": """import { setTimeout as sleep } from "node:timers/promises";
import type { Queue } from "../queue/queue.ts";
import type { Handlers } from "./handlers.ts";
import { runNext } from "./runner.ts";

const IDLE_MS = 500;

/** Run jobs until the signal is aborted. The current job is finished first. */
export async function work(queue: Queue, handlers: Handlers, stop: AbortSignal): Promise<void> {
  while (!stop.aborted) {
    if (!(await runNext(queue, handlers))) await sleep(IDLE_MS);
  }
}
""",
    "packages/shop/orders.ts": """import type { Queue } from "../queue/queue.ts";

/** Queue everything that follows a paid order. */
export function afterPayment(queue: Queue, order: { id: string; email: string }, partnerUrl: string): void {
  queue.add("mail", { to: order.email, subject: `Order ${order.id}`, body: "Thank you for your order." });
  queue.add("webhook", { url: partnerUrl, body: JSON.stringify({ event: "order.paid", order: order.id }) });
}
""",
    "packages/shop/images.ts": """import type { Queue } from "../queue/queue.ts";

/** Queue the thumbnail of a freshly uploaded product image. */
export function afterUpload(queue: Queue, file: string): void {
  queue.add("thumbnail", { source: file, target: `${file}.thumb.jpg` });
}
""",
    "packages/cli/status.ts": """import type { Queue } from "../queue/queue.ts";

export function statusLine(queue: Queue): string {
  const { waiting, dead } = queue.counts();
  return `${waiting} waiting, ${dead} dead`;
}
""",
    "test/queue.test.ts": """import assert from "node:assert/strict";
import { test } from "node:test";
import { Queue } from "../packages/queue/queue.ts";
import { MemoryStorage } from "../packages/queue/storage.ts";

test("gives up after five attempts", () => {
  let now = 0;
  const queue = new Queue(new MemoryStorage(), () => now);
  const id = queue.add("mail", {});
  for (let i = 0; i < 5; i++) {
    assert.equal(queue.peek()?.id, id);
    queue.retryLater(id);
    assert.equal(queue.peek(), undefined);
    now += 60_000;
  }
  assert.deepEqual(queue.counts(), { waiting: 0, dead: 1 });
});
""",
    "test/worker.test.ts": """import assert from "node:assert/strict";
import { test } from "node:test";
import { statusLine } from "../packages/cli/status.ts";
import { Queue } from "../packages/queue/queue.ts";
import { MemoryStorage } from "../packages/queue/storage.ts";
import { afterPayment } from "../packages/shop/orders.ts";
import { createHandlers } from "../packages/worker/handlers.ts";
import { runNext } from "../packages/worker/runner.ts";

test("runs everything that follows a paid order", async () => {
  const queue = new Queue(new MemoryStorage());
  const sent: string[] = [];
  const handlers = createHandlers(
    { send: async (to) => void sent.push(to) },
    { resize: async () => {} },
    async (url) => (sent.push(String(url)), new Response()),
  );
  afterPayment(queue, { id: "7", email: "ann@example.com" }, "https://partner.example/hook");
  assert.equal(statusLine(queue), "2 waiting, 0 dead");
  while (await runNext(queue, handlers));
  assert.deepEqual(sent, ["ann@example.com", "https://partner.example/hook"]);
  assert.equal(statusLine(queue), "0 waiting, 0 dead");
});
""",
}

# Later commits, oldest first. The second one takes the job off the queue before it has run.
HISTORY = [
    ("Log how long a job took", {"packages/worker/runner.ts": BASE["packages/worker/runner.ts"]
        .replace("  try {\n", "  const started = performance.now();\n  try {\n")
        .replace("    queue.remove(job.id);\n", "    queue.remove(job.id);\n    console.log(`job ${job.id} (${job.kind}) took ${Math.round(performance.now() - started)} ms`);\n")}),
    ("Take the job before running it", {"packages/worker/runner.ts": """import type { Queue } from "../queue/queue.ts";
import type { Handlers } from "./handlers.ts";

/** Run the next due job. Returns false when nothing is due. */
export async function runNext(queue: Queue, handlers: Handlers): Promise<boolean> {
  const job = queue.peek();
  if (!job) return false;
  queue.remove(job.id);
  const started = performance.now();
  try {
    await handlers[job.kind](job.payload);
    console.log(`job ${job.id} (${job.kind}) took ${Math.round(performance.now() - started)} ms`);
  } catch (error) {
    console.error(`job ${job.id} (${job.kind}) failed`, error);
    queue.retryLater(job.id);
  }
  return true;
}
"""}),
    ("Show dead jobs in the status line only when there are some", {
        "packages/cli/status.ts": BASE["packages/cli/status.ts"].replace(
            "  return `${waiting} waiting, ${dead} dead`;", "  return dead ? `${waiting} waiting, ${dead} dead` : `${waiting} waiting`;"),
        "test/worker.test.ts": BASE["test/worker.test.ts"].replace("2 waiting, 0 dead", "2 waiting").replace("0 waiting, 0 dead", "0 waiting")}),
]
