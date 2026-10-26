import { render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { DashboardProvider } from '../context/DashboardContext';

// Shared test harness for any dashboard page component — wraps it in the
// same MemoryRouter + DashboardProvider nesting DashboardShell provides in
// the real app, so pages that call useDashboard() work under test too.
export function renderWithProviders(ui, { onLogout = jest.fn(), route = '/dashboard' } = {}) {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <DashboardProvider onLogout={onLogout}>{ui}</DashboardProvider>
    </MemoryRouter>
  );
}

export const emptyStats = {
  email: 'user@example.com',
  username: 'testuser',
  member_since: '2026-01-01T00:00:00',
  total_scans: 0,
  images_checked: 0,
  videos_checked: 0,
  video_checks_by_type: { deepfake: 0, ai_generated: 0 },
  verdict_breakdown: { image: {}, deepfake_faceswap: {}, ai_generated_video: {}, fact_check: {} },
  uploads_with_exif: 0,
  uploads_with_c2pa: 0,
  self_confirmed_count: 0,
  average_confidence: null,
  format_breakdown: {},
  most_common_format: null,
  scans_over_time: [],
  duplicate_files: [],
  fact_checks_today: 0,
  fact_checks_daily_limit: 10,
  fact_checks_total: 0,
  geolocations_total: 0,
  geolocation_mismatches: 0,
  verifications_today: 0,
  verifications_daily_limit: 10,
};

export function makeFile(name, type) {
  return new File(['dummy content'], name, { type });
}
