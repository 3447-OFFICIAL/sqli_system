import { useHealth, usePage } from '../hooks';
import { Badge } from '../ui';

const STATES = {
  checking: ['idle', 'Checking', 'Waiting for the API to answer.'],
  healthy: ['safe', 'Healthy', 'The API answered, a detector is loaded and the decision log can be read.'],
  unavailable: ['warn', 'Unavailable', 'The API answered but reports that its detector or decision log is not usable.'],
  unreachable: ['attack', 'Unreachable', 'No answer from the API. It may be stopped, or this page may be pointed at the wrong address.'],
};

export default function Status() {
  usePage('Instance status', 'Health of this Aegis Sentinel instance: API, detector and decision store.');
  const health = useHealth();
  const [tone, label, meaning] = STATES[health.state];
  return (
    <div className="wrap py-10">
      <h1>Instance status</h1>
      <p className="mt-3 max-w-[62ch] text-muted">
        This checks the API, its detector and its decision store through <code>GET /healthz</code>. It does not check the
        MySQL proxy or your database.
      </p>
      <section className="panel mt-8 max-w-2xl p-6" aria-live="polite">
        <p><Badge tone={tone}>{label}</Badge></p>
        <p className="mt-3">{meaning}</p>
        <dl className="mt-5 grid gap-3 border-t border-line pt-5 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-muted">Last successful check</dt>
            <dd className="font-mono">{health.lastOk ? new Date(health.lastOk).toLocaleString() : 'none since this page opened'}</dd>
          </div>
          {health.body && (
            <div>
              <dt className="text-muted">Detector and model version</dt>
              <dd className="break-all font-mono">{health.body.detector}, {health.body.model_version}</dd>
            </div>
          )}
        </dl>
        <button type="button" className="btn btn-quiet mt-5" onClick={health.retry} disabled={health.state === 'checking'}>
          Check again
        </button>
      </section>
    </div>
  );
}
