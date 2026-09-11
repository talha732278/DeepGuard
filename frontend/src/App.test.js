import { render, screen } from '@testing-library/react';
import App from './App';

// App renders BrowserRouter internally; jsdom's default test URL is
// http://localhost/, so this exercises the "/" (Landing) route.
test('renders the landing page with the AuthentiScan brand and hero heading', () => {
  render(<App />);
  expect(screen.getByText('AuthentiScan')).toBeInTheDocument();
  expect(screen.getByText(/Know what's/i)).toBeInTheDocument();
});

test('shows Log In and Sign Up links when logged out', () => {
  render(<App />);
  expect(screen.getByText('Log In')).toBeInTheDocument();
  expect(screen.getByText('Sign Up Free')).toBeInTheDocument();
});
