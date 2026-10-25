import { render, screen } from '@testing-library/react';
import FactCheckResult from './FactCheckResult';

describe('FactCheckResult', () => {
  it('renders nothing when there is no result', () => {
    const { container } = render(<FactCheckResult result={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders the verdict badge, explanation, and sources', () => {
    render(<FactCheckResult result={{
      verdict: 'SUPPORTED',
      explanation: 'Multiple sources confirm this.',
      sources: [{ title: 'Example Source', url: 'https://example.com', snippet: 'snippet text' }],
    }} />);

    expect(screen.getByText('SUPPORTED')).toBeInTheDocument();
    expect(screen.getByText('Multiple sources confirm this.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Example Source' })).toHaveAttribute('href', 'https://example.com');
    expect(screen.getByText(/not a definitive verdict/i)).toBeInTheDocument();
  });

  it('renders with no sources for an UNCERTAIN result', () => {
    render(<FactCheckResult result={{
      verdict: 'UNCERTAIN', explanation: 'No relevant sources were found.', sources: null,
    }} />);
    expect(screen.getByText('UNCERTAIN')).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });
});
