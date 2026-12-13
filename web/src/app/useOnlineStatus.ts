import { useCallback, useEffect, useState } from 'react';

export interface OnlineStatus {
  online: boolean;
}

/**
 * Track the browser's connectivity.
 *
 * The app is designed to run offline against a local engine, so this is shown
 * as information, never as a blocker. `navigator.onLine` is only a hint that a
 * network interface exists; reachability is reported separately by readiness.
 */
export function useOnlineStatus(): OnlineStatus {
  const [online, setOnline] = useState(() =>
    typeof navigator === 'undefined' ? true : navigator.onLine,
  );

  const update = useCallback(() => {
    setOnline(typeof navigator === 'undefined' ? true : navigator.onLine);
  }, []);

  useEffect(() => {
    window.addEventListener('online', update);
    window.addEventListener('offline', update);
    return () => {
      window.removeEventListener('online', update);
      window.removeEventListener('offline', update);
    };
  }, [update]);

  return { online };
}
