import { test } from 'node:test'
import assert from 'node:assert/strict'
import { applyEvent, deckIs, emptyState, markDisconnected, variableValues } from '../src/state.ts'

/** A state event shaped like SlideQueue 1.3's `_status_dict()` (fields trimmed). */
function stateEvent(over: Record<string, unknown> = {}) {
	return {
		type: 'state',
		queue: [
			{ id: 11, index: 0, name: 'opening.pptx', display_name: 'Opening', state: 'IDLE', type: 'powerpoint' },
			{ id: 12, index: 1, name: 'keynote.pptx', display_name: 'Keynote', state: 'LIVE', type: 'powerpoint' },
			{ id: 13, index: 2, name: 'awards.pdf', display_name: 'Awards', state: 'IDLE', type: 'pdf' },
		],
		active_index: 1,
		active_id: 12,
		live_type: 'powerpoint',
		live_state: 'LIVE',
		busy: false,
		slide: { current: 4, count: 20 },
		folder: [],
		machine: { id: 'abc', name: 'FOH' },
		ts: 1,
		...over,
	}
}

test('a state event fills the decks, live deck and slide position', () => {
	const s = applyEvent(emptyState(), stateEvent())
	assert.deepEqual(
		s.decks.map((d) => [d.number, d.name, d.state]),
		[
			[1, 'Opening', 'IDLE'],
			[2, 'Keynote', 'LIVE'],
			[3, 'Awards', 'IDLE'],
		],
	)
	assert.equal(s.liveNumber, 2)
	assert.equal(s.liveState, 'LIVE')
	assert.equal(s.slideCurrent, 4)
	assert.equal(s.slideCount, 20)
	assert.equal(s.machineName, 'FOH')
})

test('a deck without a display name falls back to its file name', () => {
	const s = applyEvent(
		emptyState(),
		stateEvent({ queue: [{ id: 1, index: 0, name: 'raw.pptx', display_name: '', state: 'IDLE' }] }),
	)
	assert.equal(s.decks[0].name, 'raw.pptx')
})

test('nothing live: active_index -1 means no live deck', () => {
	const s = applyEvent(emptyState(), stateEvent({ active_index: -1, live_state: 'IDLE', slide: { current: null, count: null } }))
	assert.equal(s.liveNumber, 0)
	assert.equal(s.slideCurrent, null)
	assert.equal(s.slideCount, null)
})

test('a slide event moves the slide position and leaves the queue alone', () => {
	const before = applyEvent(emptyState(), stateEvent())
	const after = applyEvent(before, { type: 'slide', slide: { current: 5, count: 20 } })
	assert.equal(after.slideCurrent, 5)
	assert.equal(after.slideCount, 20)
	assert.deepEqual(after.decks, before.decks)
	assert.equal(after.liveNumber, 2)
})

test('log, machines and malformed events change nothing', () => {
	const before = applyEvent(emptyState(), stateEvent())
	assert.equal(applyEvent(before, { type: 'log', message: 'x' }), before)
	assert.equal(applyEvent(before, { type: 'machines', machines: [] }), before)
	assert.equal(applyEvent(before, null), before)
	assert.equal(applyEvent(before, 'garbage'), before)
	assert.equal(applyEvent(before, { type: 'state', queue: 'not a list' }), before)
})

test('deckIs answers for 1-based deck numbers and is false past the end', () => {
	const s = applyEvent(emptyState(), stateEvent())
	assert.equal(deckIs(s, 2, 'LIVE'), true)
	assert.equal(deckIs(s, 1, 'LIVE'), false)
	assert.equal(deckIs(s, 9, 'LIVE'), false)
	assert.equal(deckIs(s, 0, 'LIVE'), false)
})

test('deckIs sees a loading deck', () => {
	const queue = stateEvent().queue.map((d) => (d.id === 13 ? { ...d, state: 'LOADING' } : { ...d, state: 'IDLE' }))
	const s = applyEvent(emptyState(), stateEvent({ queue, active_index: 2, live_state: 'LOADING' }))
	assert.equal(deckIs(s, 3, 'LOADING'), true)
	assert.equal(deckIs(s, 3, 'LIVE'), false)
})

test('variables: slide text reads "4 / 20" while a deck is live', () => {
	const v = variableValues(applyEvent(emptyState(), stateEvent()), 12)
	assert.equal(v.slide_text, '4 / 20')
	assert.equal(v.slide_current, 4)
	assert.equal(v.slide_count, 20)
})

test('variables: slide text is just the slide when the count is unknown', () => {
	const v = variableValues(applyEvent(emptyState(), stateEvent({ slide: { current: 7, count: null } })), 12)
	assert.equal(v.slide_text, '7')
})

test('variables: slide text is a dash when nothing is live, and blank numbers', () => {
	const v = variableValues(
		applyEvent(emptyState(), stateEvent({ active_index: -1, live_state: 'IDLE', slide: { current: null, count: null } })),
		12,
	)
	assert.equal(v.slide_text, '–')
	assert.equal(v.slide_current, '')
	assert.equal(v.slide_count, '')
})

test('variables: slide text says LOADING while a deck opens', () => {
	const v = variableValues(applyEvent(emptyState(), stateEvent({ live_state: 'LOADING', slide: { current: null, count: null } })), 12)
	assert.equal(v.slide_text, 'LOADING')
})

test('variables: live deck, next deck and per-deck names', () => {
	const v = variableValues(applyEvent(emptyState(), stateEvent()), 12)
	assert.equal(v.live_deck_number, 2)
	assert.equal(v.live_deck_name, 'Keynote')
	assert.equal(v.live_state, 'LIVE')
	assert.equal(v.next_deck_name, 'Awards')
	assert.equal(v.deck_count, 3)
	assert.equal(v.deck_1_name, 'Opening')
	assert.equal(v.deck_3_name, 'Awards')
	assert.equal(v.deck_4_name, '')
	assert.equal(v.deck_12_name, '')
	assert.equal('deck_13_name' in v, false)
	assert.equal(v.machine_name, 'FOH')
})

test('variables: no next deck when the last deck is live', () => {
	const v = variableValues(applyEvent(emptyState(), stateEvent({ active_index: 2 })), 12)
	assert.equal(v.next_deck_name, '')
})

test('variables: no next deck name when nothing is live (SlideQueue does not say where next goes)', () => {
	const v = variableValues(applyEvent(emptyState(), stateEvent({ active_index: -1, live_state: 'IDLE' })), 12)
	assert.equal(v.live_deck_number, 0)
	assert.equal(v.live_deck_name, '')
	assert.equal(v.next_deck_name, '')
})

test('variables: the empty state before connecting says OFFLINE', () => {
	const v = variableValues(emptyState(), 2)
	assert.equal(v.slide_text, 'OFFLINE')
	assert.equal(v.deck_count, 0)
	assert.equal(v.deck_1_name, '')
	assert.equal(v.deck_2_name, '')
})

test('losing the connection keeps deck names but drops the live tally', () => {
	const s = markDisconnected(applyEvent(emptyState(), stateEvent()))
	const v = variableValues(s, 12)
	assert.equal(v.deck_2_name, 'Keynote')
	assert.equal(v.slide_text, 'OFFLINE')
	assert.equal(v.slide_current, '')
	assert.equal(v.live_deck_number, 0)
	assert.equal(v.live_deck_name, '')
	assert.equal(v.next_deck_name, '')
	assert.equal(deckIs(s, 2, 'LIVE'), false)
})

test('a slide event while disconnected does not bring the tally back', () => {
	const s = applyEvent(markDisconnected(applyEvent(emptyState(), stateEvent())), { type: 'slide', slide: { current: 2, count: 9 } })
	assert.equal(variableValues(s, 12).slide_text, 'OFFLINE')
})

test('the first state event after reconnecting brings everything back', () => {
	const s = applyEvent(markDisconnected(applyEvent(emptyState(), stateEvent())), stateEvent())
	assert.equal(variableValues(s, 12).slide_text, '4 / 20')
	assert.equal(deckIs(s, 2, 'LIVE'), true)
})
