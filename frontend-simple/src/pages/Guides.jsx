import { Link } from 'react-router';
import { usePage } from '../hooks';
import { API_BASE } from '../api';

const GUIDES = [
  ['First-time setup', [['/guides/quickstart', 'Quickstart', 'Install, add the model, share one decision log and start the proxy in observe mode.']]],
  ['Day-to-day operation', [
    ['/guides/operating-modes', 'Operating modes', 'Read observe and block decisions, and decide when to enforce.'],
    ['/guides/decision-log', 'Decision log', 'Sources, outcome labels, review and what text is stored.'],
  ]],
];

export function GuideIndex() {
  usePage('Guides', 'Setup and operation guides for Aegis Sentinel.');
  return (
    <div className="wrap py-10">
      <h1>Guides</h1>
      {GUIDES.map(([group, items]) => (
        <section key={group} className="mt-10 grid gap-4 md:grid-cols-[14rem_1fr]">
          <h2 className="text-lg sm:text-xl">{group}</h2>
          <ul className="divide-y divide-line border-y border-line">
            {items.map(([to, name, text]) => (
              <li key={to}>
                <Link to={to} className="block py-5 hover:bg-surface">
                  <span className="block font-semibold text-teal underline underline-offset-4">{name}</span>
                  <span className="block text-muted">{text}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function Article({ title, description, next, children }) {
  usePage(title, description);
  return (
    <article className="wrap py-10">
      <p className="mb-3 text-sm"><Link to="/guides" className="link">All guides</Link></p>
      <h1>{title}</h1>
      <div className="prose-guide">{children}</div>
      <p className="mt-10 border-t border-line pt-5">Next: <Link to={next[0]} className="link">{next[1]}</Link></p>
    </article>
  );
}

export function Quickstart() {
  return (
    <Article title="Quickstart" description="Run Aegis Sentinel locally with the proxy in observe mode."
      next={['/guides/operating-modes', 'Operating modes']}>
      <p>This runs the API, the console and the MySQL proxy on one machine. You need Python 3.11, a compatible Node.js (20.19 or later, or 22.12 or later) and a MySQL server to protect.</p>

      <h2>1. Install</h2>
      <pre tabIndex={0}>{`python -m venv .venv
.venv\\Scripts\\activate        # Linux or macOS: source .venv/bin/activate
pip install -r requirements.txt
npm --prefix frontend-simple ci`}</pre>

      <h2>2. Provide the model</h2>
      <p>The trained model (about 420 MB) is not in git or in the Docker image. Put it in <code>data/models/semantiguard</code>, or point <code>AEGIS_MODEL_DIR</code> at it. The folder needs a <code>manifest.json</code>; a folder without one needs:</p>
      <pre tabIndex={0}>python -m semantiguard.manifest &lt;folder&gt;</pre>
      <p>The API refuses to start when the model is missing or differs from its manifest. <code>AEGIS_DETECTOR=ensemble</code> runs the older detector instead.</p>

      <h2>3. Share one decision log</h2>
      <p>Set the same <code>DATABASE_URL</code> in the terminal that runs the API and the one that runs the proxy. Without it both use a SQLite file in the repository.</p>
      <pre tabIndex={0}>{`$env:DATABASE_URL = "sqlite:///D:/aegis/decisions.db"   # PowerShell
export DATABASE_URL=sqlite:////var/lib/aegis/decisions.db  # bash`}</pre>

      <h2>4. Start the API and console</h2>
      <pre tabIndex={0}>{`uvicorn api.main:app --port 8000
npm --prefix frontend-simple run dev`}</pre>
      <p>The console is at <code>http://localhost:5173</code>, or at <code>http://localhost:8000/app/</code> from the API after <code>npm run build</code>. In development the sign-in is <code>admin</code>. Set <code>AEGIS_ADMIN_PASSWORD</code>, or use the one the API prints when it starts without it. With <code>AEGIS_ENV=production</code> you must set <code>SECRET_KEY</code> and <code>AEGIS_ADMIN_PASSWORD</code>. The API’s own reference is at <a className="link" href={`${API_BASE}/docs`}>{`${API_BASE}/docs`}</a> while the API is running (not in production).</p>

      <h2>5. Start the proxy in observe mode</h2>
      <pre tabIndex={0}>python -m semantiguard.proxy --listen 127.0.0.1:3307 --server 127.0.0.1:3306 --mode observe</pre>
      <p>Point the application at port 3307. The default mode is <code>observe</code>, which blocks nothing. Add <code>--mode block</code> only after you have reviewed the decisions.</p>

      <h2>Docker</h2>
      <p>The image serves the built console from the API on port 8000. The model is mounted from <code>data/models/semantiguard</code> (<code>AEGIS_MODEL_PATH</code>).</p>
      <pre tabIndex={0}>{`docker compose up -d --build
MYSQL_SERVER=host.docker.internal:3306 docker compose --profile proxy up -d`}</pre>
    </Article>
  );
}

export function OperatingModes() {
  return (
    <Article title="Operating modes" description="How to read observe and block mode decisions, and their limits."
      next={['/guides/decision-log', 'Decision log']}>
      <h2>Observe</h2>
      <p><code>--mode observe</code> forwards everything. A row labelled <strong>Would block</strong> was judged an attack; <strong>Would refuse</strong> means block mode would have refused it without a verdict.</p>
      <h2>Block</h2>
      <p><code>--mode block</code> returns an error for <strong>Blocked</strong> and <strong>Refused</strong> statements. MySQL does not receive them.</p>
      <h2>Before you enable blocking</h2>
      <ol>
        <li>Run observe mode long enough to cover your normal traffic, including scheduled jobs.</li>
        <li>Filter decisions to the proxy and to attacks and refusals. Read what was flagged.</li>
        <li>If legitimate statements are flagged, do not switch yet. Mark them, then use a per-application allow-list or training. The <Link to="/benchmarks" className="link">benchmarks</Link> show how often this happens on real applications.</li>
      </ol>
      <h2>Refusals that are not attack verdicts</h2>
      <ul>
        <li><strong>busy</strong>: the statement waited longer than the queue allows.</li>
        <li><strong>too large</strong> or <strong>size limit</strong>: it costs more to judge than the cap.</li>
        <li><strong>model unavailable</strong>: refused unless <code>--on-failure rules</code> lets signature rules decide.</li>
        <li><strong>unknown shape</strong>: <code>--strict</code> is on and the shape is not in the allow-list.</li>
      </ul>
      <h2>MySQL transport limits</h2>
      <ul>
        <li>TLS and compression between the application and the proxy are not supported. Run the proxy next to the application.</li>
        <li>Multi-statement queries (<code>a; b</code>) are switched off unless you pass <code>--allow-multi-statements</code>.</li>
        <li>Statements without a <code>/*sg session=…*/</code> tag are judged on their text alone.</li>
      </ul>
      <h2>Where the console gets the mode</h2>
      <p>The console has no live connection to the proxy’s settings. It shows the mode written on the newest proxy decision, with its time. After you restart the proxy, the display changes only once a new statement passes through.</p>
    </Article>
  );
}

export function DecisionLogGuide() {
  return (
    <Article title="Decision log" description="Decision sources, outcome labels, review and stored text."
      next={['/demo', 'Try the interactive demo']}>
      <h2>Two sources</h2>
      <ul>
        <li><strong>Proxy</strong>: a statement an application sent. The outcome says what was done with it.</li>
        <li><strong>Statement check</strong>: text an operator submitted in the console or to <code>/predict</code>. It is only classified, so it reads <strong>Judged an attack</strong> or <strong>No attack found</strong>.</li>
      </ul>
      <h2>Outcomes</h2>
      <dl>
        {[['Allowed', 'Forwarded to MySQL.'], ['Would block', 'Judged an attack in observe mode, and forwarded.'],
          ['Blocked', 'Judged an attack in block mode, and not forwarded.'],
          ['Would refuse / Refused', 'No verdict was reached. The reason is shown after the label.']].map(([term, meaning]) => (
          <div key={term} className="grid gap-1 border-b border-line py-2 sm:grid-cols-[14rem_1fr]">
            <dt className="font-semibold">{term}</dt>
            <dd>{meaning}</dd>
          </div>
        ))}
      </dl>
      <h2>Review</h2>
      <p>A row judged an attack or refused can be marked <strong>false positive</strong>, and unmarked. The mark queues it for a person. It does not change what the proxy allows or blocks.</p>
      <h2>What text is stored</h2>
      <ul>
        <li>Proxy statements have quoted strings and numbers replaced by <code>?</code> before they are written.</li>
        <li><code>--log-raw</code> turns that off and stores the statement as sent.</li>
        <li>Statement checks are stored exactly as submitted. Do not paste passwords or personal data into the checker.</li>
        <li>Rows are deleted after 30 days by default (<code>--retention-days</code> for the proxy, <code>AEGIS_RETENTION_DAYS</code> for the API).</li>
      </ul>
      <h2>What the console can see</h2>
      <p>The console loads the newest rows, at most 500 in one request. Search and counts cover only those loaded rows. An older row is still in the database but has no page in the console.</p>
    </Article>
  );
}
