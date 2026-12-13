import { useRef, useState, type DragEvent, type KeyboardEvent } from 'react';
import { formatBytes } from './options';

export interface FileDropProps {
  file: File | null;
  onFile: (file: File | null) => void;
  invalidMessage?: string;
  disabled?: boolean;
}

const ACCEPT = '.pdf,.docx,.txt,.md';

/**
 * A drop zone that is also a normal file input.
 *
 * The visible element is a button so keyboard users get the native picker; the
 * hidden input keeps the platform file dialog and validation semantics.
 */
export function FileDrop({ file, onFile, invalidMessage, disabled = false }: FileDropProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const openPicker = (): void => {
    if (!disabled) inputRef.current?.click();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>): void => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      openPicker();
    }
  };

  const onDrop = (event: DragEvent<HTMLDivElement>): void => {
    event.preventDefault();
    setDragging(false);
    if (disabled) return;
    const dropped = event.dataTransfer.files.item(0);
    if (dropped) onFile(dropped);
  };

  return (
    <div>
      <div
        className={`file-drop${dragging ? ' is-dragging' : ''}${
          invalidMessage ? ' is-invalid' : ''
        }`}
        role="button"
        tabIndex={disabled ? -1 : 0}
        aria-label="Choose a contract to analyze"
        aria-disabled={disabled}
        onClick={openPicker}
        onKeyDown={onKeyDown}
        onDragOver={(event) => {
          event.preventDefault();
          if (!disabled) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <input
          ref={inputRef}
          className="ui-visually-hidden"
          type="file"
          accept={ACCEPT}
          aria-label="Contract file"
          disabled={disabled}
          onChange={(event) => {
            const selected = event.target.files?.item(0) ?? null;
            onFile(selected);
          }}
        />
        {file ? (
          <div className="file-drop__selected">
            <span className="file-drop__name">{file.name}</span>
            <span className="file-drop__meta mono">{formatBytes(file.size)}</span>
            <button
              type="button"
              className="ui-btn ui-btn--ghost ui-btn--sm"
              onClick={(event) => {
                event.stopPropagation();
                onFile(null);
                if (inputRef.current) inputRef.current.value = '';
              }}
            >
              Remove
            </button>
          </div>
        ) : (
          <div className="file-drop__prompt">
            <span className="file-drop__icon" aria-hidden="true">
              ⇪
            </span>
            <span>
              Drop a contract here, or <u>browse</u>
            </span>
            <span className="file-drop__meta mono">PDF · DOCX · TXT · MD — up to 25 MB</span>
          </div>
        )}
      </div>
      {invalidMessage ? (
        <p className="field-error" role="alert">
          {invalidMessage}
        </p>
      ) : null}
    </div>
  );
}
