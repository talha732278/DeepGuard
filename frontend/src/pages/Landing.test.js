import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Landing from './Landing';

function renderPage() {
  return render(<MemoryRouter><Landing isLoggedIn={false} /></MemoryRouter>);
}

describe('Landing page — comparison table', () => {
  it('renders the comparison section with all four competitor columns', () => {
    renderPage();
    expect(screen.getByRole('heading', { name: 'What sets DeepGuard apart' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'DeepGuard' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'ZeroGPT' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Hive' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'AI or Not' })).toBeInTheDocument();
  });

  it('renders every comparison row label', () => {
    renderPage();
    expect(screen.getByText('Published accuracy with a real methodology')).toBeInTheDocument();
    expect(screen.getByText('Discloses its own known limitations')).toBeInTheDocument();
    expect(screen.getByText('Checks C2PA Content Credentials')).toBeInTheDocument();
    expect(screen.getByText('Reads EXIF camera/GPS metadata')).toBeInTheDocument();
    expect(screen.getByText('Names which generator likely made it')).toBeInTheDocument();
    expect(screen.getByText('Standalone fact-checking assistant')).toBeInTheDocument();
    expect(screen.getByText('Geolocation + Street View cross-check')).toBeInTheDocument();
    expect(screen.getByText('Downloadable evidence report (hash + PDF + QR)')).toBeInTheDocument();
  });

  it('is honest about the one row where DeepGuard is behind (generator attribution)', () => {
    renderPage();
    const row = screen.getByText('Names which generator likely made it').closest('tr');
    const cells = Array.from(row.querySelectorAll('td.cmp-cell'));
    // us, zerogpt, hive, aiornot in that order
    expect(cells[0]).toHaveClass('cmp-no');   // DeepGuard: not built yet
    expect(cells[2]).toHaveClass('cmp-yes');  // Hive: does this
  });

  it('marks the DeepGuard column as highlighted on every row', () => {
    renderPage();
    const usCells = document.querySelectorAll('td.cmp-us-col');
    expect(usCells.length).toBe(8); // one per comparison row
  });

  it('links to the Model Transparency page as the source for the comparison', () => {
    renderPage();
    const links = screen.getAllByRole('link', { name: 'Model Transparency' });
    expect(links.some((l) => l.getAttribute('href') === '/transparency')).toBe(true);
  });
});
