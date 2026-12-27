const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

module.exports = {
  testDir: __dirname,
  testMatch: 'reading.spec.cjs',
  outputDir: fs.mkdtempSync(path.join(os.tmpdir(), 'llm-textbook-review-')),
  workers: 1,
  reporter: 'list',
  use: {
    browserName: 'chromium',
    channel: 'chrome',
    headless: true,
    javaScriptEnabled: false,
    contextOptions: { reducedMotion: 'reduce' },
    trace: { mode: 'on', snapshots: false, screenshots: false, sources: false },
  },
};
