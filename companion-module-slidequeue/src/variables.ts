import type { CompanionVariableDefinition } from '@companion-module/base'

/** At least this many deck_N_name variables (and deck presets) exist, more if the queue is longer. */
export const MIN_DECK_SLOTS = 12

export function buildVariableDefinitions(deckSlots: number): CompanionVariableDefinition[] {
	const defs: CompanionVariableDefinition[] = [
		{ variableId: 'slide_text', name: 'Slide position, e.g. "4 / 20" (OFFLINE when not connected)' },
		{ variableId: 'slide_current', name: 'Current slide number' },
		{ variableId: 'slide_count', name: 'Number of slides in the live deck' },
		{ variableId: 'live_deck_number', name: 'Number of the live deck (0 when nothing is live)' },
		{ variableId: 'live_deck_name', name: 'Name of the live deck' },
		{ variableId: 'live_state', name: 'Output state: IDLE, LOADING or LIVE' },
		{ variableId: 'next_deck_name', name: 'Name of the deck "Next deck" will arm (blank when nothing is live)' },
		{ variableId: 'deck_count', name: 'Number of decks in the queue' },
		{ variableId: 'machine_name', name: 'Name of this SlideQueue PC' },
	]
	for (let n = 1; n <= deckSlots; n++) {
		defs.push({ variableId: `deck_${n}_name`, name: `Name of deck ${n}` })
	}
	return defs
}
