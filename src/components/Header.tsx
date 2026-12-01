import { useState } from "react";
import { ArrowPathIcon } from "@heroicons/react/24/outline";
import { checkForUpdates, type UpdateCheckResult } from "../lib/updater";

const Header = () => {
  const [checking, setChecking] = useState(false);
  const [status, setStatus] = useState<UpdateCheckResult | null>(null);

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
        <div>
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
            <p className={`mt-1 text-right text-xs ${statusColor}`}>{status.message}</p>
          )}
        </div>
      </div>
    </header>
  );
};

export default Header;
