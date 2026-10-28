import { render, screen } from '@testing-library/react';
import App from './App';
import { badgeClass } from './utils/dashboardHelpers';

// three/@react-three/fiber ship source Jest/CRA's babel preset can't
// transform (see Landing.test.js) -- stub the component since App.js
// transitively renders Landing.js on the "/" route.
jest.mock('./components/InteractiveGlobe', () => ({
  __esModule: true,
  default: () => <div data-testid="interactive-globe" />,
}));

// App renders BrowserRouter internally; jsdom's default test URL is
// http://localhost/, so this exercises the "/" (Landing) route.
test('renders the landing page with the DeepGuard brand and hero heading', () => {
  render(<App />);
  // "DeepGuard" legitimately appears more than once (nav brand, comparison
  // table column header, footer) -- scope to the nav brand specifically.
  expect(screen.getByText('DeepGuard', { selector: '.landing-nav-brand' })).toBeInTheDocument();
  expect(screen.getByText(/Know what's/i)).toBeInTheDocument();
});

test('shows Log In and Sign Up links when logged out', () => {
  render(<App />);
  expect(screen.getByText('Log In')).toBeInTheDocument();
  expect(screen.getByText('Sign Up Free')).toBeInTheDocument();
});

describe('badgeClass — fact-check verdicts', () => {
  it('maps SUPPORTED to the real (green) class', () => {
    expect(badgeClass('SUPPORTED')).toBe('real');
  });
  it('maps CONTRADICTED to the fake (red) class', () => {
    expect(badgeClass('CONTRADICTED')).toBe('fake');
  });
  it('maps UNCLEAR to the uncertain (amber) class', () => {
    expect(badgeClass('UNCLEAR')).toBe('uncertain');
  });
});
