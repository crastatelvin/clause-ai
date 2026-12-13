import { NavLink } from 'react-router-dom';

export interface SidebarProps {
  /** Called after a navigation click so a mobile drawer can close. */
  onNavigate?: () => void;
  id?: string;
}

interface NavItem {
  to: string;
  label: string;
  hint: string;
  glyph: string;
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/upload', label: 'New analysis', hint: 'Upload a contract', glyph: '+' },
  { to: '/library', label: 'Library', hint: 'Documents and reports', glyph: '▤' },
  { to: '/compare', label: 'Compare', hint: 'Two analyses side by side', glyph: '⇄' },
  { to: '/settings', label: 'Settings', hint: 'Providers, models, data', glyph: '⚙' },
];

/**
 * Primary navigation. It is a plain list of links so it works without
 * JavaScript state, and `aria-current` marks the active page.
 */
export function Sidebar({ onNavigate, id }: SidebarProps) {
  return (
    <nav className="app-sidebar" id={id} aria-label="Primary">
      <div className="app-sidebar__brand">
        <span className="app-sidebar__mark serif">C</span>
        <span className="app-sidebar__wordmark">
          <span className="app-sidebar__name serif">ClauseAI</span>
          <span className="app-sidebar__tag mono">local-first</span>
        </span>
      </div>

      <ul className="app-sidebar__list">
        {NAV_ITEMS.map((item) => (
          <li key={item.to}>
            <NavLink
              to={item.to}
              className={({ isActive }) =>
                `app-sidebar__link${isActive ? ' is-active' : ''}`
              }
              onClick={onNavigate}
            >
              <span className="app-sidebar__glyph" aria-hidden="true">
                {item.glyph}
              </span>
              <span className="app-sidebar__label">
                {item.label}
                <span className="app-sidebar__hint">{item.hint}</span>
              </span>
            </NavLink>
          </li>
        ))}
      </ul>

      <ul className="app-sidebar__list app-sidebar__list--secondary">
        <li>
          <NavLink
            to="/account"
            className={({ isActive }) =>
              `app-sidebar__link${isActive ? ' is-active' : ''}`
            }
            onClick={onNavigate}
          >
            <span className="app-sidebar__glyph" aria-hidden="true">
              ◍
            </span>
            <span className="app-sidebar__label">Account</span>
          </NavLink>
        </li>
        <li>
          <NavLink
            to="/about"
            className={({ isActive }) =>
              `app-sidebar__link${isActive ? ' is-active' : ''}`
            }
            onClick={onNavigate}
          >
            <span className="app-sidebar__glyph" aria-hidden="true">
              i
            </span>
            <span className="app-sidebar__label">About</span>
          </NavLink>
        </li>
      </ul>
    </nav>
  );
}
