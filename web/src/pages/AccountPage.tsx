import { Link } from 'react-router-dom';
import { EmptyState } from '../components/ui';
import { useAuth } from '../features/auth/AuthProvider';
import { ProfileSection } from '../features/account/ProfileSection';
import { SecuritySection } from '../features/account/SecuritySection';
import { TokensSection } from '../features/account/TokensSection';
import { DangerSection } from '../features/account/DangerSection';

export default function AccountPage() {
  const { me } = useAuth();

  if (!me) {
    return (
      <EmptyState
        title="No account on this install"
        body="This browser has no signed-in account. Sign in to manage a profile, recovery codes, and API tokens."
        action={
          <Link className="btn btn-primary" to="/login">
            Go to sign in
          </Link>
        }
      />
    );
  }

  return (
    <section className="page account-page">
      <header className="account-header">
        <p className="mono eyebrow">Account</p>
        <h1 className="serif account-title">{me.user.display_name || me.user.username}</h1>
        <p className="account-lede">
          <span className="mono">@{me.user.username}</span>
          <span aria-hidden="true"> · </span>
          {me.user.role}
          {me.user.email ? (
            <>
              <span aria-hidden="true"> · </span>
              {me.user.email}
            </>
          ) : null}
        </p>
      </header>

      <div className="account-grid">
        <ProfileSection />
        <SecuritySection />
        <TokensSection />
        <DangerSection />
      </div>
    </section>
  );
}
