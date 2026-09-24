// Shared with backend/main.py's _validate_password_strength — keep both in
// sync if these rules ever change (same duplication pattern already used
// for the username rules: schemas.py's USERNAME_PATTERN vs. the JSX
// `pattern` prop on Signup's username input).
export const PASSWORD_RULES = [
  { key: 'length', label: '8+ characters', test: (pw) => pw.length >= 8 },
  { key: 'uppercase', label: 'Uppercase', test: (pw) => /[A-Z]/.test(pw) },
  { key: 'lowercase', label: 'Lowercase', test: (pw) => /[a-z]/.test(pw) },
  { key: 'number', label: 'Number', test: (pw) => /[0-9]/.test(pw) },
  { key: 'special', label: 'Special character', test: (pw) => /[^A-Za-z0-9]/.test(pw) },
];

export const isPasswordStrong = (password) => PASSWORD_RULES.every((rule) => rule.test(password));
