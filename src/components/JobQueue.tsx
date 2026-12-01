import { useEffect } from "react";
import { invoke } from "@tauri-apps/api/core";
import {
  ArrowPathIcon,
  BellIcon,
  CheckCircleIcon,
  ClockIcon,
  DocumentTextIcon,
  TrashIcon,
  XCircleIcon,
  XMarkIcon,
} from "@heroicons/react/24/outline";
import {
  cancelQueuedJob,
  clearFinishedJobs,
  dismissNotice,
  markNoticeRead,
  removeJob,
  useJobs,
  useNotices,
  type JobStatus,
  type Notice,
  type QueuedJob,
} from "../lib/jobQueue";

function StatusBadge({ status }: { status: JobStatus }) {
  const styles: Record<JobStatus, string> = {
    queued: "bg-amber-50 text-amber-700 ring-amber-200",
    running: "bg-blue-50 text-blue-700 ring-blue-200",
    completed: "bg-green-50 text-green-700 ring-green-200",
    failed: "bg-red-50 text-red-700 ring-red-200",
  };

  const labels: Record<JobStatus, string> = {
    queued: "Queued",
    running: "Running",
    completed: "Done",
    failed: "Failed",
  };

  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-xs font-medium ring-1 ${styles[status]}`}
    >
      {status === "queued" && <ClockIcon className="h-3.5 w-3.5" />}
      {status === "running" && (
        <ArrowPathIcon className="h-3.5 w-3.5 animate-spin" />
      )}
      {status === "completed" && <CheckCircleIcon className="h-3.5 w-3.5" />}
      {status === "failed" && <XCircleIcon className="h-3.5 w-3.5" />}
      {labels[status]}
    </span>
  );
}

function JobItem({ job }: { job: QueuedJob }) {
  const isFinished = job.status === "completed" || job.status === "failed";

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-gray-900">
            {job.title}
          </p>
          <p className="mt-1 flex items-center gap-1 text-xs text-gray-500">
            <DocumentTextIcon className="h-3.5 w-3.5" />
            {job.kind === "mol" ? "MOL Signer" : "CV Generator"} ·{" "}
            {new Date(job.createdAt).toLocaleTimeString()}
          </p>
        </div>
        <StatusBadge status={job.status} />
      </div>

      {job.status === "running" && (
        <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-blue-100">
          <div className="h-full w-1/3 animate-pulse rounded-full bg-blue-500" />
        </div>
      )}

      {job.error && (
        <p className="mt-3 text-xs text-red-600">{job.error}</p>
      )}

      {job.status === "completed" && job.output && (
        <p
          className="mt-3 truncate text-xs text-gray-500"
          title={job.output}
        >
          {job.output}
        </p>
      )}

      <div className="mt-3 flex justify-end gap-2">
        {job.status === "completed" && job.output && (
          <button
            type="button"
            onClick={() => invoke("open_path", { path: job.output })}
            className="rounded-lg bg-blue-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-600"
          >
            Open
          </button>
        )}
        {job.status === "queued" && (
          <button
            type="button"
            onClick={() => cancelQueuedJob(job.id)}
            className="rounded-lg border border-gray-300 px-3 py-1.5 text-xs font-medium text-gray-600 hover:border-gray-400"
          >
            Cancel
          </button>
        )}
        {isFinished && (
          <button
            type="button"
            onClick={() => removeJob(job.id)}
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-medium text-gray-500 hover:bg-gray-100 hover:text-red-600"
          >
            <TrashIcon className="h-3.5 w-3.5" />
            Remove
          </button>
        )}
      </div>
    </div>
  );
}

export function JobQueuePanel({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const jobs = useJobs();
  if (!open) return null;

  const finishedCount = jobs.filter(
    (job) => job.status === "completed" || job.status === "failed"
  ).length;
  const displayed = [...jobs].sort((a, b) => b.createdAt - a.createdAt);

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-black/30"
      onClick={onClose}
    >
      <aside
        className="flex h-full w-full max-w-md flex-col bg-gray-50 shadow-xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between border-b border-gray-200 bg-white px-5 py-4">
          <div>
            <h3 className="text-lg font-semibold text-gray-900">
              Processing queue
            </h3>
            <p className="mt-1 text-xs text-gray-500">
              Files are processed one at a time. You can keep adding more.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-gray-500 hover:bg-gray-100"
            aria-label="Close queue"
          >
            <XMarkIcon className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {displayed.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center text-center">
              <BellIcon className="mb-3 h-10 w-10 text-gray-300" />
              <p className="text-sm font-medium text-gray-700">Nothing queued</p>
              <p className="mt-1 text-xs text-gray-500">
                Completed jobs and notifications will appear here.
              </p>
            </div>
          ) : (
            displayed.map((job) => <JobItem key={job.id} job={job} />)
          )}
        </div>

        {finishedCount > 0 && (
          <div className="border-t border-gray-200 bg-white px-5 py-3 text-right">
            <button
              type="button"
              onClick={clearFinishedJobs}
              className="text-xs font-medium text-gray-500 hover:text-red-600"
            >
              Clear finished
            </button>
          </div>
        )}
      </aside>
    </div>
  );
}

function Toast({ notice }: { notice: Notice }) {
  useEffect(() => {
    const timer = window.setTimeout(() => markNoticeRead(notice.id), 8000);
    return () => window.clearTimeout(timer);
  }, [notice.id]);

  if (notice.read) return null;

  const success = notice.kind === "success";

  return (
    <div
      className={`pointer-events-auto flex items-start gap-3 rounded-xl border bg-white p-4 shadow-lg ${
        success ? "border-green-200" : "border-red-200"
      }`}
    >
      {success ? (
        <CheckCircleIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-green-600" />
      ) : (
        <XCircleIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-red-600" />
      )}
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-gray-900">{notice.title}</p>
        <p className="mt-1 break-words text-xs text-gray-600">
          {notice.message}
        </p>
      </div>
      <button
        type="button"
        onClick={() => dismissNotice(notice.id)}
        className="rounded p-0.5 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
        aria-label="Dismiss notification"
      >
        <XMarkIcon className="h-4 w-4" />
      </button>
    </div>
  );
}

export function ToastStack() {
  const notices = useNotices();
  const visible = notices.filter((notice) => !notice.read).slice(-3).reverse();

  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-50 w-80 space-y-2">
      {visible.map((notice) => (
        <Toast key={notice.id} notice={notice} />
      ))}
    </div>
  );
}
