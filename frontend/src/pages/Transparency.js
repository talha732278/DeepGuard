import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import { ShieldCheck, ArrowLeft } from 'lucide-react';
import { getModelTransparency } from '../api';

function pct(n) {
  return `${n.toFixed(2)}%`;
}

function GeneratorTable({ title, model }) {
  const rows = Object.entries(model.per_generator).sort((a, b) => a[0].localeCompare(b[0]));
  // Only the AI-generated-video model's rows carry this field (added
  // 2026-10-26, after a real user-reported miss showed ROC-AUC alone
  // overstates what the production threshold actually catches) -- shown
  // only where it's real data, not a blank column on the other table.
  const hasCatchRate = rows.some(([, r]) => r.fake_caught_pct !== undefined);
  return (
    <div className="transparency-table-block">
      <h3>{title}</h3>
      <div className="transparency-table-wrap">
        <table>
          <thead>
            <tr>
              <th>Generator</th>
              <th>n (real / fake)</th>
              <th>Accuracy</th>
              <th>ROC-AUC</th>
              {hasCatchRate && <th>Fakes caught</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map(([name, r]) => (
              <tr key={name} className={r.roc_auc_pct < 50 ? 'below-chance' : ''}>
                <td>{name.replace(/_/g, ' ')}</td>
                <td>{r.n_real} / {r.n_fake}</td>
                <td>{pct(r.accuracy_pct)}</td>
                <td>{r.roc_auc_pct}</td>
                {hasCatchRate && <td>{r.fake_caught_pct != null ? pct(r.fake_caught_pct) : '—'}</td>}
              </tr>
            ))}
            <tr className="macro-row">
              <td>Macro average</td>
              <td>—</td>
              <td>{pct(model.macro_avg_accuracy_pct)}</td>
              <td>{model.macro_avg_roc_auc_pct}</td>
              {hasCatchRate && <td>—</td>}
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Transparency() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  // Reached from both the public Landing nav and the authenticated
  // dashboard's sidebar — "back" should return to whichever one the user
  // actually came from, not always the public home page.
  const isLoggedIn = !!localStorage.getItem('token');

  useEffect(() => {
    getModelTransparency()
      .then(res => setData(res.data))
      .catch(() => setError('Could not load model transparency data from the server.'));
  }, []);

  return (
    <div className="transparency-page">
      <div className="wrap transparency-inner">
        <Link to={isLoggedIn ? '/dashboard' : '/'} className="transparency-back">
          <ArrowLeft size={15} /> {isLoggedIn ? 'Back to Dashboard' : 'Back home'}
        </Link>

        <motion.div
          className="transparency-hero"
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5 }}
        >
          <div className="kick"><ShieldCheck size={14} style={{ marginRight: 6, verticalAlign: -2 }} />Model Transparency</div>
          <h1>How accurate is this, really?</h1>
          <p className="transparency-subtitle">
            Every number here is a measured result, including the ones that don't look good.
            We'd rather show you where these models actually struggle than only publish the
            flattering ones.
          </p>
        </motion.div>

        {error && <div className="error-message">{error}</div>}
        {!data && !error && <div className="transparency-loading">Loading real evaluation data…</div>}

        {data && (
          <>
            <section className="transparency-section">
              <div className="kick">In-distribution accuracy</div>
              <h2>Held-out evaluation, same data pool as training</h2>
              <p className="transparency-note">
                All CLEAN — each measured on a val set proven disjoint from what its model
                trained on. Full methodology in <code>MODEL_CARD.md</code>.
              </p>
              <p className="transparency-note">
                <strong>Gap, named explicitly:</strong> the cross-generator check below only
                covers the two video models. The AI-generated-image detector has no equivalent
                unseen-generator evaluation — no comparable held-out image benchmark has been
                sourced or run. Its number above is in-distribution only; don't read it as
                evidence the image model generalizes to generators it's never seen, the way the
                video numbers below are backed by a real check.
              </p>
              <div className="transparency-cards">
                {Object.values(data.in_distribution).map((m) => (
                  <div className="transparency-card" key={m.label}>
                    <div className="transparency-card-label">{m.label}</div>
                    <div className="transparency-card-value">{pct(m.accuracy_pct)}</div>
                    <div className="transparency-card-sub">
                      {m.roc_auc != null && <>ROC-AUC {m.roc_auc} · </>}n={m.n.toLocaleString()}
                    </div>
                    {m.metric && <div className="transparency-card-sub">{m.metric}</div>}
                  </div>
                ))}
              </div>
            </section>

            <section className="transparency-section">
              <div className="kick">Cross-generator generalization</div>
              <h2>DF26: modern generators, never trained on</h2>
              <p className="transparency-note">{data.df26_cross_generator.description}</p>
              <GeneratorTable
                title={data.df26_cross_generator.models.deepfake_faceswap.label}
                model={data.df26_cross_generator.models.deepfake_faceswap}
              />
              <GeneratorTable
                title={data.df26_cross_generator.models.ai_generated_video.label}
                model={data.df26_cross_generator.models.ai_generated_video}
              />
              <p className="transparency-note">
                ROC-AUC ≈ 50 is random chance. Rows below 50 mean the model's ranking is
                <em> worse</em> than a coin flip on that generator. The near-chance rows are
                specifically the <strong>open-weight</strong> image-to-video generators (Hunyuan,
                LTX, Wan 2.2's i2v modes) — they start from a real photo, and almost all of the
                model's training data is text-to-video. The commercial-API generators (Grok, Kling,
                Veo, Wan 2.6) are i2v-only in this benchmark too, and are nowhere near chance — "i2v"
                itself isn't the gap, those specific open-weight architectures are.
              </p>
              <p className="transparency-note">
                "Fakes caught" (above) is the number that matters for what you'll actually
                experience: ROC-AUC measures how well the model's scores rank fakes above real
                content across every possible cutoff, not what the one fixed threshold the live app
                uses actually flags. A generator can have strong ROC-AUC and still have real misses
                at that threshold — Veo 3.1's 93.3 ROC-AUC only translates to 76% of its fakes
                actually caught, which is why the threshold was recalibrated 2026-10-26 (0.5 → 0.4)
                after a real user-reported miss. See <code>MODEL_CARD.md</code> for the full
                calibration.
              </p>
            </section>
          </>
        )}

        <section className="transparency-section">
          <div className="kick">Out of scope</div>
          <h2>What DeepGuard can't detect</h2>
          <p className="transparency-note">
            <strong>Partial edits, such as an AI-generated object added to a real video.</strong> The
            AI-generated-video check was trained only on videos that are generated end to end, and it
            scores each frame as a whole. A real video with one inserted or AI-edited object will most
            likely come back REAL — nothing in DeepGuard locates <em>where</em> in a frame an edit is,
            and the heatmap shows where the model looked, not a map of edited regions.
          </p>
        </section>
      </div>
    </div>
  );
}

export default Transparency;
