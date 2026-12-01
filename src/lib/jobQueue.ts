import { useSyncExternalStore } from "react";
import { runSidecar } from "./bridge";

export type JobKind = "cv" | "mol";
export type JobStatus = "queued" | "running" | "completed" | "failed";

export type JobResult = {
  output?: string;
  [key: string]: unknown;
};

export type QueuedJob = {
  id: string;
  kind: JobKind;
  title: string;
  command: "cv" | "mol";
  payload: Record<string, unknown>;
  status: JobStatus;
  createdAt: number;
  startedAt?: number;
  finishedAt?: number;
  error?: string;
  output?: string;
  result?: JobResult;
};

export type NoticeKind = "success" | "error";

export type Notice = {
  id: string;
  kind: NoticeKind;
  title: string;
  message: string;
  createdAt: number;
  read: boolean;
};

let jobs: QueuedJob[] = [];
let notices: Notice[] = [];
let running = false;

const jobListeners = new Set<() => void>();
const noticeListeners = new Set<() => void>();

function emitJobs(): void {
  jobListeners.forEach((listener) => listener());
}

function emitNotices(): void {
  noticeListeners.forEach((listener) => listener());
}

function setJobs(next: QueuedJob[]): void {
  jobs = next;
  emitJobs();
}

function setNotices(next: Notice[]): void {
  notices = next;
  emitNotices();
}

function subscribeJobs(listener: () => void): () => void {
  jobListeners.add(listener);
  return () => {
    jobListeners.delete(listener);
  };
}

function subscribeNotices(listener: () => void): () => void {
  noticeListeners.add(listener);
  return () => {
    noticeListeners.delete(listener);
  };
}

function getJobsSnapshot(): QueuedJob[] {
  return jobs;
}

function getNoticesSnapshot(): Notice[] {
  return notices;
}

export function useJobs(): QueuedJob[] {
  return useSyncExternalStore(subscribeJobs, getJobsSnapshot);
}

export function useNotices(): Notice[] {
  return useSyncExternalStore(subscribeNotices, getNoticesSnapshot);
}

function patchJob(id: string, patch: Partial<QueuedJob>): void {
  setJobs(
    jobs.map((job) => (job.id === id ? { ...job, ...patch } : job))
  );
}

export function pushNotice(
  input: Omit<Notice, "id" | "createdAt" | "read">
): void {
  const notice: Notice = {
    ...input,
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    createdAt: Date.now(),
    read: false,
  };
  setNotices([...notices, notice].slice(-20));
}

export function markNoticeRead(id: string): void {
  setNotices(
    notices.map((notice) =>
      notice.id === id ? { ...notice, read: true } : notice
    )
  );
}

export function dismissNotice(id: string): void {
  setNotices(notices.filter((notice) => notice.id !== id));
}

/** Process queued jobs one at a time so the Python sidecar is never overloaded. */
async function pump(): Promise<void> {
  if (running) return;

  const next = jobs.find((job) => job.status === "queued");
  if (!next) return;

  running = true;
  patchJob(next.id, { status: "running", startedAt: Date.now() });

  try {
    const result = await runSidecar<JobResult>(next.command, next.payload);
    patchJob(next.id, {
      status: "completed",
      finishedAt: Date.now(),
      result,
      output: result.output,
    });
    pushNotice({
      kind: "success",
      title: `${next.title} finished`,
      message: result.output
        ? "Output is ready. Open it from the queue."
        : "Processing finished.",
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    patchJob(next.id, {
      status: "failed",
      finishedAt: Date.now(),
      error: message,
    });
    pushNotice({
      kind: "error",
      title: `${next.title} failed`,
      message,
    });
  } finally {
    running = false;
    void pump();
  }
}

/** Add work to the queue and return immediately. */
export function enqueueJob(
  input: Pick<QueuedJob, "kind" | "title" | "command" | "payload">
): string {
  const job: QueuedJob = {
    ...input,
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    status: "queued",
    createdAt: Date.now(),
  };

  setJobs([...jobs, job]);
  void pump();
  return job.id;
}

export function cancelQueuedJob(id: string): void {
  const job = jobs.find((item) => item.id === id);
  if (!job || job.status !== "queued") return;
  setJobs(jobs.filter((item) => item.id !== id));
}

export function removeJob(id: string): void {
  const job = jobs.find((item) => item.id === id);
  if (!job || job.status === "running") return;
  setJobs(jobs.filter((item) => item.id !== id));
}

export function clearFinishedJobs(): void {
  setJobs(
    jobs.filter((job) => job.status === "queued" || job.status === "running")
  );
}
