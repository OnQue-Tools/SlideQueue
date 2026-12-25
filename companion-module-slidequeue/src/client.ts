/**
 * Talks to SlideQueue's web remote (the same HTTP API its phone remote uses).
 *
 * - Live state: one long GET /events (Server-Sent Events). SlideQueue sends the full
 *   state as soon as the stream opens, then every change, and a ping every 15 s.
 * - Commands: POST /deck/arm, /slide/next, ... with a JSON body.
 * - Token (if SlideQueue has one) goes in the X-SlideQueue-Token header, never the URL.
 *
 * The stream reconnects by itself with a short back-off, and is dropped and reopened if
 * it goes silent for longer than SlideQueue's ping interval allows.
 */
import http from 'node:http'
import { SseParser } from './sse.ts'

export type ConnectionKind = 'connecting' | 'ok' | 'disconnected' | 'unreachable' | 'auth_failed' | 'error'

export interface ConnectionStatus {
	kind: ConnectionKind
	message?: string
}

export interface CommandResult {
	ok: boolean
	error?: string
}

export interface ClientOptions {
	host: string
	port: number
	token?: string
	/** Wait before each reconnect attempt; the last value repeats. */
	retryDelaysMs?: number[]
	/** Drop the stream after this long with no bytes (SlideQueue pings every 15 s). */
	idleTimeoutMs?: number
	commandTimeoutMs?: number
}

export interface ClientHandlers {
	onEvent(event: unknown): void
	onStatus(status: ConnectionStatus): void
}

const DEFAULT_RETRY_MS = [500, 1000, 2000, 5000]
const DEFAULT_IDLE_MS = 40_000
const CONNECT_TIMEOUT_MS = 5_000
const DEFAULT_COMMAND_MS = 12_000

const UNREACHABLE_CODES = new Set(['ECONNREFUSED', 'EHOSTUNREACH', 'ENETUNREACH', 'ENOTFOUND', 'EAI_AGAIN', 'ETIMEDOUT'])

export class SlideQueueClient {
	readonly #opts: ClientOptions
	readonly #handlers: ClientHandlers
	readonly #parser = new SseParser()
	#running = false
	#req: http.ClientRequest | null = null
	#retryTimer: NodeJS.Timeout | null = null
	#watchdog: NodeJS.Timeout | null = null
	#attempt = 0
	#lastStatus = ''

	constructor(opts: ClientOptions, handlers: ClientHandlers) {
		this.#opts = opts
		this.#handlers = handlers
	}

	get #where(): string {
		return `${this.#opts.host}:${this.#opts.port}`
	}

	get #tokenMessage(): string {
		return `SlideQueue at ${this.#where} refused the token. Check the token in this connection's settings.`
	}

	start(): void {
		if (this.#running) return
		this.#running = true
		this.#attempt = 0
		this.#status({ kind: 'connecting', message: `Connecting to SlideQueue at ${this.#where}` })
		this.#connect()
	}

	stop(): void {
		this.#running = false
		if (this.#retryTimer) clearTimeout(this.#retryTimer)
		this.#retryTimer = null
		const req = this.#req
		this.#req = null
		this.#clearWatchdog()
		req?.destroy()
	}

	/** Send one command. Never throws: failures come back as { ok: false, error }. */
	command(path: string, body: Record<string, unknown> = {}): Promise<CommandResult> {
		return new Promise((resolve) => {
			let settled = false
			const finish = (r: CommandResult) => {
				if (!settled) {
					settled = true
					resolve(r)
				}
			}
			const payload = JSON.stringify(body)
			const req = http.request(
				{
					host: this.#opts.host,
					port: this.#opts.port,
					path,
					method: 'POST',
					agent: false,
					timeout: this.#opts.commandTimeoutMs ?? DEFAULT_COMMAND_MS,
					headers: this.#headers({
						'Content-Type': 'application/json',
						'Content-Length': Buffer.byteLength(payload),
					}),
				},
				(res) => {
					let text = ''
					res.setEncoding('utf8')
					res.on('data', (d: string) => (text += d))
					res.on('error', (err) => finish({ ok: false, error: err.message }))
					res.on('end', () => {
						if (res.statusCode === 401) return finish({ ok: false, error: this.#tokenMessage })
						try {
							const j: unknown = JSON.parse(text)
							if (typeof j === 'object' && j !== null) {
								const r = j as { ok?: unknown; error?: unknown }
								if (r.ok === true) return finish({ ok: true })
								return finish({
									ok: false,
									error: typeof r.error === 'string' ? r.error : `SlideQueue answered HTTP ${res.statusCode}`,
								})
							}
						} catch {
							// fall through
						}
						finish({ ok: false, error: `SlideQueue answered HTTP ${res.statusCode}` })
					})
				},
			)
			req.on('timeout', () => req.destroy(new Error(`SlideQueue at ${this.#where} did not answer in time`)))
			req.on('error', (err) => finish({ ok: false, error: this.#describe(err) }))
			req.end(payload)
		})
	}

	// ------------------------------------------------------------------
	// Event stream
	// ------------------------------------------------------------------

	#connect(): void {
		if (!this.#running) return
		this.#parser.reset()
		const req = http.request({
			host: this.#opts.host,
			port: this.#opts.port,
			path: '/events',
			method: 'GET',
			agent: false,
			headers: this.#headers({ Accept: 'text/event-stream' }),
		})
		this.#req = req
		this.#armWatchdog(req, Math.min(CONNECT_TIMEOUT_MS, this.#idleMs), `No answer from SlideQueue at ${this.#where}`)

		req.on('response', (res) => {
			if (req !== this.#req) return void res.resume()
			if (res.statusCode === 401) {
				res.resume()
				this.#status({ kind: 'auth_failed', message: this.#tokenMessage })
				return this.#retry(req, true)
			}
			if (res.statusCode !== 200) {
				res.resume()
				this.#status({ kind: 'error', message: `SlideQueue answered HTTP ${res.statusCode} for its live updates` })
				return this.#retry(req)
			}

			this.#attempt = 0
			this.#status({ kind: 'ok' })
			this.#armWatchdog(req, this.#idleMs, 'SlideQueue stopped sending updates')
			res.setEncoding('utf8')
			res.on('data', (chunk: string) => {
				if (req !== this.#req) return
				this.#armWatchdog(req, this.#idleMs, 'SlideQueue stopped sending updates')
				for (const event of this.#parser.push(chunk)) this.#handlers.onEvent(event)
			})
			const lost = () => {
				if (req !== this.#req) return
				this.#status({ kind: 'disconnected', message: `Lost the connection to SlideQueue at ${this.#where}` })
				this.#retry(req)
			}
			res.on('end', lost)
			res.on('close', lost)
			res.on('error', lost)
		})

		req.on('error', (err) => {
			if (req !== this.#req) return
			const code = (err as NodeJS.ErrnoException).code ?? ''
			this.#status({ kind: UNREACHABLE_CODES.has(code) ? 'unreachable' : 'disconnected', message: this.#describe(err) })
			this.#retry(req)
		})

		req.end()
	}

	/** Close `req` (if it is still the live one) and schedule the next attempt. */
	#retry(req: http.ClientRequest, slow = false): void {
		if (req !== this.#req) return
		this.#req = null
		this.#clearWatchdog()
		req.destroy()
		if (!this.#running) return
		const delays = this.#opts.retryDelaysMs?.length ? this.#opts.retryDelaysMs : DEFAULT_RETRY_MS
		const delay = slow ? delays[delays.length - 1] : delays[Math.min(this.#attempt, delays.length - 1)]
		this.#attempt++
		this.#retryTimer = setTimeout(() => {
			this.#retryTimer = null
			this.#connect()
		}, delay)
	}

	get #idleMs(): number {
		return this.#opts.idleTimeoutMs ?? DEFAULT_IDLE_MS
	}

	#armWatchdog(req: http.ClientRequest, ms: number, message: string): void {
		this.#clearWatchdog()
		this.#watchdog = setTimeout(() => {
			if (req !== this.#req) return
			this.#status({ kind: 'disconnected', message })
			this.#retry(req)
		}, ms)
	}

	#clearWatchdog(): void {
		if (this.#watchdog) clearTimeout(this.#watchdog)
		this.#watchdog = null
	}

	// ------------------------------------------------------------------

	#headers(extra: Record<string, string | number>): Record<string, string | number> {
		const h = { ...extra }
		if (this.#opts.token) h['X-SlideQueue-Token'] = this.#opts.token
		return h
	}

	#describe(err: Error): string {
		const code = (err as NodeJS.ErrnoException).code ?? ''
		if (UNREACHABLE_CODES.has(code)) {
			return `Can't reach SlideQueue at ${this.#where} (${code}). Is SlideQueue running with its web remote switched on?`
		}
		return err.message || code || 'unknown error'
	}

	/** Report a status change; repeats of the same status are not reported again. */
	#status(s: ConnectionStatus): void {
		const key = `${s.kind}|${s.message ?? ''}`
		if (key === this.#lastStatus) return
		this.#lastStatus = key
		this.#handlers.onStatus(s)
	}
}
