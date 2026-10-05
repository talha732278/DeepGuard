import { useCallback, useState } from 'react';
import { checkDuplicate } from '../api';

// Mirrors the backend's sha256_of_file() exactly: a plain SHA-256 over the
// raw file bytes, no transformation either side, so the hash computed here
// matches whatever /analyze/image or /analyze/video would compute from the
// same file. Returns null (rather than throwing) when the Web Crypto API
// isn't available (very old browser, or a non-secure context) — the
// duplicate check is a convenience, never a hard requirement for uploading.
async function sha256Hex(file) {
  if (!window.crypto?.subtle) return null;
  const buffer = await file.arrayBuffer();
  const digest = await window.crypto.subtle.digest('SHA-256', buffer);
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, '0')).join('');
}

// Shared by ImageCheck and VideoCheck: the active, upload-time half of
// duplicate-file detection (the historical half just flags hash collisions
// after the fact, in /me/stats). Hashes the file client-side and asks the
// backend whether this exact user has already analyzed these exact bytes
// under this exact detection_type *before* paying for real model
// inference — the actually-expensive part on this CPU-only setup.
export function useDuplicateCheck() {
  const [pendingDuplicate, setPendingDuplicate] = useState(null);
  const [checkingDuplicate, setCheckingDuplicate] = useState(false);

  // Returns true when the caller should proceed straight to analysis
  // (no duplicate found, or the check itself couldn't be made) and false
  // when it instead populated pendingDuplicate for a confirm prompt.
  const checkBeforeAnalyze = useCallback(async (file, mediaType, detectionType) => {
    setCheckingDuplicate(true);
    try {
      const hash = await sha256Hex(file);
      if (!hash) return true;
      const res = await checkDuplicate(hash, mediaType, detectionType);
      if (res.data.is_duplicate) {
        setPendingDuplicate({
          existingVerdict: res.data.existing_verdict,
          existingUploadedAt: res.data.existing_uploaded_at,
        });
        return false;
      }
      return true;
    } catch {
      // A failed duplicate check (network hiccup, etc.) should never block
      // a real upload — fail open.
      return true;
    } finally {
      setCheckingDuplicate(false);
    }
  }, []);

  const cancelDuplicate = useCallback(() => setPendingDuplicate(null), []);
  const clearDuplicate = useCallback(() => setPendingDuplicate(null), []);

  return { pendingDuplicate, checkingDuplicate, checkBeforeAnalyze, cancelDuplicate, clearDuplicate };
}
