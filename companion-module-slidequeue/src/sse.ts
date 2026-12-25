/**
 * Reader for SlideQueue's /events stream (Server-Sent Events).
 *
 * SlideQueue sends one JSON object per event as `data: {...}` followed by a blank
 * line, and a `: ping` comment every 15 s while idle. Chunks from the socket can
 * split an event anywhere, so text is buffered until the blank line arrives.
 */
export class SseParser {
	#buffer = ''
	#data: string[] = []

	/** Feed received text; returns the JSON payload of every event it completed. */
	push(chunk: string): unknown[] {
		this.#buffer += chunk
		const out: unknown[] = []
		let nl: number
		while ((nl = this.#buffer.indexOf('\n')) >= 0) {
			let line = this.#buffer.slice(0, nl)
			this.#buffer = this.#buffer.slice(nl + 1)
			if (line.endsWith('\r')) line = line.slice(0, -1)

			if (line === '') {
				if (this.#data.length > 0) {
					const text = this.#data.join('\n')
					this.#data = []
					try {
						out.push(JSON.parse(text))
					} catch {
						// not JSON: skip it, keep reading
					}
				}
			} else if (line.startsWith('data:')) {
				const value = line.slice(5)
				this.#data.push(value.startsWith(' ') ? value.slice(1) : value)
			}
			// comments (": ping") and other fields (event:, id:, retry:) are ignored
		}
		return out
	}

	/** Forget any half-received event (call when the connection is replaced). */
	reset(): void {
		this.#buffer = ''
		this.#data = []
	}
}
