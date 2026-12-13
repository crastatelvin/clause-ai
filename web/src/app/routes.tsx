import { Link, Outlet, useRouteError } from 'react-router-dom';
import DevUiPage from '../pages/DevUiPage';

/**
 * Route table.
 *
 * The pages are placeholders at this milestone: routing, providers, and the
 * not-found path are what M4-03 establishes. Each upcoming page item replaces
 * one element below with the real page component.
 */
function Shell() {
  return <Outlet />;
}

function Placeholder({ title, body }: { title: string; body: string }) {
  return (
    <section className="placeholder-page">
      <p className="mono eyebrow">ClauseAI · local-first</p>
      <h1 className="serif">{title}</h1>
      <p className="placeholder-body">{body}</p>
      <Link className="btn btn-primary" to="/library">
        Back to library
      </Link>
    </section>
  );
}

function NotFound() {
  const error = useRouteError();
  const message = error instanceof Error ? error.message : null;
  return (
    <section className="placeholder-page">
      <p className="mono eyebrow">404</p>
      <h1 className="serif">Page not found</h1>
      <p className="placeholder-body">
        That route does not exist in this build.
        {message ? <span className="mono"> {message}</span> : null}
      </p>
      <Link className="btn btn-primary" to="/library">
        Back to library
      </Link>
    </section>
  );
}

const page = (title: string, body: string) => (
  <Placeholder title={title} body={body} />
);

export const routes = [
  {
    path: '/',
    element: <Shell />,
    errorElement: <NotFound />,
    children: [
      { index: true, element: page('Library', 'Your analyses will live here.') },
      {
        path: 'first-run',
        element: page('First run', 'Create the first administrator for this install.'),
      },
      { path: 'login', element: page('Sign in', 'Authenticate to this local install.') },
      {
        path: 'register',
        element: page('Register', 'Join this install with an invite code.'),
      },
      {
        path: 'forgot-password',
        element: page('Forgot password', 'Begin account recovery.'),
      },
      {
        path: 'reset-password',
        element: page('Reset password', 'Use a recovery code to set a new password.'),
      },
      {
        path: 'onboarding',
        element: page('Onboarding', 'Configure the local runtime and defaults.'),
      },
      {
        path: 'library',
        element: page('Library', 'Your analyses will live here.'),
      },
      {
        path: 'upload',
        element: page('New analysis', 'Upload a contract to analyze locally.'),
      },
      {
        path: 'analysis/:analysisId',
        element: page('Analysis', 'The report opens here.'),
      },
      {
        path: 'analysis/:analysisId/:tab',
        element: page('Analysis', 'The report opens here.'),
      },
      {
        path: 'compare',
        element: page('Compare', 'Compare two analyses side by side.'),
      },
      {
        path: 'account',
        element: page('Account', 'Profile, security, sessions, and API tokens.'),
      },
      {
        path: 'settings',
        element: page('Settings', 'Providers, models, defaults, rules, and data.'),
      },
      { path: 'about', element: page('About', 'Local-first statement and licenses.') },
      { path: 'dev/ui', element: <DevUiPage /> },
      { path: '*', element: <NotFound /> },
    ],
  },
];

