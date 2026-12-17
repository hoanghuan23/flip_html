const fs = require('node:fs');
const path = require('node:path');

function chromePath() {
  const configured = process.env.CHROME_PATH || process.env.PUPPETEER_EXECUTABLE_PATH;
  if (configured) return configured;

  const names = process.platform === 'win32'
    ? ['chrome.exe', 'msedge.exe']
    : ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome'];
  const candidates = [];
  for (const directory of (process.env.PATH || '').split(path.delimiter)) {
    if (directory) candidates.push(...names.map(name => path.join(directory, name)));
  }
  if (process.platform === 'win32') {
    for (const directory of [process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA]) {
      if (!directory) continue;
      candidates.push(path.join(directory, 'Google', 'Chrome', 'Application', 'chrome.exe'));
      candidates.push(path.join(directory, 'Microsoft', 'Edge', 'Application', 'msedge.exe'));
    }
  } else if (process.platform === 'darwin') {
    candidates.push('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome');
    candidates.push('/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge');
  } else {
    candidates.push('/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser');
  }
  const found = candidates.find(candidate => {
    try { return fs.statSync(candidate).isFile(); } catch { return false; }
  });
  if (!found) throw new Error('Không tìm thấy Chrome/Edge. Hãy đặt CHROME_PATH tới tệp trình duyệt.');
  return found;
}

module.exports = {chromePath};
