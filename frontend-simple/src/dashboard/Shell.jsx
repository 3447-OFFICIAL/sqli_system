import { Link, NavLink, Outlet } from 'react-router';
import { Activity, List, LayoutDashboard, ScanSearch } from 'lucide-react';
import { useAuth } from '../auth-context';
import { Brand, Main, SkipLink } from '../ui';

const LINKS = [
  ['/dashboard', 'Overview', <LayoutDashboard size={16} aria-hidden />],
  ['/dashboard/decisions', 'Decisions', <List size={16} aria-hidden />],
  ['/dashboard/check', 'Check a statement', <ScanSearch size={16} aria-hidden />],
  ['/dashboard/system', 'System', <Activity size={16} aria-hidden />],
];

export default function DashboardShell() {
  const { signOut } = useAuth();
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
      <SkipLink />
      <header className="on-dark bg-graphite text-graphite-text lg:sticky lg:top-0 lg:flex lg:h-screen lg:flex-col">
        <div className="flex items-center justify-between gap-3 px-4 py-4">
          <Brand to="/dashboard" />
          <button type="button" onClick={() => signOut()} className="text-sm font-semibold underline underline-offset-4 lg:hidden">Sign out</button>
        </div>
        <nav aria-label="Console" className="grid grid-cols-2 gap-1 px-2 pb-2 lg:block lg:space-y-1">
          {LINKS.map(([to, text, icon]) => (
            <NavLink key={to} to={to} end={to === '/dashboard'}
              className={({ isActive }) => `flex items-center gap-2.5 whitespace-nowrap rounded-md px-3 py-2.5 text-sm font-semibold ${isActive ? 'bg-graphite-light text-white shadow-[inset_0_-2px_0_#86c7c0] lg:shadow-[inset_3px_0_0_#86c7c0]' : 'text-graphite-muted hover:text-white'}`}>
              {icon} {text}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto hidden space-y-3 border-t border-graphite-line px-5 py-4 text-sm lg:block">
          <Link to="/" className="block text-graphite-muted hover:text-white">Public site</Link>
          <Link to="/guides" className="block text-graphite-muted hover:text-white">Guides</Link>
          <button type="button" onClick={() => signOut()} className="font-semibold underline underline-offset-4">Sign out</button>
        </div>
      </header>
      <Main className="min-w-0 px-4 py-6 sm:px-8"><div className="mx-auto max-w-5xl space-y-6"><Outlet /></div></Main>
    </div>
  );
}
