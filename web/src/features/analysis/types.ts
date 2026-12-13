/** Export formats the API can render from a stored report. */
export type ExportFormat = 'json' | 'md' | 'pdf' | 'docx';

export const EXPORT_FORMATS: Array<{ format: ExportFormat; label: string }> = [
  { format: 'pdf', label: 'PDF' },
  { format: 'docx', label: 'DOCX' },
  { format: 'md', label: 'Markdown' },
  { format: 'json', label: 'JSON' },
];
