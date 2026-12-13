import { useId, useRef, type KeyboardEvent, type ReactNode } from 'react';

export interface TabItem {
  id: string;
  label: ReactNode;
  /** Optional count or short marker shown after the label. */
  badge?: ReactNode;
  disabled?: boolean;
}

export interface TabsProps {
  items: TabItem[];
  /** The active tab id. Use the URL as the source of truth where possible. */
  value: string;
  onChange: (id: string) => void;
  /** The panel rendered below the tab list for the active tab. */
  children?: ReactNode;
  label: string;
  className?: string;
}

const cx = (...parts: Array<string | false | undefined>): string =>
  parts.filter(Boolean).join(' ');

/**
 * An accessible tab list following the WAI-ARIA tabs pattern: roving focus,
 * arrow/Home/End keys, and `aria-controls` wired to a single active panel.
 */
export function Tabs({ items, value, onChange, children, label, className }: TabsProps) {
  const baseId = useId();
  const listRef = useRef<HTMLDivElement>(null);

  const enabled = items.filter((item) => !item.disabled);

  const focusTab = (id: string): void => {
    const list = listRef.current;
    if (!list) return;
    // Match on the dataset instead of a CSS selector: tab ids come from the
    // caller and need no escaping, and `CSS.escape` is absent in jsdom.
    const button = Array.from(
      list.querySelectorAll<HTMLButtonElement>('[data-tab-id]'),
    ).find((candidate) => candidate.dataset.tabId === id);
    button?.focus();
  };

  const move = (direction: 1 | -1): void => {
    if (enabled.length === 0) return;
    const index = enabled.findIndex((item) => item.id === value);
    const next = enabled[(index + direction + enabled.length) % enabled.length];
    if (!next) return;
    onChange(next.id);
    focusTab(next.id);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>): void => {
    switch (event.key) {
      case 'ArrowRight':
        event.preventDefault();
        move(1);
        break;
      case 'ArrowLeft':
        event.preventDefault();
        move(-1);
        break;
      case 'Home': {
        event.preventDefault();
        const first = enabled[0];
        if (first) {
          onChange(first.id);
          focusTab(first.id);
        }
        break;
      }
      case 'End': {
        event.preventDefault();
        const last = enabled[enabled.length - 1];
        if (last) {
          onChange(last.id);
          focusTab(last.id);
        }
        break;
      }
      default:
        break;
    }
  };

  return (
    <div className={cx('ui-tabs', className)}>
      <div
        ref={listRef}
        className="ui-tabs__list"
        role="tablist"
        aria-label={label}
        onKeyDown={onKeyDown}
      >
        {items.map((item) => {
          const selected = item.id === value;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              id={`${baseId}-tab-${item.id}`}
              data-tab-id={item.id}
              aria-selected={selected}
              aria-controls={`${baseId}-panel-${item.id}`}
              tabIndex={selected ? 0 : -1}
              className="ui-tabs__tab"
              disabled={item.disabled}
              onClick={() => onChange(item.id)}
            >
              {item.label}
              {item.badge !== undefined ? (
                <span className="ui-badge ui-badge--neutral" style={{ marginLeft: '0.4rem' }}>
                  {item.badge}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
      <div
        className="ui-tabs__panel"
        role="tabpanel"
        id={`${baseId}-panel-${value}`}
        aria-labelledby={`${baseId}-tab-${value}`}
        tabIndex={0}
      >
        {children}
      </div>
    </div>
  );
}
