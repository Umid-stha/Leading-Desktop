import { invoke } from "@tauri-apps/api/core";
import { open, save } from "@tauri-apps/plugin-dialog";
import { Command, type Child } from "@tauri-apps/plugin-shell";

export type PickedFile = {
  path: string;
  name: string;
  size: number;
};

type SidecarCommand = "cv" | "mol" | "warmup";

type OneShotResponse<T> =
  | { ok: true; data: T }
  | { ok: false; error: string; type?: string };

type ServeResponse<T> =
  | { id: number; ok: true; data: T }
  | { id: number; ok: false; error: string; type?: string };

type PendingRequest = {
  resolve: (value: unknown) => void;
  reject: (reason: Error) => void;
  timer: number;
};

const RESPONSE_PREFIX = "@@SIGNER@@";
const REQUEST_TIMEOUT_MS = 10 * 60 * 1000;

let sidecarChild: Child | null = null;
let sidecarStarting: Promise<Child> | null = null;
let requestCounter = 0;
const pendingRequests = new Map<number, PendingRequest>();

class SidecarStartError extends Error {}

export function isTauri(): boolean {
  return "__TAURI_INTERNALS__" in window;
}

function requirePath(file: PickedFile): PickedFile {
  if (!file.path) {
    throw new Error("The selected file did not include a usable path. Please reinstall the app.");
  }
  return file;
}

export async function fileInfo(path: string): Promise<PickedFile> {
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

function rejectPending(error: Error): void {
  pendingRequests.forEach((pending) => {
    window.clearTimeout(pending.timer);
    pending.reject(error);
  });
  pendingRequests.clear();
}

function resetSidecar(): void {
  sidecarChild = null;
  sidecarStarting = null;
}

function handleServeLine(rawLine: string): void {
  const line = rawLine.trim();
  if (!line) return;

  if (!line.startsWith(RESPONSE_PREFIX)) {
    // Keep unexpected library output visible without breaking the protocol.
    console.debug("[signer]", line);
    return;
  }

  let response: ServeResponse<unknown>;
  try {
    response = JSON.parse(line.slice(RESPONSE_PREFIX.length)) as ServeResponse<unknown>;
  } catch {
    console.warn("[signer] Ignoring malformed response:", line);
    return;
  }

  const pending = pendingRequests.get(response.id);
  if (!pending) return;

  pendingRequests.delete(response.id);
  window.clearTimeout(pending.timer);

  if (response.ok) {
    pending.resolve(response.data);
  } else {
    pending.reject(new Error(response.error || "Unknown signer error."));
  }
}

async function startSidecar(): Promise<Child> {
  if (sidecarChild) return sidecarChild;
  if (sidecarStarting) return sidecarStarting;

  if (!isTauri()) {
    throw new SidecarStartError("The signer is available only in the desktop app.");
  }

  const command = Command.sidecar("binaries/signer", ["--serve"]);

  command.stdout.on("data", handleServeLine);
  command.stderr.on("data", (line) => {
    console.debug("[signer]", line);
  });
  command.on("close", ({ code, signal }) => {
    const error = new Error(
      `The signer process stopped unexpectedly (code ${code ?? "unknown"}, signal ${
        signal ?? "none"
      }).`
    );
    resetSidecar();
    rejectPending(error);
  });
  command.on("error", (message) => {
    const error = new Error(message || "The signer process failed to start.");
    resetSidecar();
    rejectPending(error);
  });

  sidecarStarting = command
    .spawn()
    .then((child) => {
      sidecarChild = child;
      return child;
    })
    .catch((error: unknown) => {
      resetSidecar();
      const message = error instanceof Error ? error.message : String(error);
      throw new SidecarStartError(message || "The signer process failed to start.");
    });

  return sidecarStarting;
}

function sendServeRequest<T>(
  child: Child,
  command: SidecarCommand,
  payload: Record<string, unknown>
): Promise<T> {
  const id = ++requestCounter;
  const request = JSON.stringify({ id, command, payload });

  return new Promise<T>((resolve, reject) => {
    const timer = window.setTimeout(() => {
      pendingRequests.delete(id);
      resetSidecar();
      void child.kill().catch(() => undefined);
      reject(new Error("The signer did not respond in time. Please try again."));
    }, REQUEST_TIMEOUT_MS);

    pendingRequests.set(id, {
      resolve: resolve as (value: unknown) => void,
      reject,
      timer,
    });

    void child.write(`${request}\n`).catch((error: unknown) => {
      pendingRequests.delete(id);
      window.clearTimeout(timer);
      reject(error instanceof Error ? error : new Error(String(error)));
    });
  });
}

/** Start the sidecar at app launch so the first job skips process startup. */
export function prestartSidecar(): void {
  if (!isTauri()) return;
  void startSidecar().catch(() => undefined);
}

/** Load the signature model in the background so the first MOL job is faster. */
export async function warmupSidecar(): Promise<void> {
  if (!isTauri()) return;

  try {
    const child = await startSidecar();
    void sendServeRequest<{ warming: boolean }>(child, "warmup", {}).catch(() => undefined);
  } catch {
    // Warmup failures are non-fatal.
  }
}

async function runPersistent<T>(
  command: "cv" | "mol",
  payload: Record<string, unknown>
): Promise<T> {
  const child = await startSidecar();
  return sendServeRequest<T>(child, command, payload);
}

async function runOneShot<T>(
  command: "cv" | "mol",
  payload: Record<string, unknown>
): Promise<T> {
  const request = JSON.stringify({ command, payload });
  const output = await Command.sidecar("binaries/signer", [request]).execute();
  const stdout = output.stdout.trim();

  // The Python CLI always writes a JSON error to stdout before exiting with a
  // nonzero code. Prefer that over the raw traceback in stderr.
  let response: OneShotResponse<T> | null = null;
  if (stdout) {
    try {
      response = JSON.parse(stdout) as OneShotResponse<T>;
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
  if (!response.ok) {
    throw new Error(response.error || "Unknown signer error.");
  }

  return response.data;
}

/** Run the bundled Python sidecar, reusing a warm process when possible. */
export async function runSidecar<T>(
  command: "cv" | "mol",
  payload: Record<string, unknown>
): Promise<T> {
  if (!isTauri()) {
    throw new Error("The signer is available only in the desktop app.");
  }

  try {
    return await runPersistent<T>(command, payload);
  } catch (error) {
    // If the warm server could not start, fall back to the one-shot path so a
    // transient spawn problem does not lose the user's work.
    if (error instanceof SidecarStartError) {
      return runOneShot<T>(command, payload);
    }
    throw error;
  }
}

if (typeof window !== "undefined") {
  window.addEventListener("beforeunload", () => {
    const child = sidecarChild;
    resetSidecar();
    rejectPending(new Error("The app is closing."));
    if (child) void child.kill().catch(() => undefined);
  });
}
