import { usePage } from '../hooks';
import { repoFile } from '../repo';
import { percent } from '../state';
import { Badge } from '../ui';
import { LIVE, OLDER, RECIPE, SERVED_VS_CANDIDATES } from './data';

const Files = ({ names }) => (
  <p className="mt-3 text-sm text-muted">
    Source: {names.map((name, i) => (
      <span key={name}>{i > 0 && ', '}<a href={repoFile(`results/${name}`)} className="link">results/{name}</a></span>
    ))}
  </p>
);

/** A table of figures that scrolls inside its own box; the box takes focus so a keyboard can scroll it. */
const Table = ({ caption, head, rows }) => (
  <div className="panel overflow-x-auto" tabIndex={0} role="region" aria-label={caption}>
    <table className="w-full min-w-[34rem] text-sm">
      <caption className="sr-only">{caption}</caption>
      <thead className="border-b border-line">
        <tr>{head.map((cell, i) => <th key={cell} scope="col" className={`px-4 py-3 font-semibold ${i ? 'text-right' : 'text-left'}`}>{cell}</th>)}</tr>
      </thead>
      <tbody className="divide-y divide-line">
        {rows.map(([name, ...cells]) => (
          <tr key={name}>
            <th scope="row" className="px-4 py-2.5 text-left font-normal">{name}</th>
            {cells.map((cell, i) => <td key={i} className="px-4 py-2.5 text-right font-mono tabular-nums">{cell}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

export default function Benchmarks() {
  usePage('Benchmarks', 'What was measured for Aegis Sentinel, on which data, and what the served model does not do.');
  const { columns, gateWrong, rows } = SERVED_VS_CANDIDATES;
  return (
    <div className="wrap space-y-12 py-10">
      <header>
        <h1>Benchmarks</h1>
        <p className="mt-3 max-w-[65ch] text-muted">
          Research measurements, not a promise about your traffic. The model being served is older than the current
          training recipe, so their numbers are listed separately.
        </p>
      </header>

      <section>
        <h2>On real application captures, legitimate statements are flagged often</h2>
        <p className="mb-4 mt-2 max-w-[68ch]">
          Statements captured from running WordPress and Redmine instances, plus SQLMap and AI-written attacks against
          them. False positives are the share of distinct legitimate statements flagged. Without an allow-list or
          per-application training, neither model below is usable in block mode.
        </p>
        <Table caption="Live captures, served model and candidate5"
          head={['Application and model', 'Legitimate flagged', 'SQLMap caught', 'AI-written caught']}
          rows={LIVE.map((r) => [`${r.app}, ${r.name}`, percent(r.fpr), percent(r.sqlmap), percent(r.ai)])} />
        <Files names={['compare_candidate5_live.json']} />
      </section>

      <section>
        <h2>The served model and the candidates that did not replace it</h2>
        <p className="mb-4 mt-2 max-w-[68ch]">
          Seed 0, the same 9,592 benchmark rows and the same scoring path for every model. The served model is in
          <code> data/models/semantiguard</code>; the others are candidates.
        </p>
        <Table caption="Served model against candidates" head={['Measure', ...columns]}
          rows={[
            ['Promotion gate statements wrong, of 18', ...gateWrong],
            ...rows.map(([name, , values]) => [name, ...values.map((v) => `${v.toFixed(2)}%`)]),
          ]} />
        <div className="panel mt-4 p-5">
          <p><Badge tone="warn">No candidate was promoted</Badge></p>
          <p className="mt-2 max-w-[68ch]">
            The gate was fixed before training: every attack statement in it must be refused and every legitimate one
            allowed. All three candidates let <code>select name from users where id = 2; shutdown</code> through, as
            the served model also does, so the served model is unchanged.
          </p>
        </div>
        <Files names={['compare_candidate5.txt', 'compare_per_app.txt']} />
      </section>

      <section>
        <h2>The current training recipe, over five seeds</h2>
        <p className="mb-4 mt-2 max-w-[68ch]">
          Mean of five models trained from seeds 0 to 4 on the repository’s assembled dataset, about 49,900 test queries
          per seed. Payload families are split before variants are made. These are not the served model. Endpoint traffic
          and sessions are simulated.
        </p>
        <Table caption="Five-seed evaluation"
          head={['System', 'Accuracy', 'False positives', 'AI-written, unseen', 'Stacked caught']}
          rows={RECIPE.map((r) => [r.name, percent(r.accuracy), percent(r.fpr), percent(r.zeroDay), percent(r.stacked)])} />
        <p className="mt-3 max-w-[68ch] text-sm text-muted">
          Most of the performance comes from SQL-BERT. ModSecurity’s false positives are high partly because the normal
          traffic here is often whole SQL statements, which a web firewall is not designed to receive.
        </p>
        <Files names={['semantiguard_stacked.json']} />
      </section>

      <section>
        <h2>Older experiments, not rerun</h2>
        <p className="mb-4 mt-2 max-w-[68ch]">
          Measured on older code. Do not compare them with the tables above. On CSIC 2010, never trained on and mostly not
          SQL injection, {percent(OLDER.csic.detected)} of anomalous requests and {percent(OLDER.csic.fpr)} of normal ones
          were flagged.
        </p>
        <Table caption="Skeleton allow-list experiment, 80/20 split of distinct legitimate statements"
          head={['Application', 'Flagged, model alone', 'Flagged, with allow-list']}
          rows={OLDER.allowlist.map((r) => [r.app, percent(r.before), percent(r.after)])} />
        <p className="mt-3 max-w-[68ch] text-sm text-muted">An allow-list helps only for statement shapes it has learned. New shapes still go to the model.</p>
        <Files names={['csic2010.json', 'allowlist_eval.json']} />
      </section>
    </div>
  );
}
