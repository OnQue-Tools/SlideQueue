import type { CompanionActionDefinitions } from '@companion-module/base'

/** Sends one command to SlideQueue (the instance logs any failure). */
export type Send = (path: string, body?: Record<string, unknown>) => Promise<void>

export function buildActions(send: Send): CompanionActionDefinitions {
	return {
		slide_next: {
			name: 'Next slide',
			options: [],
			callback: async () => send('/slide/next'),
		},
		slide_prev: {
			name: 'Previous slide',
			options: [],
			callback: async () => send('/slide/prev'),
		},
		slide_goto: {
			name: 'Go to slide',
			options: [{ type: 'number', id: 'slide', label: 'Slide', default: 1, min: 1, max: 9999 }],
			callback: async (action) => {
				const n = Math.trunc(Number(action.options.slide))
				if (n >= 1) await send('/slide/goto', { n })
			},
		},
		deck_next: {
			name: 'Next deck (arm the next presentation in the queue)',
			options: [],
			callback: async () => send('/queue/next'),
		},
		deck_arm: {
			name: 'Arm deck',
			description: 'Arm and go live with the deck at this position in the queue (1 = first)',
			options: [{ type: 'number', id: 'deck', label: 'Deck number', default: 1, min: 1, max: 999 }],
			callback: async (action) => {
				const n = Math.trunc(Number(action.options.deck))
				if (n >= 1) await send('/deck/arm', { index: n - 1 })
			},
		},
		deck_disarm: {
			name: 'Disarm (clear the output)',
			options: [],
			callback: async () => send('/deck/disarm'),
		},
	}
}
