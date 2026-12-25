import type { SomeCompanionConfigField } from '@companion-module/base'

export interface Config {
	host: string
	port: number
}

/** Kept in Companion's secrets store, not the plain config. */
export interface Secrets {
	token?: string
}

export const DEFAULT_PORT = 8760

export function getConfigFields(): SomeCompanionConfigField[] {
	return [
		{
			type: 'static-text',
			id: 'info',
			label: 'Before you connect',
			width: 12,
			value:
				'In SlideQueue settings, under WEB REMOTE (HTTP), tick "Enable web remote". ' +
				'If Companion runs on a different PC, set Bind to "LAN (all interfaces)".',
		},
		{
			type: 'textinput',
			id: 'host',
			label: 'SlideQueue address',
			tooltip: '127.0.0.1 when SlideQueue runs on this PC, otherwise that PC\'s IP address',
			width: 8,
			default: '127.0.0.1',
		},
		{
			type: 'number',
			id: 'port',
			label: 'Port',
			width: 4,
			default: DEFAULT_PORT,
			min: 1,
			max: 65535,
		},
		{
			type: 'secret-text',
			id: 'token',
			label: 'Shared token (leave empty if SlideQueue has none)',
			width: 8,
		},
	]
}
