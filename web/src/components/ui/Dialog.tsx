import { useEffect, useId, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Icon } from './Icon';

export interface DialogProps {
  open: boolean;
  onClose: () => void;
  title: string;
  children?: ReactNode;
  footer?: ReactNode;
  /** Prevent closing on backdrop click for destructive confirmations. */
  dismissible?: boolean;
}

/**
 * A modal dialog built on the native `<dialog>` element so focus containment,
 * Escape handling, and the top layer come from the platform rather than a
 * hand-rolled trap.
 */
export function Dialog({
  open,
  onClose,
  title,
  children,
  footer,
  dismissible = true,
}: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    // jsdom and older engines do not implement the dialog top-layer methods;
    // fall back to the `open` attribute so the element still renders.
    if (open && !dialog.open) {
      if (typeof dialog.showModal === 'function') dialog.showModal();
      else dialog.setAttribute('open', '');
    } else if (!open && dialog.open) {
      if (typeof dialog.close === 'function') dialog.close();
      else dialog.removeAttribute('open');
    }
  }, [open]);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;

    const onCancel = (event: Event): void => {
      event.preventDefault();
      if (dismissible) onClose();
    };
    const onClick = (event: MouseEvent): void => {
      // A click on the backdrop targets the dialog element itself.
      if (dismissible && event.target === dialog) onClose();
    };

    dialog.addEventListener('cancel', onCancel);
    dialog.addEventListener('click', onClick);
    return () => {
      dialog.removeEventListener('cancel', onCancel);
      dialog.removeEventListener('click', onClick);
    };
  }, [dismissible, onClose]);

  if (typeof document === 'undefined') return null;

  return createPortal(
    <dialog ref={ref} className="ui-dialog" aria-labelledby={titleId}>
      <div className="ui-dialog__panel">
        <div className="ui-dialog__header">
          <div>
            <span className="eyebrow">ClauseAI</span>
            <h2 id={titleId} className="ui-dialog__title">
              {title}
            </h2>
          </div>
          {dismissible ? (
            <button
              type="button"
              className="ui-dialog__close"
              aria-label="Close dialog"
              onClick={onClose}
            >
              <Icon name="close" size={16} />
            </button>
          ) : null}
        </div>
        <div className="ui-dialog__body">{children}</div>
        {footer ? <div className="ui-dialog__footer">{footer}</div> : null}
      </div>
    </dialog>,
    document.body,
  );
}
