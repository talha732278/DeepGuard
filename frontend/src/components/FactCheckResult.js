import { badgeClass } from '../utils/dashboardHelpers';

function FactCheckResult({ result }) {
  if (!result) return null;

  return (
    <div className="fact-check-result">
      <div className={`verdict-badge ${badgeClass(result.verdict)}`}>{result.verdict}</div>
      {result.explanation && <p className="fact-check-explanation">{result.explanation}</p>}
      {result.sources && result.sources.length > 0 && (
        <ul className="fact-check-sources">
          {result.sources.map((s, i) => (
            <li key={i}>
              <a href={s.url} target="_blank" rel="noopener noreferrer">{s.title}</a>
              {s.snippet && <span className="fact-check-source-snippet"> — {s.snippet}</span>}
            </li>
          ))}
        </ul>
      )}
      <p className="fact-check-disclaimer">
        AI-assisted analysis — check the sources yourself, not a definitive verdict.
      </p>
    </div>
  );
}

export default FactCheckResult;
