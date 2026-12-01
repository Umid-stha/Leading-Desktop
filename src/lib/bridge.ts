import { invoke } from "@tauri-apps/api/core";
import { open, save } from "@tauri-apps/plugin-dialog";
import { Command } from "@tauri-apps/plugin-shell";

export type PickedFile = {
  path: string;
  name: string;
  size: number;
};

type SidecarResponse<T> =
  | { ok: true; data: T }
  | { ok: false; error: string; type?: string };

export function isTauri(): boolean {
  return "__TAURI_INTERNALS__" in window;
}

function requirePath(file: PickedFile): PickedFile {
  if (!file.path) {
    throw new Error("The selected file did not include a usable path. Please reinstall the app.");
  }
  return file;
}

async function fileInfo(path: string): Promise<PickedFile> {
  return requirePath(await invoke<PickedFile>("file_info", { path }));
}

/** Open a native Windows file picker. */
export async function pickFile(kind: "pdf" | "image"): Promise<PickedFile | null> {
  if (!isTauri()) {
    throw new Error("File dialogs are available only in the desktop app.");
  }

  const selected = await open({
    multiple: false,
    directory: false,
    filters: [
      kind === "pdf"
        ? { name: "PDF files", extensions: ["pdf"] }
        : { name: "Image files", extensions: ["png", "jpg", "jpeg"] },
    ],
  });

  if (typeof selected !== "string") return null;
  return requirePath(await fileInfo(selected));
}

/** Save a dropped browser File into the app data directory. */
export async function saveDroppedFile(file: File): Promise<PickedFile> {
  return requirePath(
    await invoke<PickedFile>("write_temp_file", {
      name: file.name,
      bytes: Array.from(new Uint8Array(await file.arrayBuffer())),
    })
  );
}

/** Open a native Windows save dialog. */
export async function chooseSavePath(defaultName: string): Promise<string | null> {
  const selected = await save({
    defaultPath: defaultName,
    filters: [{ name: "PDF files", extensions: ["pdf"] }],
  });
  return typeof selected === "string" ? selected : null;
}

/** Run the bundled Python sidecar with a JSON request argument. */
export async function runSidecar<T>(
  command: "cv" | "mol",
  payload: Record<string, unknown>
): Promise<T> {
  const request = JSON.stringify({ command, payload });
  const output = await Command.sidecar("binaries/signer", [request]).execute();
  const stdout = output.stdout.trim();

  // The Python CLI always writes a JSON error to stdout before exiting with a
  // nonzero code. Prefer that over the raw traceback in stderr.
  let response: SidecarResponse<T> | null = null;
  if (stdout) {
    try {
      response = JSON.parse(stdout) as SidecarResponse<T>;
    } catch {
      if (output.code === 0) throw new Error("The signer returned an invalid response.");
    }
  }

  if (output.code !== 0) {
    if (response && !response.ok) {
      throw new Error(response.error || "Unknown signer error.");
    }
    throw new Error(output.stderr.trim() || `Sidecar exited with code ${output.code}`);
  }

  if (!response) throw new Error("The signer returned an empty response.");
  try {
    response = JSON.parse(stdout) as SidecarResponse<T>;
  } catch {
    throw new Error("The signer returned an invalid response.");
  }

  if (!response.ok) {
    throw new Error(response.error || "Unknown signer error.");
  }

  return response.data;
}
