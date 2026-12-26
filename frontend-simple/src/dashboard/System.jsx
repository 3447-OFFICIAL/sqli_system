import { Link } from 'react-router';
import { API_BASE } from '../api';
import { useFeed, useHealth, usePage, useProxyEvidence } from '../hooks';
import { Badge, Notice } from '../ui';
import { when } from '../state';
import { Connection, FeedProblems, PageHead, ProxyEvidence } from './parts';

export default function System() {
  usePage('System', 'API health, model version, feed connection and proxy activity.');
  const health = useHealth();
  const feed = useFeed();
  const evidence = useProxyEvidence(feed.rows, feed.connection);
  const row = (title, children) => (
    <section className="grid gap-3 py-6 md:grid-cols-[14rem_1fr]">
      <h2 className="text-base sm:text-base">{title}</h2>
      <div className="space-y-2 text-sm">{children}</div>
    </section>
  );

  return (
    <>
      <PageHead title="System">
        <button type="button" className="btn btn-quiet" onClick={() => { health.retry(); feed.refresh(); evidence.retry(); }}>Check again</button>
      </PageHead>
      <FeedProblems feed={feed} />
      {health.state !== 'healthy' && health.state !== 'checking' && (
        <Notice role="alert" title={health.state === 'unreachable' ? 'API unreachable' : 'API unavailable'}>
          Details below from earlier may be out of date.
        </Notice>
      )}
      <div className="divide-y divide-line border-y border-line">
        {row('API and detector', (
          <>
            <p><Badge tone={health.state === 'healthy' ? 'safe' : health.state === 'checking' ? 'idle' : 'warn'}>{health.state}</Badge></p>
            {health.body && <p className="break-all">Detector <span className="font-mono">{health.body.detector}</span>, model version <span className="font-mono">{health.body.model_version}</span>, as reported by the server.</p>}
            <p className="text-muted">Last successful check: {health.lastOk ? new Date(health.lastOk).toLocaleTimeString() : 'none yet'}. API address: <span className="break-all font-mono">{API_BASE}</span>.</p>
          </>
        ))}
        {row('Live feed', (
          <>
            <Connection feed={feed} />
            <p className="text-muted">Last data received: {feed.updatedAt ? new Date(feed.updatedAt).toLocaleTimeString() : 'none yet'}.</p>
          </>
        ))}
        {row('Proxy activity', (
          <>
            <ProxyEvidence evidence={evidence} updatedAt={feed.updatedAt} />
            {evidence.row && <p><Link to={`/dashboard/decisions/${evidence.row.id}?source=proxy`} className="link">Open that decision</Link>, logged {when(evidence.row.timestamp)}.</p>}
          </>
        ))}
        {row('Troubleshooting', (
          <ul className="space-y-2">
            <li><Link to="/guides/quickstart" className="link">Set up the model, shared database and proxy</Link></li>
            <li><Link to="/guides/decision-log" className="link">Why a decision may be missing from the log</Link></li>
            <li><Link to="/guides/operating-modes" className="link">Refusal reasons and proxy options</Link></li>
            <li><a href={`${API_BASE}/api-docs`} className="link">API reference</a></li>
          </ul>
        ))}
      </div>
    </>
  );
}
