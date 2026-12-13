/**
 * Locate-a-span event contract.
 *
 * The findings tab and the document viewer are separate panes. Rather than
 * lifting scroll state into a shared store for one interaction, the findings
 * tab emits a small DOM event carrying the exact character span; the document
 * viewer listens for it, scrolls, and flashes the range. This keeps the two
 * features independent and makes the behaviour easy to test.
 */

export const LOCATE_EVENT = 'clause:locate';

export interface LocateDetail {
  analysisId: string;
  charStart: number;
  charEnd: number;
}

export function emitLocate(detail: LocateDetail, target: EventTarget = window): void {
  target.dispatchEvent(new CustomEvent<LocateDetail>(LOCATE_EVENT, { detail }));
}

export function onLocate(
  handler: (detail: LocateDetail) => void,
  target: EventTarget = window,
): () => void {
  const listener = (event: Event): void => {
    const detail = (event as CustomEvent<LocateDetail>).detail;
    if (detail) handler(detail);
  };
  target.addEventListener(LOCATE_EVENT, listener);
  return () => target.removeEventListener(LOCATE_EVENT, listener);
}
