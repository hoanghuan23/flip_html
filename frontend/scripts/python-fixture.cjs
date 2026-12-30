const fs = require('node:fs');
const path = require('node:path');

function testPython(override) {
  if (override) return override;
  const windows = process.platform === 'win32';
  const venv = path.resolve(__dirname, '../../.venv', windows ? 'Scripts/python.exe' : 'bin/python');
  return fs.existsSync(venv) ? venv : (windows ? 'python' : 'python3');
}

async function stopBackend(child) {
  if (child.pid && child.exitCode === null && child.signalCode === null) {
    const exited = new Promise(resolve => child.once('exit', resolve));
    child.kill('SIGTERM');
    await exited;
  }
}

module.exports = {testPython, stopBackend};
