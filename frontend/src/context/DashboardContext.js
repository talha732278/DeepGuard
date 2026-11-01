import { createContext, useContext, useState, useCallback, useEffect } from 'react';
import { getMyUploads, getMyStats, getMyCredits, downloadReport, confirmVerdict, getErrorMessage } from '../api';

// Shared state for every authenticated dashboard page (Overview, Image/Video
// Checking, History, and the UserMenu) — fetched once in DashboardShell and
// consumed here instead of prop-drilling through the sidebar layout.
const DashboardContext = createContext(null);

export function DashboardProvider({ onLogout, children }) {
  const [stats, setStats] = useState(null);
  const [statsError, setStatsError] = useState('');
  const [statsLoading, setStatsLoading] = useState(true);
  const [credits, setCredits] = useState(null);
  const [history, setHistory] = useState([]);
  const [downloadingId, setDownloadingId] = useState(null);
  const [confirmingId, setConfirmingId] = useState(null);

  // Stats loading failure must never make UserMenu (and its only Log Out
  // control) disappear — surface an honest error instead of a silent,
  // permanently blank dashboard.
  const refreshStats = useCallback(async () => {
    setStatsLoading(true);
    // Credits ride along with every stats refresh, so every page that
    // already refreshes stats after a check (all of them do) also updates
    // the balance pill without a page reload. Kept in its own try so a
    // credits failure can never take down the stats it sits next to.
    const creditsPromise = (async () => {
      try {
        const res = await getMyCredits();
        setCredits(res.data);
      } catch (err) {}
    })();
    try {
      const res = await getMyStats();
      setStats(res.data);
      setStatsError('');
    } catch (err) {
      setStatsError(getErrorMessage(err, 'Could not load your account info.'));
    }
    await creditsPromise;
    setStatsLoading(false);
  }, []);

  const refreshHistory = useCallback(async () => {
    try {
      const res = await getMyUploads();
      setHistory(res.data);
    } catch (err) {}
  }, []);

  const handleDownloadReport = useCallback(async (id) => {
    setDownloadingId(id);
    try {
      const res = await downloadReport(id);
      const url = window.URL.createObjectURL(new Blob([res.data], { type: 'application/pdf' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = `deepguard_report_${id}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } finally {
      setDownloadingId(null);
    }
  }, []);

  const handleConfirmVerdict = useCallback(async (id, verdict) => {
    setConfirmingId(id);
    try {
      const res = await confirmVerdict(id, verdict);
      refreshHistory();
      refreshStats();
      return res.data;
    } finally {
      setConfirmingId(null);
    }
  }, [refreshHistory, refreshStats]);

  useEffect(() => {
    refreshStats();
    refreshHistory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Whether the account's plan includes a feature. Treated as available until
  // the account info has loaded (the server enforces it either way), so a
  // paid user never sees a lock flash by while the page loads.
  const hasFeature = useCallback(
    (feature) => !credits || !Array.isArray(credits.features) || credits.features.includes(feature),
    [credits],
  );

  const value = {
    stats, statsLoading, statsError, refreshStats, credits, hasFeature,
    history, refreshHistory,
    downloadingId, handleDownloadReport,
    confirmingId, handleConfirmVerdict,
    onLogout,
  };

  return <DashboardContext.Provider value={value}>{children}</DashboardContext.Provider>;
}

export function useDashboard() {
  const ctx = useContext(DashboardContext);
  if (!ctx) throw new Error('useDashboard must be used within a DashboardProvider');
  return ctx;
}
