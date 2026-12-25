import { InstanceBase, InstanceStatus, runEntrypoint, type CompanionVariableValues } from '@companion-module/base'
import { buildActions } from './actions.ts'
import { SlideQueueClient, type ConnectionStatus } from './client.ts'
import { DEFAULT_PORT, getConfigFields, type Config, type Secrets } from './config.ts'
import { buildFeedbacks } from './feedbacks.ts'
import { buildPresets } from './presets.ts'
import { applyEvent, emptyState, markDisconnected, variableValues, type SlideQueueState } from './state.ts'
import { UpgradeScripts } from './upgrades.ts'
import { MIN_DECK_SLOTS, buildVariableDefinitions } from './variables.ts'

const FEEDBACK_IDS = ['deck_live', 'deck_loading', 'output_live']

const STATUS: Record<ConnectionStatus['kind'], InstanceStatus> = {
	connecting: InstanceStatus.Connecting,
	ok: InstanceStatus.Ok,
	disconnected: InstanceStatus.Disconnected,
	unreachable: InstanceStatus.ConnectionFailure,
	auth_failed: InstanceStatus.AuthenticationFailure,
	error: InstanceStatus.UnknownError,
}

class SlideQueueInstance extends InstanceBase<Config, Secrets> {
	#client: SlideQueueClient | null = null
	#state: SlideQueueState = emptyState()
	#deckSlots = MIN_DECK_SLOTS
	#published: CompanionVariableValues = {}

	async init(config: Config, _isFirstInit: boolean, secrets: Secrets): Promise<void> {
		this.setActionDefinitions(buildActions((path, body) => this.#send(path, body)))
		this.setFeedbackDefinitions(buildFeedbacks(() => this.#state))
		this.#defineDeckSlots()
		this.#publish()
		this.#connect(config, secrets)
	}

	async configUpdated(config: Config, secrets: Secrets): Promise<void> {
		this.#connect(config, secrets)
	}

	async destroy(): Promise<void> {
		this.#client?.stop()
		this.#client = null
	}

	getConfigFields() {
		return getConfigFields()
	}

	#connect(config: Config, secrets: Secrets): void {
		this.#client?.stop()
		this.#client = null
		this.#setState(markDisconnected(this.#state))

		const host = (config.host ?? '').trim()
		const port = Number(config.port) || DEFAULT_PORT
		if (!host) {
			this.updateStatus(InstanceStatus.BadConfig, 'Enter the address of the PC running SlideQueue')
			return
		}
		this.#client = new SlideQueueClient(
			{ host, port, token: (secrets?.token ?? '').trim() },
			{
				onEvent: (event) => this.#setState(applyEvent(this.#state, event)),
				onStatus: (status) => this.#onStatus(status),
			},
		)
		this.#client.start()
	}

	#onStatus(status: ConnectionStatus): void {
		this.updateStatus(STATUS[status.kind], status.message ?? null)
		if (status.kind === 'ok') {
			this.log('info', 'Connected to SlideQueue')
		} else if (status.kind !== 'connecting') {
			if (status.message) this.log(status.kind === 'auth_failed' ? 'error' : 'warn', status.message)
			this.#setState(markDisconnected(this.#state))
		}
	}

	async #send(path: string, body?: Record<string, unknown>): Promise<void> {
		if (!this.#client) {
			this.log('warn', `${path}: not connected to SlideQueue (check the connection settings)`)
			return
		}
		const res = await this.#client.command(path, body)
		if (!res.ok) this.log('warn', `SlideQueue refused ${path}: ${res.error ?? 'unknown error'}`)
	}

	#setState(next: SlideQueueState): void {
		if (next === this.#state) return
		this.#state = next
		if (next.decks.length > this.#deckSlots) {
			this.#deckSlots = next.decks.length
			this.#defineDeckSlots()
		}
		this.#publish()
	}

	/** (Re)declare the variables and presets for the current number of deck slots. */
	#defineDeckSlots(): void {
		this.setVariableDefinitions(buildVariableDefinitions(this.#deckSlots))
		this.setPresetDefinitions(buildPresets(this.#deckSlots))
		this.#published = {}
	}

	/** Push changed variable values and re-check the button highlights. */
	#publish(): void {
		const values = variableValues(this.#state, this.#deckSlots)
		const changed: CompanionVariableValues = {}
		let any = false
		for (const [id, value] of Object.entries(values)) {
			if (this.#published[id] !== value) {
				changed[id] = value
				any = true
			}
		}
		if (any) {
			this.setVariableValues(changed)
			Object.assign(this.#published, changed)
		}
		this.checkFeedbacks(...FEEDBACK_IDS)
	}
}

runEntrypoint(SlideQueueInstance, UpgradeScripts)
