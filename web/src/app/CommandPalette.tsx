import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Dialog } from '../components/ui';
import { useTheme } from './ThemeProvider';

interface Command {
  id: string;
  label: string;
  path?: string;
  action?: () => void;
}

const NAVIGATION: Command[] = [
  { id: 'library', label: 'Go to Library', path: '/library' },
  { id: 'upload', label: 'New analysis', path: '/upload' },
  { id: 'compare', label: 'Compare analyses', path: '/compare' },
  { id: 'settings', label: 'Open Settings', path: '/settings' },
  { id: 'account', label: 'Open Account', path: '/account' },
  { id: 'onboarding', label: 'Open setup wizard', path: '/onboarding' },
  { id: 'about', label: 'About ClauseAI', path: '/about' },
];

export interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
}

/**
 * Navigation command palette. The full action set arrives in M4-16; this
 * milestone wires the trigger, the `Ctrl/Cmd+K` shortcut, and keyboard
 * selection so the shell is usable by keyboard alone.
 */
export function CommandPalette({ open, onClose }: CommandPaletteProps) {
  const navigate = useNavigate();
  const { theme, toggleTheme } = useTheme();
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const commands = useMemo<Command[]>(() => {
    const themeCommand: Command = {
      id: 'theme',
      label: theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode',
      action: toggleTheme,
    };
    return [...NAVIGATION, themeCommand];
  }, [theme, toggleTheme]);

  const results = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return commands;
    return commands.filter((command) => command.label.toLowerCase().includes(needle));
  }, [commands, query]);

  useEffect(() => {
    if (!open) {
      setQuery('');
      setActive(0);
    }
  }, [open]);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  const choose = (command: Command | undefined): void => {
    if (!command) return;
    if (command.action) command.action();
    else if (command.path) navigate(command.path);
    onClose();
  };

  // Mount only while open so a closed palette leaves no inert dialog in the
  // document and focus returns naturally to whatever opened it.
  if (!open) return null;

  return (
    <Dialog open={open} onClose={onClose} title="Command palette">
      <div>
        <label className="ui-visually-hidden" htmlFor="command-palette-input">
          Search commands
        </label>
        <input
          id="command-palette-input"
          ref={inputRef}
          className="command-palette__input"
          type="search"
          value={query}
          placeholder="Type a command…"
          autoComplete="off"
          onChange={(event) => {
            setQuery(event.target.value);
            setActive(0);
          }}
          onKeyDown={(event) => {
            if (event.key === 'ArrowDown') {
              event.preventDefault();
              setActive((current) => Math.min(current + 1, results.length - 1));
            } else if (event.key === 'ArrowUp') {
              event.preventDefault();
              setActive((current) => Math.max(current - 1, 0));
            } else if (event.key === 'Enter') {
              event.preventDefault();
              choose(results[active]);
            }
          }}
        />
        {results.length === 0 ? (
          <p className="command-palette__empty">No matching commands.</p>
        ) : (
          <ul className="command-palette__list" role="listbox" aria-label="Commands">
            {results.map((command, index) => (
              <li key={command.id}>
                <button
                  type="button"
                  role="option"
                  aria-selected={index === active}
                  className={`command-palette__item${index === active ? ' is-active' : ''}`}
                  onMouseEnter={() => setActive(index)}
                  onClick={() => choose(command)}
                >
                  {command.label}
                </button>
              </li>
            ))}
          </ul>
        )}
        <p className="command-palette__hint mono">↑↓ to move · Enter to open · Esc to close</p>
      </div>
    </Dialog>
  );
}

/** True when the event is the platform's command-palette shortcut. */
export function isPaletteShortcut(event: KeyboardEvent): boolean {
  return (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k';
}
