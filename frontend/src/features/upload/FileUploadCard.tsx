import { useRef, useState } from 'react';
import {
  UploadCloud,
  FileSpreadsheet,
  FileText,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Trash2,
  RefreshCw,
} from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import type { FileCategory, UploadResponse } from '@/types/api';
import {
  cn,
  formatBytes,
  hasAllowedExtension,
  MAX_UPLOAD_SIZE_MB,
} from '@/utils/format';

export interface UploadedFileState {
  file: File;
  status: 'uploading' | 'uploaded' | 'error';
  progress: number;
  uploadResponse: UploadResponse | null;
  errorMessage: string | null;
}

interface FileUploadCardProps {
  category: FileCategory;
  title: string;
  description: string;
  acceptedExtensions: readonly string[];
  acceptAttr: string;
  files: UploadedFileState[];
  maxSizeMb?: number;
  onSelectFiles: (files: File[]) => void;
  onRemove: (index: number) => void;
  onRetry: (index: number) => void;
}

export function FileUploadCard({
  category,
  title,
  description,
  acceptedExtensions,
  acceptAttr,
  files,
  maxSizeMb = MAX_UPLOAD_SIZE_MB,
  onSelectFiles,
  onRemove,
  onRetry,
}: FileUploadCardProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [localErrors, setLocalErrors] = useState<string[]>([]);

  const Icon = category === 'excel' ? FileSpreadsheet : FileText;
  const anyUploading = files.some((f) => f.status === 'uploading');
  const allUploaded = files.length > 0 && files.every((f) => f.status === 'uploaded');

  const handleCandidates = (fileList: FileList | null | undefined) => {
    setLocalErrors([]);
    if (!fileList || fileList.length === 0) return;

    const existingKeys = new Set(
      files.map((item) => `${item.file.name.toLowerCase()}::${item.file.size}`)
    );
    const batchKeys = new Set<string>();
    const validFiles: File[] = [];
    const errors: string[] = [];

    for (const file of Array.from(fileList)) {
      const key = `${file.name.toLowerCase()}::${file.size}`;
      if (existingKeys.has(key) || batchKeys.has(key)) {
        errors.push(`${file.name}: Duplicate file already selected.`);
        continue;
      }
      if (!hasAllowedExtension(file.name, acceptedExtensions)) {
        errors.push(
          `${file.name}: Unsupported file extension. Allowed: ${acceptedExtensions.join(', ')}.`
        );
        continue;
      }
      if (file.size === 0) {
        errors.push(`${file.name}: Selected file is empty (0 bytes).`);
        continue;
      }
      if (file.size > maxSizeMb * 1024 * 1024) {
        errors.push(
          `${file.name}: File exceeds the maximum allowed size of ${maxSizeMb} MB.`
        );
        continue;
      }
      batchKeys.add(key);
      validFiles.push(file);
    }

    if (errors.length > 0) {
      setLocalErrors(errors);
    }
    if (validFiles.length > 0) {
      onSelectFiles(validFiles);
    }
  };

  return (
    <div className="space-y-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          handleCandidates(e.dataTransfer.files);
        }}
        className={cn(
          'flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-5 py-8 text-center transition-colors',
          dragging
            ? 'border-blue-500 bg-blue-50/70'
            : allUploaded
              ? 'border-emerald-300 bg-emerald-50/30'
              : 'border-slate-300 bg-slate-50/60 hover:border-slate-400'
        )}
      >
        <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-full border border-slate-200 bg-white text-blue-700">
          <UploadCloud className="h-5 w-5" aria-hidden="true" />
        </div>
        <h3 className="text-sm font-semibold text-navy-900">{title}</h3>
        <p className="mt-1 max-w-sm text-xs text-slate-600">{description}</p>
        <p className="mt-2 text-[11px] font-medium text-slate-500">
          Accepted: {acceptedExtensions.join(', ')} · Max {maxSizeMb} MB per file
        </p>

        <input
          ref={inputRef}
          type="file"
          multiple
          accept={acceptAttr}
          className="hidden"
          onChange={(e) => {
            handleCandidates(e.target.files);
            e.target.value = '';
          }}
          aria-label={title}
        />

        <Button
          variant="outline"
          size="sm"
          className="mt-3"
          onClick={() => inputRef.current?.click()}
          disabled={anyUploading}
        >
          {files.length > 0 ? 'Add More Files' : 'Browse Files'}
        </Button>
      </div>

      {localErrors.length > 0 && (
        <div
          role="alert"
          className="space-y-1 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
        >
          {localErrors.map((errMsg) => (
            <div key={errMsg} className="flex items-start gap-2">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{errMsg}</span>
            </div>
          ))}
        </div>
      )}

      {files.length > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between px-0.5 text-xs text-slate-600">
            <span className="font-medium">
              {files.length} {files.length === 1 ? 'file' : 'files'} selected
            </span>
          </div>

          {files.map((state, index) => (
            <div
              key={`${state.file.name}-${state.file.size}-${index}`}
              className="rounded-lg border border-slate-200 bg-white p-3.5"
            >
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex min-w-0 items-start gap-3">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-slate-50 text-navy-800">
                    <Icon className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-navy-900">
                      {state.file.name}
                    </p>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {formatBytes(state.file.size)} ·{' '}
                      {state.uploadResponse?.extension || state.file.type || 'file'}
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {state.status === 'uploading' && (
                    <Badge variant="info">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Uploading {state.progress}%
                    </Badge>
                  )}
                  {state.status === 'uploaded' && (
                    <Badge variant="success">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Validated &amp; Uploaded
                    </Badge>
                  )}
                  {state.status === 'error' && (
                    <>
                      <Badge variant="danger">
                        <AlertCircle className="h-3.5 w-3.5" />
                        Failed
                      </Badge>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => onRetry(index)}
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                        Retry
                      </Button>
                    </>
                  )}
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => onRemove(index)}
                    aria-label={`Remove ${state.file.name}`}
                  >
                    <Trash2 className="h-4 w-4 text-slate-500" />
                  </Button>
                </div>
              </div>

              {state.status === 'uploading' && (
                <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full bg-blue-600 transition-all"
                    style={{ width: `${state.progress}%` }}
                  />
                </div>
              )}

              {state.uploadResponse && state.uploadResponse.warnings.length > 0 && (
                <ul className="mt-2.5 list-disc space-y-0.5 rounded-md border border-amber-200 bg-amber-50 px-5 py-2 text-xs text-amber-800">
                  {state.uploadResponse.warnings.map((w) => (
                    <li key={w}>{w}</li>
                  ))}
                </ul>
              )}

              {state.errorMessage && (
                <p className="mt-2.5 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                  {state.errorMessage}
                </p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
