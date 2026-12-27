// Start from a JS action so the artifact client has the Actions runtime environment.
// Use the runner's Node binary even after the disk cleanup removes the tool cache.
const fs = require('node:fs')
const { spawn } = require('node:child_process')
const dir = process.env.RUNNER_TEMP + '/rom-monitor'
const uploader = process.env.GITHUB_WORKSPACE + '/rom-uploader/dist/upload/index.js'
fs.accessSync(uploader, fs.constants.R_OK)
fs.mkdirSync(dir, { recursive: true })
const log = fs.openSync(dir + '/monitor.log', 'a')
const worker = spawn('bash', ['monitor.sh', process.execPath, dir, uploader], {
  cwd: __dirname,
  detached: true,
  stdio: ['ignore', log, log]
})
worker.unref()
fs.closeSync(log)
