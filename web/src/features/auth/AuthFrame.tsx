import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from '../../components/ui/Icon';

interface AuthFrameProps {
  eyebrow: string;
  title: string;
  lede: string;
  children: ReactNode;
  footer?: ReactNode;
}

const ASSURANCES = [
  {
    icon: 'shield' as const,
    title: 'Private by architecture',
    body: 'Documents, embeddings, and reports stay inside this workspace.',
  },
  {
    icon: 'spark' as const,
    title: 'Reasoned, not guessed',
    body: 'Rule findings and local model narrative arrive with exact citations.',
  },
  {
    icon: 'lock' as const,
    title: 'No cloud dependency',
    body: 'No hosted model, no telemetry, no external font or script requests.',
  },
];

/** Two-column auth shell: the form on the left, the local-first stage right. */
export function AuthFrame({ eyebrow, title, lede, children, footer }: AuthFrameProps) {
  return (
    <main className="auth-page">
      <div className="auth-panel">
        <section className="auth-card" aria-labelledby="auth-title">
          <div className="auth-card__heading">
            <p className="eyebrow">{eyebrow}</p>
            <h1 id="auth-title" className="serif auth-title">
              {title}
            </h1>
            <p className="auth-lede">{lede}</p>
          </div>
          {children}
          {footer ? <div className="auth-alt">{footer}</div> : null}
        </section>
      </div>
      <aside className="auth-brand" aria-label="About this install">
        <div className="auth-brand__glow" aria-hidden="true" />
        <div className="auth-brand__top">
          <span className="auth-brand__badge">
            <Icon name="shield" size={13} />
            Local-first workspace
          </span>
          <p className="auth-brand__mark serif">
            Clause<span>AI</span>
          </p>
          <p className="auth-brand__note">
            Contract review runs on this machine. Documents, analysis, and chat stay
            here; nothing is sent to a hosted model.
          </p>
        </div>

        <ul className="auth-brand__features">
          {ASSURANCES.map((item) => (
            <li key={item.title}>
              <span className="auth-brand__feature-icon" aria-hidden="true">
                <Icon name={item.icon} size={16} />
              </span>
              <span>
                <strong>{item.title}</strong>
                <span>{item.body}</span>
              </span>
            </li>
          ))}
        </ul>

        <div className="auth-brand__foot">
          <span className="mono">Chambers edition · v2.0</span>
          <Link to="/about">Read more</Link>
        </div>
      </aside>
    </main>
  );
}
