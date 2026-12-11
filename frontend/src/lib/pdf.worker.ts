// The pdf.js worker, behind the polyfills it needs on older Safari. Imports run
// in order, so the polyfills are in place before the worker's code runs.
import '#lib/pdf-polyfills.ts';
import 'pdfjs-dist/legacy/build/pdf.worker.min.mjs';
