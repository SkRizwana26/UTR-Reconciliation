import { useRef, useState } from 'react';
import {
  UploadCloud,
  FileSpreadsheet,
  FileText,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Trash2,
} from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import type { FileCategory, SelectedFileState } from '@/types/api';
import {
  cn,
  formatBytes,
  hasAllowedExtension,
  MAX_UPLOAD_SIZE_MB,
} from '@/utils/format';

interface FileDropzoneProps {
  category: FileCategory;
  title: string;
  description: string;
  acceptedExtensions: readonly string[];
  acceptAttr: string;
  selected: SelectedFileState | null;
  onFileSelected: (file: File) => void;
  onClear: () => void;
  onValidate: () => void;
}

export function FileDropzone({
  category,
  title,
  description,
  acceptedExtensions,
  acceptAttr,
  selected,
  onFileSelected,
  onClear,
  onValidate,
}: FileDropzoneProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  const Icon = category === 'excel' ? FileSpreadsheet : FileText;

  const handleCandidate = (file: File | undefined) => {
    setLocalError(null);
    if (!file) return;

    if (!hasAllowedExtension(file.name, acceptedExtensions)) {
      setLocalError(
        `Unsupported file extension. Allowed: ${acceptedExtensions.join(', ')}.`
      );
      return;
    }

    const maxBytes = MAX_UPLOAD_SIZE_MB * 1024 * 1024;
    if (file.size === 0) {
      setLocalError('Selected file is empty (0 bytes).');
      return;
    }
    if (file.size > maxBytes) {
      setLocalError(
        `File exceeds maximum allowed size of ${MAX_UPLOAD_SIZE_MB} MB.`
      );
      return;
    }

    onFileSelected(file);
  };

  return (
    <div className="space-y-4">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          handleCandidate(e.dataTransfer.files[0]);
        }}
        className={cn(
          'flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-10 text-center transition-colors',
          dragging
            ? 'border-blue-500 bg-blue-50/70'
            : 'border-slate-300 bg-slate-50/60 hover:border-slate-400'
        )}
      >
        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full border border-slate-200 bg-white text-blue-700">
          <UploadCloud className="h-6 w-6" aria-hidden="true" />
        </div>
        <h3 className="text-sm font-semibold text-navy-900">{title}</h3>
        <p className="mt-1 max-w-md text-xs text-slate-600">{description}</p>
        <p className="mt-2 text-[11px] font-medium text-slate-500">
          Accepted formats: {acceptedExtensions.join(', ')} · Max {MAX_UPLOAD_SIZE_MB} MB per file
        </p>

        <input
          ref={inputRef}
          type="file"
          accept={acceptAttr}
          className="hidden"
          onChange={(e) => {
            handleCandidate(e.target.files?.[0]);
            e.target.value = '';
          }}
          aria-label={title}
        />

        <Button
          variant="outline"
          size="sm"
          className="mt-4"
          onClick={() => inputRef.current?.click()}
        >
          Browse Local File
        </Button>
      </div>

      {localError && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-700"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{localError}</span>
        </div>
      )}

      {selected && (
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex min-w-0 items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-slate-50 text-navy-800">
                <Icon className="h-5 w-5" aria-hidden="true" />
              </div>
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-navy-900">
                  {selected.file.name}
                </p>
                <p className="mt-0.5 text-xs text-slate-500">
                  {formatBytes(selected.file.size)} ·{' '}
                  {selected.file.type || 'application/octet-stream'}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {selected.validationStatus === 'valid' && (
                <Badge variant="success">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Security Validated
                </Badge>
              )}
              {selected.validationStatus === 'invalid' && (
                <Badge variant="danger">
                  <AlertCircle className="h-3.5 w-3.5" />
                  Validation Failed
                </Badge>
              )}
              {selected.validationStatus === 'validating' && (
                <Badge variant="info">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Validating…
                </Badge>
              )}

              <Button
                variant="primary"
                size="sm"
                onClick={onValidate}
                disabled={selected.validationStatus === 'validating'}
              >
                {selected.validationStatus === 'valid'
                  ? 'Re-run Security Check'
                  : 'Run Security Check'}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={onClear}
                aria-label="Remove selected file"
              >
                <Trash2 className="h-4 w-4 text-slate-500" />
              </Button>
            </div>
          </div>

          {selected.errorMessage && (
            <p className="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
              {selected.errorMessage}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
