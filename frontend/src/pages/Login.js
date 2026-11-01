import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import { login, resendVerification, getErrorMessage } from '../api';
import PasswordInput from '../components/PasswordInput';

function Login({ onLogin }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [unverified, setUnverified] = useState(false);
  const [resendStatus, setResendStatus] = useState('');
  const navigate = useNavigate();

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setUnverified(false);
    setResendStatus('');
    try {
      await login(email, password);
      onLogin();
      navigate('/dashboard');
    } catch (err) {
      setError(getErrorMessage(err, 'Invalid email or password'));
      setUnverified(err.response?.status === 403);
    }
  };

  const handleResend = async () => {
    setResendStatus('');
    try {
      const res = await resendVerification(email);
      setResendStatus(res.data.detail);
    } catch (err) {
      setResendStatus(getErrorMessage(err, 'Could not resend the verification email.'));
    }
  };

  return (
    <div className="auth-wrapper">
      <motion.div
        className="auth-card"
        initial={{ opacity: 0, y: 18, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.45, ease: [0.16, 1, 0.3, 1] }}
      >
        <Link to="/" className="switch-link" style={{ display: 'block', marginBottom: 18 }}>← Back home</Link>
        <h1>Welcome back</h1>
        <p className="subtitle">Log in to check your images and videos</p>
        {error && <div className="error-message">{error}</div>}
        {unverified && (
          <button type="button" onClick={handleResend} style={{ marginBottom: 14 }}>
            Resend verification email
          </button>
        )}
        {resendStatus && <div className="error-message">{resendStatus}</div>}
        <form onSubmit={handleSubmit}>
          <input type="email" placeholder="Email" value={email} onChange={e => setEmail(e.target.value)} required />
          <PasswordInput placeholder="Password" value={password} onChange={e => setPassword(e.target.value)} required />
          <button type="submit">Log In</button>
        </form>
        <p className="switch-link"><Link to="/forgot-password">Forgot your password?</Link></p>
        <p className="switch-link">No account? <Link to="/signup">Sign up</Link></p>
      </motion.div>
    </div>
  );
}

export default Login;
