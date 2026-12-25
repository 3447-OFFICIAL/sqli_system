import { useEffect, useRef, useState } from 'react';
import '@fontsource-variable/space-grotesk';
import '@fontsource-variable/jetbrains-mono';
import './landing.css';
import { LAYERS, startScene } from './scene';

const REPO = 'https://github.com/3447-OFFICIAL/sqli_system';

// every line below describes something in this repository (see README.md and semantiguard/)
const FEATURES = [
  ['Decoding', 'URL and double-URL decoding plus Unicode NFKC, so disguised payloads are read in one form.'],
  ['Normaliser', 'Comments and null bytes are dealt with before anything is scored.'],
  ['Structure', '19 structural features taken from the sqlparse token stream.'],
  ['SQL-BERT', 'BERT with 847 added SQL tokens, pre-trained on 239,343 statements.'],
  ['Intent', '23 intent classes with a 128-dimension projection.'],
  ['Profiles', 'Per-endpoint Gaussian mixtures measure how far a query strays from the usual intent.'],
  ['Context', '12 session and HTTP features around each statement.'],
  ['Fusion', 'LightGBM on 160 features, blended 0.45 / 0.55 with SQL-BERT.'],
  ['Long queries', 'Overlapping windows past 128 tokens, so nothing hides beyond the cut.'],
  ['MySQL proxy', 'Runs inline between the application and the database.'],
  ['Allow-list', 'Optional query-shape list for applications you have onboarded.'],
  ['Console', 'Test statements and watch intercepts arrive over a live socket.'],
];

const STAGES = [
  ['Proxy', 'The statement arrives on the MySQL wire.'],
  ['Allow-list', 'A known, safe shape can pass here.'],
  ['Normaliser', 'Encodings and comments are stripped away.'],
  ['Structure', 'Token features describe the shape of the query.'],
  ['SQL-BERT', 'The model reads what the query is trying to do.'],
  ['Fusion', 'Both scores are blended into one verdict.'],
];

const SPECS = [
  ['Language model', 'bert-base-uncased, 847 added tokens'],
  ['Classifier', 'LightGBM over 160 features'],
  ['Intent classes', '23'],
  ['Structural features', '19'],
  ['Context features', '12'],
  ['Protocol', 'MySQL, inline proxy'],
  ['Default on model failure', 'Block'],
  ['API', 'FastAPI with a WebSocket alert stream'],
  ['Console', 'React and Vite'],
  ['Fallback detector', 'Rule filter, six classifiers, character LSTM'],
];

const NAV = [['about', 'About'], ['features', 'Features'], ['inline', 'Inline'], ['specs', 'Specs'], ['start', 'Start']];

// where the appliance sits when each section is centred; x is a share of half the screen width
const POSES = {
  top: { x: 0, y: 1.1, rx: -0.12, ry: -0.5, rz: -0.14, scale: 0.72, explode: 0 },
  about: { x: 0.5, y: 0, rx: 0.1, ry: -1.15, rz: 0.1, scale: 1, explode: 0 },
  features: { x: 0.68, y: 0, rx: 0.25, ry: 0.6, rz: -0.25, scale: 0.7, explode: 0 },
  layers: { x: 0.4, y: 0, rx: -0.35, ry: -1.0, rz: 0.04, scale: 0.78, explode: 1 },
  inline: { x: 0, y: 0.5, rx: 0, ry: 0, rz: 0, scale: 0.85, explode: 0 },
  specs: { x: -0.66, y: 0, rx: 0.15, ry: 0.9, rz: 0.18, scale: 0.72, explode: 0 },
  start: { x: 0, y: 1.05, rx: -0.2, ry: 6.28, rz: 0, scale: 0.55, explode: 0 },
};

function poseAt() {
  const middle = window.innerHeight / 2;
  const stops = Object.keys(POSES).map((id) => {
    const box = document.getElementById(id).getBoundingClientRect();
    // tall sections hold their pose while they fill the screen
    const centre = box.height > window.innerHeight * 1.5
      ? Math.min(Math.max(middle, box.top + middle), box.bottom - middle)
      : box.top + box.height / 2;
    return [centre, POSES[id]];
  });
  let next = stops.findIndex(([centre]) => centre >= middle);
  if (next < 0) next = stops.length - 1;
  const [a, from] = stops[Math.max(next - 1, 0)];
  const [b, to] = stops[next];
  const t = b === a ? 1 : Math.min(Math.max((middle - a) / (b - a), 0), 1);
  const eased = t * t * (3 - 2 * t);
  const pose = {};
  for (const k in to) pose[k] = from[k] + (to[k] - from[k]) * eased;
  if (window.innerWidth < 760) { // text takes the full width there, so the object stays behind its middle
    pose.x *= 0.25;
    pose.scale *= 0.66;
    pose.y += pose.explode; // opened layers move above the text
  }
  return pose;
}

export default function Landing() {
  const canvas = useRef(null);
  const marquee = useRef(null);
  const [stage, setStage] = useState(0);
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const before = document.title;
    document.title = 'Aegis Sentinel: SQL injection detection, inline';
    const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let stop;
    try {
      stop = startScene(canvas.current, poseAt, calm);
    } catch {
      canvas.current.hidden = true; // no WebGL: the page reads the same without the object
    }
    const onScroll = () => {
      setScrolled(window.scrollY > window.innerHeight * 0.4);
      const box = document.getElementById('layers').getBoundingClientRect();
      const done = -box.top / (box.height - window.innerHeight);
      setStage(Math.min(LAYERS - 1, Math.max(0, Math.floor(done * LAYERS))));
      if (marquee.current && !calm) {
        const at = marquee.current.parentElement.getBoundingClientRect().top;
        marquee.current.style.transform = `translateX(${(at - window.innerHeight / 2) * 0.6}px)`;
      }
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => {
      window.removeEventListener('scroll', onScroll);
      stop?.();
      document.title = before;
    };
  }, []);

  return (
    <div className="lp">
      <canvas ref={canvas} className="lp-canvas" aria-hidden="true" />

      <header className={`lp-nav${scrolled ? ' is-scrolled' : ''}`}>
        <a href="#top" className="lp-mark" aria-label="Aegis Sentinel, top of page">A;</a>
        <nav aria-label="Page">
          {NAV.map(([id, label]) => <a key={id} href={`#${id}`}>{label}</a>)}
        </nav>
        <a href="#console" className="lp-btn lp-btn-small">Console</a>
      </header>

      <main>
        <section id="top" className="lp-hero">
          <h1 className="lp-word">Aegis</h1>
          <p>SQL injection, read for what it means <span>and stopped before the database.</span></p>
          <a href="#about" className="lp-btn">Explore Aegis Sentinel</a>
        </section>

        <section id="about" className="lp-section lp-left">
          <div>
            <p className="lp-tag">About the system</p>
            <h2>A detector built for structure and intent.</h2>
            <p>Aegis Sentinel is a research project that judges a query by how it is built and what it tries to do,
              not by a list of signatures. Run it as an API, or put it inline as a MySQL proxy.</p>
          </div>
        </section>

        <section id="features" className="lp-section lp-left lp-features">
          <div>
            <p className="lp-tag">Features</p>
            <h2>What happens to a statement</h2>
            <ol>
              {FEATURES.map(([name, text], i) => (
                <li key={name}>
                  <span>{String(i + 1).padStart(2, '0')}</span>
                  <h3>{name}</h3>
                  <p>{text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="layers" className="lp-layers">
          <div className="lp-pin">
            <p className="lp-tag">Layer by layer</p>
            <h2>Opened up</h2>
            <ol>
              {STAGES.map(([name, text], i) => (
                <li key={name} className={i === stage ? 'is-on' : undefined}>
                  <h3>{name}</h3>
                  <p>{text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <div className="lp-marquee" aria-hidden="true"><p ref={marquee}>Precision in every query</p></div>

        <section id="inline" className="lp-section lp-centre">
          <div>
            <h2>Inline mode</h2>
            <p>Point the application at the proxy instead of the database. A statement judged to be an attack is
              refused; if the model cannot answer, the default is to refuse as well.</p>
            <pre aria-label="Command that starts the proxy">python -m semantiguard.proxy --listen 127.0.0.1:3307 --server 127.0.0.1:3306</pre>
          </div>
        </section>

        <section id="specs" className="lp-section lp-right">
          <div>
            <p className="lp-tag">Specifications</p>
            <h2>What it is made of</h2>
            <dl>
              {SPECS.map(([term, value]) => (
                <div key={term}><dt>{term}</dt><dd>{value}</dd></div>
              ))}
            </dl>
          </div>
        </section>

        <section id="start" className="lp-section lp-centre lp-start">
          <div>
            <h2>Run it yourself</h2>
            <p>It is self-hosted. Clone the repository, install the requirements and start the API.</p>
            <pre>uvicorn api.main:app --port 8000</pre>
            <p className="lp-actions">
              <a href={`${REPO}#-getting-started`} className="lp-btn">Read the guide</a>
              <a href="#console" className="lp-btn lp-btn-ghost">Open the console</a>
            </p>
          </div>
        </section>
      </main>

      <footer className="lp-foot">
        <span>Aegis Sentinel</span>
        <a href={REPO}>Source on GitHub</a>
      </footer>
    </div>
  );
}
