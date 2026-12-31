import {
  useCallback,
  useEffect,
  useState,
  type ChangeEvent,
  type DragEvent,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  CheckCircleIcon,
  DocumentTextIcon,
  ExclamationTriangleIcon,
  HandThumbUpIcon,
  IdentificationIcon,
  LightBulbIcon,
  PencilSquareIcon,
} from "@heroicons/react/24/outline";
import {
  chooseSavePath,
  fileInfo,
  isTauri,
  pickFile,
  saveDroppedFile,
  warmupSidecar,
  type PickedFile,
} from "../lib/bridge";
import { enqueueJob, useJobs } from "../lib/jobQueue";
import { formatSize } from "../lib/format";
import { invoke } from "@tauri-apps/api/core";
import { getCurrentWebview } from "@tauri-apps/api/webview";

type FieldName = "input_pdf" | "passport" | "thumb";

function dropTarget(x: number, y: number): FieldName | null {
  // Tauri reports physical pixels. DOM hit testing uses CSS pixels.
  const element = document.elementFromPoint(x / window.devicePixelRatio, y / window.devicePixelRatio);
  const field = element?.closest<HTMLElement>("[data-mol-field]")?.dataset.molField;
  return field === "input_pdf" || field === "passport" || field === "thumb" ? field : null;
}

type Detection = {
  found: boolean;
  confidence: number;
  box: [number, number, number, number] | null;
  reason: string | null;
};

type SignResult = {
  output?: string;
  detection?: Detection | null;
};

const PDFSigner = () => {
  const [formData, setFormData] = useState({
    input_pdf: null as PickedFile | null,
    passport: null as PickedFile | null,
    passport_type: "N",
    thumb: null as PickedFile | null,
  });

  const [showModal, setShowModal] = useState(false);
  const [outputPath, setOutputPath] = useState("");
  const [detection, setDetection] = useState<Detection | null>(null);
  const [error, setError] = useState("");
  const [queuedMessage, setQueuedMessage] = useState("");
  const [submittedJobId, setSubmittedJobId] = useState<string | null>(null);
  const jobs = useJobs();

  const submittedJob = jobs.find((job) => job.id === submittedJobId);

  useEffect(() => {
    // Load the signature model while the user is choosing files so the first
    // job does not pay the model-loading cost.
    void warmupSidecar();
  }, []);

  useEffect(() => {
    if (!submittedJob) return;

    if (submittedJob.status === "completed") {
      const result = submittedJob.result as SignResult | undefined;
      setOutputPath(submittedJob.output ?? result?.output ?? "");
      setDetection(result?.detection ?? null);
      setShowModal(true);
      setSubmittedJobId(null);
    } else if (submittedJob.status === "failed") {
      setError(submittedJob.error || "Signing failed.");
      setSubmittedJobId(null);
    }
  }, [submittedJob]);

  const [dragging, setDragging] = useState<FieldName | null>(null);
  const setField = useCallback((field: FieldName, file: PickedFile | null) => {
    setFormData((prev) => ({ ...prev, [field]: file }));
    setError("");
    setQueuedMessage("");
  }, []);

  useEffect(() => {
    if (!isTauri()) return;
    let active = true;
    const listener = getCurrentWebview().onDragDropEvent(async ({ payload }) => {
      if (!active) return;
      if (payload.type === "leave") {
        setDragging(null);
        return;
      }
      const field = dropTarget(payload.position.x, payload.position.y);
      if (payload.type !== "drop") {
        setDragging(field);
        return;
      }
      setDragging(null);
      if (!field) return;
      if (payload.paths.length !== 1) {
        setError("Drop one file at a time.");
        return;
      }
      const [path] = payload.paths;
      const pdf = field === "input_pdf";
      if (pdf ? !/\.pdf$/i.test(path) : !/\.(png|jpe?g)$/i.test(path)) {
        setError(pdf ? "Drop a PDF in the document box." : "Drop a PNG, JPG or JPEG image here.");
        return;
      }
      try {
        const file = await fileInfo(path);
        if (active) setField(field, file);
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : String(err));
      }
    });
    listener.catch(() => {
      if (active) setError("Could not enable drag and drop. Click a box to select a file.");
    });
    return () => {
      active = false;
      void listener.then(unlisten => unlisten(), () => {});
    };
  }, [setField]);

  const handlePick = async (field: FieldName) => {
    try {
      const picked = await pickFile(field === "input_pdf" ? "pdf" : "image");
      if (picked) setField(field, picked);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDrop = async (event: DragEvent<HTMLDivElement>, field: FieldName) => {
    event.preventDefault();
    const dropped = event.dataTransfer.files[0];
    if (!dropped) return;

    try {
      setField(field, await saveDroppedFile(dropped));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleFileInputChange = async (
    event: ChangeEvent<HTMLInputElement>,
    field: FieldName
  ) => {
    const selected = event.target.files?.[0];
    if (!selected) return;
    try {
      setField(field, await saveDroppedFile(selected));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const removeFile = (field: FieldName) => setField(field, null);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setQueuedMessage("");

    if (!formData.input_pdf || !formData.passport || !formData.thumb) {
      setError("Please upload all required files");
      return;
    }

    try {
      const originalName = formData.input_pdf.name?.trim() || "document.pdf";
      const dot = originalName.lastIndexOf(".");
      const base = dot > 0 ? originalName.slice(0, dot) : originalName;
      const ext = dot > 0 ? originalName.slice(dot) : ".pdf";
      const safeExt = /\.pdf$/i.test(ext) ? ext : ".pdf";
      const defaultName = `${base} - signed${safeExt}`;
      const output = await chooseSavePath(defaultName);
      if (!output) return;
      if (output === formData.input_pdf.path) {
        setError("Choose a different output file name or location so the original PDF is not overwritten.");
        return;
      }

      const title = `Sign ${formData.input_pdf.name}`;
      const jobId = enqueueJob({
        kind: "mol",
        title,
        command: "mol",
        payload: {
          input_pdf: formData.input_pdf.path,
          passport: formData.passport.path,
          thumb: formData.thumb.path,
          passport_type: formData.passport_type || "N",
          name_text: "Signature",
          output,
        },
      });

      setSubmittedJobId(jobId);
      setQueuedMessage(`${title} was added to the queue. You can prepare another document.`);
      setFormData((prev) => ({
        input_pdf: null,
        passport: null,
        passport_type: prev.passport_type,
        thumb: null,
      }));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const FilePreview = ({
    file,
    fieldName,
    label,
    icon,
    acceptTypes,
  }: {
    file: PickedFile | null;
    fieldName: FieldName;
    label: string;
    icon: ReactNode;
    acceptTypes: string;
  }) => (
    <div
      data-mol-field={fieldName}
      className={`border-2 border-dashed rounded-lg p-6 hover:border-primary transition-all duration-200 ${dragging === fieldName ? "border-primary bg-blue-50" : "border-gray-300 bg-gray-50"}`}
      onDragOver={(event) => event.preventDefault()}
      onDrop={(event) => handleDrop(event, fieldName)}
    >
      <input
        type="file"
        accept={acceptTypes}
        onChange={(event) => handleFileInputChange(event, fieldName)}
        className="hidden"
        id={`${fieldName}-upload`}
      />

      {!file ? (
        <button
          type="button"
          onClick={() => handlePick(fieldName)}
          className="cursor-pointer block text-center w-full"
        >
          <div className="mb-3 flex justify-center text-gray-400">{icon}</div>
          <h3 className="text-base font-semibold text-gray-900 mb-2">{label}</h3>
          <p className="text-sm text-gray-600 mb-2">
            Click to upload or drag and drop
          </p>
          <p className="text-xs text-gray-500">
            {fieldName === "input_pdf"
              ? "PDF files only"
              : "Image files (PNG, JPG, JPEG)"}
          </p>
        </button>
      ) : (
        <div className="text-center">
          <div className="mb-3 flex justify-center">
            <CheckCircleIcon className="h-10 w-10 text-green-600" />
          </div>
          <h3 className="text-base font-semibold text-gray-900 mb-2">{label}</h3>
          <p className="text-sm text-gray-600 mb-3 truncate px-4">{file.name}</p>
          <p className="text-xs text-gray-500 mb-3">{formatSize(file.size)}</p>
          <div className="flex gap-2 justify-center">
            <button
              type="button"
              onClick={() => handlePick(fieldName)}
              className="px-4 py-2 bg-primary text-white rounded-lg hover:bg-primary/90 transition-colors duration-200 text-sm font-medium"
            >
              Change
            </button>
            <button
              type="button"
              onClick={() => removeFile(fieldName)}
              className="px-4 py-2 bg-red-600 text-white rounded-lg hover:bg-red-700 transition-colors duration-200 text-sm font-medium"
            >
              Remove
            </button>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">MOL Signature Tool</h1>
        <p className="text-gray-600">Upload your PDF document, signature, and thumb stamp.</p>
      </div>

      <div className="bg-white rounded-lg shadow-sm border border-gray-200">
        <div className="p-6">
          <form onSubmit={handleSubmit}>
            {error && (
              <div className="mb-6 p-4 bg-red-50 border border-red-200 rounded-lg">
                <div className="flex items-start gap-3">
                  <ExclamationTriangleIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-red-600" />
                  <div>
                    <h3 className="font-semibold text-red-800 mb-1">Error</h3>
                    <p className="text-sm text-red-600">{error}</p>
                  </div>
                </div>
              </div>
            )}

            {queuedMessage && (
              <div className="mb-6 p-4 bg-green-50 border border-green-200 rounded-lg">
                <div className="flex items-start gap-3">
                  <CheckCircleIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-green-600" />
                  <p className="text-sm text-green-700">{queuedMessage}</p>
                </div>
              </div>
            )}

            <div className="mb-6 p-4 bg-primary/5 border border-primary/20 rounded-lg">
              <div className="flex items-start gap-3">
                <LightBulbIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-primary" />
                <div>
                  <h3 className="font-semibold text-gray-900 mb-2">Instructions</h3>
                  <ul className="text-sm text-gray-700 space-y-1">
                    <li className="flex items-start gap-2">
                      <span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" />
                      <span>The signature will be inserted below the "Signature" text on page 2</span>
                    </li>
                    <li className="flex items-start gap-2">
                      <span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" />
                      <span>The thumb impression will be placed to the right of the signature</span>
                    </li>
                    <li className="flex items-start gap-2">
                      <span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" />
                      <span>All three files are required</span>
                    </li>
                  </ul>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-6">
              <FilePreview
                file={formData.input_pdf}
                fieldName="input_pdf"
                label="PDF Document"
                icon={<DocumentTextIcon className="h-10 w-10" />}
                acceptTypes="application/pdf"
              />

              <div>
                <label className="block mb-2 font-medium">Passport Type</label>
                <div className="flex items-center mb-4 gap-4">
                  <label className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="passport_type"
                      value="O"
                      checked={formData.passport_type === "O"}
                      onChange={() => setFormData((prev) => ({ ...prev, passport_type: "O" }))}
                      className="form-radio"
                    />
                    Old Passport
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="passport_type"
                      value="N"
                      checked={formData.passport_type === "N"}
                      onChange={() => setFormData((prev) => ({ ...prev, passport_type: "N" }))}
                      className="form-radio"
                    />
                    New Passport
                  </label>
                </div>
                <FilePreview
                  file={formData.passport}
                  fieldName="passport"
                  label="Scanned copy of passport"
                  icon={<IdentificationIcon className="h-10 w-10" />}
                  acceptTypes="image/png,image/jpeg,image/jpg"
                />
              </div>

              <FilePreview
                file={formData.thumb}
                fieldName="thumb"
                label="Thumb Stamp"
                icon={<HandThumbUpIcon className="h-10 w-10" />}
                acceptTypes="image/png,image/jpeg,image/jpg"
              />
            </div>

            <div className="flex justify-end pt-4 border-t border-gray-200">
              <button
                type="submit"
                disabled={
                  !formData.input_pdf ||
                  !formData.passport ||
                  !formData.thumb
                }
                className="px-8 py-3 bg-primary text-white rounded-lg hover:bg-primary/90 transition-all duration-200 font-medium disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <span className="flex items-center gap-2">
                  <PencilSquareIcon className="h-5 w-5" />
                  Add to queue
                </span>
              </button>
            </div>
          </form>
        </div>
      </div>

      <div className="bg-white rounded-lg shadow-sm border border-gray-200 p-6">
        <h3 className="text-lg font-semibold text-gray-900 mb-4">Technical Details</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-sm text-gray-600">
          <div className="flex items-start gap-2">
            <span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" />
            <span><strong>Signature Size:</strong> 140 x 70 pixels</span>
          </div>
          <div className="flex items-start gap-2">
            <span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" />
            <span><strong>Thumb Size:</strong> 60 x 60 pixels</span>
          </div>
          <div className="flex items-start gap-2">
            <span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" />
            <span><strong>Target Page:</strong> Page 2 of the PDF</span>
          </div>
          <div className="flex items-start gap-2">
            <span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" />
            <span><strong>Local AI Detection:</strong> no server required</span>
          </div>
        </div>
      </div>

      {showModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-3xl p-8 max-w-md w-full mx-auto transform animate-scale-in">
            <div className="text-center mb-6">
              <div className="w-16 h-16 bg-green-100 rounded-full flex items-center justify-center mx-auto mb-4">
                <CheckCircleIcon className="h-8 w-8 text-green-600" />
              </div>
              <h3 className="text-2xl font-bold text-gray-800 mb-2">
                MOL Signed Successfully!
              </h3>
              <p className="text-gray-600">
                Your document has been signed and is ready to download.
              </p>
              {detection && (
                <p className="mt-3 text-sm text-gray-500">
                  Signature confidence: {(detection.confidence * 100).toFixed(1)}%
                </p>
              )}
            </div>

            <p className="mb-5 text-xs text-gray-500 truncate" title={outputPath}>
              Saved to: {outputPath}
            </p>

            <div className="flex gap-4">
              <button
                onClick={() => setShowModal(false)}
                className="flex-1 py-3 border border-gray-300 text-gray-700 rounded-xl hover:border-gray-400 transition-all duration-200 font-medium"
              >
                Close
              </button>
              <button
                onClick={() => invoke("open_path", { path: outputPath })}
                className="flex-1 py-3 bg-blue-500 text-white rounded-xl hover:bg-blue-600 transition-all duration-200 font-medium"
              >
                Open PDF
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default PDFSigner;
