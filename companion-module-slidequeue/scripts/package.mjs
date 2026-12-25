// Build the Companion package (slidequeue-<version>.tgz) and check it really holds the module code.
//
// companion-module-build runs `npx webpack` through PowerShell on Windows. Where PowerShell
// script execution is disabled, npx.ps1 is blocked, and the tool still writes a .tgz with no
// main.js in it. So: allow scripts for this build process only (nothing system-wide changes),
// and refuse to call the build good unless pkg/main.js is there.
import { spawnSync } from 'node:child_process'
import { existsSync, readFileSync, rmSync, statSync } from 'node:fs'

const env = { ...process.env }
if (process.platform === 'win32') env.PSExecutionPolicyPreference = 'Bypass'

function run(cmd) {
	const r = spawnSync(cmd, { stdio: 'inherit', env, shell: true })
	if (r.status !== 0) process.exit(r.status ?? 1)
}

rmSync('dist', { recursive: true, force: true })
run('npx tsc -p tsconfig.build.json')
run('npx companion-module-build')

const main = 'pkg/main.js'
if (!existsSync(main) || statSync(main).size < 10_000) {
	console.error(`\nPACKAGE IS BROKEN: ${main} is missing or empty (the webpack step failed, see above).`)
	process.exit(1)
}
const { version } = JSON.parse(readFileSync('package.json', 'utf8'))
console.log(`\nOK: slidequeue-${version}.tgz (${main} ${statSync(main).size} bytes)`)
