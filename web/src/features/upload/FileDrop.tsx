import { useRef, useState, type DragEvent } from 'react';
import { Icon } from '../../components/ui/Icon';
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
        }${file ? ' has-file' : ''}`}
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
            <span className="file-drop__selected-icon" aria-hidden="true">
              <Icon name="file" size={22} />
            </span>
            <div className="file-drop__selected-copy">
              <span className="file-drop__name">{file.name}</span>
              <span className="file-drop__meta mono">
                {formatBytes(file.size)} · ready to analyze
              </span>
            </div>
            <span className="file-drop__ready">
              <Icon name="check" size={14} />
              Selected
            </span>
            <button
              type="button"
              className="ui-btn ui-btn--ghost ui-btn--sm"
              onClick={(event) => {
                event.stopPropagation();
                if (inputRef.current) inputRef.current.click();
              }}
            >
              Replace
            </button>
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
          <button
            type="button"
            className="file-drop__trigger"
            aria-label="Choose a contract to analyze"
            disabled={disabled}
            onClick={openPicker}
          >
            <span className="file-drop__prompt">
              <span className="file-drop__icon" aria-hidden="true">
                <Icon name="upload" size={24} />
              </span>
              <span className="file-drop__title">
                Drop a contract here, or <span className="file-drop__browse">browse files</span>
              </span>
              <span className="file-drop__meta mono">PDF · DOCX · TXT · MD — up to 25 MB</span>
              <span className="file-drop__assure">
                <Icon name="shield" size={13} />
                Parsed and analyzed locally
              </span>
            </span>
          </button>
        )}
      </div>
      {invalidMessage ? (
        <p className="field-error" role="alert">
          <Icon name="alert" size={14} />
          {invalidMessage}
        </p>
      ) : null}
    </div>
  );
}
