# Leading Desktop

Windows desktop app for the two local LMP tools:

- **Generate CV** — local replacement for `POST /api/cv_gen/`
- **MOL Signer** — local replacement for `POST /api/cv_gen/sign_pdf/`

It uses a Tauri window, a Python sidecar, and no hosted backend. The LMP logo is bundled locally, so CV generation works offline.

## Current status

The origin remote is set to:

```text
https://github.com/Umid-stha/Leading-Desktop.git
```

That repository was not available when this project was scaffolded, so create it on GitHub (empty, no README) before pushing:

```bash
git remote -v
git add .
git commit -m "Scaffold Leading Desktop app"
git push -u origin main
```

## Background queue

Both tools add work to a local queue instead of blocking the form. After you choose an output path, the job starts in the background and the form clears so you can prepare another document. Jobs run one at a time to avoid overloading the Python sidecar.

The sidecar stays warm between jobs: the app starts it once at launch, and opening the MOL Signer preloads the signature model in the background. This avoids paying Python startup and model-loading costs for every CV or MOL job.

Use the **Queue** button in the header to see queued, running, finished, and failed jobs. A toast notification appears when a job finishes or fails, and the queue button shows the number of active jobs. Finished jobs can be opened or removed from the queue.

Notifications are in-app only; no OS notification permission is required.

## Windows setup

Building the Windows installer must be done on Windows.

```powershell
./scripts/build-sidecar.ps1
npm ci
npm run tauri build
```

The sidecar is built as a single PyInstaller executable so Tauri can launch it as an external binary. The installer is written under `src-tauri/target/release/bundle/nsis/`.

The sidecar script installs a CPU-only PyTorch build, then the rest of `requirements-desktop.txt`. On first run, the app downloads the Hugging Face signature model and caches it in the user's Hugging Face cache. After that, signing works offline.

## Development

On Linux/macOS for UI work:

```bash
./scripts/setup-dev.sh
npm run tauri dev
```

The Linux dev sidecar wrapper is `src-tauri/binaries/signer-x86_64-unknown-linux-gnu`. Windows releases use `signer-x86_64-pc-windows-msvc.exe`, produced by `scripts/build-sidecar.ps1`.

## Where behavior comes from

- CV PDF rendering: drawn locally with PyMuPDF, following the structure of the original `cv_template.html`.
- MOL PDF placement: matches Django's `sign_pdf` logic, including page 2, first `"Signature"` match, 140x70 signature box, and 60x60 thumb box to the right.
- Signature detection: copied from `Leading-test/signature_detector.py`.
- Signature refinement preserves scanned handwriting, smooths opacity with less filtering near strong edges, targets a 20% ink increase and removes faint detached noise. MOL placement uses 80% of the capped size for small crops requiring over 1.2 pt per source pixel and 90% of the normal fit otherwise.

Set `LEADING_DEBUG_DIR` to a writable folder if you want the intermediate refinement images written there.

## Auto updates

Tauri update signing is configured for GitHub Releases. The GitHub repository must be public because the updater endpoint is an unauthenticated `releases/latest/download/latest.json` URL. The public key is committed in `src-tauri/tauri.conf.json`.

The generated private key is stored outside this repo at:

```text
/home/akashi/.opencode/leading-desktop/tauri-signing.key
```

Its password is:

```text
leading-desktop-update-key
```

Add these GitHub repository secrets before publishing a release:

```text
TAURI_SIGNING_PRIVATE_KEY        # contents of tauri-signing.key
TAURI_SIGNING_PRIVATE_KEY_PASSWORD  # leading-desktop-update-key
```

Publishing a tag like `v0.1.0` runs `.github/workflows/release.yml`, builds the NSIS installer, signs it, and uploads `latest.json` plus the installer to GitHub Releases. The app checks that endpoint on startup and from **Check for updates**.

There is no Windows code-signing certificate, so Windows SmartScreen may warn on first install. Tauri update signatures are still active and verify updates after installation.

## Important files

```text
src/pages/CVGen.tsx
src/pages/MOLSigner.tsx
src/lib/bridge.ts
python/signer_cli.py
python/cv_core.py
python/mol_core.py
python/signature_detector.py
python/signature_refine.py
python/templates/cv_template.html  # visual reference only
python/assets/logoLMP.jpg
src-tauri/src/main.rs
src-tauri/tauri.conf.json
.github/workflows/release.yml
scripts/build-sidecar.ps1
```
