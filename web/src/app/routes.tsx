import { Link, Outlet, useRouteError } from 'react-router-dom';
import { AppShell } from './AppShell';
import DevUiPage from '../pages/DevUiPage';
import LibraryPage from '../pages/LibraryPage';
import UploadPage from '../pages/UploadPage';
import AnalysisPage from '../pages/AnalysisPage';
import ComparePage from '../pages/ComparePage';
import SettingsPage from '../pages/SettingsPage';
import OnboardingPage from '../pages/OnboardingPage';

/**
 * Route table.
 *
 * Product pages render inside the persistent `AppShell`; auth, onboarding, and
 * the design-system catalogue are full-screen and live outside it. The pages
 * themselves are placeholders until their page milestone lands.
 */
function FullScreen() {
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
    element: <FullScreen />,
    errorElement: <NotFound />,
    children: [
      {
        // Product surface: everything here gets navigation and the topbar.
        element: <AppShell />,
        children: [
          { index: true, element: <LibraryPage /> },
          {
            path: 'library',
            element: <LibraryPage />,
          },
          {
            path: 'upload',
            element: <UploadPage />,
          },
          {
            path: 'analysis/:analysisId',
            element: <AnalysisPage />,
          },
          {
            path: 'analysis/:analysisId/:tab',
            element: <AnalysisPage />,
          },
          {
            path: 'compare',
            element: <ComparePage />,
          },
          {
            path: 'account',
            element: page('Account', 'Profile, security, sessions, and API tokens.'),
          },
          {
            path: 'settings',
            element: <SettingsPage />,
          },
          {
            path: 'about',
            element: page('About', 'Local-first statement and licenses.'),
          },
        ],
      },
      // Full-screen surfaces: no shell chrome.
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
        element: <OnboardingPage />,
      },
      { path: 'dev/ui', element: <DevUiPage /> },
      { path: '*', element: <NotFound /> },
    ],
  },
];
