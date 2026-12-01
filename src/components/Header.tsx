import { useState } from "react";
import { ArrowPathIcon, BellIcon } from "@heroicons/react/24/outline";
import { checkForUpdates, type UpdateCheckResult } from "../lib/updater";
import { useJobs, useNotices } from "../lib/jobQueue";
import { JobQueuePanel, ToastStack } from "./JobQueue";

const Header = () => {
  const [checking, setChecking] = useState(false);
  const [status, setStatus] = useState<UpdateCheckResult | null>(null);
  const [queueOpen, setQueueOpen] = useState(false);
  const jobs = useJobs();
  const notices = useNotices();

  const activeCount = jobs.filter(
    (job) => job.status === "queued" || job.status === "running"
  ).length;
  const unreadCount = notices.filter((notice) => !notice.read).length;

  const handleCheck = async () => {
    setChecking(true);
    try {
      setStatus(await checkForUpdates());
    } finally {
      setChecking(false);
    }
  };

  const statusColor =
    status?.status === "failed"
      ? "text-red-600"
      : status?.status === "up-to-date" || status?.status === "installed"
        ? "text-green-600"
        : "text-gray-500";

  return (
    <>
      <header className="bg-white shadow-sm border-b border-gray-200 px-6 py-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-lg font-semibold text-gray-900">Leading Tools</h2>
            <p className="text-xs text-gray-500">
              {new Date().toLocaleDateString("en-US", {
                weekday: "long",
                year: "numeric",
                month: "long",
                day: "numeric",
              })}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setQueueOpen(true)}
              className="relative flex items-center gap-2 px-3 py-2 text-sm font-medium text-gray-600 rounded-lg hover:bg-gray-100 hover:text-primary transition-colors"
            >
              <BellIcon className="h-4 w-4" />
              Queue
              {activeCount > 0 && (
                <span className="inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-primary px-1.5 text-xs font-semibold text-white">
                  {activeCount}
                </span>
              )}
              {unreadCount > 0 && (
                <span className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full bg-red-500 ring-2 ring-white" />
              )}
            </button>
            <button
              type="button"
              onClick={handleCheck}
              disabled={checking}
              className="flex items-center gap-2 px-3 py-2 text-sm font-medium text-gray-600 rounded-lg hover:bg-gray-100 hover:text-primary transition-colors disabled:opacity-60"
            >
              <ArrowPathIcon className={`h-4 w-4 ${checking ? "animate-spin" : ""}`} />
              {checking ? "Checking..." : "Check for updates"}
            </button>
            {status?.message && (
              <p className={`mt-1 text-right text-xs ${statusColor}`}>
                {status.message}
              </p>
            )}
          </div>
        </div>
      </header>
      <JobQueuePanel open={queueOpen} onClose={() => setQueueOpen(false)} />
      <ToastStack />
    </>
  );
};

export default Header;
