import { Link, useLocation } from 'react-router';
import { usePage } from '../hooks';
import { Wire } from '../ui';

export default function NotFound() {
  usePage('Page not found', 'Nothing is served at this address.');
  const { pathname } = useLocation();
  return (
    <div className="wrap py-14">
      <h1>This page does not exist</h1>
      <p className="mb-8 mt-3 text-muted">Nothing is served at <code className="break-all">{pathname}</code>.</p>
      <Wire stage="stopped" />
      <p className="mt-8 flex flex-wrap gap-3">
        <Link to="/" className="btn btn-primary">Go to the home page</Link>
        <Link to="/guides" className="btn btn-quiet">Browse the guides</Link>
        <Link to="/demo" className="btn btn-quiet">Try the demo</Link>
      </p>
    </div>
  );
}
