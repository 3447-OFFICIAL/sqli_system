import { Link } from 'react-router';
import { usePage } from '../hooks';
import { Wire } from '../ui';

const CAPABILITIES = [
  ['Observe mode', 'The proxy forwards every statement and records what it would have refused. Use it first, on real traffic, without risking the application.',
    ['/demo', 'See a would-block decision in the demo'], ['/guides/operating-modes', 'Operating modes guide']],
  ['Block mode', 'A statement judged an attack gets an error back and never reaches MySQL. Statements the proxy cannot judge, because it is busy, the statement is too large or the model is unavailable, are refused and labelled as refusals, not attacks.',
    ['/demo', 'See a blocked and a refused statement'], ['/guides/operating-modes', 'Operating modes guide']],
  ['Statement assessment', 'A signed-in operator can submit one statement and get a classification, the probability of attack and which component decided. It judges text only; no database traffic is involved.',
    ['/dashboard/check', 'Check a statement (sign-in needed)'], ['/guides/decision-log', 'What a check records']],
  ['Decision review', 'Proxy and statement-check decisions appear in one list, live. Open a row for its details and mark a wrong one as a false positive. A mark records feedback and never changes what is allowed.',
    ['/dashboard/decisions', 'Open decisions (sign-in needed)'], ['/guides/decision-log', 'Decision log guide']],
];

export default function Product() {
  usePage('Product', 'Observe mode, block mode, statement assessment and decision review in Aegis Sentinel.');
  return (
    <div className="wrap py-10">
      <h1>What Aegis Sentinel does</h1>
      <p className="mt-3 max-w-[62ch] text-lg text-muted">
        A detector for SQL injection, a MySQL proxy that applies it, and a console that shows what happened.
      </p>

      <section className="mt-10">
        <h2 className="mb-5">From application to database</h2>
        <Wire stage="forwarded" />
        <div className="mt-6 grid gap-4 md:grid-cols-[1fr_auto_1fr] md:items-center">
          <p className="panel p-4 text-sm">The proxy writes each decision to the <strong>decision log</strong>, the database named by <code>DATABASE_URL</code>.</p>
          <p aria-hidden className="text-center text-muted max-md:rotate-90">→</p>
          <p className="panel p-4 text-sm">The API reads the same log and streams new rows to the <strong>console</strong> about once a second.</p>
        </div>
        <p className="mt-3 text-sm text-muted">If the proxy and the API point at different databases, proxy rows never appear.</p>
      </section>

      <div className="mt-14 divide-y divide-line border-y border-line">
        {CAPABILITIES.map(([name, text, ...links]) => (
          <section key={name} className="grid gap-3 py-7 md:grid-cols-[14rem_1fr] md:gap-8">
            <h2 className="text-lg sm:text-xl">{name}</h2>
            <div>
              <p className="max-w-[65ch]">{text}</p>
              <p className="mt-3 flex flex-wrap gap-x-6 gap-y-2 text-sm">
                {links.map(([to, label]) => <Link key={label} to={to} className="link">{label}</Link>)}
              </p>
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
