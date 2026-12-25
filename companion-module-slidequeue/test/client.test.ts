import { test, after } from 'node:test'
import assert from 'node:assert/strict'
import { spawn, type ChildProcess } from 'node:child_process'
import { existsSync } from 'node:fs'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { SlideQueueClient, type ConnectionStatus } from '../src/client.ts'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const PYTHON = process.env.SLIDEQUEUE_PYTHON ?? path.join(HERE, '..', '..', '.venv', 'Scripts', 'python.exe')
const FAKE = path.join(HERE, 'fake_slidequeue.py')
const skip = existsSync(PYTHON) ? false : `no Python at ${PYTHON} (set SLIDEQUEUE_PYTHON)`

const procs = new Set<ChildProcess>()
const clients = new Set<SlideQueueClient>()
after(() => {
	for (const c of clients) c.stop()
	for (const p of procs) p.kill()
})

/** Start the fake SlideQueue; resolves with the port it bound. */
function startFake(port = 0, token = ''): Promise<{ port: number; proc: ChildProcess }> {
	return new Promise((resolve, reject) => {
		const proc = spawn(PYTHON, ['-u', FAKE, String(port), token], { stdio: ['pipe', 'pipe', 'inherit'] })
		procs.add(proc)
		proc.on('exit', () => procs.delete(proc))
		let out = ''
		proc.stdout!.setEncoding('utf8')
		proc.stdout!.on('data', (d: string) => {
			out += d
			const m = /READY (\d+)/.exec(out)
			if (m) resolve({ port: Number(m[1]), proc })
		})
		proc.on('error', reject)
		proc.on('exit', (code) => reject(new Error(`fake SlideQueue exited (${code}) before READY: ${out}`)))
	})
}

function stopFake(proc: ChildProcess): Promise<void> {
	return new Promise((resolve) => {
		if (proc.exitCode !== null) return resolve()
		proc.once('exit', () => resolve())
		proc.kill()
	})
}

/** A port with nothing listening on it. */
function freePort(): Promise<number> {
	return new Promise((resolve) => {
		const s = net.createServer().listen(0, '127.0.0.1', () => {
			const { port } = s.address() as net.AddressInfo
			s.close(() => resolve(port))
		})
	})
}

async function waitFor(what: string, check: () => boolean, ms = 5000): Promise<void> {
	const end = Date.now() + ms
	while (!check()) {
		if (Date.now() > end) throw new Error(`timed out waiting for ${what}`)
		await new Promise((r) => setTimeout(r, 20))
	}
}

function makeClient(port: number, token = '', extra: { idleTimeoutMs?: number } = {}) {
	const events: any[] = []
	const statuses: ConnectionStatus[] = []
	const client = new SlideQueueClient(
		{ host: '127.0.0.1', port, token, retryDelaysMs: [50, 100], ...extra },
		{ onEvent: (e) => events.push(e), onStatus: (s) => statuses.push(s) },
	)
	clients.add(client)
	return { client, events, statuses }
}

test('receives the queue as soon as it connects', { skip }, async () => {
	const { port } = await startFake()
	const { client, events, statuses } = makeClient(port)
	client.start()
	await waitFor('state event', () => events.some((e) => e.type === 'state'))
	assert.equal(events.find((e) => e.type === 'state').queue.length, 3)
	assert.ok(statuses.some((s) => s.kind === 'ok'))
	client.stop()
})

test('arming a deck succeeds and comes back as a state event', { skip }, async () => {
	const { port } = await startFake()
	const { client, events } = makeClient(port)
	client.start()
	await waitFor('first state', () => events.length > 0)
	assert.deepEqual(await client.command('/deck/arm', { index: 1 }), { ok: true })
	await waitFor('deck 2 live', () => events.some((e) => e.type === 'state' && e.active_index === 1))
	client.stop()
})

test('next slide comes back as a slide event', { skip }, async () => {
	const { port } = await startFake()
	const { client, events } = makeClient(port)
	client.start()
	await waitFor('first state', () => events.length > 0)
	await client.command('/deck/arm', { index: 0 })
	assert.deepEqual(await client.command('/slide/next'), { ok: true })
	await waitFor('slide 2', () => events.some((e) => e.type === 'slide' && e.slide.current === 2))
	client.stop()
})

test('a command SlideQueue refuses resolves with its error, it does not throw', { skip }, async () => {
	const { port } = await startFake()
	const { client } = makeClient(port)
	assert.deepEqual(await client.command('/slide/next'), { ok: false, error: 'nothing live' })
})

test('a wrong token reports an authentication failure', { skip }, async () => {
	const { port } = await startFake(0, 'right-token')
	const { client, statuses } = makeClient(port, 'wrong-token')
	client.start()
	await waitFor('auth failure', () => statuses.some((s) => s.kind === 'auth_failed'))
	assert.equal(statuses.some((s) => s.kind === 'ok'), false)
	const res = await client.command('/slide/next')
	assert.equal(res.ok, false)
	assert.match(res.error ?? '', /token/i)
	client.stop()
})

test('the right token connects and commands work', { skip }, async () => {
	const { port } = await startFake(0, 'right-token')
	const { client, events } = makeClient(port, 'right-token')
	client.start()
	await waitFor('state event', () => events.some((e) => e.type === 'state'))
	assert.deepEqual(await client.command('/deck/arm', { index: 2 }), { ok: true })
	client.stop()
})

test('reconnects by itself when SlideQueue restarts', { skip }, async () => {
	const first = await startFake()
	const { client, events, statuses } = makeClient(first.port)
	client.start()
	await waitFor('first state', () => events.length === 1)
	await stopFake(first.proc)
	await waitFor('drop noticed', () => statuses.some((s) => s.kind === 'disconnected' || s.kind === 'unreachable'))
	await startFake(first.port)
	await waitFor('state after restart', () => events.filter((e) => e.type === 'state').length >= 2, 8000)
	assert.equal(statuses.at(-1)?.kind, 'ok')
	client.stop()
})

test('a command while SlideQueue is not running resolves with an error', async () => {
	const { client } = makeClient(await freePort())
	const res = await client.command('/slide/next')
	assert.equal(res.ok, false)
	assert.ok(res.error)
})

test('reports unreachable when nothing is listening', async () => {
	const { client, statuses } = makeClient(await freePort())
	client.start()
	await waitFor('unreachable', () => statuses.some((s) => s.kind === 'unreachable'))
	client.stop()
})

test('a stream that goes silent is dropped and reopened; stop() ends the retries', async () => {
	let connections = 0
	const sockets = new Set<net.Socket>()
	const silent = net.createServer((sock) => {
		connections++
		sockets.add(sock)
		sock.on('close', () => sockets.delete(sock))
		sock.on('error', () => {})
		sock.once('data', () => sock.write('HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n'))
	})
	await new Promise<void>((r) => silent.listen(0, '127.0.0.1', r))
	const { port } = silent.address() as net.AddressInfo

	const { client } = makeClient(port, '', { idleTimeoutMs: 150 })
	client.start()
	await waitFor('a second connection', () => connections >= 2)
	client.stop()
	await waitFor('sockets closed after stop', () => sockets.size === 0)
	const settled = connections
	await new Promise((r) => setTimeout(r, 400))
	assert.equal(connections, settled, 'no new connections after stop()')
	await new Promise<void>((r) => silent.close(() => r()))
})
