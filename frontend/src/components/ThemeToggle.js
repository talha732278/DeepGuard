import { useState } from 'react';
import { Sun, Moon } from 'lucide-react';
import { getStoredTheme, setStoredTheme } from '../utils/theme';

function ThemeToggle({ className = '' }) {
  const [theme, setTheme] = useState(getStoredTheme());

  const toggle = () => {
    const next = theme === 'light' ? 'dark' : 'light';
    setStoredTheme(next);
    setTheme(next);
  };

  return (
    <button
      type="button"
      className={`theme-toggle-btn ${className}`}
      onClick={toggle}
      aria-label={theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme'}
      title={theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme'}
    >
      {theme === 'light' ? <Moon size={16} /> : <Sun size={16} />}
    </button>
  );
}

export default ThemeToggle;
