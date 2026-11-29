import path from 'node:path';

// axe-core is loaded by file path, never imported.
const axePath = path.join('node_modules', 'axe-core', 'axe.min.js');

console.log(axePath);
