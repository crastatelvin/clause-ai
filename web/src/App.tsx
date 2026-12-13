import { AppRouter } from './app/AppProviders';

/**
 * The application root. Providers and routing live in `app/` so this file stays
 * a thin mount point for tests and the dev server alike.
 */
export default function App() {
  return <AppRouter />;
}
