// Shared primitives. Every status is said in words; colour only repeats it.
import { useEffect, useRef } from 'react';
import { Link, useLocation } from 'react-router';
import { outcome, percent, sourceName, when } from './state';

const TONE = {
  attack: 'border-attack/30 bg-attack-soft text-attack',
  safe: 'border-safe/30 bg-safe-soft text-safe',
  warn: 'border-warn/30 bg-warn-soft text-warn',
  error: 'border-warn/30 bg-warn-soft text-warn',
  idle: 'border-line bg-paper text-muted',
};

export const Badge = ({ tone = 'idle', children }) => (
  <span className={`inline-block whitespace-nowrap rounded border px-2 py-0.5 text-xs font-semibold ${TONE[tone]}`}>
    {children}
  </span>
);

export const Notice = ({ tone = 'warn', title, children, action, role = 'status' }) => (
  <div role={role} className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border px-4 py-3 text-sm ${TONE[tone]}`}>
    <div>
      {title && <p className="font-semibold">{title}</p>}
      {children}
    </div>
    {action}
  </div>
);

export const Brand = ({ to = '/' }) => (
  <Link to={to} className="flex items-center gap-2.5 text-base font-bold tracking-tight">
    <img src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" width="28" height="28" />
    Aegis Sentinel
  </Link>
);

/** <main> that takes focus and returns to the top when the route changes. */
export function Main({ children, className }) {
  const ref = useRef(null);
  const { pathname } = useLocation();
  const previous = useRef(pathname);
  useEffect(() => {
    if (previous.current === pathname) return;
    previous.current = pathname;
    window.scrollTo(0, 0);
    ref.current?.focus({ preventScroll: true });
  }, [pathname]);
  return <main id="content" ref={ref} tabIndex={-1} className={className}>{children}</main>;
}

export const SkipLink = () => (
  <a href="#content" className="sr-only z-50 rounded-md bg-ink px-4 py-2 text-white focus:not-sr-only focus:absolute focus:px-4 focus:py-2 focus:left-3 focus:top-3">
    Skip to content
  </a>
);

/**
 * Where the proxy sits, and what happened to one statement.
 * stage: null (no statement), 'forwarded', 'recorded' (forwarded and noted) or 'stopped'.
 */
export function Wire({ stage = null, caption }) {
  const node = (name, detail, strong) => (
    <div className={`rounded-lg border px-4 py-3 text-center ${strong ? 'border-teal bg-teal-soft' : 'border-line bg-surface'}`}>
      <p className="font-semibold">{name}</p>
      <p className="font-mono text-xs text-muted">{detail}</p>
    </div>
  );
  const leg = (open) => (
    <div aria-hidden className="flex items-center justify-center">
      <span className={`block h-8 w-0 border-l-2 md:h-0 md:w-full md:border-l-0 md:border-t-2 ${open ? 'border-teal' : 'border-dashed border-attack'}`} />
    </div>
  );
  return (
    <figure>
      <div className="grid md:grid-cols-[1fr_minmax(2rem,0.6fr)_1fr_minmax(2rem,0.6fr)_1fr] md:items-center">
        {node('Application', 'connects to :3307')}
        {leg(true)}
        {node('Aegis proxy', 'judges each statement', true)}
        {leg(stage !== 'stopped')}
        {node('MySQL', stage === 'stopped' ? 'never receives it' : 'listens on :3306')}
      </div>
      {caption && <figcaption className="mt-3 text-sm text-muted">{caption}</figcaption>}
    </figure>
  );
}

/** Decisions as a table that stacks on small screens. `to` makes each statement a link. */
export function DecisionList({ rows, to, caption }) {
  return (
    <table className="w-full table-fixed text-left text-sm">
      <caption className="sr-only">{caption}</caption>
      <thead className="border-b border-line text-muted max-md:sr-only">
        <tr>
          <th className="w-40 px-4 py-2 font-semibold">Time</th>
          <th className="px-4 py-2 font-semibold">Statement</th>
          <th className="w-52 px-4 py-2 font-semibold">What happened</th>
          <th className="w-24 px-4 py-2 text-right font-semibold">Attack prob.</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-line">
        {rows.map((row) => {
          const done = outcome(row);
          return (
            <tr key={row.id} className="max-md:grid max-md:grid-cols-[1fr_auto] max-md:gap-x-3 max-md:gap-y-1 max-md:px-4 max-md:py-3 md:hover:bg-paper">
              <td className="whitespace-nowrap font-mono text-xs tabular-nums text-muted max-md:order-3 md:px-4 md:py-3">{when(row.timestamp)}</td>
              <td className="min-w-0 max-md:order-1 max-md:col-span-2 md:px-4 md:py-3">
                {to ? (
                  <Link to={to(row)} title={row.query} className="block truncate font-mono text-[13px] underline decoration-line underline-offset-4 hover:decoration-teal">
                    {row.query || '(empty statement)'}
                  </Link>
                ) : <span title={row.query} className="block truncate font-mono text-[13px]">{row.query}</span>}
                <span className="text-xs text-muted">{sourceName(row.source)}, {row.endpoint}{row.review ? ', marked false positive' : ''}</span>
              </td>
              <td className="max-md:order-2 md:px-4 md:py-3"><Badge tone={done.tone}>{done.label}</Badge></td>
              <td className="whitespace-nowrap text-right font-mono text-xs tabular-nums max-md:order-4 md:px-4 md:py-3">
                <span className="text-muted md:hidden">attack prob. </span>{percent(row.probability)}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
