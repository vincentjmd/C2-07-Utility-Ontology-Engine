import '@testing-library/jest-dom';
import { vi } from 'vitest';

// Mock scrollIntoView in JSDOM
if (typeof window !== 'undefined' && window.HTMLElement) {
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
}
if (typeof Element !== 'undefined' && Element.prototype) {
  Element.prototype.scrollIntoView = vi.fn();
}
