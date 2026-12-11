// Applies the theme chosen on this device before the first paint, so a forced
// theme never flashes the system one. A file rather than an inline script: the
// project keeps no inline JS. Same key and values as src/lib/theme.ts, which
// theme.test.ts checks.
try {
    const mode = localStorage.getItem('theme-mode');
    if (mode === 'light' || mode === 'dark') {
        document.documentElement.dataset.mode = mode;
    }
} catch {
    // Storage blocked: the system theme applies.
}
