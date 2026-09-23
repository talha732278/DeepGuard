import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Transparency from './Transparency';
import { getModelTransparency } from '../api';

jest.mock('../api', () => ({
  getModelTransparency: jest.fn(),
}));

beforeEach(() => {
  getModelTransparency.mockReset();
  getModelTransparency.mockResolvedValue({ data: null });
  localStorage.clear();
});

function renderTransparency() {
  return render(
    <MemoryRouter>
      <Transparency />
    </MemoryRouter>
  );
}

test('links back to the public home page when logged out', () => {
  renderTransparency();
  const back = screen.getByText(/back home/i).closest('a');
  expect(back).toHaveAttribute('href', '/');
});

test('links back to the dashboard instead when logged in, since that\'s where the sidebar reaches this page from', () => {
  localStorage.setItem('token', 'fake-token');
  renderTransparency();
  const back = screen.getByText(/back to dashboard/i).closest('a');
  expect(back).toHaveAttribute('href', '/dashboard');
});
