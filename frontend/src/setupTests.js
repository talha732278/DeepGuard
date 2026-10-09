// jest-dom adds custom jest matchers for asserting on DOM nodes.
// allows you to do things like:
// expect(element).toHaveTextContent(/react/i)
// learn more: https://github.com/testing-library/jest-dom
import '@testing-library/jest-dom';

// jsdom doesn't provide TextEncoder/TextDecoder globally, but react-router
// v7 requires them — polyfill from Node's built-in util module.
import { TextEncoder, TextDecoder } from 'util';
if (typeof global.TextEncoder === 'undefined') {
  global.TextEncoder = TextEncoder;
  global.TextDecoder = TextDecoder;
}

// jsdom doesn't implement IntersectionObserver, which Framer Motion's
// whileInView (used on Landing's scroll-reveal sections) requires.
if (typeof global.IntersectionObserver === 'undefined') {
  global.IntersectionObserver = class IntersectionObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

// jsdom's window.scrollTo exists but just logs a "not implemented" warning
// when called (Framer Motion's layout measurement touches it) — replace it
// with a real no-op instead.
window.scrollTo = () => {};

// jsdom's Blob/File implementation (this project's jsdom 16.7.0) has no
// arrayBuffer() method at all, which useDuplicateCheck needs to hash an
// uploaded file client-side before the active duplicate-file check — a
// real browser (and Node's own File/Blob) has had it for years. Polyfill
// via jsdom's own FileReader, which does exist, so tests exercise the
// same hash-then-check code path a real browser takes instead of silently
// hitting the "hashing failed, skip the check" fallback.
if (typeof Blob !== 'undefined' && typeof Blob.prototype.arrayBuffer !== 'function') {
  Blob.prototype.arrayBuffer = function () {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(reader.error);
      reader.readAsArrayBuffer(this);
    });
  };
}

// jsdom doesn't define window.crypto.subtle at all (confirmed empirically,
// not assumed — jest-environment-jsdom's "window" doesn't inherit Node's
// own global crypto the way a real browser or Node script would). Wire it
// to Node's real webcrypto implementation rather than a fake stub, so
// useDuplicateCheck's hashing produces genuine SHA-256 digests in tests
// too, not just in production.
if (!window.crypto) window.crypto = {};
if (!window.crypto.subtle) {
  // eslint-disable-next-line global-require
  const nodeSubtle = require('crypto').webcrypto.subtle;
  // Node 20's webcrypto (the version CI runs) rejects an ArrayBuffer created
  // in jsdom's realm -- which is what the FileReader polyfill above returns
  // -- with "2nd argument is not instance of ArrayBuffer". Re-wrap the bytes
  // in a Node-realm Uint8Array before digesting; the hash is unchanged.
  window.crypto.subtle = {
    digest: (algorithm, data) => nodeSubtle.digest(
      algorithm,
      ArrayBuffer.isView(data)
        ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength)
        : new Uint8Array(data),
    ),
  };
}
