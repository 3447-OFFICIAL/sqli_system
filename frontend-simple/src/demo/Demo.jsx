import { useRef, useState } from 'react';
import { Link } from 'react-router';
import { usePage } from '../hooks';
import { kind, outcome, percent } from '../state';
import { Badge, Wire } from '../ui';
import { SCENARIOS } from './fixtures';

export default function Demo() {
  usePage('Interactive demo', 'Walk through four simulated proxy decisions. No account, API or database needed.');
  const [selected, setSelected] = useState(SCENARIOS[0].id);
  const [ran, setRan] = useState(null);
  const result = useRef(null);
  const scenario = SCENARIOS.find((item) => item.id === selected);
  const shown = ran === selected;
  const done = outcome(scenario.row);
  const refused = kind(scenario.row).includes('refuse');

  const run = (event) => {
    event.preventDefault();
    setRan(selected);
    requestAnimationFrame(() => result.current?.focus());
  };
  const reset = () => {
    setRan(null);
    setSelected(SCENARIOS[0].id);
  };

  return (
    <div className="wrap py-10">
      <h1>Interactive demo</h1>
      <p className="mt-3 max-w-[60ch] text-muted">
        Four situations the proxy can be in. Pick one and run it. Everything here is bundled with the page: it takes no
        SQL from you, calls no API and records nothing.
      </p>

      <div className="mt-8 grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <form onSubmit={run} className="panel self-start p-5">
          <fieldset>
            <legend className="mb-3 flex w-full items-center justify-between gap-3 font-semibold">
              Scenario <Badge>Simulated data</Badge>
            </legend>
            <div className="grid gap-2">
              {SCENARIOS.map((item) => (
                <label key={item.id} className={`flex cursor-pointer gap-3 rounded-md border p-3 ${selected === item.id ? 'border-teal bg-teal-soft' : 'border-line hover:border-muted'}`}>
                  <input type="radio" name="scenario" value={item.id} checked={selected === item.id}
                    onChange={() => { setSelected(item.id); setRan(null); }} className="mt-1 accent-teal" />
                  <span>
                    <span className="block text-sm font-semibold">{item.name}</span>
                    <span className="block text-sm text-muted">{item.summary}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <div className="mt-4 flex flex-wrap gap-2">
            <button type="submit" className="btn btn-primary">Run scenario</button>
            <button type="button" className="btn btn-quiet" onClick={reset}>Reset</button>
          </div>
        </form>

        <section ref={result} tabIndex={-1} aria-label="Result" aria-live="polite" className="panel min-w-0 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg sm:text-xl">{shown ? 'Decision' : 'Result'}</h2>
            <Badge>Simulated data</Badge>
          </div>
          {!shown ? (
            <div className="mt-4">
              <p className="mb-5 text-muted">Run the scenario to see what the proxy does with the statement and what it writes down.</p>
              <Wire />
            </div>
          ) : (
            <div className="mt-4 space-y-5">
              <p><Badge tone={done.tone}>{done.label}</Badge></p>
              <Wire stage={scenario.stage} />
              <p>{scenario.explanation}</p>
              <pre className="overflow-x-auto rounded-md bg-graphite p-4 font-mono text-[13px] text-graphite-text"><code>{scenario.row.query}</code></pre>
              <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-4">
                {[['Mode', scenario.row.mode], ['Decided by', scenario.row.decided_by],
                  ['Attack probability', refused ? 'not judged' : percent(scenario.row.probability)],
                  ['Sent to MySQL', scenario.row.blocked ? 'no' : 'yes']].map(([term, value]) => (
                  <div key={term}>
                    <dt className="text-muted">{term}</dt>
                    <dd className="font-mono font-semibold">{value}</dd>
                  </div>
                ))}
              </dl>
              <p className="border-t border-line pt-4 text-sm text-muted">{scenario.next}</p>
            </div>
          )}
        </section>
      </div>

      <div className="mt-10 flex flex-wrap items-center justify-between gap-4 border-t border-line pt-6">
        <p className="max-w-[55ch]">To see decisions on your own traffic, run the proxy in observe mode next to your application.</p>
        <Link to="/guides/quickstart" className="btn btn-primary">Open the self-hosting guide</Link>
      </div>
    </div>
  );
}
