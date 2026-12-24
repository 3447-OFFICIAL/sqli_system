import { Link } from 'react-router';
import { useFeed, useHealth, usePage, useProxyEvidence } from '../hooks';
import { tally } from '../state';
import { Badge, DecisionList } from '../ui';
import { Connection, FeedProblems, PageHead, ProxyEvidence, Skeleton } from './parts';

const BAR = { attack: 'bg-attack', safe: 'bg-safe', warn: 'bg-warn' };
const API_HEALTH = { checking: ['idle', 'Checking'], healthy: ['safe', 'Healthy'], unavailable: ['warn', 'Unavailable'], unreachable: ['attack', 'Unreachable'] };

export default function Overview() {
  usePage('Overview', 'Operator overview: health, live feed and recent decisions.');
  const health = useHealth();
  const feed = useFeed();
  const evidence = useProxyEvidence(feed.rows, feed.connection);
  const counts = tally(feed.rows).filter((entry) => entry.count > 0);
  const [tone, label] = API_HEALTH[health.state];
  const detailLink = (row) => `/dashboard/decisions/${row.id}`;

  return (
    <>
      <PageHead title="Overview">
        <Link to="/dashboard/check" className="btn btn-primary">Check a statement</Link>
      </PageHead>

      <div className="grid gap-4 md:grid-cols-2">
        <section className="panel p-4">
          <h2 className="mb-3 text-base sm:text-base">API and model</h2>
          <p className="flex flex-wrap items-center gap-2"><Badge tone={tone}>API {label.toLowerCase()}</Badge> <Connection feed={feed} /></p>
          <p className="mt-2 break-all text-sm text-muted">
            {health.body ? <>Detector {health.body.detector}, model <span className="font-mono">{health.body.model_version}</span></> : 'Model version unknown until the API answers.'}
          </p>
        </section>
        <section className="panel p-4">
          <h2 className="mb-3 text-base sm:text-base">Proxy mode</h2>
          <ProxyEvidence evidence={evidence} updatedAt={feed.updatedAt} />
        </section>
      </div>

      <FeedProblems feed={feed} />

      {feed.rows.length > 0 && (
        <section aria-labelledby="mix">
          <h2 id="mix" className="text-base sm:text-base">Outcomes in the newest {feed.rows.length} decisions</h2>
          <div aria-hidden className="mt-3 flex h-3 gap-px overflow-hidden rounded-full bg-line">
            {counts.map((entry) => <span key={entry.name} className={BAR[entry.tone]} style={{ flexGrow: entry.count }} />)}
          </div>
          <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-2 text-sm">
            {counts.map((entry) => (
              <li key={entry.name} className="flex items-center gap-2">
                <span className="font-mono font-semibold tabular-nums">{entry.count}</span>
                <Badge tone={entry.tone}>{entry.label}</Badge>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="panel overflow-hidden">
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          <h2 className="text-base sm:text-base">Recent decisions</h2>
          <Link to="/dashboard/decisions" className="link text-sm">All decisions</Link>
        </div>
        {feed.loading ? <Skeleton />
          : feed.rows.length ? <DecisionList rows={feed.rows.slice(0, 8)} to={detailLink} caption="Eight newest decisions" />
            : !feed.error && (
              <p className="p-6 text-muted">No decisions yet. <Link to="/dashboard/check" className="link">Check a statement</Link> or <Link to="/guides/quickstart" className="link">connect the proxy</Link>.</p>
            )}
      </section>
    </>
  );
}
