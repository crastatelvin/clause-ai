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
        <div className="account-identity">
          <span className="account-monogram serif" aria-hidden="true">
            {(me.user.display_name || me.user.username).slice(0, 1).toUpperCase()}
          </span>
          <div>
            <p className="eyebrow">Account</p>
            <h1 className="serif account-title">
              {me.user.display_name || me.user.username}
            </h1>
            <p className="account-lede">
              <span className="mono">@{me.user.username}</span>
              <span aria-hidden="true"> · </span>
              <span className="account-role">{me.user.role}</span>
              {me.user.email ? (
                <>
                  <span aria-hidden="true"> · </span>
                  {me.user.email}
                </>
              ) : null}
            </p>
          </div>
        </div>
      </header>

      <div className="account-grid">
        <div className="account-col">
          <ProfileSection />
          <TokensSection />
        </div>
        <div className="account-col">
          <SecuritySection />
        </div>
        <div className="account-col account-col--wide">
          <DangerSection />
        </div>
      </div>
    </section>
  );
}
