import { useState } from 'react';
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardFooter,
  CardHeader,
  Dialog,
  EmptyState,
  ProgressBar,
  SeverityBadge,
  Skeleton,
  Tabs,
  ToastItem,
} from '../components/ui';
import type { Severity } from '../lib/types';

const SEVERITIES: Severity[] = ['critical', 'high', 'medium', 'low'];

/**
 * Internal catalogue of every primitive at `/dev/ui`.
 *
 * It exists so the design system can be reviewed in one place and so an
 * accessibility sweep has a single page to scan. It is not linked from the
 * product navigation.
 */
export default function DevUiPage() {
  const [tab, setTab] = useState('overview');
  const [dialogOpen, setDialogOpen] = useState(false);

  return (
    <main className="devui">
      <header className="devui__header">
        <p className="eyebrow">Design system</p>
        <h1 className="serif devui__title">UI primitives</h1>
        <p className="page-header__subtitle">
          Chambers tokens, components, motion states, and accessibility patterns in one
          catalogue.
        </p>
      </header>

      <section aria-labelledby="buttons-heading" className="devui__section">
        <h2 id="buttons-heading" className="serif devui__section-title">
          Buttons
        </h2>
        <div className="devui__row">
          <Button variant="primary">Primary</Button>
          <Button variant="secondary">Secondary</Button>
          <Button variant="ghost">Ghost</Button>
          <Button variant="danger">Danger</Button>
          <Button variant="primary" loading>
            Loading
          </Button>
          <Button variant="secondary" disabled>
            Disabled
          </Button>
          <Button variant="secondary" size="sm">
            Small
          </Button>
          <Button variant="secondary" size="lg">
            Large
          </Button>
        </div>
      </section>

      <section aria-labelledby="badges-heading" className="devui__section">
        <h2 id="badges-heading" className="serif devui__section-title">
          Badges
        </h2>
        <div className="devui__row">
          <Badge>Neutral</Badge>
          <Badge tone="info">Info</Badge>
          {SEVERITIES.map((severity) => (
            <SeverityBadge key={severity} severity={severity} />
          ))}
        </div>
      </section>

      <section aria-labelledby="cards-heading" className="devui__section">
        <h2 id="cards-heading" className="serif devui__section-title">
          Cards
        </h2>
        <Card>
          <CardHeader
            title="Analysis summary"
            subtitle="A card groups related information with layered surfaces."
            actions={<Button size="sm">Action</Button>}
          />
          <CardBody>
            Cards use the paper surface, a hairline border, subtle top highlight, and
            restrained elevation.
          </CardBody>
          <CardFooter>
            <Button variant="ghost" size="sm">
              Cancel
            </Button>
            <Button variant="primary" size="sm">
              Continue
            </Button>
          </CardFooter>
        </Card>
      </section>

      <section aria-labelledby="tabs-heading" className="devui__section">
        <h2 id="tabs-heading" className="serif devui__section-title">
          Tabs
        </h2>
        <Tabs
          label="Report sections"
          value={tab}
          onChange={setTab}
          items={[
            { id: 'overview', label: 'Overview' },
            { id: 'findings', label: 'Findings', badge: 4 },
            { id: 'document', label: 'Document' },
            { id: 'chat', label: 'Chat', disabled: true },
          ]}
        >
          <p className="field__hint">Active tab: {tab}</p>
        </Tabs>
      </section>

      <section aria-labelledby="feedback-heading" className="devui__section">
        <h2 id="feedback-heading" className="serif devui__section-title">
          Feedback
        </h2>
        <div className="devui__stack">
          <ProgressBar value={62} label="Analysis progress" />
          <Skeleton />
          <Skeleton variant="text" width="80%" />
          <Skeleton variant="text" width="55%" />
          <EmptyState
            title="No analyses yet"
            body="Upload a contract to see a risk report here."
            action={<Button variant="primary">Upload a contract</Button>}
          />
        </div>
      </section>

      <section aria-labelledby="dialog-heading" className="devui__section">
        <h2 id="dialog-heading" className="serif devui__section-title">
          Dialog and toast
        </h2>
        <div className="devui__row">
          <Button onClick={() => setDialogOpen(true)}>Open dialog</Button>
        </div>
        <div className="toast-viewport devui__toast-preview">
          <ToastItem tone="success" onDismiss={() => undefined}>
            Analysis complete.
          </ToastItem>
        </div>
        <Dialog
          open={dialogOpen}
          onClose={() => setDialogOpen(false)}
          title="Delete analysis?"
          footer={
            <>
              <Button onClick={() => setDialogOpen(false)}>Cancel</Button>
              <Button variant="danger" onClick={() => setDialogOpen(false)}>
                Delete
              </Button>
            </>
          }
        >
          This removes the analysis and its report. The uploaded document stays in the
          library.
        </Dialog>
      </section>
    </main>
  );
}
