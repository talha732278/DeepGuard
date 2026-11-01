// Decorative stand-ins rendered under the blur on a locked panel. They are
// generic shapes, deliberately NOT derived from the user's file, so they
// look identical whatever the file contains and reveal nothing about it.
const Line = ({ w = '100%' }) => <div className="ph-line" style={{ width: w }} />;

export function EvidencePlaceholder() {
  return (
    <div>
      <div className="ph-bar-row">
        {Array.from({ length: 12 }, (_, i) => (
          <div key={i} className="ph-bar" style={{ opacity: 0.35 + ((i * 7) % 5) / 10 }} />
        ))}
      </div>
      <div className="ph-grid">
        {Array.from({ length: 6 }, (_, i) => <div key={i} className="ph-tile" />)}
      </div>
      <div className="ph-image" />
    </div>
  );
}

export function MetadataPlaceholder() {
  return (
    <div>
      {['38%', '52%', '44%', '60%', '34%', '48%'].map((w, i) => (
        <div key={i} className="ph-row"><Line w="26%" /><Line w={w} /></div>
      ))}
    </div>
  );
}

export function ProvenancePlaceholder() {
  return (
    <div>
      {['46%', '40%', '56%'].map((w, i) => (
        <div key={i} className="ph-row"><Line w="26%" /><Line w={w} /></div>
      ))}
    </div>
  );
}

export function HashPlaceholder() {
  return (
    <div className="ph-hash">
      9f2c4ab1e07d5c83a6b19d0e4f7a2c58b3d6e91f0a47c2d8e5b1f39a6c0d74e2
    </div>
  );
}
