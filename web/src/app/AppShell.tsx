import { useCallback, useEffect, useState } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { Sidebar } from './Sidebar';
import { Topbar } from './Topbar';
import { CommandPalette, isPaletteShortcut } from './CommandPalette';

/**
 * The product shell: persistent navigation, a status topbar, and the routed
 * page. On narrow screens the sidebar becomes an off-canvas drawer; Escape
 * closes it and the overlay captures the click outside.
 */
const SIDEBAR_PREFERENCE_KEY = 'clauseai:sidebar-collapsed';

function readSidebarPreference(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_PREFERENCE_KEY) === 'true';
  } catch {
    return false;
  }
}

export function AppShell() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(readSidebarPreference);
  const location = useLocation();

  const closeSidebar = useCallback(() => setSidebarOpen(false), []);

  useEffect(() => {
    try {
      window.localStorage.setItem(SIDEBAR_PREFERENCE_KEY, String(sidebarCollapsed));
    } catch {
      // Private browsing or a blocked storage API: collapse still works per page.
    }
  }, [sidebarCollapsed]);

  // Route changes dismiss a mobile drawer.
  useEffect(() => {
    setSidebarOpen(false);
  }, [location.pathname]);

  // Ctrl/Cmd+K opens the palette from anywhere; Escape closes the drawer.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent): void => {
      if (isPaletteShortcut(event)) {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      } else if (event.key === 'Escape') {
        setSidebarOpen(false);
        setPaletteOpen(false);
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, []);

  return (
    <div className={`app-shell${sidebarCollapsed ? ' app-shell--collapsed' : ''}`}>
      <a className="app-skip-link" href="#main-content">
        Skip to content
      </a>

      <div className={`app-shell__nav${sidebarOpen ? ' is-open' : ''}`}>
        <Sidebar
          id="app-sidebar"
          onNavigate={closeSidebar}
          collapsed={sidebarCollapsed}
          onToggleCollapsed={() => setSidebarCollapsed((value) => !value)}
        />
      </div>

      {sidebarOpen ? (
        <button
          type="button"
          className="app-shell__scrim"
          aria-label="Close navigation"
          onClick={closeSidebar}
        />
      ) : null}

      <div className="app-shell__body">
        <Topbar
          onOpenPalette={() => setPaletteOpen(true)}
          onToggleSidebar={() => setSidebarOpen((open) => !open)}
          sidebarOpen={sidebarOpen}
        />
        <main id="main-content" className="app-main" tabIndex={-1}>
          <Outlet />
        </main>
      </div>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
    </div>
  );
}
