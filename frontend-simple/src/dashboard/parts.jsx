import { errorMessage, when } from '../state';
import { Badge, Notice } from '../ui';

export const PageHead = ({ title, children }) => (
  <div className="flex flex-wrap items-center justify-between gap-3">
    <h1 className="text-2xl sm:text-3xl">{title}</h1>
    {children}
  </div>
);

export const Connection = ({ feed }) => (
  <p role="status">
    {feed.connection === 'live'
      ? <Badge tone="safe">Live feed connected</Badge>
      : <Badge tone="warn">{feed.connection === 'connecting' ? 'Live feed connecting' : 'Live feed reconnecting'}</Badge>}
  </p>
);

/** The feed's problems, said once, above whatever it last managed to load. */
export function FeedProblems({ feed }) {
  if (feed.error) {
    return (
      <Notice role="alert" title="Could not load decisions"
        action={<button type="button" className="btn btn-quiet" onClick={feed.refresh}>Try again</button>}>
        {feed.error.response ? errorMessage(feed.error) : 'Cannot reach the API.'}
        {feed.rows.length > 0 && ' The rows below may be out of date.'}
      </Notice>
    );
  }
  if (feed.connection === 'reconnecting') {
    return <Notice title="Live updates are paused">Reconnecting. New decisions may be missing until the feed returns.</Notice>;
  }
  return null;
}

export const Skeleton = ({ lines = 4 }) => (
  <div role="status" className="space-y-3 p-4">
    <span className="sr-only">Loading</span>
    {Array.from({ length: lines }, (_, i) => <div key={i} aria-hidden className="h-8 animate-pulse rounded bg-line/60" />)}
  </div>
);

const STALE_MS = 10 * 60 * 1000;

export function ProxyEvidence({ evidence, updatedAt }) {
  const { row, state } = evidence;
  if (!row) {
    return (
      <p className="text-sm text-muted">
        {state === 'loading' ? 'Looking for proxy decisions…'
          : state === 'failed' ? 'Could not read proxy decisions.'
            : 'No proxy decisions in the log. The proxy may not be running, may not have seen traffic, or may write to a different database.'}
      </p>
    );
  }
  // updatedAt is when the feed last delivered anything, which stands in for "now" without reading a clock in render
  const stale = updatedAt && updatedAt - new Date(row.timestamp).getTime() > STALE_MS;
  return (
    <div className="space-y-2 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        <Badge tone={row.mode === 'block' ? 'safe' : 'warn'}>{row.mode === 'block' ? 'Block mode' : 'Observe mode'}</Badge>
        {stale && <Badge>Old evidence</Badge>}
      </p>
      <p>Seen on the newest proxy decision, <span className="font-mono">{when(row.timestamp)}</span>.</p>
      <p className="text-muted">The console cannot ask the proxy whether it is running or how it is set now.</p>
    </div>
  );
}
