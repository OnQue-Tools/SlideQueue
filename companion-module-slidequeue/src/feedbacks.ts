import { combineRgb, type CompanionFeedbackDefinitions } from '@companion-module/base'
import { deckIs, type SlideQueueState } from './state.ts'

export const LIVE_BG = combineRgb(204, 0, 0)
export const LOADING_BG = combineRgb(255, 153, 0)
export const WHITE = combineRgb(255, 255, 255)
export const BLACK = combineRgb(0, 0, 0)

const deckOption = { type: 'number', id: 'deck', label: 'Deck number', default: 1, min: 1, max: 999 } as const

export function buildFeedbacks(getState: () => SlideQueueState): CompanionFeedbackDefinitions {
	return {
		deck_live: {
			type: 'boolean',
			name: 'Deck is live',
			description: 'The deck at this position in the queue is on the output',
			defaultStyle: { bgcolor: LIVE_BG, color: WHITE },
			options: [deckOption],
			callback: (fb) => deckIs(getState(), Math.trunc(Number(fb.options.deck)), 'LIVE'),
		},
		deck_loading: {
			type: 'boolean',
			name: 'Deck is loading',
			description: 'The deck at this position in the queue is opening',
			defaultStyle: { bgcolor: LOADING_BG, color: BLACK },
			options: [deckOption],
			callback: (fb) => deckIs(getState(), Math.trunc(Number(fb.options.deck)), 'LOADING'),
		},
		output_live: {
			type: 'boolean',
			name: 'Something is live',
			description: 'Any deck is live or loading',
			defaultStyle: { bgcolor: LIVE_BG, color: WHITE },
			options: [],
			callback: () => {
				const s = getState()
				return s.connected && s.liveNumber > 0
			},
		},
	}
}
