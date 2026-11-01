import { useState } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
  ShieldCheck,
  Image as ImageIcon,
  Drama,
  Film,
  UploadCloud,
  ListChecks,
  Sparkles,
  ArrowRight,
  CircleCheck,
  XCircle,
  Minus,
  MapPin,
} from 'lucide-react';
import InteractiveGlobe from '../components/InteractiveGlobe';
import ThemeToggle from '../components/ThemeToggle';

const fadeUp = {
  hidden: { opacity: 0, y: 20 },
  show: { opacity: 1, y: 0, transition: { duration: 0.6, ease: [0.16, 1, 0.3, 1] } },
};

const stagger = {
  hidden: {},
  show: { transition: { staggerChildren: 0.1 } },
};

// Every row here is something we can actually back up — see MODEL_CARD.md /
// the live /transparency page for DeepGuard's own column, and the 2026-10-26
// research session for the competitors' (live-tested where their upload flow
// allowed it, not assumed from marketing copy). "partial" / "unknown" are
// deliberate, not softened to a clean yes/no — a claim we can't verify isn't
// the same as a confirmed "no".
const COMPARISON_ROWS = [
  { label: 'Published accuracy with a real methodology', us: 'yes', zerogpt: 'no', hive: 'no', aiornot: 'partial' },
  { label: 'Discloses its own known limitations', us: 'yes', zerogpt: 'no', hive: 'no', aiornot: 'no' },
  { label: 'Checks C2PA Content Credentials', us: 'yes', zerogpt: 'no', hive: 'yes', aiornot: 'unknown' },
  { label: 'Reads EXIF camera/GPS metadata', us: 'yes', zerogpt: 'no', hive: 'unknown', aiornot: 'unknown' },
  { label: 'Names which generator likely made it', us: 'no', zerogpt: 'no', hive: 'yes', aiornot: 'no' },
  { label: 'Standalone fact-checking assistant', us: 'yes', zerogpt: 'no', hive: 'no', aiornot: 'no' },
  { label: 'Geolocation + Street View cross-check', us: 'yes', zerogpt: 'no', hive: 'no', aiornot: 'no' },
  { label: 'Downloadable evidence report (hash + PDF + QR)', us: 'yes', zerogpt: 'no', hive: 'no', aiornot: 'no' },
];

const STATUS = {
  yes: { Icon: CircleCheck, className: 'cmp-yes', note: 'Yes' },
  no: { Icon: XCircle, className: 'cmp-no', note: 'No' },
  partial: { Icon: Minus, className: 'cmp-partial', note: 'Claims it, no methodology shown' },
  unknown: { Icon: Minus, className: 'cmp-unknown', note: 'Not verified' },
};

// Illustrative only -- not real stored analyses. Real coordinates (so the
// globe places them correctly), explicitly labeled "Example" in the UI so
// this never reads as a fabricated real result.
const GLOBE_EXAMPLE_MARKERS = [
  { id: 'lahore', lat: 31.5204, lon: 74.3587, place: 'Lahore, Pakistan', note: 'EXIF GPS confirmed the visual estimate' },
  { id: 'paris', lat: 48.8566, lon: 2.3522, place: 'Paris, France', note: 'Visual estimate only — no EXIF present' },
  { id: 'nyc', lat: 40.7128, lon: -74.0060, place: 'New York, USA', note: 'Street View verification matched' },
  { id: 'tokyo', lat: 35.6762, lon: 139.6503, place: 'Tokyo, Japan', note: 'Visual estimate only — no EXIF present' },
  { id: 'capetown', lat: -33.9249, lon: 18.4241, place: 'Cape Town, South Africa', note: 'EXIF GPS confirmed the visual estimate' },
];

function ComparisonCell({ value, highlight }) {
  const { Icon, className, note } = STATUS[value];
  return (
    <td className={`cmp-cell ${className} ${highlight ? 'cmp-us-col' : ''}`}>
      <Icon size={18} />
      <span className="cmp-note">{note}</span>
    </td>
  );
}

function Landing({ isLoggedIn }) {
  const [activeMarker, setActiveMarker] = useState(GLOBE_EXAMPLE_MARKERS[0]);

  return (
    <div className="landing-page">
      <motion.nav
        className="landing-nav"
        initial={{ opacity: 0, y: -16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5 }}
      >
        <div className="wrap">
          <div className="landing-nav-brand">
            <span className="brand-mark"><ShieldCheck size={22} strokeWidth={2} /></span>DeepGuard
          </div>
          <div className="landing-nav-links">
            <ThemeToggle />
            <Link to="/pricing" className="nav-btn">Pricing</Link>
            <Link to="/transparency" className="nav-btn">Model Transparency</Link>
            {isLoggedIn ? (
              <Link to="/dashboard" className="nav-btn nav-btn-primary">Go to Dashboard</Link>
            ) : (
              <>
                <Link to="/login" className="nav-btn">Log In</Link>
                <Link to="/signup" className="nav-btn nav-btn-primary">Sign Up Free</Link>
              </>
            )}
          </div>
        </div>
      </motion.nav>

      <header className="hero">
        <div className="wrap">
          <motion.div
            className="hero-badge"
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: 0.1 }}
          >
            <span className="pulse-dot" /> Powered by a trained detection model — not a guess
          </motion.div>

          <motion.h1
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.65, delay: 0.2 }}
          >
            Know what's <span className="grad">real</span>.<br />Before you share it.<span className="cursor" />
          </motion.h1>

          <motion.p
            className="hero-subtitle"
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.32 }}
          >
            Upload an image or video and get an instant verdict — backed by real
            computer-vision models trained to spot AI-generated content,
            face-swaps, and deepfakes, with a visual explanation of what the
            model actually saw.
          </motion.p>

          <motion.div
            className="hero-cta"
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.42 }}
          >
            <Link to={isLoggedIn ? '/dashboard' : '/signup'} className="cta-btn cta-btn-primary">
              {isLoggedIn ? 'Analyze Something' : 'Start Scanning Free'} <ArrowRight size={15} />
            </Link>
            <a href="#how-it-works" className="cta-btn cta-btn-secondary">See how it works</a>
          </motion.div>

          <motion.div
            className="stat-row"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.6, delay: 0.55 }}
          >
            <div className="stat">
              <div className="stat-value">93.5%</div>
              <div className="stat-label">Video verdict accuracy</div>
            </div>
            <div className="stat">
              <div className="stat-value">3</div>
              <div className="stat-label">Detection categories</div>
            </div>
            <div className="stat">
              <div className="stat-value">100%</div>
              <div className="stat-label">Real model, every scan</div>
            </div>
          </motion.div>
        </div>
      </header>

      <motion.section
        className="detects-section"
        variants={stagger}
        initial="hidden"
        whileInView="show"
        viewport={{ once: true, amount: 0.2 }}
      >
        <div className="wrap">
          <motion.div className="kick" variants={fadeUp}>Coverage</motion.div>
          <motion.h2 variants={fadeUp}>What it detects</motion.h2>
          <div className="detects-grid">
            <motion.div className="detect-card" variants={fadeUp}>
              <div className="detect-icon"><ImageIcon size={20} /></div>
              <h3>AI-Generated Images</h3>
              <p>Spot images produced by tools like Midjourney, DALL·E, or Stable Diffusion, vs. genuine photos.</p>
            </motion.div>
            <motion.div className="detect-card" variants={fadeUp}>
              <div className="detect-icon"><Drama size={20} /></div>
              <h3>Deepfakes &amp; Face-Swaps</h3>
              <p>Detect manipulated faces in video — trained on real face-swap and deepfake footage, evaluated frame-by-frame and across time.</p>
            </motion.div>
            <motion.div className="detect-card" variants={fadeUp}>
              <div className="detect-icon"><Film size={20} /></div>
              <h3>AI-Generated Video</h3>
              <p>Identify footage produced by generative video models rather than captured by a real camera.</p>
            </motion.div>
          </div>
        </div>
      </motion.section>

      <motion.section
        className="geo-showcase-section"
        initial={{ opacity: 0, y: 24 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true, amount: 0.15 }}
        transition={{ duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
      >
        <div className="wrap geo-showcase-wrap">
          <div className="geo-showcase-copy">
            <div className="kick">Geolocation</div>
            <h2>Where was this actually taken?</h2>
            <p>
              Combines the photo's embedded GPS data with a visual AI estimate, cross-checked
              against real Street View imagery when they disagree. Drag the globe, or click a pin
              for an example.
            </p>
            {activeMarker && (
              <div className="geo-showcase-card">
                <div className="geo-showcase-card-label">
                  <MapPin size={14} /> Example result
                </div>
                <div className="geo-showcase-card-place">{activeMarker.place}</div>
                <div className="geo-showcase-card-note">{activeMarker.note}</div>
              </div>
            )}
          </div>
          <div className="geo-showcase-globe">
            <InteractiveGlobe
              markers={GLOBE_EXAMPLE_MARKERS}
              activeMarker={activeMarker}
              onSelectMarker={setActiveMarker}
            />
          </div>
        </div>
      </motion.section>

      <motion.section
        className="compare-section"
        initial={{ opacity: 0, y: 24 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true, amount: 0.15 }}
        transition={{ duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
      >
        <div className="wrap">
          <div className="kick">Comparison</div>
          <h2>What sets DeepGuard apart</h2>
          <p className="compare-intro">
            Not a claim of higher accuracy — none of these publish enough to compare on that basis.
            This is what's actually verifiable: what each one discloses, and what each one does
            beyond a single yes/no guess.
          </p>
          <div className="compare-table-wrap">
            <table className="compare-table">
              <thead>
                <tr>
                  <th className="cmp-label-col">Feature</th>
                  <th className="cmp-us-col">DeepGuard</th>
                  <th>ZeroGPT</th>
                  <th>Hive</th>
                  <th>AI or Not</th>
                </tr>
              </thead>
              <tbody>
                {COMPARISON_ROWS.map((row) => (
                  <tr key={row.label}>
                    <td className="cmp-label-col">{row.label}</td>
                    <ComparisonCell value={row.us} highlight />
                    <ComparisonCell value={row.zerogpt} />
                    <ComparisonCell value={row.hive} />
                    <ComparisonCell value={row.aiornot} />
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="compare-footnote">
            Researched directly, not assumed — live-tested against each tool, with sources on our{' '}
            <Link to="/transparency">Model Transparency</Link> page.
          </p>
        </div>
      </motion.section>

      <motion.section
        className="how-section"
        id="how-it-works"
        variants={stagger}
        initial="hidden"
        whileInView="show"
        viewport={{ once: true, amount: 0.2 }}
      >
        <div className="wrap">
          <motion.div className="kick" variants={fadeUp}>Process</motion.div>
          <motion.h2 variants={fadeUp}>How it works</motion.h2>
          <div className="how-steps">
            <motion.div className="how-step" variants={fadeUp}>
              <div className="how-step-num"><UploadCloud size={19} /></div>
              <h3>Upload</h3>
              <p>Choose an image or video from your device.</p>
            </motion.div>
            <motion.div className="how-step" variants={fadeUp}>
              <div className="how-step-num"><ListChecks size={19} /></div>
              <h3>Pick what to check</h3>
              <p>Tell us exactly what you're checking for — the right model runs, not a generic guess.</p>
            </motion.div>
            <motion.div className="how-step" variants={fadeUp}>
              <div className="how-step-num"><Sparkles size={19} /></div>
              <h3>Get a real verdict</h3>
              <p>See the model's confidence and a heatmap showing exactly what influenced the decision.</p>
            </motion.div>
          </div>
        </div>
      </motion.section>

      <motion.section
        className="honesty-section"
        initial={{ opacity: 0, y: 24 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true, amount: 0.3 }}
        transition={{ duration: 0.6 }}
      >
        <div className="wrap">
          <div className="honesty-card">
            <h2>Built honestly, not oversold</h2>
            <p>
              Every verdict comes from a real, trained model — evaluated on held-out
              data with measured accuracy, not a black box. We'd rather tell you a
              model's limits than pretend it's perfect.
            </p>
          </div>
        </div>
      </motion.section>

      <motion.div
        className="final-cta"
        initial={{ opacity: 0, y: 20 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true, amount: 0.4 }}
        transition={{ duration: 0.6 }}
      >
        <div className="wrap">
          <h2>Ready to check something?</h2>
          <Link to={isLoggedIn ? '/dashboard' : '/signup'} className="cta-btn cta-btn-primary">
            {isLoggedIn ? 'Analyze Something' : 'Start Scanning Free'} <ArrowRight size={15} />
          </Link>
        </div>
      </motion.div>

      <footer className="landing-footer">
        DeepGuard — a media authenticity detector · real model, every scan
      </footer>
    </div>
  );
}

export default Landing;
