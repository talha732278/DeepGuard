// Light/dark theme, persisted across the whole site (public pages + the
// authenticated dashboard) via one shared localStorage key. Dark is the
// site's original, unchanged default — nothing changes for a visitor who
// never touches the toggle.
const THEME_STORAGE_KEY = 'deepguard-theme';

export const getStoredTheme = () => {
  try {
    return localStorage.getItem(THEME_STORAGE_KEY) === 'light' ? 'light' : 'dark';
  } catch (err) {
    return 'dark';
  }
};

export const applyTheme = (theme) => {
  if (theme === 'light') {
    document.documentElement.setAttribute('data-theme', 'light');
  } else {
    document.documentElement.removeAttribute('data-theme');
  }
};

export const setStoredTheme = (theme) => {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch (err) {}
  applyTheme(theme);
};
