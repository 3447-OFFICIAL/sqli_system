import { Link } from 'react-router';
import { usePage } from '../hooks';
import { Badge, Wire } from '../ui';
import { SCENARIOS } from '../demo/fixtures';
import { outcome, sourceName } from '../state';

export default function Home() {
  usePage('Aegis Sentinel', 'A self-hosted MySQL proxy that judges each statement for SQL injection, with an operator console.');
  return (
    <>
      <section className="wrap grid gap-10 py-12 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] lg:items-center lg:py-20">
        <div>
          <h1 className="text-4xl sm:text-5xl">See what would be blocked before you block it</h1>
          <p className="mt-5 max-w-[52ch] text-lg leading-relaxed text-muted">
            Aegis Sentinel is a proxy that sits between your application and MySQL and judges each statement for SQL
            injection. You host it, watch its decisions, and choose when it starts refusing.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Link to="/demo" className="btn btn-primary">Try interactive demo</Link>
            <Link to="/guides/quickstart" className="btn btn-quiet">Self-hosting guide</Link>
          </div>
          <p className="mt-4 text-sm text-muted">
            Already running it? <Link to="/login" className="link">Sign in</Link>
          </p>
        </div>

        <figure className="on-dark min-w-0 overflow-hidden rounded-xl bg-graphite text-graphite-text">
          <figcaption className="flex flex-wrap items-center justify-between gap-2 border-b border-graphite-line px-5 py-3 text-sm">
            <span className="font-semibold">Decisions in the console</span>
            <span className="text-graphite-muted">Example activity, not live</span>
          </figcaption>
          <ul className="divide-y divide-graphite-line">
            {SCENARIOS.map(({ row }) => {
              const done = outcome(row);
              return (
                <li key={row.id} className="grid gap-2 px-5 py-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
                  <div className="min-w-0">
                    <p className="truncate font-mono text-[13px]">{row.query}</p>
                    <p className="text-xs text-graphite-muted">{sourceName(row.source)}, {row.endpoint}, {row.mode} mode</p>
                  </div>
                  <p><Badge tone={done.tone}>{done.label}</Badge></p>
                </li>
              );
            })}
          </ul>
        </figure>
      </section>

      <section className="border-y border-line bg-surface py-14">
        <div className="wrap">
          <h2>One hop between your application and the database</h2>
          <p className="mb-8 mt-3 max-w-[60ch] text-muted">
            Point the application at the proxy’s port instead of MySQL’s. No code change is needed. Each decision goes to
            a shared log that the console reads.
          </p>
          <Wire stage="forwarded" caption="The proxy does not support TLS or compression from the application, so run it on the same host or a trusted network." />
        </div>
      </section>

      <section className="wrap grid gap-10 py-16 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <h2>Start by observing</h2>
        <ol className="divide-y divide-line border-y border-line">
          {[['Observe', 'Everything is forwarded. What would have been refused is recorded, so nothing in your application breaks.'],
            ['Review', 'Read the recorded statements. Mark legitimate ones as false positives so you can count them.'],
            ['Block', 'Switch the proxy to block mode when the recorded decisions are ones you would accept.']].map(([step, text], index) => (
            <li key={step} className="grid gap-1 py-5 sm:grid-cols-[9rem_1fr] sm:gap-6">
              <h3>{index + 1}. {step}</h3>
              <p className="text-muted">{text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="wrap">
        <div className="panel grid gap-4 p-6 sm:p-8 md:grid-cols-[1fr_auto] md:items-center">
          <div>
            <h2>This is research software, and it has limits</h2>
            <p className="mt-2 max-w-[68ch] text-muted">
              On captured WordPress and Redmine traffic the served model flagged 28% and 37% of distinct legitimate
              statements. It is not usable in block mode on an application without an allow-list or per-application
              training.
            </p>
          </div>
          <Link to="/benchmarks" className="btn btn-quiet">Read the measurements</Link>
        </div>
      </section>
    </>
  );
}
