import { useState } from 'react';
import { Outlet } from 'react-router-dom';
import { Menu, X } from 'lucide-react';
import Sidebar from './Sidebar';
import UserMenu from './UserMenu';
import CreditsPill from './CreditsPill';
import { DashboardProvider } from '../context/DashboardContext';

function DashboardShellInner({ sidebarOpen, setSidebarOpen }) {
  return (
    <div className="app-shell">
      <Sidebar open={sidebarOpen} onNavigate={() => setSidebarOpen(false)} />
      {sidebarOpen && <div className="sidebar-backdrop" onClick={() => setSidebarOpen(false)} />}

      <div className="app-shell-main">
        <div className="topbar">
          <button
            type="button"
            className="sidebar-toggle-btn"
            onClick={() => setSidebarOpen(!sidebarOpen)}
            aria-label="Toggle navigation menu"
          >
            {sidebarOpen ? <X size={20} /> : <Menu size={20} />}
          </button>
          <div className="console-statusbar">
            <span>DEEPGUARD CONSOLE</span>
            <span className="console-statusbar-detail">
              IMAGE MODEL <b>ONLINE</b> &nbsp;//&nbsp; DEEPFAKE/FACE-SWAP MODEL <b>ONLINE</b>
              &nbsp;//&nbsp; AI-GENERATED VIDEO MODEL <b>ONLINE</b>
            </span>
            <span className="console-statusbar-compact">All models <b>ONLINE</b></span>
          </div>
          <CreditsPill />
          <UserMenu />
        </div>

        <div className="app-shell-content">
          <Outlet />
        </div>
      </div>
    </div>
  );
}

function DashboardShell({ onLogout }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);

  return (
    <DashboardProvider onLogout={onLogout}>
      <DashboardShellInner sidebarOpen={sidebarOpen} setSidebarOpen={setSidebarOpen} />
    </DashboardProvider>
  );
}

export default DashboardShell;
