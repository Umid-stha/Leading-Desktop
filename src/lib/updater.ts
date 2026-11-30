import { ask } from "@tauri-apps/plugin-dialog";
import { relaunch } from "@tauri-apps/plugin-process";
import { check } from "@tauri-apps/plugin-updater";

/**
 * Silent startup update check. Failures are ignored in development and when
 * GitHub Releases is unreachable; the app still works offline.
 */
export async function checkForUpdates(): Promise<boolean> {
  try {
    const update = await check();
    if (!update) return false;

    const accepted = await ask(
      `Version ${update.version} is available. Install and restart now?`,
      { title: "Leading Desktop update", kind: "info" }
    );
    if (!accepted) return false;

    await update.downloadAndInstall();
    await relaunch();
    return true;
  } catch (error) {
    console.warn("Update check skipped:", error);
    return false;
  }
}
