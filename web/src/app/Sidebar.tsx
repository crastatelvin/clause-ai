import { NavLink } from 'react-router-dom';
import { Icon, type IconName } from '../components/ui/Icon';
import { useOptionalAuth } from '../features/auth/AuthProvider';

export interface SidebarProps {
  /** Called after a navigation click so a mobile drawer can close. */
  onNavigate?: () => void;
  id?: string;
  /** Desktop rail state; ignored on narrow screens where the drawer is full width. */
  collapsed?: boolean;
  onToggleCollapsed?: () => void;
}

interface NavItem {
  to: string;
  label: string;
  hint: string;
  icon: IconName;
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/upload', label: 'New analysis', hint: 'Upload a contract', icon: 'plus' },
  { to: '/library', label: 'Library', hint: 'Documents and reports', icon: 'library' },
  { to: '/compare', label: 'Compare', hint: 'Two analyses side by side', icon: 'compare' },
  { to: '/settings', label: 'Settings', hint: 'Providers, models, data', icon: 'settings' },
];

const SECONDARY_ITEMS: NavItem[] = [
  { to: '/account', label: 'Account', hint: 'Profile and security', icon: 'user' },
  { to: '/about', label: 'About', hint: 'Local-first statement', icon: 'info' },
];

/**
 * Primary navigation. It is a plain list of links so it works without
 * JavaScript state, and `aria-current` marks the active page.
 */
export function Sidebar({
  onNavigate,
  id,
  collapsed = false,
  onToggleCollapsed,
}: SidebarProps) {
  const auth = useOptionalAuth();
  const account = auth?.status === 'authenticated' ? auth.me?.user : null;
  const displayName = account?.display_name || account?.username || '';
  const initials =
    displayName
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? '')
      .join('') || 'U';
  const roleLabel = account?.role === 'admin' ? 'Administrator' : 'Analyst';

  return (
    <nav
      className={`app-sidebar${collapsed ? ' is-collapsed' : ''}`}
      id={id}
      aria-label="Primary"
    >
      <div className="app-sidebar__brand">
        <span className="app-sidebar__mark" aria-hidden="true">
          <span className="app-sidebar__mark-letter serif">C</span>
        </span>
        <span className="app-sidebar__wordmark">
          <span className="app-sidebar__name serif">ClauseAI</span>
          <span className="app-sidebar__tag mono">Chambers · local-first</span>
        </span>
        {onToggleCollapsed ? (
          <button
            type="button"
            className="app-sidebar__collapse"
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!collapsed}
            aria-controls={id ?? 'app-sidebar'}
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            onClick={onToggleCollapsed}
          >
            <Icon name={collapsed ? 'panel-left-open' : 'panel-left-close'} size={17} />
          </button>
        ) : null}
        <button
          type="button"
          className="app-sidebar__close"
          aria-label="Close navigation"
          onClick={onNavigate}
        >
          <Icon name="close" size={17} />
        </button>
      </div>

      <div
        className="app-sidebar__workspace"
        aria-label="Workspace"
        title={collapsed ? 'Private chambers' : undefined}
      >
        <span className="app-sidebar__workspace-icon" aria-hidden="true">
          <Icon name="shield" size={15} />
        </span>
        <span>
          <span className="app-sidebar__workspace-kicker mono">Workspace</span>
          <span className="app-sidebar__workspace-name">Private chambers</span>
        </span>
      </div>

      <div className="app-sidebar__section">
        <p className="app-sidebar__section-label mono">Workspace</p>
        <ul className="app-sidebar__list">
          {NAV_ITEMS.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                className={({ isActive }) =>
                  `app-sidebar__link${isActive ? ' is-active' : ''}`
                }
                onClick={onNavigate}
                title={collapsed ? `${item.label} — ${item.hint}` : undefined}
              >
                <span className="app-sidebar__glyph" aria-hidden="true">
                  <Icon name={item.icon} size={18} />
                </span>
                <span className="app-sidebar__label">
                  {item.label}
                  <span className="app-sidebar__hint">{item.hint}</span>
                </span>
              </NavLink>
            </li>
          ))}
        </ul>
      </div>

      <div className="app-sidebar__section app-sidebar__list--secondary">
        <p className="app-sidebar__section-label mono">Install</p>
        <ul className="app-sidebar__list">
          {SECONDARY_ITEMS.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                className={({ isActive }) =>
                  `app-sidebar__link${isActive ? ' is-active' : ''}`
                }
                onClick={onNavigate}
                title={collapsed ? `${item.label} — ${item.hint}` : undefined}
              >
                <span className="app-sidebar__glyph" aria-hidden="true">
                  <Icon name={item.icon} size={17} />
                </span>
                <span className="app-sidebar__label">
                  {item.label}
                  <span className="app-sidebar__hint">{item.hint}</span>
                </span>
              </NavLink>
            </li>
          ))}
        </ul>
      </div>

      <div className="app-sidebar__foot">
        {account && auth ? (
          <div className="app-sidebar__account">
            <span className="app-sidebar__avatar" aria-hidden="true">
              {initials}
            </span>
            <span className="app-sidebar__account-copy">
              <strong>{displayName}</strong>
              <span>{roleLabel}</span>
            </span>
            <button
              type="button"
              className="app-sidebar__logout"
              aria-label="Sign out"
              title={`Sign out ${account.username}`}
              onClick={() => void auth.logout()}
            >
              <Icon name="log-out" size={16} />
              <span className="app-sidebar__logout-label">Sign out</span>
            </button>
          </div>
        ) : null}
        <div
          className="app-sidebar__privacy"
          title={collapsed ? 'Nothing leaves this machine' : undefined}
        >
          <span className="app-sidebar__privacy-icon" aria-hidden="true">
            <Icon name="lock" size={14} />
          </span>
          <span>
            <strong>Nothing leaves this machine.</strong>
            <span>Local models · local data · no telemetry</span>
          </span>
        </div>
      </div>
    </nav>
  );
}
