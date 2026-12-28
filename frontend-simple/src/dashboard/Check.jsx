import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { getEndpoints, predict } from '../api';
import { usePage } from '../hooks';
import { assessment, errorMessage, percent } from '../state';
import { Badge } from '../ui';
import { PageHead } from './parts';

const USUAL_LIMIT = 2048; // MAX_PAYLOAD_SIZE can change it, so the server's 413 decides

export default function Check() {
  usePage('Check a statement', 'Classify one SQL statement or input value.');
  const [query, setQuery] = useState('');
  const [endpoint, setEndpoint] = useState('unknown');
  const [endpoints, setEndpoints] = useState([]);
  const [scan, setScan] = useState({ phase: 'idle' });
  const request = useRef(0);
  const view = assessment(scan);

  useEffect(() => { getEndpoints().then(setEndpoints).catch(() => setEndpoints([])); }, []);

  // any edit makes the old verdict, and any answer still on its way, about something else
  const edit = (change) => (event) => {
    request.current += 1;
    change(event.target.value);
    setScan({ phase: 'idle' });
  };
  const run = async (event) => {
    event.preventDefault();
    if (!query.trim()) return;
    const mine = ++request.current;
    setScan({ phase: 'loading' });
    try {
      const result = await predict(query, endpoint);
      if (request.current === mine) setScan({ phase: 'result', result });
    } catch (error) {
      if (request.current === mine) setScan({ phase: 'error', message: errorMessage(error) });
    }
  };
  const result = scan.phase === 'result' ? scan.result : null;
  const scores = Object.entries(result?.individual_probabilities ?? {});

  return (
    <>
      <PageHead title="Check a statement" />
      <p className="max-w-[65ch] text-muted">
        This classifies text. It does not send anything to a database. The text you submit is saved in the decision log as
        written, so leave out passwords and personal data.
      </p>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <form onSubmit={run} className="panel grid content-start gap-4 p-5">
          <label className="label">Statement or input value
            <textarea value={query} onChange={edit(setQuery)} rows={8} required spellCheck={false}
              aria-describedby="length-note" className="field font-mono font-normal" />
          </label>
          <p id="length-note" className={`-mt-2 font-mono text-xs ${query.length > USUAL_LIMIT ? 'font-semibold text-attack' : 'text-muted'}`}>
            {query.length} characters{query.length > USUAL_LIMIT && `, over the default limit of ${USUAL_LIMIT}. The API may reject it.`}
          </p>
          <label className="label">Endpoint it came from
            <select value={endpoint} onChange={edit(setEndpoint)} className="field font-normal">
              <option value="unknown">unknown</option>
              {endpoints.filter((name) => name !== 'unknown').map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
          </label>
          <button type="submit" className="btn btn-primary justify-self-start" disabled={scan.phase === 'loading' || !query.trim()}>
            {scan.phase === 'loading' ? 'Checking…' : 'Check statement'}
          </button>
        </form>

        <section className="panel self-start p-5" aria-live="polite">
          <h2 className="mb-3 text-base sm:text-base">Assessment</h2>
          <Badge tone={view.tone}>{view.label}</Badge>
          {scan.phase === 'idle' && <p className="mt-3 text-sm text-muted">Submit a statement to see its classification.</p>}
          {view.detail && <p role="alert" className="mt-3 text-sm font-semibold text-warn">{view.detail}</p>}
          {result && (
            <>
              <p className="mt-4 font-mono text-4xl font-semibold tabular-nums">{percent(view.probability)}</p>
              <p className="text-sm text-muted">attack probability</p>
              <dl className="mt-4 space-y-2 border-t border-line pt-4 text-sm">
                {[['Confidence in this verdict', percent(result.confidence)], ['Decided by', result.decided_by],
                  ['Latency', `${result.latency_ms.toFixed(0)} ms`], ['Model version', result.model_version],
                  result.prediction === 1 && ['Looks like', result.attack_type]].filter(Boolean).map(([term, value]) => (
                  <div key={term} className="flex justify-between gap-4">
                    <dt className="text-muted">{term}</dt>
                    <dd className="break-all text-right font-mono">{value}</dd>
                  </div>
                ))}
              </dl>
              {scores.length > 0 && (
                <div className="mt-4 border-t border-line pt-4">
                  <h3 className="mb-2 text-sm">Component scores</h3>
                  {scores.map(([name, value]) => (
                    <div key={name} className="mb-2">
                      <p className="flex justify-between text-xs"><span>{name}</span><span className="font-mono">{percent(value)}</span></p>
                      <div aria-hidden className="mt-1 h-1.5 rounded-full bg-line"><div className="h-full rounded-full bg-teal" style={{ width: percent(value) }} /></div>
                    </div>
                  ))}
                </div>
              )}
              <p className="mt-4">
                {result.id == null
                  ? <span className="text-sm font-semibold text-warn">The decision log could not be written, so this check was not saved.</span>
                  : <Link to={`/dashboard/decisions/${result.id}`} className="link text-sm">Open the logged decision</Link>}
              </p>
            </>
          )}
        </section>
      </div>
    </>
  );
}
