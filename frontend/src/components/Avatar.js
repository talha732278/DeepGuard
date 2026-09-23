// Generated (not uploaded) avatar — an initial on a deterministic color
// pulled from the app's own accent palette, so no photo upload/storage is
// needed and every user still gets a visually distinct badge. Extracted
// from the old Dashboard.js so it can be reused by UserMenu's trigger too.
const AVATAR_COLORS = ['var(--pink)', 'var(--green)', 'var(--amber)'];

export const avatarFor = (email) => {
  const letter = (email || '?').charAt(0).toUpperCase();
  let hash = 0;
  for (let i = 0; i < (email || '').length; i++) hash = email.charCodeAt(i) + ((hash << 5) - hash);
  return { letter, color: AVATAR_COLORS[Math.abs(hash) % AVATAR_COLORS.length] };
};

function Avatar({ email, size = 44, fontSize = 17 }) {
  const { letter, color } = avatarFor(email);
  return (
    <div
      className="avatar-circle"
      style={{
        background: color,
        width: size,
        height: size,
        fontSize,
      }}
    >
      {letter}
    </div>
  );
}

export default Avatar;
