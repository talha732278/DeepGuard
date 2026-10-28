import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Landing from './Landing';

// three/@react-three/fiber ship source that CRA's bundled babel preset
// can't transform under Jest (modern class syntax, ESM-only entry points)
// -- same reasoning as mocking qrcode/react-leaflet elsewhere in this
// codebase: stub the component so tests exercise Landing's own markup/
// state around it, not the real WebGL library.
jest.mock('../components/InteractiveGlobe', () => ({
  __esModule: true,
  default: ({ markers, activeMarker, onSelectMarker }) => (
    <div data-testid="interactive-globe">
      {markers.map((m) => (
        <button key={m.id} onClick={() => onSelectMarker(m)}>{m.place}</button>
      ))}
      {activeMarker && <span>active:{activeMarker.id}</span>}
    </div>
  ),
}));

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

describe('Landing page — geolocation globe showcase', () => {
  it('renders the globe with example markers and a default active result', () => {
    renderPage();
    expect(screen.getByRole('heading', { name: 'Where was this actually taken?' })).toBeInTheDocument();
    expect(screen.getByTestId('interactive-globe')).toBeInTheDocument();
    expect(screen.getByText('Lahore, Pakistan', { selector: '.geo-showcase-card-place' })).toBeInTheDocument();
    expect(screen.getByText('EXIF GPS confirmed the visual estimate')).toBeInTheDocument();
  });

  it('updates the result card when a different marker is selected', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: 'Tokyo, Japan' }));
    expect(screen.getByText('Tokyo, Japan', { selector: '.geo-showcase-card-place' })).toBeInTheDocument();
    expect(screen.getByText('Visual estimate only — no EXIF present')).toBeInTheDocument();
  });

  it('labels the result as an example, not a real stored analysis', () => {
    renderPage();
    expect(screen.getByText('Example result')).toBeInTheDocument();
  });
});
