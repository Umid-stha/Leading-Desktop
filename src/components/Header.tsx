import { ArrowPathIcon } from "@heroicons/react/24/outline";
import { checkForUpdates } from "../lib/updater";

const Header = () => {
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
        <button
          type="button"
          onClick={checkForUpdates}
          className="flex items-center gap-2 px-3 py-2 text-sm font-medium text-gray-600 rounded-lg hover:bg-gray-100 hover:text-primary transition-colors"
        >
          <ArrowPathIcon className="h-4 w-4" />
          Check for updates
        </button>
      </div>
    </header>
  );
};

export default Header;
