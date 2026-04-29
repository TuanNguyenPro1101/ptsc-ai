import { expect } from 'vitest';
import * as matchers from '@testing-library/jest-dom/matchers';

expect.extend(matchers);

class ResizeObserverMock {
	observe() {}
	unobserve() {}
	disconnect() {}
}

if (!globalThis.ResizeObserver) {
	globalThis.ResizeObserver = ResizeObserverMock as unknown as typeof ResizeObserver;
}

if (typeof HTMLElement !== 'undefined') {
	Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
		configurable: true,
		get() {
			return 1024;
		},
	});

	Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
		configurable: true,
		get() {
			return 768;
		},
	});

	Object.defineProperty(HTMLElement.prototype, 'offsetWidth', {
		configurable: true,
		get() {
			return 1024;
		},
	});

	Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
		configurable: true,
		get() {
			return 768;
		},
	});

	Object.defineProperty(HTMLElement.prototype, 'getBoundingClientRect', {
		configurable: true,
		value() {
			return {
				x: 0,
				y: 0,
				top: 0,
				left: 0,
				right: 1024,
				bottom: 768,
				width: 1024,
				height: 768,
				toJSON: () => ({}),
			};
		},
	});
}
