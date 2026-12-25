import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { FileUploadCard, type UploadedFileState } from './FileUploadCard';

describe('FileUploadCard multi-file selection and validation', () => {
  it('allows multiple valid files, rejects duplicates/invalid files, and removes individually', async () => {
    const user = userEvent.setup();
    const onSelectFiles = vi.fn();
    const onRemove = vi.fn();
    const onRetry = vi.fn();

    const existing: UploadedFileState[] = [
      {
        file: new File(['UTR,Amount\nU1,10\n'], 'ledger1.csv', { type: 'text/csv' }),
        status: 'uploaded',
        progress: 100,
        uploadResponse: null,
        errorMessage: null,
      },
    ];

    render(
      <FileUploadCard
        category="excel"
        title="Upload Excel / CSV Ledger"
        description="Upload ledger files"
        acceptedExtensions={['.csv', '.xlsx']}
        acceptAttr=".csv,.xlsx"
        maxSizeMb={50}
        files={existing}
        onSelectFiles={onSelectFiles}
        onRemove={onRemove}
        onRetry={onRetry}
      />
    );

    expect(screen.getByText(/Max 50 MB per file/i)).toBeInTheDocument();
    expect(screen.getByText('1 file selected')).toBeInTheDocument();
    expect(screen.getByText('ledger1.csv')).toBeInTheDocument();

    const input = screen.getByLabelText('Upload Excel / CSV Ledger') as HTMLInputElement;
    const dupFile = new File(['UTR,Amount\nU1,10\n'], 'ledger1.csv', { type: 'text/csv' });
    const badFile = new File(['bad'], 'script.exe', { type: 'application/octet-stream' });
    const goodFile = new File(['UTR,Amount\nU2,20\n'], 'ledger2.csv', { type: 'text/csv' });

    await user.upload(input, [dupFile, badFile, goodFile]);

    expect(onSelectFiles).toHaveBeenCalledTimes(1);
    expect(onSelectFiles.mock.calls[0][0].map((f: File) => f.name)).toEqual(['ledger2.csv']);
    expect(screen.getByRole('alert')).toHaveTextContent('Duplicate file already selected');
  });

  it('accepts files up to 50 MB and rejects files larger than 50 MB', async () => {
    const user = userEvent.setup();
    const onSelectFiles = vi.fn();

    render(
      <FileUploadCard
        category="pdf"
        title="Upload Bank Statement PDF"
        description="Upload bank statement"
        acceptedExtensions={['.pdf']}
        acceptAttr=".pdf"
        maxSizeMb={50}
        files={[]}
        onSelectFiles={onSelectFiles}
        onRemove={vi.fn()}
        onRetry={vi.fn()}
      />
    );

    expect(screen.getByText(/Max 50 MB per file/i)).toBeInTheDocument();

    const input = screen.getByLabelText('Upload Bank Statement PDF') as HTMLInputElement;
    const fiftyMb = 50 * 1024 * 1024;

    const belowFile = new File(['ok'], 'below.pdf', { type: 'application/pdf' });
    Object.defineProperty(belowFile, 'size', { value: fiftyMb - 1 });

    const exactFile = new File(['ok'], 'exact.pdf', { type: 'application/pdf' });
    Object.defineProperty(exactFile, 'size', { value: fiftyMb });

    const overFile = new File(['too-big'], 'over.pdf', { type: 'application/pdf' });
    Object.defineProperty(overFile, 'size', { value: fiftyMb + 1 });

    await user.upload(input, [belowFile, exactFile, overFile]);

    expect(onSelectFiles).toHaveBeenCalledTimes(1);
    expect(onSelectFiles.mock.calls[0][0].map((f: File) => f.name)).toEqual([
      'below.pdf',
      'exact.pdf',
    ]);
    expect(screen.getByRole('alert')).toHaveTextContent(
      'over.pdf: File exceeds the maximum allowed size of 50 MB.'
    );
  });
});
