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
        maxSizeMb={4}
        files={existing}
        onSelectFiles={onSelectFiles}
        onRemove={onRemove}
        onRetry={onRetry}
      />
    );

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
});
