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
} from 'lucide-react';
import ThemeToggle from '../components/ThemeToggle';

const fadeUp = {
  hidden: { opacity: 0, y: 20 },
  show: { opacity: 1, y: 0, transition: { duration: 0.6, ease: [0.16, 1, 0.3, 1] } },
};

const stagger = {
  hidden: {},
  show: { transition: { staggerChildren: 0.1 } },
};

function Landing({ isLoggedIn }) {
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
