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
            </tr>
          </thead>
          <tbody>
            {rows.map(([name, r]) => (
              <tr key={name} className={r.roc_auc_pct < 50 ? 'below-chance' : ''}>
                <td>{name.replace(/_/g, ' ')}</td>
                <td>{r.n_real} / {r.n_fake}</td>
                <td>{pct(r.accuracy_pct)}</td>
                <td>{r.roc_auc_pct}</td>
              </tr>
            ))}
            <tr className="macro-row">
              <td>Macro average</td>
              <td>—</td>
              <td>{pct(model.macro_avg_accuracy_pct)}</td>
              <td>{model.macro_avg_roc_auc_pct}</td>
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
                <em> worse</em> than a coin flip on that generator. After the 2026-10 retrain the
                AI-generated-video model is well above chance on most generators, but still near
                chance on the image-to-video ("i2v") ones: those start from a real photo, and almost
                all of its training data is text-to-video.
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
