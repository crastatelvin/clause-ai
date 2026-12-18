import type { SVGProps } from 'react';

export type IconName =
  | 'plus'
  | 'library'
  | 'compare'
  | 'settings'
  | 'user'
  | 'info'
  | 'search'
  | 'sun'
  | 'moon'
  | 'menu'
  | 'close'
  | 'upload'
  | 'shield'
  | 'check'
  | 'arrow-right'
  | 'file'
  | 'alert'
  | 'chevron-down'
  | 'spark'
  | 'copy'
  | 'download'
  | 'refresh'
  | 'trash'
  | 'lock'
  | 'clock'
  | 'key'
  | 'cloud'
  | 'plug'
  | 'panel-left-close'
  | 'panel-left-open'
  | 'log-out';

const PATHS: Record<IconName, string[]> = {
  plus: ['M12 5v14', 'M5 12h14'],
  library: ['M4 5.5h6v13H4z', 'M14 5.5h6v7h-6z', 'M14 15.5h6v3h-6z'],
  compare: ['M8 4 4 8l4 4', 'M4 8h16', 'M16 20l4-4-4-4', 'M20 16H4'],
  settings: [
    'M12 15.2a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.4Z',
    'M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06-2.55 2.55-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1.03 1.56V21h-3.6v-.36a1.7 1.7 0 0 0-1.1-1.56 1.7 1.7 0 0 0-1.87.34l-.06.06L5.1 16.93l.06-.06A1.7 1.7 0 0 0 5.5 15a1.7 1.7 0 0 0-1.56-1.03H3.6v-3.6h.34A1.7 1.7 0 0 0 5.5 9.3a1.7 1.7 0 0 0-.34-1.87L5.1 7.37l2.56-2.55.06.06a1.7 1.7 0 0 0 1.87.34A1.7 1.7 0 0 0 10.6 3.6V3h3.6v.6a1.7 1.7 0 0 0 1.03 1.56 1.7 1.7 0 0 0 1.87-.34l.06-.06 2.55 2.55-.06.06a1.7 1.7 0 0 0-.34 1.87A1.7 1.7 0 0 0 20.87 10.3h.53v3.6h-.53A1.7 1.7 0 0 0 19.4 15Z',
  ],
  user: ['M20 21a8 8 0 0 0-16 0', 'M12 13a5 5 0 1 0 0-10 5 5 0 0 0 0 10Z'],
  info: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z', 'M12 16v-5', 'M12 8h.01'],
  search: ['M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16Z', 'm21 21-4.3-4.3'],
  sun: [
    'M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10Z',
    'M12 1v2',
    'M12 21v2',
    'M4.22 4.22l1.42 1.42',
    'M18.36 18.36l1.42 1.42',
    'M1 12h2',
    'M21 12h2',
    'M4.22 19.78l1.42-1.42',
    'M18.36 5.64l1.42-1.42',
  ],
  moon: ['M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z'],
  menu: ['M4 6h16', 'M4 12h16', 'M4 18h16'],
  close: ['M6 6l12 12', 'M18 6 6 18'],
  upload: ['M12 16V4', 'm7 9 5-5 5 5', 'M4 17v2a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-2'],
  shield: ['M12 22s8-3.5 8-10V5l-8-3-8 3v7c0 6.5 8 10 8 10Z', 'm9 12 2 2 4-4'],
  check: ['m5 12 4.5 4.5L19 7'],
  'arrow-right': ['M5 12h14', 'm13 6 6 6-6 6'],
  file: ['M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z', 'M14 2v6h6', 'M8 13h8', 'M8 17h5'],
  alert: ['M12 9v4', 'M12 17h.01', 'M10.3 3.9 2.4 17.5A2 2 0 0 0 4.1 20.5h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z'],
  'chevron-down': ['m6 9 6 6 6-6'],
  spark: ['m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8Z', 'M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8Z'],
  copy: ['M9 9h11v11H9z', 'M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1'],
  download: ['M12 4v12', 'm7 11 5 5 5-5', 'M4 20h16'],
  refresh: ['M20 11a8 8 0 0 0-14.9-3', 'M4 4v4h4', 'M4 13a8 8 0 0 0 14.9 3', 'M20 20v-4h-4'],
  trash: ['M4 7h16', 'M9 7V4h6v3', 'M6 7l1 13h10l1-13', 'M10 11v5', 'M14 11v5'],
  lock: ['M6 10h12a2 2 0 0 1 2 2v8H4v-8a2 2 0 0 1 2-2Z', 'M8 10V7a4 4 0 0 1 8 0v3'],
  clock: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z', 'M12 7v5l3 2'],
  key: ['M21 2 15 8', 'M18 5l3 3', 'M10.5 13.5a5 5 0 1 1-7-7 5 5 0 0 1 7 7Z', 'm10.5 13.5 4.5 4.5'],
  cloud: ['M7 18a5 5 0 1 1 .9-9.9A6 6 0 0 1 19 10a4 4 0 0 1-1 7.9Z'],
  plug: ['M9 2v6', 'M15 2v6', 'M6 8h12v4a6 6 0 0 1-12 0Z', 'M12 18v4'],
  'panel-left-close': ['M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1Z', 'M8 4v16', 'm15 9-3 3 3 3'],
  'panel-left-open': ['M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1Z', 'M8 4v16', 'm12 9 3 3-3 3'],
  'log-out': ['M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4', 'M16 17l5-5-5-5', 'M21 12H9'],
};

export interface IconProps extends Omit<SVGProps<SVGSVGElement>, 'name'> {
  name: IconName;
  size?: number;
  strokeWidth?: number;
}

/** Crisp inline SVG icon set. Icons inherit currentColor and never load remote assets. */
export function Icon({ name, size = 18, strokeWidth = 1.7, className, ...rest }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className={className}
      {...rest}
    >
      {PATHS[name].map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}
