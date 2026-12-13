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
    <main style={{ maxWidth: 960, margin: '0 auto', padding: '2.5rem 1.5rem 5rem' }}>
      <p className="mono eyebrow">Design system</p>
      <h1 className="serif" style={{ fontSize: '2rem', margin: '0.5rem 0 2rem' }}>
        UI primitives
      </h1>

      <section aria-labelledby="buttons-heading" style={{ marginBottom: '2.5rem' }}>
        <h2 id="buttons-heading" className="serif" style={{ marginBottom: '1rem' }}>
          Buttons
        </h2>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem' }}>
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

      <section aria-labelledby="badges-heading" style={{ marginBottom: '2.5rem' }}>
        <h2 id="badges-heading" className="serif" style={{ marginBottom: '1rem' }}>
          Badges
        </h2>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
          <Badge>Neutral</Badge>
          <Badge tone="info">Info</Badge>
          {SEVERITIES.map((severity) => (
            <SeverityBadge key={severity} severity={severity} />
          ))}
        </div>
      </section>

      <section aria-labelledby="cards-heading" style={{ marginBottom: '2.5rem' }}>
        <h2 id="cards-heading" className="serif" style={{ marginBottom: '1rem' }}>
          Cards
        </h2>
        <Card>
          <CardHeader
            title="Analysis summary"
            subtitle="A card groups related information."
            actions={<Button size="sm">Action</Button>}
          />
          <CardBody>
            Cards use the cream surface, a faint border, and a small shadow.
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

      <section aria-labelledby="tabs-heading" style={{ marginBottom: '2.5rem' }}>
        <h2 id="tabs-heading" className="serif" style={{ marginBottom: '1rem' }}>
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
          <p style={{ color: 'var(--ink-muted)' }}>Active tab: {tab}</p>
        </Tabs>
      </section>

      <section aria-labelledby="feedback-heading" style={{ marginBottom: '2.5rem' }}>
        <h2 id="feedback-heading" className="serif" style={{ marginBottom: '1rem' }}>
          Feedback
        </h2>
        <div style={{ display: 'grid', gap: '1rem' }}>
          <ProgressBar value={62} label="Analysis progress" />
          <div style={{ display: 'grid', gap: '0.5rem' }}>
            <Skeleton />
            <Skeleton variant="text" width="80%" />
            <Skeleton variant="text" width="55%" />
          </div>
          <EmptyState
            title="No analyses yet"
            body="Upload a contract to see a risk report here."
            action={<Button variant="primary">Upload a contract</Button>}
          />
        </div>
      </section>

      <section aria-labelledby="dialog-heading" style={{ marginBottom: '2.5rem' }}>
        <h2 id="dialog-heading" className="serif" style={{ marginBottom: '1rem' }}>
          Dialog and toast
        </h2>
        <Button onClick={() => setDialogOpen(true)}>Open dialog</Button>
        <div className="toast-viewport" style={{ position: 'static', marginTop: '1rem' }}>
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
          This removes the analysis and its report. The uploaded document stays in
          the library.
        </Dialog>
      </section>
    </main>
  );
}
