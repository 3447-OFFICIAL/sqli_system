import { useCallback, useEffect, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';
import { getLogs, review } from '../api';
import { usePage } from '../hooks';
import { errorMessage, kind, outcome, percent, sourceName } from '../state';
import { Badge, Notice } from '../ui';
import { PageHead, Skeleton } from './parts';

/** There is no log-by-id route: look in the newest 500, with the list's filters first and then without. */
async function find(id, filters) {
  for (const query of filters.verdict || filters.source ? [filters, {}] : [{}]) {
    const row = (await getLogs({ ...query, limit: 500 })).find((item) => item.id === id);
    if (row) return row;
  }
  return null;
}

export default function Detail() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const verdict = params.get('verdict') ?? '';
  const source = params.get('source') ?? '';
  usePage(`Decision ${id}`, 'One logged decision and its review.');

  const key = `${id}|${verdict}|${source}`;
  const [found, setFound] = useState({ key: null });
  const [saving, setSaving] = useState({ state: 'idle' });
  const load = useCallback(() => find(Number(id), { verdict, source })
    .then((row) => setFound({ key, row }))
    .catch((error) => setFound({ key, error })), [id, verdict, source, key]);
  useEffect(() => { load(); }, [load]);

  const current = found.key === key ? found : null;
  const back = <Link to={`/dashboard/decisions${params.size ? `?${params}` : ''}`} className="link text-sm">Back to decisions</Link>;

  if (!current) return <><PageHead title={`Decision ${id}`}>{back}</PageHead><div className="panel"><Skeleton /></div></>;
  if (current.error) {
    return (
      <>
        <PageHead title={`Decision ${id}`}>{back}</PageHead>
        <Notice role="alert" title="Could not load this decision" action={<button type="button" className="btn btn-quiet" onClick={() => { setFound({ key: null }); load(); }}>Try again</button>}>
          {current.error.response ? errorMessage(current.error) : 'Cannot reach the API.'}
        </Notice>
      </>
    );
  }
  const row = current.row;
  if (!row) {
    return (
      <>
        <PageHead title={`Decision ${id}`}>{back}</PageHead>
        <div className="panel p-6">
          <h2 className="text-lg sm:text-xl">This decision is not available here</h2>
          <p className="mt-2 max-w-[62ch] text-muted">
            It is not among the newest 500 rows the console can load. It may be older than that, removed by retention, or
            the number may be wrong.
          </p>
        </div>
      </>
    );
  }

  const done = outcome(row);
  const refused = kind(row).includes('refuse');
  const mark = async () => {
    setSaving({ state: 'saving' });
    try {
      const saved = await review(row.id, row.review ? null : 'false_positive');
      setFound({ key, row: { ...row, review: saved.review } });
      setSaving({ state: 'saved', text: saved.review ? 'Marked as a false positive.' : 'Mark removed.' });
    } catch (error) {
      setSaving({ state: 'failed', text: `Not saved. ${error.response?.status === 404 ? 'The decision no longer exists.' : errorMessage(error)}` });
    }
  };

  const fields = [
    ['Time', new Date(row.timestamp).toLocaleString()],
    ['Source', sourceName(row.source)],
    ['Endpoint', row.endpoint],
    ['Decided by', row.decided_by],
    row.source === 'proxy' && ['Proxy mode at the time', row.mode],
    ['Model version', row.model_version],
    ['Latency', row.latency_ms == null ? null : `${row.latency_ms.toFixed(1)} ms`],
    ['Attack probability', refused ? 'not judged' : row.probability == null ? null : percent(row.probability)],
    row.confidence != null && ['Confidence in the verdict', percent(row.confidence)],
    row.risk_level && ['Risk level', row.risk_level],
    row.verdict === 1 && row.attack_type && row.attack_type !== 'Normal' && ['Attack type', row.attack_type],
    ['Review', row.review ? 'Marked false positive' : 'Not marked'],
  ].filter(Boolean);

  return (
    <>
      <PageHead title={`Decision ${row.id}`}>{back}</PageHead>
      <p><Badge tone={done.tone}>{done.label}</Badge></p>
      <section>
        <h2 className="mb-2 text-base sm:text-base">Logged text</h2>
        <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-graphite p-4 font-mono text-[13px] text-graphite-text">{row.query || '(empty)'}</pre>
        {row.source === 'proxy' && <p className="mt-2 text-sm text-muted">Proxy text has literals replaced by ? unless the proxy runs with --log-raw.</p>}
      </section>
      <dl className="panel grid gap-x-6 gap-y-4 p-5 sm:grid-cols-2 lg:grid-cols-3">
        {fields.map(([term, value]) => (
          <div key={term} className="min-w-0">
            <dt className="text-sm text-muted">{term}</dt>
            <dd className="break-all font-mono text-sm font-semibold">{value || 'not recorded'}</dd>
          </div>
        ))}
      </dl>
      {row.verdict === 1 && (
        <section className="panel p-5">
          <h2 className="text-base sm:text-base">Review</h2>
          <p className="mb-3 mt-1 text-sm text-muted">A mark records your feedback. It does not change what the proxy allows or blocks.</p>
          <button type="button" className="btn btn-quiet" onClick={mark} disabled={saving.state === 'saving'}>
            {saving.state === 'saving' ? 'Saving…' : row.review ? 'Remove false-positive mark' : 'Mark as false positive'}
          </button>
          <p role="status" className={`mt-2 text-sm font-semibold ${saving.state === 'failed' ? 'text-attack' : 'text-safe'}`}>{saving.text}</p>
        </section>
      )}
    </>
  );
}
