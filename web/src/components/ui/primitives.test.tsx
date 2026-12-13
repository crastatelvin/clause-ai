// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, useState, type ReactNode } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardHeader,
  Dialog,
  EmptyState,
  ErrorState,
  ProgressBar,
  SeverityBadge,
  Skeleton,
  Tabs,
} from './index';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function render(node: ReactNode) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(node);
  });
  return container;
}

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.restoreAllMocks();
});

describe('Button', () => {
  it('applies variant, size, block, and type defaults', () => {
    const el = render(
      <>
        <Button variant="primary" size="lg" block>
          Go
        </Button>
        <Button variant="danger">Delete</Button>
      </>,
    );
    const [primary, danger] = Array.from(el.querySelectorAll('button'));
    expect(primary?.className).toContain('ui-btn--primary');
    expect(primary?.className).toContain('ui-btn--lg');
    expect(primary?.className).toContain('ui-btn--block');
    expect(primary?.getAttribute('type')).toBe('button');
    expect(danger?.className).toContain('ui-btn--danger');
  });

  it('disables itself and exposes aria-busy while loading', () => {
    const el = render(
      <Button loading variant="primary">
        Working
      </Button>,
    );
    const button = el.querySelector('button');
    expect(button?.disabled).toBe(true);
    expect(button?.getAttribute('aria-busy')).toBe('true');
    expect(button?.querySelector('.ui-btn__spinner')).not.toBeNull();
  });

  it('forwards clicks when enabled', () => {
    const onClick = vi.fn();
    const el = render(<Button onClick={onClick}>Run</Button>);
    act(() => {
      el.querySelector('button')?.click();
    });
    expect(onClick).toHaveBeenCalledOnce();
  });
});

describe('Badge and SeverityBadge', () => {
  it('maps severity to a tone and always shows the word', () => {
    const el = render(
      <>
        <SeverityBadge severity="critical" />
        <SeverityBadge severity="low" />
        <Badge tone="info">Info</Badge>
      </>,
    );
    const badges = Array.from(el.querySelectorAll('.ui-badge'));
    expect(badges[0]?.className).toContain('ui-badge--critical');
    expect(badges[0]?.textContent).toBe('Critical');
    expect(badges[1]?.textContent).toBe('Low');
    expect(badges[2]?.className).toContain('ui-badge--info');
  });
});

describe('Card', () => {
  it('renders header, body, and subtitle', () => {
    const el = render(
      <Card>
        <CardHeader title="Title" subtitle="Subtitle" actions={<span>act</span>} />
        <CardBody>Body</CardBody>
      </Card>,
    );
    expect(el.querySelector('.ui-card__title')?.textContent).toBe('Title');
    expect(el.querySelector('.ui-card__subtitle')?.textContent).toBe('Subtitle');
    expect(el.querySelector('.ui-card__body')?.textContent).toBe('Body');
  });
});

function TabHost() {
  const [value, setValue] = useState('one');
  return (
    <Tabs
      label="Sections"
      value={value}
      onChange={setValue}
      items={[
        { id: 'one', label: 'One' },
        { id: 'two', label: 'Two' },
        { id: 'three', label: 'Three' },
      ]}
    >
      <p>Panel {value}</p>
    </Tabs>
  );
}

describe('Tabs', () => {
  it('selects the active tab and updates the panel', () => {
    const el = render(<TabHost />);
    const tabs = Array.from(el.querySelectorAll('[role="tab"]'));
    expect(tabs[0]?.getAttribute('aria-selected')).toBe('true');
    expect(el.querySelector('[role="tabpanel"]')?.textContent).toContain('Panel one');

    act(() => {
      (tabs[1] as HTMLElement).click();
    });
    expect(tabs[1]?.getAttribute('aria-selected')).toBe('true');
    expect(el.querySelector('[role="tabpanel"]')?.textContent).toContain('Panel two');
  });

  it('moves selection with arrow, Home, and End keys', () => {
    const el = render(<TabHost />);
    const list = el.querySelector('[role="tablist"]') as HTMLElement;

    act(() => {
      list.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
    });
    expect(el.querySelector('[role="tab"][aria-selected="true"]')?.textContent).toContain('Two');

    act(() => {
      list.dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }));
    });
    expect(el.querySelector('[role="tab"][aria-selected="true"]')?.textContent).toContain('Three');

    act(() => {
      list.dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true }));
    });
    expect(el.querySelector('[role="tab"][aria-selected="true"]')?.textContent).toContain('One');
  });
});

describe('Dialog', () => {
  it('renders into the body and closes on cancel', () => {
    const onClose = vi.fn();
    render(
      <Dialog open onClose={onClose} title="Confirm">
        Body
      </Dialog>,
    );
    const dialog = document.querySelector('dialog');
    expect(dialog).not.toBeNull();
    expect(dialog?.getAttribute('open')).not.toBeNull();
    expect(document.body.textContent).toContain('Confirm');

    act(() => {
      dialog?.dispatchEvent(new Event('cancel'));
    });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('hides the close control when not dismissible', () => {
    render(
      <Dialog open onClose={() => undefined} title="Locked" dismissible={false}>
        Body
      </Dialog>,
    );
    const dialog = document.querySelector('dialog');
    expect(dialog?.querySelector('[aria-label="Close dialog"]')).toBeNull();
  });
});

describe('feedback primitives', () => {
  it('Skeleton is decorative', () => {
    const el = render(<Skeleton width="50%" variant="text" />);
    const node = el.querySelector('.ui-skeleton');
    expect(node?.getAttribute('aria-hidden')).toBe('true');
  });

  it('EmptyState and ErrorState expose status and retry', () => {
    const onRetry = vi.fn();
    const el = render(
      <>
        <EmptyState title="Nothing here" body="Empty" />
        <ErrorState title="Failed" body="Broken" onRetry={onRetry} />
      </>,
    );
    expect(el.textContent).toContain('Nothing here');
    const retry = Array.from(el.querySelectorAll('button')).find(
      (button) => button.textContent === 'Retry',
    );
    act(() => {
      retry?.click();
    });
    expect(onRetry).toHaveBeenCalledOnce();
    expect(el.querySelector('.ui-empty--error')).not.toBeNull();
  });

  it('ProgressBar clamps and reports values', () => {
    const el = render(
      <>
        <ProgressBar value={150} max={100} label="Over" />
        <ProgressBar value={-10} max={100} label="Under" />
      </>,
    );
    const bars = Array.from(el.querySelectorAll('[role="progressbar"]'));
    expect(bars[0]?.getAttribute('aria-valuenow')).toBe('100');
    expect(bars[1]?.getAttribute('aria-valuenow')).toBe('0');
  });
});
