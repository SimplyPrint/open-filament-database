/**
 * Slicer keys come from the schema's slicer_key enum, which `ofd script sync_slicer_keys`
 * keeps in step with slicer-profiles-db. The editor must list every one of them, keep
 * "generic", still read the older schema shape, and never drop a key it finds in data.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const filamentSchema = JSON.parse(
	readFileSync(resolve(__dirname, '../../../../../schemas/filament_schema.json'), 'utf-8')
);

let served: any = filamentSchema;
vi.mock('$lib/services/schemaService', () => ({
	fetchEntitySchema: vi.fn(async () => served)
}));

async function freshModule() {
	vi.resetModules();
	return import('../slicerConfig');
}

describe('buildSlicerConfig', () => {
	it('lists every slicer_key enum value, then generic, with labels from x-labels', async () => {
		const { buildSlicerConfig } = await freshModule();
		const { keys, labels, descriptions } = buildSlicerConfig(filamentSchema);
		const slicerKey = filamentSchema.definitions.slicer_key;

		expect(keys).toEqual([...slicerKey.enum, 'generic']);
		expect(labels.orcaslicer).toBe('Orca Slicer');
		expect(labels.generic).toBe('Generic');
		expect(descriptions.prusaslicer).toBe(slicerKey['x-labels'].prusaslicer.description);
	});

	it('falls back to the key for a slicer without x-labels', async () => {
		const { buildSlicerConfig } = await freshModule();
		const schema = structuredClone(filamentSchema);
		schema.definitions.slicer_key.enum.push('newslicer');

		const { keys, labels, descriptions } = buildSlicerConfig(schema);
		expect(keys.at(-2)).toBe('newslicer');
		expect(labels.newslicer).toBe('newslicer');
		expect(descriptions.newslicer).toBe('');
	});

	it('still reads the older shape, with every slicer in slicer_settings.properties', async () => {
		const { buildSlicerConfig } = await freshModule();
		const legacy = {
			definitions: {
				slicer_settings: {
					properties: {
						prusaslicer: { 'x-label': 'PrusaSlicer', 'x-description': 'Prusa' },
						generic: { 'x-label': 'Generic', description: 'All slicers' }
					}
				}
			}
		};
		const { keys, labels, descriptions } = buildSlicerConfig(legacy);
		expect(keys).toEqual(['prusaslicer', 'generic']);
		expect(labels.prusaslicer).toBe('PrusaSlicer');
		expect(descriptions.generic).toBe('All slicers');
	});
});

describe('slicer keys found in data', () => {
	beforeEach(() => {
		served = filamentSchema;
	});

	it("get a toggle and a form in that entity's form, before generic, and are saved back", async () => {
		const mod = await freshModule();
		await mod.loadSlicerConfig();

		const enabled = mod.initializeSlicerEnabled({ futureslicer: { profile_name: 'x' } });
		const keys = Object.keys(enabled);

		expect(enabled.futureslicer).toBe(true);
		expect(keys.at(-1)).toBe('generic');
		expect(keys.at(-2)).toBe('futureslicer');
		expect(keys).toContain('orcaslicer');
		expect(mod.slicerLabel('futureslicer')).toBe('futureslicer');
		expect(Object.keys(mod.initializeSlicerForms(enabled))).toContain('futureslicer');

		const forms = { futureslicer: mod.initializeSlicerForm('futureslicer', { profile_name: 'x' }) };
		expect(mod.buildSlicerSettings(enabled, forms)).toEqual({
			futureslicer: { profile_name: 'x' }
		});
	});

	it("do not leak into another entity's form", async () => {
		const mod = await freshModule();
		await mod.loadSlicerConfig();

		mod.initializeSlicerEnabled({ futureslicer: { profile_name: 'x' } });

		expect(Object.keys(mod.initializeSlicerEnabled({}))).not.toContain('futureslicer');
		expect(mod.getSlicerKeys()).not.toContain('futureslicer');
		expect(mod.slicerKeysFor()).toEqual([...filamentSchema.definitions.slicer_key.enum, 'generic']);
	});
});

describe('slicerKeysFor', () => {
	it('reads a one-shot iterable once, keeping generic', async () => {
		const mod = await freshModule();
		served = { definitions: { slicer_key: { enum: ['orcaslicer'] } } };
		await mod.loadSlicerConfig();
		function* keys() {
			yield 'futureslicer';
			yield 'generic';
		}
		expect(mod.slicerKeysFor(keys())).toEqual(['orcaslicer', 'futureslicer', 'generic']);
		served = filamentSchema;
	});
});

describe('slicer form', () => {
	it('hides the profile IDs slicer-profiles-db writes, so editors cannot change them', async () => {
		const { createSlicerSettingsSchema } = await freshModule();
		for (const isGeneric of [false, true]) {
			const props = createSlicerSettingsSchema(isGeneric).properties;
			expect(props).not.toHaveProperty('id');
			expect(props).not.toHaveProperty('generic_id');
		}
	});

	it('round-trips every field of an entry, including ones the form does not show', async () => {
		const { initializeSlicerForm, getSlicerData } = await freshModule();
		const entry = {
			profile_name: 'Bambu PLA Basic',
			id: 'GFA00',
			generic_id: 'GFL99',
			overrides: { filament_flow_ratio: ['0.98'] },
			nozzle_temp: 220,
			future_field: 'kept'
		};
		expect(getSlicerData(initializeSlicerForm('orcaslicer', entry))).toEqual(entry);
	});
});
