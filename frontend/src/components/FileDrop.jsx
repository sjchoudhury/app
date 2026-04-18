import React, { useRef, useState } from "react";
import { UploadCloud, FileText, X, CheckCircle2 } from "lucide-react";

/**
 * FileDrop — single- or multi-file dropzone with design-system polish.
 */
export default function FileDrop({
  label,
  accept = "",
  multiple = false,
  files = [],
  onChange,
  testid = "file-drop",
  optional = false,
  hint = "",
}) {
  const ref = useRef(null);
  const [over, setOver] = useState(false);

  const handle = (fl) => {
    if (!fl || fl.length === 0) return;
    onChange(multiple ? [...files, ...Array.from(fl)] : [fl[0]]);
  };

  const remove = (i) => {
    const next = files.filter((_, idx) => idx !== i);
    onChange(next);
  };

  return (
    <div data-testid={testid}>
      <label className="text-xs uppercase tracking-widest text-slate-500 mb-2 block">
        {label} {optional && <span className="text-slate-400 normal-case tracking-normal">(optional)</span>}
      </label>
      <div
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); handle(e.dataTransfer.files); }}
        onClick={() => ref.current?.click()}
        className="fr-card cursor-pointer text-center p-8 transition-colors"
        style={{
          borderStyle: "dashed",
          borderWidth: 2,
          background: over ? "#F0FDF4" : "#FAFAF8",
          borderColor: over ? "var(--fr-primary)" : "var(--fr-border-strong)",
        }}
      >
        <input
          ref={ref}
          type="file"
          accept={accept}
          multiple={multiple}
          className="hidden"
          onChange={(e) => handle(e.target.files)}
        />
        <UploadCloud size={28} className="mx-auto mb-2" style={{ color: "var(--fr-primary)" }} />
        <div className="text-sm text-slate-700 font-medium">
          Drop here or <span className="underline">choose file{multiple ? "s" : ""}</span>
        </div>
        {hint && <div className="text-xs text-slate-500 mt-1">{hint}</div>}
        {accept && <div className="text-[10px] text-slate-400 mt-2 font-mono uppercase tracking-widest">{accept}</div>}
      </div>

      {files.length > 0 && (
        <ul className="mt-3 space-y-1.5">
          {files.map((f, i) => (
            <li key={i} data-testid={`${testid}-file-${i}`}
                className="flex items-center justify-between text-sm border rounded-sm px-3 py-2 bg-white"
                style={{ borderColor: "var(--fr-border)" }}>
              <div className="flex items-center gap-2 min-w-0">
                <FileText size={14} className="text-slate-500 shrink-0" />
                <span className="truncate">{f.name}</span>
                <span className="text-xs text-slate-400 font-mono shrink-0">({(f.size / 1024).toFixed(1)} KB)</span>
              </div>
              <button onClick={(e) => { e.stopPropagation(); remove(i); }}
                      className="text-slate-400 hover:text-red-600" aria-label="Remove">
                <X size={14} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
