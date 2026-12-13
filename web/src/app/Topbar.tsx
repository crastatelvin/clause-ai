import { useQuery } from '@tanstack/react-query';
import { healthApi } from '../lib/api';
import { queryKeys } from './queryClient';
import { useTheme } from './ThemeProvider';
import { useOnlineStatus } from './useOnlineStatus';

export interface TopbarProps {
  onOpenPalette: () => void;
  onToggleSidebar: () => void;
  sidebarOpen: boolean;
}

/**
 * Engine status is advisory: a failed readiness check means the local API is
 * starting or stopped, not that the browser is broken. The badge never blocks
 * navigation.
 */
function useEngineStatus(): { label: string; tone: 'ok' | 'warn' | 'error' } {
  const { data, isError, isLoading } = useQuery({
    queryKey: queryKeys.readiness,
    queryFn: healthApi.ready,
    staleTime: 15_000,
    refetchInterval: 30_000,
    retry: false,
  });

  if (isLoading) return { label: 'Checking engine…', tone: 'warn' };
  if (isError || !data) return { label: 'Engine unavailable', tone: 'error' };
  if (data.status === 'ready') return { label: 'Engine ready', tone: 'ok' };
  return { label: 'Engine not ready', tone: 'warn' };
}

export function Topbar({ onOpenPalette, onToggleSidebar, sidebarOpen }: TopbarProps) {
  const { theme, toggleTheme } = useTheme();
  const { online } = useOnlineStatus();
  const engine = useEngineStatus();

  return (
    <header className="app-topbar">
      <button
        type="button"
        className="app-topbar__menu"
        aria-label={sidebarOpen ? 'Close navigation' : 'Open navigation'}
        aria-expanded={sidebarOpen}
        aria-controls="app-sidebar"
        onClick={onToggleSidebar}
      >
        <span aria-hidden="true">☰</span>
      </button>

      <button
        type="button"
        className="app-topbar__palette"
        aria-haspopup="dialog"
        onClick={onOpenPalette}
      >
        <span aria-hidden="true">⌕</span>
        <span className="app-topbar__palette-label">Search commands</span>
        <kbd className="mono">Ctrl K</kbd>
      </button>

      <div className="app-topbar__status">
        <span
          className={`status-dot status-dot--${engine.tone}`}
          aria-hidden="true"
        />
        <span className="app-topbar__status-label">{engine.label}</span>
        {!online ? (
          <span className="status-pill mono" title="No network interface">
            Offline
          </span>
        ) : null}
        <button
          type="button"
          className="app-topbar__theme"
          onClick={toggleTheme}
          aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
        >
          {theme === 'dark' ? '☀' : '☾'}
        </button>
      </div>
    </header>
  );
}
