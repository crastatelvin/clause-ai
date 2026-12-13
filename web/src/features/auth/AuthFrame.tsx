import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';

interface AuthFrameProps {
  eyebrow: string;
  title: string;
  lede: string;
  children: ReactNode;
  footer?: ReactNode;
}

/** Two-column auth shell: the form on the left, the local-first promise right. */
export function AuthFrame({ eyebrow, title, lede, children, footer }: AuthFrameProps) {
  return (
    <main className="auth-page">
      <div className="auth-panel">
        <section className="auth-card" aria-labelledby="auth-title">
          <div>
            <p className="mono eyebrow">{eyebrow}</p>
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
        <p className="mono eyebrow">ClauseAI · local-first</p>
        <p className="auth-brand__mark serif">
          Clause<span>AI</span>
        </p>
        <p className="auth-brand__note">
          Contract review runs on this machine. Documents, analysis, and chat stay
          here; nothing is sent to a hosted model. <Link to="/about">Read more</Link>
        </p>
      </aside>
    </main>
  );
}
