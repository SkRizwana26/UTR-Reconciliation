import {
  ExternalLink,
  ShieldCheck,
  Terminal,
  FileSpreadsheet,
  ScanText,
} from 'lucide-react';
import { PageHeader } from '@/components/common/PageHeader';
import { Card, CardBody, CardHeader } from '@/components/ui/Card';
import { API_DOCS_URL } from '@/services/apiClient';

export function HelpPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Help & Documentation"
        description="Operational guidance, supported file specifications, security controls, and external setup instructions."
        actions={
          <a
            href={API_DOCS_URL}
            target="_blank"
            rel="noreferrer"
            className="inline-flex h-9 items-center gap-2 rounded-md border border-slate-300 bg-white px-4 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            OpenAPI Docs
            <ExternalLink className="h-4 w-4" />
          </a>
        }
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex items-center gap-2">
            <FileSpreadsheet className="h-4 w-4 text-blue-700" />
            <h2 className="text-sm font-semibold text-navy-900">
              Supported File Formats
            </h2>
          </CardHeader>
          <CardBody className="space-y-2.5 text-sm text-slate-700">
            <p>
              <strong>Internal Ledger / Payout Sheet:</strong> Excel workbooks (
              <code>.xlsx</code>, <code>.xls</code>) and comma-separated files (
              <code>.csv</code>).
            </p>
            <p>
              <strong>Bank Statements / Settlement Reports:</strong> Digital PDFs
              (text-selectable tables) and scanned PDFs (image-based pages requiring
              Tesseract OCR).
            </p>
            <p className="text-xs text-slate-500">
              Default upload limit is 25 MB per file, configurable via{' '}
              <code>MAX_UPLOAD_SIZE_MB</code>.
            </p>
          </CardBody>
        </Card>

        <Card>
          <CardHeader className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-emerald-700" />
            <h2 className="text-sm font-semibold text-navy-900">
              Security &amp; Data Handling
            </h2>
          </CardHeader>
          <CardBody>
            <ul className="list-disc space-y-1.5 pl-5 text-sm text-slate-700">
              <li>Allowlisted extensions and MIME type validation on every upload.</li>
              <li>Magic-byte file signature checks block disguised binaries.</li>
              <li>Filename sanitization and strict path traversal protection.</li>
              <li>Randomized UUID4 file identifiers (never client filenames).</li>
              <li>No permanent storage of sensitive financial files by default.</li>
              <li>All configuration and limits loaded from environment variables.</li>
            </ul>
          </CardBody>
        </Card>

        <Card>
          <CardHeader className="flex items-center gap-2">
            <ScanText className="h-4 w-4 text-amber-700" />
            <h2 className="text-sm font-semibold text-navy-900">
              External Prerequisite: Tesseract OCR
            </h2>
          </CardHeader>
          <CardBody className="space-y-2.5 text-sm text-slate-700">
            <p>
              Python&apos;s <code>pytesseract</code> package is a wrapper around the
              native Tesseract OCR binary. Install Tesseract separately to support
              scanned PDF bank statements in Phase 2:
            </p>
            <pre className="overflow-x-auto rounded-md border border-slate-200 bg-slate-900 p-3 text-xs text-slate-100">
{`# Windows (via winget)
winget install UB-Mannheim.TesseractOCR

# macOS (Homebrew)
brew install tesseract

# Ubuntu / Debian
sudo apt-get install tesseract-ocr`}
            </pre>
            <p className="text-xs text-slate-500">
              If Tesseract is installed outside your system PATH, set{' '}
              <code>TESSERACT_CMD</code> in <code>.env</code>.
            </p>
          </CardBody>
        </Card>

        <Card>
          <CardHeader className="flex items-center gap-2">
            <Terminal className="h-4 w-4 text-navy-800" />
            <h2 className="text-sm font-semibold text-navy-900">
              Local Startup Commands
            </h2>
          </CardHeader>
          <CardBody className="space-y-2.5 text-sm text-slate-700">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Backend (FastAPI)
            </p>
            <pre className="overflow-x-auto rounded-md border border-slate-200 bg-slate-900 p-3 text-xs text-slate-100">
{`cd backend
python -m venv .venv
.venv\\Scripts\\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000`}
            </pre>
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Frontend (Vite + React)
            </p>
            <pre className="overflow-x-auto rounded-md border border-slate-200 bg-slate-900 p-3 text-xs text-slate-100">
{`cd frontend
npm install
npm run dev`}
            </pre>
          </CardBody>
        </Card>
      </div>
    </div>
  );
}
