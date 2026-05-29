import { useDropzone, type Accept } from 'react-dropzone';
import { UploadCloud } from 'lucide-react';

interface Props {
  onFiles: (files: File[]) => void;
  /** Optional MIME→extension map. Omit to accept any file (backend validates). */
  accept?: Accept;
  multiple?: boolean;
  disabled?: boolean;
  /** Primary call-to-action line. */
  label?: string;
  /** Secondary line, e.g. the accepted formats. */
  hint?: string;
  /** Accessible name for the underlying file input. */
  inputAriaLabel?: string;
  className?: string;
}

/**
 * Shared click-or-drag file picker so upload UX is consistent across the
 * onboarding wizard and the workspace hub (replaces bare <input type=file>).
 */
export function FileDropzone({
  onFiles,
  accept,
  multiple = false,
  disabled = false,
  label = 'Kéo thả tệp vào đây hoặc bấm để chọn',
  hint,
  inputAriaLabel,
  className = '',
}: Props) {
  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop: (accepted) => {
      if (accepted.length) onFiles(accepted);
    },
    accept,
    multiple,
    disabled,
  });

  return (
    <div
      {...getRootProps()}
      className={`flex cursor-pointer flex-col items-center justify-center gap-1.5 rounded-xl border-2 border-dashed px-4 py-6 text-center transition-colors ${
        disabled
          ? 'cursor-not-allowed border-slate-200 bg-slate-50 opacity-60'
          : isDragActive
            ? 'border-cyan-400 bg-cyan-50'
            : 'border-slate-300 bg-white hover:border-cyan-300 hover:bg-slate-50'
      } ${className}`}
    >
      <input {...getInputProps(inputAriaLabel ? { 'aria-label': inputAriaLabel } : {})} />
      <UploadCloud className={`h-5 w-5 ${isDragActive ? 'text-cyan-600' : 'text-slate-400'}`} aria-hidden="true" />
      <p className="text-sm font-medium text-slate-700">{isDragActive ? 'Thả tệp để tải lên' : label}</p>
      {hint && <p className="text-xs text-slate-400">{hint}</p>}
    </div>
  );
}
