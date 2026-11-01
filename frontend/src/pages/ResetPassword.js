import { useState } from 'react';
import { useSearchParams, Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import { resetPassword, getErrorMessage } from '../api';
import PasswordChecklist from '../components/PasswordChecklist';
import PasswordInput from '../components/PasswordInput';
import { isPasswordStrong } from '../utils/passwordRules';

function ResetPassword() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get('token');
  const [newPassword, setNewPassword] = useState('');
  const [confirmNewPassword, setConfirmNewPassword] = useState('');
  const [error, setError] = useState('');
  const [success, setSuccess] = useState(false);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    if (newPassword !== confirmNewPassword) {
      setError("New password and confirmation don't match.");
      return;
    }
    setLoading(true);
    try {
      await resetPassword(token, newPassword);
      setSuccess(true);
    } catch (err) {
      setError(getErrorMessage(err, 'Could not reset your password. Please try again.'));
    } finally {
      setLoading(false);
    }
  };

  if (!token) {
    return (
      <div className="auth-wrapper">
        <motion.div
          className="auth-card"
          initial={{ opacity: 0, y: 18, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: 0.45, ease: [0.16, 1, 0.3, 1] }}
        >
          <h1>Reset link missing</h1>
          <p className="subtitle">This password reset link is missing its token.</p>
          <p className="switch-link"><Link to="/forgot-password">Request a new link</Link></p>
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
        <h1>{success ? 'Password reset' : 'Choose a new password'}</h1>
        {error && <div className="error-message">{error}</div>}
        {success ? (
          <>
            <p className="subtitle">Your password has been reset successfully.</p>
            <p className="switch-link"><Link to="/login">Log in</Link></p>
          </>
        ) : (
          <form onSubmit={handleSubmit}>
            <PasswordInput
              placeholder="New password" value={newPassword}
              onChange={e => setNewPassword(e.target.value)} required
            />
            <PasswordChecklist password={newPassword} />
            <PasswordInput
              placeholder="Confirm new password" value={confirmNewPassword}
              onChange={e => setConfirmNewPassword(e.target.value)} required
            />
            <button type="submit" disabled={loading || !isPasswordStrong(newPassword)}>{loading ? 'Resetting…' : 'Reset password'}</button>
          </form>
        )}
      </motion.div>
    </div>
  );
}

export default ResetPassword;
