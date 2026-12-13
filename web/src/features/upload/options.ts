/** Options offered by the upload form. Keep in step with the engine rule packs. */

export const SUPPORTED_EXTENSIONS = ['.pdf', '.docx', '.txt', '.md'];
export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;

export interface Choice<T extends string> {
  value: T;
  label: string;
  hint: string;
}

export const DEPTH_OPTIONS: Array<Choice<'fast' | 'balanced' | 'deep'>> = [
  { value: 'fast', label: 'Fast', hint: 'Rules only, no model pass' },
  { value: 'balanced', label: 'Balanced', hint: 'Rules plus a single model pass' },
  { value: 'deep', label: 'Deep', hint: 'Section-by-section; slower, most thorough' },
];

export const JURISDICTION_OPTIONS: Array<Choice<string>> = [
  { value: 'generic', label: 'Generic', hint: 'Jurisdiction-neutral rule pack' },
  { value: 'us-generic', label: 'United States (general)', hint: 'US federal overlay' },
  { value: 'us-ca', label: 'California', hint: 'California overlay' },
  { value: 'us-ny', label: 'New York', hint: 'New York overlay' },
  { value: 'uk', label: 'United Kingdom', hint: 'England & Wales overlay' },
  { value: 'eu', label: 'European Union', hint: 'GDPR and EU overlay' },
  { value: 'ca', label: 'Canada', hint: 'Canadian overlay' },
  { value: 'au', label: 'Australia', hint: 'Australian overlay' },
  { value: 'india', label: 'India', hint: 'Indian overlay' },
];


export const LANGUAGE_OPTIONS: Array<Choice<string>> = [
  { value: 'en', label: 'English', hint: 'Contracts authored in English' },
];

export function fileExtension(name: string): string {
  const dot = name.lastIndexOf('.');
  return dot === -1 ? '' : name.slice(dot).toLowerCase();
}

export interface FileValidation {
  ok: boolean;
  message?: string;
}

/** Client-side gate mirrors the server limits so a bad file fails instantly. */
export function validateFile(file: File): FileValidation {
  const extension = fileExtension(file.name);
  if (!SUPPORTED_EXTENSIONS.includes(extension)) {
    return {
      ok: false,
      message: `Unsupported file type. Use one of ${SUPPORTED_EXTENSIONS.join(', ')}.`,
    };
  }
  if (file.size === 0) {
    return { ok: false, message: 'That file is empty.' };
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return {
      ok: false,
      message: `That file is larger than ${MAX_UPLOAD_BYTES / (1024 * 1024)} MB.`,
    };
  }
  return { ok: true };
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
