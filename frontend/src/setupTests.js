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
