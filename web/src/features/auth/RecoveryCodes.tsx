import { useState } from 'react';
import { Link } from 'react-router-dom';

interface RecoveryCodesProps {
  username: string;
  codes: string[];
  /** Where to go once the user confirms the codes are saved. */
  next?: string;
}

function downloadCodes(username: string, codes: string[]) {
  const body = [
    `ClauseAI recovery codes for ${username}`,
    '',
    'Each code works once. Store them somewhere safe and offline.',
    '',
    ...codes,
    '',
  ].join('\n');
  const blob = new Blob([body], { type: 'text/plain' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `clauseai-recovery-${username}.txt`;
  anchor.click();
  URL.revokeObjectURL(url);
}

/**
 * Show recovery codes exactly once and refuse to continue until the user
 * acknowledges that they are stored.
 */
export function RecoveryCodes({ username, codes, next = '/login' }: RecoveryCodesProps) {
  const [confirmed, setConfirmed] = useState(false);

  return (
    <div className="auth-done">
      <p className="auth-lede">
        Save these recovery codes now. They are shown once and cannot be retrieved later;
        each one can reset the password a single time.
      </p>
      <pre className="auth-codes" aria-label="Recovery codes">
        {codes.join('\n')}
      </pre>
      <div className="auth-meta">
        <button
          type="button"
          className="btn"
          onClick={() => downloadCodes(username, codes)}
        >
          Download codes
        </button>
        <span className="mono">{codes.length} codes</span>
      </div>
      <label className="auth-check">
        <input
          type="checkbox"
          checked={confirmed}
          onChange={(event) => setConfirmed(event.target.checked)}
        />
        <span>I saved these codes somewhere safe and understand they will not be shown again.</span>
      </label>
      {confirmed ? (
        <Link className="btn btn-primary auth-submit" to={next} replace>
          Continue to sign in
        </Link>
      ) : (
        <button type="button" className="btn btn-primary auth-submit" disabled>
          Continue to sign in
        </button>
      )}
    </div>
  );
}
