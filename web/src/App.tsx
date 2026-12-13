import { useTheme } from './app/ThemeProvider';

/**
 * The shell is intentionally minimal at this milestone: it proves the Vite +
 * React + TypeScript toolchain, the theme provider, and the bundled fonts all
 * work. Real routes arrive in M4-03.
 */
export default function App() {
  const { theme, toggleTheme } = useTheme();

  return (
    <main
      style={{
        minHeight: '100vh',
        display: 'grid',
        placeItems: 'center',
        padding: '2rem',
      }}
    >
      <section className="card" style={{ maxWidth: 520, width: '100%' }}>
        <p
          className="mono"
          style={{ fontSize: '0.7rem', letterSpacing: '0.12em', textTransform: 'uppercase' }}
        >
          ClauseAI · local-first
        </p>
        <h1 className="serif" style={{ fontSize: '2rem', marginTop: '0.5rem' }}>
          Contract risk, on your machine.
        </h1>
        <p style={{ marginTop: '0.75rem', color: 'var(--ink-muted)', lineHeight: 1.6 }}>
          The frontend scaffold is running. Documents, analyses, and chat arrive in the
          next milestones.
        </p>
        <button
          type="button"
          onClick={toggleTheme}
          style={{
            marginTop: '1.5rem',
            padding: '0.5rem 1rem',
            borderRadius: 6,
            border: '1px solid var(--border-strong)',
            background: 'var(--bg-elevated)',
            color: 'var(--ink)',
          }}
        >
          {theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
        </button>
      </section>
    </main>
  );
}
