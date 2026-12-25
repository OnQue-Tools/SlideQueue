/**
 * End-to-end check of the PACKAGED module (pkg/main.js, what Companion imports).
 *
 * This test plays Companion's part of the module protocol (IPC messages over a forked
 * process): it registers the module, initialises it with a config pointing at the fake
 * SlideQueue, presses buttons through executeAction and watches the variables, the
 * feedbacks and the connection status the module reports back.
 *
 * Needs `npm run package` first (it skips otherwise). It does not touch a running
 * Companion or SlideQueue.
 */
import { test, after } from 'node:test'
import assert from 'node:assert/strict'
import { fork, spawn, type ChildProcess } from 'node:child_process'
import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.join(HERE, '..')
const PKG_MAIN = path.join(ROOT, 'pkg', 'main.js')
const PKG_MANIFEST = path.join(ROOT, 'pkg', 'companion', 'manifest.json')
const PYTHON = process.env.SLIDEQUEUE_PYTHON ?? path.join(ROOT, '..', '.venv', 'Scripts', 'python.exe')
const FAKE = path.join(HERE, 'fake_slidequeue.py')

const skip = !existsSync(PKG_MAIN)
	? 'pkg/main.js missing: run `npm run package` first'
	: !existsSync(PYTHON)
		? `no Python at ${PYTHON}`
		: false

const children = new Set<ChildProcess>()
after(() => {
	for (const c of children) c.kill()
})

function startFake(port = 0, token = ''): Promise<{ port: number; proc: ChildProcess }> {
	return new Promise((resolve, reject) => {
		const proc = spawn(PYTHON, ['-u', FAKE, String(port), token], { stdio: ['pipe', 'pipe', 'inherit'] })
		children.add(proc)
		let out = ''
		proc.stdout!.setEncoding('utf8')
		proc.stdout!.on('data', (d: string) => {
			out += d
			const m = /READY (\d+)/.exec(out)
			if (m) resolve({ port: Number(m[1]), proc })
		})
		proc.on('exit', (code) => reject(new Error(`fake SlideQueue exited (${code}): ${out}`)))
	})
}

/** Plays Companion: answers the module's calls and lets the test make calls into it. */
class FakeCompanion {
	readonly proc: ChildProcess
	readonly calls: Array<{ name: string; payload: any }> = []
	readonly vars: Record<string, unknown> = {}
	readonly feedbackValues: Record<string, unknown> = {}
	status: { status: string; message: string | null } | null = null
	output = ''
	#nextId = 1
	#pending = new Map<number, { resolve: (v: any) => void; reject: (e: Error) => void }>()

	constructor() {
		this.proc = fork(PKG_MAIN, [], {
			env: { ...process.env, MODULE_MANIFEST: PKG_MANIFEST, CONNECTION_ID: 'test-conn', VERIFICATION_TOKEN: 'test-token' },
			stdio: ['ignore', 'pipe', 'pipe', 'ipc'],
		})
		children.add(this.proc)
		this.proc.stdout!.on('data', (d) => (this.output += d))
		this.proc.stderr!.on('data', (d) => (this.output += d))
		this.proc.on('message', (msg: any) => this.#onMessage(msg))
	}

	#onMessage(msg: any): void {
		if (msg.direction === 'response') {
			const p = this.#pending.get(msg.callbackId)
			this.#pending.delete(msg.callbackId)
			const data = msg.payload ? JSON.parse(msg.payload) : undefined
			if (msg.success) p?.resolve(data)
			else p?.reject(new Error(JSON.stringify(data)))
			return
		}
		const payload = msg.payload ? JSON.parse(msg.payload) : undefined
		this.calls.push({ name: msg.name, payload })
		if (msg.name === 'setVariableValues') for (const v of payload.newValues) this.vars[v.id] = v.value
		if (msg.name === 'setVariableDefinitions') for (const v of payload.newValues ?? []) this.vars[v.id] = v.value
		if (msg.name === 'updateFeedbackValues') for (const v of payload.values) this.feedbackValues[v.id] = v.value
		if (msg.name === 'set-status') this.status = payload
		if (msg.callbackId) {
			this.proc.send({ direction: 'response', callbackId: msg.callbackId, success: true, payload: JSON.stringify({}) })
		}
	}

	call(name: string, payload: unknown): Promise<any> {
		const id = this.#nextId++
		return new Promise((resolve, reject) => {
			this.#pending.set(id, { resolve, reject })
			this.proc.send({ direction: 'call', name, payload: JSON.stringify(payload), callbackId: id })
		})
	}

	/** Init as an existing connection: with isFirstInit the module kit swaps in the default config (port 8760). */
	init(port: number, token: string) {
		assert.notEqual(port, 8760, 'never point the test at the real SlideQueue port')
		return this.call('init', {
			label: 'slidequeue',
			isFirstInit: false,
			config: { host: '127.0.0.1', port },
			secrets: { token },
			lastUpgradeIndex: -1,
			feedbacks: {},
			actions: {},
		})
	}

	press(actionId: string, options: Record<string, unknown> = {}) {
		// Safety: only ever press buttons while the module is talking to the fake SlideQueue.
		if (this.vars.machine_name !== 'Test PC') {
			throw new Error(`refusing to press ${actionId}: module is not connected to the fake SlideQueue`)
		}
		for (const c of this.calls) {
			if (c.name === 'saveConfig' && c.payload?.config?.port === 8760) {
				throw new Error(`refusing to press ${actionId}: module config was reset to port 8760`)
			}
		}
		return this.call('executeAction', {
			action: { id: `a-${actionId}`, controlId: 'bank-1', actionId, options, disabled: false, upgradeIndex: null },
			surfaceId: undefined,
		})
	}

	async waitFor(what: string, check: () => boolean, ms = 8000): Promise<void> {
		const end = Date.now() + ms
		while (!check()) {
			if (Date.now() > end) throw new Error(`timed out waiting for ${what}\nmodule output:\n${this.output}`)
			await new Promise((r) => setTimeout(r, 20))
		}
	}
}

test('the packaged module connects, shows the queue, arms decks and moves slides', { skip }, async () => {
	const fake = await startFake(0, 'show-token')
	const companion = new FakeCompanion()
	await companion.waitFor('register', () => companion.calls.some((c) => c.name === 'register'))
	await companion.init(fake.port, 'show-token')

	// Definitions arrive
	const names = companion.calls.map((c) => c.name)
	for (const n of ['setActionDefinitions', 'setFeedbackDefinitions', 'setVariableDefinitions', 'setPresetDefinitions']) {
		assert.ok(names.includes(n), `module sent ${n}`)
	}
	const presets = companion.calls.find((c) => c.name === 'setPresetDefinitions')!.payload.presets
	assert.ok(presets.length >= 12 + 6, `presets sent: ${presets.length}`)

	// Connected, queue visible, nothing live
	await companion.waitFor('status ok', () => companion.status?.status === 'ok')
	await companion.waitFor('deck names', () => companion.vars.deck_2_name === 'Keynote')
	assert.equal(companion.vars.slide_text, '–')
	assert.equal(companion.vars.deck_count, 3)
	assert.equal(companion.vars.machine_name, 'Test PC')

	// A "deck 2" button with its live highlight
	await companion.call('updateFeedbacks', {
		feedbacks: {
			fb_live2: { id: 'fb_live2', controlId: 'bank-2', feedbackId: 'deck_live', options: { deck: 2 }, isInverted: false, disabled: false, upgradeIndex: null },
			fb_any: { id: 'fb_any', controlId: 'bank-3', feedbackId: 'output_live', options: {}, isInverted: false, disabled: false, upgradeIndex: null },
		},
	})
	await companion.waitFor('deck 2 not lit', () => companion.feedbackValues.fb_live2 === false)

	// Press "arm deck 2"
	await companion.press('deck_arm', { deck: 2 })
	await companion.waitFor('Keynote live', () => companion.vars.live_deck_name === 'Keynote')
	assert.equal(companion.vars.slide_text, '1 / 10')
	assert.equal(companion.vars.next_deck_name, 'Awards')
	await companion.waitFor('deck 2 lit', () => companion.feedbackValues.fb_live2 === true)
	await companion.waitFor('output live lit', () => companion.feedbackValues.fb_any === true)

	// Next slide, previous slide
	await companion.press('slide_next')
	await companion.waitFor('slide 2', () => companion.vars.slide_text === '2 / 10')
	await companion.press('slide_next')
	await companion.press('slide_prev')
	await companion.waitFor('back to slide 2', () => companion.vars.slide_text === '2 / 10' && companion.vars.slide_current === 2)

	// Next deck
	await companion.press('deck_next')
	await companion.waitFor('Awards live', () => companion.vars.live_deck_name === 'Awards')
	await companion.waitFor('deck 2 unlit', () => companion.feedbackValues.fb_live2 === false)

	// A refused command is logged, not a crash
	await companion.press('deck_next') // end of playlist
	await companion.waitFor('refusal logged', () =>
		companion.calls.some((c) => c.name === 'log-message' && /end of playlist/.test(c.payload.message)),
	)

	// Disarm
	await companion.press('deck_disarm')
	await companion.waitFor('nothing live', () => companion.vars.slide_text === '–' && companion.feedbackValues.fb_any === false)

	// Arm again, then SlideQueue goes away: no stale "live" on the buttons
	await companion.press('deck_arm', { deck: 2 })
	await companion.waitFor('deck 2 lit again', () => companion.feedbackValues.fb_live2 === true)
	fake.proc.kill()
	await companion.waitFor('OFFLINE', () => companion.vars.slide_text === 'OFFLINE')
	await companion.waitFor('deck 2 unlit when offline', () => companion.feedbackValues.fb_live2 === false)
	assert.notEqual(companion.status?.status, 'ok')
	assert.equal(companion.vars.deck_2_name, 'Keynote', 'deck names stay while offline')

	// Settings screen has the token as a secret field
	const { fields } = await companion.call('getConfigFields', {})
	assert.deepEqual(
		fields.map((f: any) => [f.id, f.type]),
		[
			['info', 'static-text'],
			['host', 'textinput'],
			['port', 'number'],
			['token', 'secret-text'],
		],
	)

	await companion.call('destroy', {})
	companion.proc.kill()
})

test('changing the connection settings moves the module to the new SlideQueue', { skip }, async () => {
	const a = await startFake()
	const b = await startFake(0, 'b-token')
	const companion = new FakeCompanion()
	await companion.waitFor('register', () => companion.calls.some((c) => c.name === 'register'))
	await companion.init(a.port, '')
	await companion.waitFor('connected to A', () => companion.status?.status === 'ok' && companion.vars.deck_count === 3)

	assert.notEqual(b.port, 8760)
	await companion.call('updateConfigAndLabel', {
		label: 'slidequeue',
		config: { host: '127.0.0.1', port: b.port },
		secrets: { token: 'b-token' },
	})
	a.proc.kill() // if the module were still on A, it would now go offline
	await new Promise((r) => setTimeout(r, 300))
	await companion.waitFor('connected to B', () => companion.status?.status === 'ok' && companion.vars.slide_text === '–')
	await companion.press('deck_arm', { deck: 1 })
	await companion.waitFor('Opening live on B', () => companion.vars.live_deck_name === 'Opening')
	companion.proc.kill()
	b.proc.kill()
})

test('the packaged module reports a wrong token', { skip }, async () => {
	const fake = await startFake(0, 'right')
	const companion = new FakeCompanion()
	await companion.waitFor('register', () => companion.calls.some((c) => c.name === 'register'))
	await companion.init(fake.port, 'wrong')
	await companion.waitFor('auth failure status', () => companion.status?.status === 'authentication_failure')
	assert.match(companion.status!.message ?? '', /token/i)
	companion.proc.kill()
	fake.proc.kill()
})
