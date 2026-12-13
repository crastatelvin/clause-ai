import { ApiError } from '../../lib/api';
import { analysesApi } from '../../lib/api';
import type { ExportFormat } from './types';

const EXTENSION: Record<ExportFormat, string> = {
  pdf: 'pdf',
  docx: 'docx',
  md: 'md',
  json: 'json',
};

function filenameFrom(response: Response, format: ExportFormat): string {
  const disposition = response.headers.get('content-disposition') ?? '';
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
  if (match && match[1]) return decodeURIComponent(match[1]);
  return `clauseai-report.${EXTENSION[format]}`;
}

/**
 * Download a rendered report.
 *
 * Uses `fetch` rather than a plain link so the page can show a success or
 * failure toast — a broken export should say so instead of opening a tab with
 * an error envelope.
 */
export async function downloadReport(
  analysisId: string,
  format: ExportFormat,
): Promise<void> {
  const response = await fetch(analysesApi.exportUrl(analysisId, format), {
    credentials: 'same-origin',
    headers: { Accept: '*/*' },
  });

  if (!response.ok) {
    let code = 'HTTP_ERROR';
    let message = `Export failed with status ${response.status}.`;
    try {
      const payload = (await response.json()) as {
        error?: { code?: unknown; message?: unknown };
      };
      if (typeof payload.error?.code === 'string') code = payload.error.code;
      if (typeof payload.error?.message === 'string') message = payload.error.message;
    } catch {
      // Keep the status-based message.
    }
    throw new ApiError(response.status, code, message);
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filenameFrom(response, format);
  anchor.rel = 'noopener';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // Revoke on the next frame so the browser has started the download.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}
