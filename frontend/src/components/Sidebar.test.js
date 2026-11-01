import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Sidebar from './Sidebar';

function renderSidebar(props = {}) {
  return render(
    <MemoryRouter initialEntries={['/dashboard']}>
      <Sidebar {...props} />
    </MemoryRouter>
  );
}

test('renders all nav items, including Model Transparency', () => {
  renderSidebar();
  expect(screen.getByText('Dashboard')).toBeInTheDocument();
  expect(screen.getByText('Image Checking')).toBeInTheDocument();
  expect(screen.getByText('Video Checking')).toBeInTheDocument();
  expect(screen.getByText('Geolocation')).toBeInTheDocument();
  expect(screen.getByText('History')).toBeInTheDocument();
  expect(screen.getByText('Plans & Credits')).toBeInTheDocument();
  expect(screen.getByText('Account & Billing')).toBeInTheDocument();
  expect(screen.getByText('Team')).toBeInTheDocument();
  expect(screen.getByText('Model Transparency')).toBeInTheDocument();
});

test('marks the current route active', () => {
  renderSidebar();
  expect(screen.getByText('Dashboard').closest('a')).toHaveClass('active');
  expect(screen.getByText('History').closest('a')).not.toHaveClass('active');
});

test('calls onNavigate when a link is clicked (used to close the mobile drawer)', () => {
  const onNavigate = jest.fn();
  renderSidebar({ onNavigate });
  fireEvent.click(screen.getByText('History'));
  expect(onNavigate).toHaveBeenCalled();
});
