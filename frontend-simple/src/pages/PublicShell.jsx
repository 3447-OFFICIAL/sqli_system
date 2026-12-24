import { useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router';
import { Menu, X } from 'lucide-react';
import { useAuth } from '../auth-context';
import { Brand, Main, SkipLink } from '../ui';
import { REPO } from '../repo';

const LINKS = [['/product', 'Product'], ['/demo', 'Demo'], ['/guides', 'Guides'], ['/benchmarks', 'Benchmarks'],
  ['/status', 'Status']];
const navClass = ({ isActive }) => `rounded px-2 py-2 text-sm font-semibold ${isActive
  ? 'text-teal underline decoration-2 underline-offset-8' : 'text-muted hover:text-ink'}`;

export default function PublicShell() {
  const { pathname } = useLocation();
  const { signedIn } = useAuth();
  const [openAt, setOpenAt] = useState(null); // the menu belongs to the page it was opened on
  const open = openAt === pathname;
  const toggle = useRef(null);

  const links = (
    <>
      {LINKS.map(([to, text]) => <NavLink key={to} to={to} className={navClass} onClick={() => setOpenAt(null)}>{text}</NavLink>)}
      <a href={REPO} className="rounded px-2 py-2 text-sm font-semibold text-muted hover:text-ink">Source</a>
    </>
  );

  return (
    <div className="flex min-h-screen flex-col">
      <SkipLink />
      <header className="border-b border-line bg-surface">
        <div className="wrap flex min-h-[4rem] items-center justify-between gap-4">
          <Brand />
          <nav aria-label="Main" className="hidden items-center gap-3 lg:flex">{links}</nav>
          <div className="flex items-center gap-2">
            <Link to={signedIn ? '/dashboard' : '/login'} className="btn btn-quiet">{signedIn ? 'Console' : 'Sign in'}</Link>
            <button ref={toggle} type="button" className="btn btn-quiet lg:hidden" aria-expanded={open} aria-controls="mobile-nav"
              onClick={() => setOpenAt(open ? null : pathname)}>
              {open ? <X size={18} aria-hidden /> : <Menu size={18} aria-hidden />}
              <span className="sr-only">Menu</span>
            </button>
          </div>
        </div>
        {open && (
          <nav id="mobile-nav" aria-label="Main" className="wrap grid gap-1 border-t border-line py-3 lg:hidden"
            onKeyDown={(event) => {
              if (event.key !== 'Escape') return;
              setOpenAt(null);
              toggle.current?.focus();
            }}>{links}</nav>
        )}
      </header>
      <Main className="flex-1"><Outlet /></Main>
      <footer className="mt-20 border-t border-line">
        <div className="wrap flex flex-wrap justify-between gap-4 py-8 text-sm text-muted">
          <p>Aegis Sentinel is a self-hosted research project on SQL injection detection.</p>
          <p className="flex flex-wrap gap-5">
            <Link to="/guides/quickstart" className="link">Self-hosting guide</Link>
            <a href={REPO} className="link">Source on GitHub</a>
          </p>
        </div>
      </footer>
    </div>
  );
}
