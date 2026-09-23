import { useState, useRef, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { ChevronDown, Lock, LogOut } from 'lucide-react';
import Avatar from './Avatar';
import ThemeToggle from './ThemeToggle';
import { useDashboard } from '../context/DashboardContext';
import { changePassword, getErrorMessage } from '../api';

function UserMenu() {
  const { stats, statsError, onLogout } = useDashboard();
  const [open, setOpen] = useState(false);
  const [showPasswordForm, setShowPasswordForm] = useState(false);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmNewPassword, setConfirmNewPassword] = useState('');
  const [passwordChangeLoading, setPasswordChangeLoading] = useState(false);
  const [passwordChangeError, setPasswordChangeError] = useState('');
  const [passwordChangeSuccess, setPasswordChangeSuccess] = useState('');
  const menuRef = useRef(null);

  useEffect(() => {
    const onClickOutside = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onClickOutside);
    return () => document.removeEventListener('mousedown', onClickOutside);
  }, []);

  const handleLogout = () => {
    localStorage.removeItem('token');
    onLogout();
    window.location.href = '/login';
  };

  const handleChangePassword = async () => {
    setPasswordChangeError('');
    setPasswordChangeSuccess('');
    if (newPassword !== confirmNewPassword) {
      setPasswordChangeError("New password and confirmation don't match.");
      return;
    }
    setPasswordChangeLoading(true);
    try {
      await changePassword(currentPassword, newPassword);
      setPasswordChangeSuccess('Password updated successfully.');
      setCurrentPassword('');
      setNewPassword('');
      setConfirmNewPassword('');
    } catch (err) {
      setPasswordChangeError(getErrorMessage(err, 'Could not update your password. Please try again.'));
    }
    setPasswordChangeLoading(false);
  };

  return (
    <div className="user-menu" ref={menuRef}>
      <button type="button" className="user-menu-trigger" onClick={() => setOpen(!open)}>
        <Avatar email={stats?.email} size={32} fontSize={13} />
        <span className="user-menu-trigger-name">{stats ? `@${stats.username}` : 'Account'}</span>
        <ChevronDown size={14} className={`user-menu-chevron ${open ? 'open' : ''}`} />
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            className="user-menu-dropdown"
            initial={{ opacity: 0, y: -8, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -8, scale: 0.97 }}
            transition={{ duration: 0.15 }}
          >
            <div className="user-menu-header">
              <Avatar email={stats?.email} size={40} fontSize={15} />
              <div>
                <div className="user-menu-username">{stats ? `@${stats.username}` : 'Account info unavailable'}</div>
                <div className="user-menu-email">{stats ? stats.email : statsError}</div>
              </div>
            </div>

            <div className="user-menu-item user-menu-theme-row">
              <span>Theme</span>
              <ThemeToggle />
            </div>

            <button
              type="button"
              className="user-menu-item"
              onClick={() => {
                setShowPasswordForm(!showPasswordForm);
                setPasswordChangeError('');
                setPasswordChangeSuccess('');
              }}
            >
              <Lock size={15} />
              {showPasswordForm ? 'Cancel' : 'Change Password'}
            </button>

            <AnimatePresence>
              {showPasswordForm && (
                <motion.div
                  className="user-menu-password-form"
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: 'auto' }}
                  exit={{ opacity: 0, height: 0 }}
                >
                  <input
                    type="password"
                    placeholder="Current password"
                    value={currentPassword}
                    onChange={(e) => setCurrentPassword(e.target.value)}
                  />
                  <input
                    type="password"
                    placeholder="New password (min 8 characters)"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                  />
                  <input
                    type="password"
                    placeholder="Confirm new password"
                    value={confirmNewPassword}
                    onChange={(e) => setConfirmNewPassword(e.target.value)}
                  />
                  {passwordChangeError && <div className="error-message">{passwordChangeError}</div>}
                  {passwordChangeSuccess && <div className="profile-password-success">{passwordChangeSuccess}</div>}
                  <button
                    type="button"
                    className="btn"
                    onClick={handleChangePassword}
                    disabled={passwordChangeLoading || !currentPassword || !newPassword || !confirmNewPassword}
                  >
                    {passwordChangeLoading && <span className="spinner" />}
                    {passwordChangeLoading ? 'Updating...' : 'Update Password'}
                  </button>
                </motion.div>
              )}
            </AnimatePresence>

            <button type="button" className="user-menu-item user-menu-logout" onClick={handleLogout}>
              <LogOut size={15} />
              Log Out
            </button>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export default UserMenu;
