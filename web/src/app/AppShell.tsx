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
export function AppShell() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const location = useLocation();

  const closeSidebar = useCallback(() => setSidebarOpen(false), []);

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
    <div className="app-shell">
      <a className="app-skip-link" href="#main-content">
        Skip to content
      </a>

      <div className={`app-shell__nav${sidebarOpen ? ' is-open' : ''}`}>
        <Sidebar id="app-sidebar" onNavigate={closeSidebar} />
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
