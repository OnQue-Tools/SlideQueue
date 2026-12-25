import { test } from 'node:test'
import assert from 'node:assert/strict'
import { buildActions } from '../src/actions.ts'
import { buildFeedbacks } from '../src/feedbacks.ts'
import { buildPresets } from '../src/presets.ts'
import { buildVariableDefinitions } from '../src/variables.ts'
import { applyEvent, emptyState, variableValues } from '../src/state.ts'

function recorder() {
	const sent: Array<[string, Record<string, unknown> | undefined]> = []
	const send = async (path: string, body?: Record<string, unknown>) => {
		sent.push([path, body])
	}
	return { sent, send }
}

async function run(actions: ReturnType<typeof buildActions>, id: string, options: Record<string, unknown> = {}) {
	const def = actions[id]
	assert.ok(def, `action ${id} exists`)
	await def.callback({ id: 'x', actionId: id, controlId: 'c', options } as any, {} as any)
}

test('arm deck 3 sends index 2 (SlideQueue counts from 0, buttons from 1)', async () => {
	const { sent, send } = recorder()
	await run(buildActions(send), 'deck_arm', { deck: 3 })
	assert.deepEqual(sent, [['/deck/arm', { index: 2 }]])
})

test('slide and deck actions hit the right SlideQueue paths', async () => {
	const { sent, send } = recorder()
	const actions = buildActions(send)
	await run(actions, 'slide_next')
	await run(actions, 'slide_prev')
	await run(actions, 'slide_goto', { slide: 7 })
	await run(actions, 'deck_next')
	await run(actions, 'deck_disarm')
	assert.deepEqual(
		sent.map(([p, b]) => [p, b ?? {}]),
		[
			['/slide/next', {}],
			['/slide/prev', {}],
			['/slide/goto', { n: 7 }],
			['/queue/next', {}],
			['/deck/disarm', {}],
		],
	)
})

test('a deck number below 1 sends nothing', async () => {
	const { sent, send } = recorder()
	await run(buildActions(send), 'deck_arm', { deck: 0 })
	assert.deepEqual(sent, [])
})

function liveKeynote() {
	return applyEvent(emptyState(), {
		type: 'state',
		queue: [
			{ display_name: 'Opening', state: 'IDLE' },
			{ display_name: 'Keynote', state: 'LIVE' },
			{ display_name: 'Awards', state: 'LOADING' },
		],
		active_index: 1,
		live_state: 'LIVE',
		slide: { current: 1, count: 5 },
	})
}

test('deck feedbacks light the live and loading decks only', () => {
	const fb = buildFeedbacks(() => liveKeynote())
	const check = (id: string, options: Record<string, unknown>) =>
		(fb[id] as any).callback({ id: 'f', feedbackId: id, controlId: 'c', options }, {})
	assert.equal(check('deck_live', { deck: 2 }), true)
	assert.equal(check('deck_live', { deck: 1 }), false)
	assert.equal(check('deck_loading', { deck: 3 }), true)
	assert.equal(check('deck_loading', { deck: 2 }), false)
	assert.equal(check('output_live', {}), true)
})

test('output_live is off when nothing is on the output', () => {
	const fb = buildFeedbacks(() => emptyState())
	assert.equal((fb.output_live as any).callback({ options: {} }, {}), false)
})

test('every variable the module sets has a definition', () => {
	const defined = buildVariableDefinitions(12).map((d) => d.variableId).sort()
	const set = Object.keys(variableValues(emptyState(), 12)).sort()
	assert.deepEqual(defined, set)
})

test('deck presets: one per slot, showing the deck name, arming that deck, lit when live', () => {
	const presets = buildPresets(12)
	for (let n = 1; n <= 12; n++) {
		const p = presets[`deck_${n}`] as any
		assert.ok(p, `preset deck_${n}`)
		assert.match(p.style.text, new RegExp(`\\$\\(slidequeue:deck_${n}_name\\)`))
		assert.deepEqual(p.steps[0].down, [{ actionId: 'deck_arm', options: { deck: n } }])
		assert.deepEqual(
			p.feedbacks.map((f: any) => [f.feedbackId, f.options.deck]),
			[
				['deck_live', n],
				['deck_loading', n],
			],
		)
	}
	assert.equal(presets.deck_13, undefined)
})

test('presets exist for slide count, next/previous slide, next deck and disarm', () => {
	const presets = buildPresets(12) as Record<string, any>
	assert.match(presets.slide_count.style.text, /\$\(slidequeue:slide_text\)/)
	assert.equal(presets.slide_next.steps[0].down[0].actionId, 'slide_next')
	assert.equal(presets.slide_prev.steps[0].down[0].actionId, 'slide_prev')
	assert.equal(presets.deck_next.steps[0].down[0].actionId, 'deck_next')
	assert.match(presets.deck_next.style.text, /\$\(slidequeue:next_deck_name\)/)
	assert.equal(presets.deck_disarm.steps[0].down[0].actionId, 'deck_disarm')
})

test('every action and feedback a preset uses exists', () => {
	const actions = buildActions(async () => {})
	const feedbacks = buildFeedbacks(() => emptyState())
	for (const [id, p] of Object.entries(buildPresets(12)) as Array<[string, any]>) {
		for (const step of p.steps) for (const a of step.down) assert.ok(actions[a.actionId], `${id} uses ${a.actionId}`)
		for (const f of p.feedbacks) assert.ok(feedbacks[f.feedbackId], `${id} uses ${f.feedbackId}`)
	}
})
