/**
 * What the module knows about SlideQueue, built from its /events stream.
 *
 * Pure functions only, so the button logic can be tested without Companion or a network.
 * Deck numbers are 1-based, the same numbers SlideQueue shows in its window.
 */

export type DeckState = 'IDLE' | 'LOADING' | 'LIVE'

export interface Deck {
	/** 1-based position in the queue */
	number: number
	name: string
	state: string
}

export interface SlideQueueState {
	/** false until the first state event, and again whenever the stream drops */
	connected: boolean
	decks: Deck[]
	/** 1-based number of the live (or loading) deck; 0 when nothing is on the output */
	liveNumber: number
	liveState: string
	slideCurrent: number | null
	slideCount: number | null
	machineName: string
}

export function emptyState(): SlideQueueState {
	return {
		connected: false,
		decks: [],
		liveNumber: 0,
		liveState: 'IDLE',
		slideCurrent: null,
		slideCount: null,
		machineName: '',
	}
}

/**
 * The stream dropped. Keep the deck names (a short blip should not blank the buttons)
 * but drop the live tally and slide position, which may be wrong by the time it is back.
 */
export function markDisconnected(state: SlideQueueState): SlideQueueState {
	return { ...state, connected: false, liveNumber: 0, liveState: 'IDLE', slideCurrent: null, slideCount: null }
}

function isRecord(v: unknown): v is Record<string, unknown> {
	return typeof v === 'object' && v !== null && !Array.isArray(v)
}

function numOrNull(v: unknown): number | null {
	return typeof v === 'number' && Number.isFinite(v) ? v : null
}

function readSlide(v: unknown): { current: number | null; count: number | null } {
	const s = isRecord(v) ? v : {}
	return { current: numOrNull(s.current), count: numOrNull(s.count) }
}

/**
 * Apply one /events payload. Returns a new state, or the same object when the event
 * does not concern the buttons (log lines, the machines list, anything malformed).
 */
export function applyEvent(state: SlideQueueState, event: unknown): SlideQueueState {
	if (!isRecord(event)) return state

	if (event.type === 'state') {
		if (!Array.isArray(event.queue)) return state
		const decks: Deck[] = event.queue.map((raw, i) => {
			const d = isRecord(raw) ? raw : {}
			const display = typeof d.display_name === 'string' ? d.display_name : ''
			const name = typeof d.name === 'string' ? d.name : ''
			return { number: i + 1, name: display || name, state: typeof d.state === 'string' ? d.state : 'IDLE' }
		})
		const active = typeof event.active_index === 'number' ? event.active_index : -1
		const slide = readSlide(event.slide)
		const machine = isRecord(event.machine) && typeof event.machine.name === 'string' ? event.machine.name : ''
		return {
			connected: true,
			decks,
			liveNumber: active >= 0 && active < decks.length ? active + 1 : 0,
			liveState: typeof event.live_state === 'string' ? event.live_state : 'IDLE',
			slideCurrent: slide.current,
			slideCount: slide.count,
			machineName: machine,
		}
	}

	if (event.type === 'slide') {
		if (!state.connected) return state
		const slide = readSlide(event.slide)
		return { ...state, slideCurrent: slide.current, slideCount: slide.count }
	}

	return state
}

/** Is deck `n` (1-based) in the given state? False for numbers outside the queue. */
export function deckIs(state: SlideQueueState, n: number, wanted: DeckState): boolean {
	const deck = state.decks[n - 1]
	return state.connected && deck !== undefined && deck.state === wanted
}

function slideText(state: SlideQueueState): string {
	if (!state.connected) return 'OFFLINE'
	if (state.liveNumber === 0) return '–'
	if (state.liveState === 'LOADING') return 'LOADING'
	if (state.slideCurrent === null) return '–'
	if (state.slideCount === null) return String(state.slideCurrent)
	return `${state.slideCurrent} / ${state.slideCount}`
}

/**
 * Companion variable values. `deckSlots` is how many deck_N_name variables exist;
 * slots past the end of the queue are blank so their buttons go empty.
 */
export function variableValues(state: SlideQueueState, deckSlots: number): Record<string, string | number> {
	const live = state.liveNumber > 0 ? state.decks[state.liveNumber - 1] : undefined
	// "Next deck" arms the one after the live deck. With nothing live SlideQueue does not
	// report where it would go, so show nothing rather than a guess.
	const next = live ? state.decks[state.liveNumber] : undefined

	const values: Record<string, string | number> = {
		slide_text: slideText(state),
		slide_current: state.liveNumber > 0 && state.slideCurrent !== null ? state.slideCurrent : '',
		slide_count: state.liveNumber > 0 && state.slideCount !== null ? state.slideCount : '',
		live_deck_number: live ? live.number : 0,
		live_deck_name: live ? live.name : '',
		live_state: state.liveState,
		next_deck_name: next ? next.name : '',
		deck_count: state.decks.length,
		machine_name: state.machineName,
	}
	for (let n = 1; n <= deckSlots; n++) {
		values[`deck_${n}_name`] = state.decks[n - 1]?.name ?? ''
	}
	return values
}
