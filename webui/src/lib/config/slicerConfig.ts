/**
 * Shared slicer configuration derived from the filament JSON schema via API.
 *
 * Slicer keys come from definitions.slicer_key.enum, which
 * `ofd script sync_slicer_keys` keeps in step with SimplyPrint/slicer-profiles-db.
 * Labels and descriptions come from definitions.slicer_key['x-labels'] and fall
 * back to the key. "generic" (cross-slicer options) is the one key defined in
 * definitions.slicer_settings.properties. Schemas from before slicer_key listed
 * every slicer there with x-label / x-description; that shape is still read.
 */

import { createForm, getValueSnapshot } from '@sjsf/form';
import { formDefaults } from '$lib/utils/formDefaults';
import { applyFormattedTitles } from '$lib/utils/schemaUtils';
import { customTranslation } from '$lib/utils/translations';
import { fetchEntitySchema } from '$lib/services/schemaService';

// --- Module-level cache populated by loadSlicerConfig() ---

let _slicerKeys: string[] = [];
let _slicerLabels: Record<string, string> = {};
let _slicerDescriptions: Record<string, string> = {};
let _loaded = false;

export type SlicerKey = string;

/**
 * Extract slicer configuration from a filament schema object.
 */
export function buildSlicerConfig(schema: any): {
	keys: string[];
	labels: Record<string, string>;
	descriptions: Record<string, string>;
} {
	const definitions = schema?.definitions ?? {};
	const slicerKey = definitions.slicer_key ?? {};
	const enumKeys: string[] = Array.isArray(slicerKey.enum) ? slicerKey.enum : [];
	const metadata: Record<string, any> = slicerKey['x-labels'] ?? {};
	const slicerProps: Record<string, any> = definitions.slicer_settings?.properties ?? {};

	const keys: string[] = [];
	const labels: Record<string, string> = {};
	const descriptions: Record<string, string> = {};

	// Enum slicers first, then whatever slicer_settings.properties defines
	// ("generic" today; every slicer in the older schema shape).
	for (const key of [...enumKeys, ...Object.keys(slicerProps)]) {
		if (keys.includes(key)) continue;
		const prop = slicerProps[key] ?? {};
		const meta = metadata[key] ?? {};
		keys.push(key);
		labels[key] = meta.label || prop['x-label'] || key;
		descriptions[key] = meta.description || prop['x-description'] || prop.description || '';
	}

	return { keys, labels, descriptions };
}

/**
 * The slicer keys one form works with: the schema's slicers, plus any other key in
 * `extra` (the entity's own slicer settings), with "generic" last where the schema
 * puts it. A key in data the loaded schema does not list (data newer than the
 * schema the editor fetched) gets a toggle and is saved back instead of silently
 * dropped. It is per form: nothing is added to the shared list, so another entity's
 * form does not offer that key.
 */
export function slicerKeysFor(extra: Iterable<string> = []): string[] {
	// Read `extra` once: it may be a one-shot iterable such as a generator.
	const extraKeys = [...extra];
	const keys = _slicerKeys.filter((key) => key !== 'generic');
	for (const key of extraKeys) {
		if (key !== 'generic' && !keys.includes(key)) keys.push(key);
	}
	if (_slicerKeys.includes('generic') || extraKeys.includes('generic')) keys.push('generic');
	return keys;
}

/** Display label for a slicer key; a key the schema does not label shows as itself. */
export function slicerLabel(key: string): string {
	return _slicerLabels[key] || key;
}

/**
 * Load slicer configuration from the filament schema API.
 * Must be called once before using sync accessors.
 * Safe to call multiple times (cached after first load).
 */
export async function loadSlicerConfig(): Promise<void> {
	if (_loaded) return;
	const schema = await fetchEntitySchema('filament');
	if (schema) {
		const config = buildSlicerConfig(schema);
		_slicerKeys = config.keys;
		_slicerLabels = config.labels;
		_slicerDescriptions = config.descriptions;
		_loaded = true;
	}
}

/** Get slicer keys. Call loadSlicerConfig() first. */
export function getSlicerKeys(): string[] {
	return _slicerKeys;
}

/** Get slicer labels map. Call loadSlicerConfig() first. */
export function getSlicerLabels(): Record<string, string> {
	return _slicerLabels;
}

/** Get slicer descriptions map. Call loadSlicerConfig() first. */
export function getSlicerDescriptions(): Record<string, string> {
	return _slicerDescriptions;
}

// --- Backward-compatible proxied exports ---
// These read from the module cache so existing consumers work without changes.

export const SLICER_KEYS: readonly string[] = new Proxy([] as string[], {
	get(target, prop) {
		if (prop === 'length') return _slicerKeys.length;
		if (prop === Symbol.iterator) return () => _slicerKeys[Symbol.iterator]();
		if (typeof prop === 'string' && !isNaN(Number(prop))) return _slicerKeys[Number(prop)];
		if (prop === 'some') return _slicerKeys.some.bind(_slicerKeys);
		if (prop === 'map') return _slicerKeys.map.bind(_slicerKeys);
		if (prop === 'filter') return _slicerKeys.filter.bind(_slicerKeys);
		if (prop === 'forEach') return _slicerKeys.forEach.bind(_slicerKeys);
		if (prop === 'includes') return _slicerKeys.includes.bind(_slicerKeys);
		return (target as any)[prop];
	}
});

export const SLICER_LABELS: Record<string, string> = new Proxy({} as Record<string, string>, {
	get(_, prop) {
		return _slicerLabels[prop as string];
	},
	ownKeys() {
		return Object.keys(_slicerLabels);
	},
	getOwnPropertyDescriptor(_, prop) {
		if (prop in _slicerLabels) {
			return { configurable: true, enumerable: true, value: _slicerLabels[prop as string] };
		}
		return undefined;
	},
	has(_, prop) {
		return prop in _slicerLabels;
	}
});

export const SLICER_DESCRIPTIONS: Record<string, string> = new Proxy({} as Record<string, string>, {
	get(_, prop) {
		return _slicerDescriptions[prop as string];
	},
	ownKeys() {
		return Object.keys(_slicerDescriptions);
	},
	getOwnPropertyDescriptor(_, prop) {
		if (prop in _slicerDescriptions) {
			return { configurable: true, enumerable: true, value: _slicerDescriptions[prop as string] };
		}
		return undefined;
	},
	has(_, prop) {
		return prop in _slicerDescriptions;
	}
});

// --- Form utilities (unchanged) ---

/**
 * Create schema for slicer settings
 * @param isGeneric - If true, creates a simpler schema without profile_name
 *
 * `id` and `generic_id` are left out on purpose. slicer-profiles-db's daily mapping
 * run (.github/workflows/update_profiles.yaml) writes them, and editors should not
 * change them by hand. They are not lost on save: the form keeps every field of the
 * entry it was given, shown or not, so they round-trip untouched (see the
 * "round-trips every field" test in __tests__/slicerConfig.test.ts).
 */
export function createSlicerSettingsSchema(isGeneric: boolean) {
	const baseProperties: Record<string, any> = {
		first_layer_bed_temp: { type: 'integer', title: 'First Layer Bed Temp' },
		first_layer_nozzle_temp: { type: 'integer', title: 'First Layer Nozzle Temp' },
		bed_temp: { type: 'integer', title: 'Bed Temp' },
		nozzle_temp: { type: 'integer', title: 'Nozzle Temp' }
	};

	if (!isGeneric) {
		return {
			type: 'object',
			properties: {
				profile_name: {
					type: 'string',
					title: 'Profile Name',
					description: 'The name of the profile for this filament'
				},
				overrides: {
					type: 'object',
					title: 'Overrides',
					additionalProperties: true,
					description: 'Key-value pairs for settings that should be overridden'
				},
				...baseProperties
			},
			required: ['profile_name']
		};
	}

	return {
		type: 'object',
		properties: baseProperties
	};
}

/**
 * Initialize a slicer form with the given key and initial value
 */
export function initializeSlicerForm(key: SlicerKey, initialValue: any = {}) {
	const isGeneric = key === 'generic';
	const schema = createSlicerSettingsSchema(isGeneric);

	return createForm({
		...formDefaults,
		schema: applyFormattedTitles(schema),
		uiSchema: {
			'ui:options': {
				submitButton: { class: 'hidden' }
			}
		},
		translation: customTranslation,
		initialValue,
		onSubmit: () => {} // Submission is handled by parent form
	} as any);
}

/**
 * Get the current value snapshot from a slicer form
 */
export function getSlicerData(form: any): any {
	if (!form) return undefined;
	return getValueSnapshot(form);
}

/**
 * Build slicer settings object from enabled slicers and their forms
 */
export function buildSlicerSettings(
	slicerEnabled: Record<SlicerKey, boolean>,
	slicerForms: Record<SlicerKey, any>
): Record<string, any> {
	const settings: Record<string, any> = {};

	for (const key of slicerKeysFor(Object.keys(slicerEnabled))) {
		if (!slicerEnabled[key] || !slicerForms[key]) continue;

		const data = getSlicerData(slicerForms[key]);
		if (data && Object.keys(data).length > 0) {
			const hasData = Object.values(data).some((v) => v !== undefined && v !== '' && v !== null);
			if (hasData) {
				settings[key] = data;
			}
		}
	}

	return settings;
}

/**
 * Initialize slicer enabled state from existing data
 */
export function initializeSlicerEnabled(
	existingSettings?: Record<string, any>
): Record<SlicerKey, boolean> {
	const enabled: Record<string, boolean> = {};
	for (const key of slicerKeysFor(Object.keys(existingSettings ?? {}))) {
		enabled[key] = !!existingSettings?.[key];
	}
	return enabled;
}

/**
 * Initialize empty slicer forms record
 */
export function initializeSlicerForms(
	slicerEnabled: Record<SlicerKey, boolean> = {}
): Record<SlicerKey, any> {
	const forms: Record<string, any> = {};
	for (const key of slicerKeysFor(Object.keys(slicerEnabled))) {
		forms[key] = null;
	}
	return forms;
}
