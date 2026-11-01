import { NavLink, Link } from 'react-router-dom';
import { ShieldCheck, LayoutDashboard, Image as ImageIcon, Film, AudioLines, History as HistoryIcon, ScanEye, CircleCheck, MapPin, Coins, UserCog, Users } from 'lucide-react';

const NAV_ITEMS = [
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/dashboard/image', label: 'Image Checking', icon: ImageIcon },
  { to: '/dashboard/video', label: 'Video Checking', icon: Film },
  { to: '/dashboard/audio', label: 'Audio Checking', icon: AudioLines },
  { to: '/dashboard/factcheck', label: 'Fact Check', icon: CircleCheck },
  { to: '/dashboard/geolocation', label: 'Geolocation', icon: MapPin },
  { to: '/dashboard/history', label: 'History', icon: HistoryIcon },
  { to: '/dashboard/plans', label: 'Plans & Credits', icon: Coins },
  { to: '/dashboard/account', label: 'Account & Billing', icon: UserCog },
  { to: '/dashboard/team', label: 'Team', icon: Users },
];

function Sidebar({ open, onNavigate }) {
  return (
    <aside className={`sidebar ${open ? 'open' : ''}`}>
      <Link to="/" className="sidebar-brand">
        <span className="brand-mark"><ShieldCheck size={22} strokeWidth={2} /></span>DeepGuard
      </Link>

      <nav className="sidebar-nav">
        {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) => `sidebar-nav-item ${isActive ? 'active' : ''}`}
            onClick={onNavigate}
          >
            <Icon size={18} />
            {label}
          </NavLink>
        ))}
        <Link
          to="/transparency"
          className="sidebar-nav-item"
          onClick={onNavigate}
        >
          <ScanEye size={18} />
          Model Transparency
        </Link>
      </nav>
    </aside>
  );
}

export default Sidebar;
