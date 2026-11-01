import { useState } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import { signup, resendVerification, getErrorMessage } from '../api';
import PasswordChecklist from '../components/PasswordChecklist';
import PasswordInput from '../components/PasswordInput';
import { isPasswordStrong } from '../utils/passwordRules';

function Signup() {
  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [signedUpEmail, setSignedUpEmail] = useState('');
  const [resendStatus, setResendStatus] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    try {
      await signup(email, username, password);
      setSignedUpEmail(email);
    } catch (err) {
      setError(getErrorMessage(err, 'Signup failed'));
    }
  };

  const handleResend = async () => {
    setResendStatus('');
    try {
      const res = await resendVerification(signedUpEmail);
      setResendStatus(res.data.detail);
    } catch (err) {
      setResendStatus(getErrorMessage(err, 'Could not resend the verification email.'));
    }
  };

  if (signedUpEmail) {
    return (
      <div className="auth-wrapper">
        <motion.div
          className="auth-card"
          initial={{ opacity: 0, y: 18, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: 0.45, ease: [0.16, 1, 0.3, 1] }}
        >
          <h1>Check your email</h1>
          <p className="subtitle">
            We sent a verification link to <strong>{signedUpEmail}</strong>. Click it to activate your account, then log in.
          </p>
          {resendStatus && <div className="error-message">{resendStatus}</div>}
          <button type="button" onClick={handleResend}>Resend verification email</button>
          <p className="switch-link">Already verified? <Link to="/login">Log in</Link></p>
        </motion.div>
      </div>
    );
  }

  return (
    <div className="auth-wrapper">
      <motion.div
        className="auth-card"
        initial={{ opacity: 0, y: 18, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.45, ease: [0.16, 1, 0.3, 1] }}
      >
        <Link to="/" className="switch-link" style={{ display: 'block', marginBottom: 18 }}>← Back home</Link>
        <h1>Create your account</h1>
        <p className="subtitle">Start detecting AI-generated content</p>
        {error && <div className="error-message">{error}</div>}
        <form onSubmit={handleSubmit}>
          <input type="email" placeholder="Email" value={email} onChange={e => setEmail(e.target.value)} required />
          <input
            type="text"
            placeholder="Username"
            value={username}
            onChange={e => setUsername(e.target.value)}
            minLength={3}
            maxLength={32}
            pattern="[A-Za-z0-9_]+"
            title="3-32 characters: letters, numbers, and underscores only"
            required
          />
          <PasswordInput placeholder="Password" value={password} onChange={e => setPassword(e.target.value)} required />
          <PasswordChecklist password={password} />
          <button type="submit" disabled={!isPasswordStrong(password)}>Sign Up</button>
        </form>
        <p className="switch-link">Already have an account? <Link to="/login">Log in</Link></p>
      </motion.div>
    </div>
  );
}

export default Signup;
