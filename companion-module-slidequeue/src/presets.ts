import { combineRgb, type CompanionButtonPresetDefinition, type CompanionPresetDefinitions } from '@companion-module/base'
import { BLACK, LIVE_BG, LOADING_BG, WHITE } from './feedbacks.ts'

const DARK = combineRgb(40, 40, 40)
const BLUE = combineRgb(0, 70, 140)

// `\\n` is a literal backslash-n, which Companion draws as a line break.
// `$(slidequeue:...)` is rewritten to the connection's own label when a preset is placed.

function button(
	category: string,
	name: string,
	text: string,
	size: CompanionButtonPresetDefinition['style']['size'],
	bgcolor: number,
	down: CompanionButtonPresetDefinition['steps'][number]['down'],
	feedbacks: CompanionButtonPresetDefinition['feedbacks'] = [],
): CompanionButtonPresetDefinition {
	return {
		type: 'button',
		category,
		name,
		style: { text, size, color: WHITE, bgcolor },
		feedbacks,
		steps: [{ down, up: [] }],
	}
}

export function buildPresets(deckSlots: number): CompanionPresetDefinitions {
	const presets: CompanionPresetDefinitions = {
		slide_count: button('Slides', 'Slide count', '$(slidequeue:slide_text)', 'auto', BLACK, []),
		slide_prev: button('Slides', 'Previous slide', 'PREV\\nSLIDE', '18', DARK, [{ actionId: 'slide_prev', options: {} }]),
		slide_next: button('Slides', 'Next slide', 'NEXT\\nSLIDE', '18', BLUE, [{ actionId: 'slide_next', options: {} }]),
		deck_next: button('Decks', 'Next deck', 'NEXT DECK\\n$(slidequeue:next_deck_name)', '14', DARK, [
			{ actionId: 'deck_next', options: {} },
		]),
		deck_disarm: button(
			'Decks',
			'Disarm',
			'DISARM',
			'18',
			DARK,
			[{ actionId: 'deck_disarm', options: {} }],
			[{ feedbackId: 'output_live', options: {}, style: { bgcolor: LIVE_BG, color: WHITE } }],
		),
		live_deck: button('Decks', 'Live deck name', 'LIVE\\n$(slidequeue:live_deck_name)', '14', BLACK, []),
	}

	for (let n = 1; n <= deckSlots; n++) {
		presets[`deck_${n}`] = button(
			'Deck buttons',
			`Arm deck ${n}`,
			`${n}\\n$(slidequeue:deck_${n}_name)`,
			'14',
			DARK,
			[{ actionId: 'deck_arm', options: { deck: n } }],
			[
				{ feedbackId: 'deck_live', options: { deck: n }, style: { bgcolor: LIVE_BG, color: WHITE } },
				{ feedbackId: 'deck_loading', options: { deck: n }, style: { bgcolor: LOADING_BG, color: BLACK } },
			],
		)
	}
	return presets
}
