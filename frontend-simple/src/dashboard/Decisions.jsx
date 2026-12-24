import { useSearchParams } from 'react-router';
import { useFeed, usePage } from '../hooks';
import { search } from '../state';
import { DecisionList } from '../ui';
import { Connection, FeedProblems, PageHead, Skeleton } from './parts';

const VERDICTS = [['', 'Everything'], ['1', 'Attacks and refusals'], ['0', 'Allowed or no attack']];
const SOURCES = [['', 'All sources'], ['proxy', 'Proxy'], ['api', 'Statement check']];
const pick = (options, value) => (options.some(([v]) => v === value) ? value : '');

export default function Decisions() {
  usePage('Decisions', 'Recent proxy and statement-check decisions.');
  const [params, setParams] = useSearchParams();
  const verdict = pick(VERDICTS, params.get('verdict'));
  const source = pick(SOURCES, params.get('source'));
  const text = params.get('q') ?? '';
  const feed = useFeed({ verdict, source });
  const rows = search(feed.rows, text);
  const filtered = Boolean(verdict || source);

  const set = (name, value) => {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value); else next.delete(name);
    setParams(next, { replace: true });
  };
  const select = (name, label, value, options) => (
    <label className="label">{label}
      <select value={value} onChange={(e) => set(name, e.target.value)} className="field font-normal">
        {options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
      </select>
    </label>
  );
  const link = (row) => {
    const query = new URLSearchParams({ ...(source && { source }), ...(verdict && { verdict }) }).toString();
    return `/dashboard/decisions/${row.id}${query && `?${query}`}`;
  };

  return (
    <>
      <PageHead title="Decisions"><Connection feed={feed} /></PageHead>
      <div className="grid gap-3 sm:grid-cols-[14rem_14rem_1fr]">
        {select('source', 'Source', source, SOURCES)}
        {select('verdict', 'Verdict', verdict, VERDICTS)}
        <label className="label">Search loaded rows
          <input type="search" value={text} onChange={(e) => set('q', e.target.value)} className="field font-normal" />
        </label>
      </div>

      <FeedProblems feed={feed} />

      <p className="text-sm text-muted" role="status">
        {feed.loading ? 'Loading…' : `Showing ${rows.length} of the newest ${feed.rows.length} ${filtered ? 'matching ' : ''}decisions.`}
      </p>
      <section className="panel overflow-hidden">
        {feed.loading ? <Skeleton lines={6} />
          : rows.length ? <DecisionList rows={rows} to={link} caption="Decisions, newest first" />
            : feed.rows.length || filtered ? (
              <div className="p-6">
                <p>No decisions match {text ? 'your search in the loaded rows' : 'these filters'}.</p>
                <button type="button" className="btn btn-quiet mt-3" onClick={() => setParams({}, { replace: true })}>Clear filters and search</button>
              </div>
            ) : !feed.error && <p className="p-6 text-muted">No activity yet. Decisions appear here as the proxy handles statements or you check one.</p>}
      </section>
    </>
  );
}
