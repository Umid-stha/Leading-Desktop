import { getVersion } from "@tauri-apps/api/app";
import { ask } from "@tauri-apps/plugin-dialog";
import { relaunch } from "@tauri-apps/plugin-process";
import { check } from "@tauri-apps/plugin-updater";

export type UpdateStatus =
  | "up-to-date"
  | "available"
  | "installed"
  | "declined"
  | "failed"
  | "busy";

export type UpdateCheckResult = {
  status: UpdateStatus;
  message: string;
};

let running = false;

async function appVersion(): Promise<string> {
  try {
    return await getVersion();
  } catch {
    return "unknown";
  }
}

function describeError(error: unknown, version: string): UpdateCheckResult {
  const detail = error instanceof Error ? error.message : String(error);
  const looksLikeNetworkError = /404|not found|failed to fetch|network|fetch/i.test(detail);
  return {
    status: "failed",
    message: looksLikeNetworkError
      ? `The update service is unavailable (v${version}). Please try again later.`
      : `Update check failed (v${version}): ${detail}`,
  };
}

/**
 * Check GitHub Releases for a newer version.
 *
 * Startup checks pass `silent: true`: failures are logged but not shown to the
 * user. Button clicks show the result so "nothing happened" is never ambiguous.
 */
export async function checkForUpdates(
  options: { silent?: boolean } = {}
): Promise<UpdateCheckResult> {
  const silent = options.silent ?? false;

  if (running) {
    return silent
      ? { status: "busy", message: "" }
      : { status: "busy", message: "An update check is already running." };
  }

  running = true;
  const version = await appVersion();

  try {
    const update = await check();
    if (!update) {
      return {
        status: "up-to-date",
        message: `You are up to date (v${version}).`,
      };
    }

    const accepted = await ask(
      `Version ${update.version} is available. Install and restart now?`,
      { title: "Leading Desktop update", kind: "info" }
    );
    if (!accepted) {
      return {
        status: "declined",
        message: `Version ${update.version} is available. You can install it later.`,
      };
    }

    await update.downloadAndInstall();
    await relaunch();
    return {
      status: "installed",
      message: `Version ${update.version} installed. Restarting...`,
    };
  } catch (error) {
    const result = describeError(error, version);
    if (silent) {
      console.warn("Update check skipped:", error);
      return { ...result, message: "" };
    }
    return result;
  } finally {
    running = false;
  }
}
