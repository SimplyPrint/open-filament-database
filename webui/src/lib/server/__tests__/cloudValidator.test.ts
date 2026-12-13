/**
 * Cloud validation compiles the API's schemas with Ajv, registering every sub-schema their
 * `./x_schema.json` references reach. These tests serve the checkout's real schemas as the
 * API would, so a reference the validator can't resolve fails here instead of on every
 * submission (#1023).
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { readFileSync } from 'fs';
import path from 'path';
import type { Job } from '../jobManager';

const SCHEMAS_DIR = path.join(process.cwd(), '../schemas');

type Schema = { properties: Record<string, unknown> };

function realSchema(file: string): Schema {
	return JSON.parse(readFileSync(path.join(SCHEMAS_DIR, file), 'utf-8'));
}

/**
 * Serve schemas the way the dataset API does: `overrides` replace or add files, and a
 * `null` override makes that file 404, like an API deployed before it existed.
 */
function serveSchemas(overrides: Record<string, object | null> = {}) {
	return vi.fn(async (input: string | URL) => {
		const url = String(input);
		const match = url.match(/\/api\/v1\/schemas\/([a-z0-9_]+\.json)$/);
		if (!match) return new Response('not found', { status: 404 });
		const file = match[1];
		if (file in overrides) {
			const body = overrides[file];
			return body === null
				? new Response('not found', { status: 404 })
				: new Response(JSON.stringify(body), { status: 200 });
		}
		try {
			return new Response(readFileSync(path.join(SCHEMAS_DIR, file), 'utf-8'), { status: 200 });
		} catch {
			return new Response('not found', { status: 404 });
		}
	});
}

const FILAMENT_PATH = 'brands/dancyn_3d_prints/materials/pla/filaments/pla_metal_series';
const VARIANT_PATH = `${FILAMENT_PATH}/variants/ember_steel`;

const filament = {
	id: 'pla_metal_series',
	name: 'PLA Metal Series',
	diameter_tolerance: 0.02,
	density: 1.24,
	min_print_temperature: 190,
	max_print_temperature: 220,
	traits: { translucent: true }
};

const variant = {
	id: 'ember_steel',
	name: 'Ember Steel',
	color_hex: '#8A3B2E',
	traits: { translucent: false }
};

const changes = [
	{ entity: { type: 'filament', path: FILAMENT_PATH }, operation: 'update', data: filament },
	{ entity: { type: 'variant', path: VARIANT_PATH }, operation: 'create', data: variant }
];

async function validate(data: unknown[] = changes) {
	// Fresh module per test: the schema cache is module-level.
	vi.resetModules();
	const { runCloudValidation } = await import('../cloudValidator');
	const job: Job = {
		id: 'test',
		type: 'validation',
		startTime: Date.now(),
		status: 'running',
		events: []
	};
	await runCloudValidation(job, data, {});
	if (job.status !== 'complete' || !job.result) {
		throw new Error(`Validation did not complete: ${JSON.stringify(job.events)}`);
	}
	return job.result as {
		is_valid: boolean;
		errors: Array<{ category: string; level: string; message: string; path?: string }>;
	};
}

function schemaErrors(result: Awaited<ReturnType<typeof validate>>) {
	return result.errors.filter((e) => e.category === 'JSON Schema');
}

describe('cloud validation schema references', () => {
	beforeEach(() => {
		vi.stubGlobal('fetch', serveSchemas());
	});

	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it('compiles the real filament and variant schemas, traits included', async () => {
		const result = await validate();
		expect(schemaErrors(result)).toEqual([]);
		expect(result.is_valid).toBe(true);
	});

	it('still checks data against the traits schema', async () => {
		const result = await validate([
			{
				entity: { type: 'variant', path: VARIANT_PATH },
				operation: 'create',
				data: { ...variant, traits: { not_a_trait: true } }
			}
		]);
		expect(result.is_valid).toBe(false);
		expect(result.errors.some((e) => e.message.includes('not_a_trait'))).toBe(true);
	});

	it('resolves a sub-schema it has never heard of', async () => {
		// The API ships a new sub-schema before the editor is redeployed.
		const withNewRef = realSchema('filament_schema.json');
		withNewRef.properties.recycling = { $ref: './recycling_schema.json' };
		vi.stubGlobal(
			'fetch',
			serveSchemas({
				'filament_schema.json': withNewRef,
				'recycling_schema.json': {
					type: 'object',
					properties: { code: { type: 'integer' } },
					additionalProperties: false
				}
			})
		);

		const ok = await validate([
			{
				entity: { type: 'filament', path: FILAMENT_PATH },
				operation: 'update',
				data: { ...filament, recycling: { code: 7 } }
			}
		]);
		expect(schemaErrors(ok)).toEqual([]);

		const bad = await validate([
			{
				entity: { type: 'filament', path: FILAMENT_PATH },
				operation: 'update',
				data: { ...filament, recycling: { code: 'seven' } }
			}
		]);
		expect(bad.is_valid).toBe(false);
		expect(schemaErrors(bad).some((e) => e.message.includes('Schema compilation error'))).toBe(
			false
		);
	});

	it('resolves a sub-schema’s own definitions and the sub-schemas it refers to', async () => {
		const withNewRef = realSchema('filament_schema.json');
		withNewRef.properties.recycling = { $ref: './recycling_schema.json' };
		vi.stubGlobal(
			'fetch',
			serveSchemas({
				'filament_schema.json': withNewRef,
				'recycling_schema.json': {
					type: 'object',
					definitions: { code: { type: 'integer', minimum: 1, maximum: 7 } },
					properties: {
						code: { $ref: '#/definitions/code' },
						material: { $ref: './material_types_schema.json' }
					},
					additionalProperties: false
				}
			})
		);

		const ok = await validate([
			{
				entity: { type: 'filament', path: FILAMENT_PATH },
				operation: 'update',
				data: { ...filament, recycling: { code: 7, material: 'PLA' } }
			}
		]);
		expect(schemaErrors(ok)).toEqual([]);

		const bad = await validate([
			{
				entity: { type: 'filament', path: FILAMENT_PATH },
				operation: 'update',
				data: { ...filament, recycling: { code: 9, material: 'NOT_A_MATERIAL' } }
			}
		]);
		const messages = schemaErrors(bad).map((e) => e.message);
		expect(messages.some((m) => m.startsWith('/recycling/code'))).toBe(true);
		expect(messages.some((m) => m.startsWith('/recycling/material'))).toBe(true);
	});

	it('falls back to the checkout copy when the API lacks a sub-schema', async () => {
		vi.stubGlobal('fetch', serveSchemas({ 'traits_schema.json': null }));
		const result = await validate();
		expect(schemaErrors(result)).toEqual([]);
		expect(result.is_valid).toBe(true);
	});

	it('resolves a reference into a sub-schema’s definitions', async () => {
		const withFragment = realSchema('filament_schema.json');
		withFragment.properties.recycling = { $ref: 'recycling_schema.json#/definitions/code' };
		vi.stubGlobal(
			'fetch',
			serveSchemas({
				'filament_schema.json': withFragment,
				'recycling_schema.json': { definitions: { code: { type: 'integer' } } }
			})
		);
		const bad = await validate([
			{
				entity: { type: 'filament', path: FILAMENT_PATH },
				operation: 'update',
				data: { ...filament, recycling: 'seven' }
			}
		]);
		const messages = schemaErrors(bad).map((e) => e.message);
		expect(messages.some((m) => m.includes('Schema compilation error'))).toBe(false);
		expect(messages.some((m) => m.startsWith('/recycling'))).toBe(true);
	});

	it('asks the API for a missing sub-schema once per submission, not once per entity', async () => {
		const fetchMock = serveSchemas({ 'traits_schema.json': null });
		vi.stubGlobal('fetch', fetchMock);
		await validate();
		const traitFetches = fetchMock.mock.calls.filter(([u]) =>
			String(u).endsWith('/traits_schema.json')
		);
		expect(traitFetches).toHaveLength(1);
	});

	it('never follows a reference outside the schemas folder', async () => {
		const sneaky = realSchema('filament_schema.json');
		sneaky.properties.traits = { $ref: '../package_schema.json' };
		const fetchMock = serveSchemas({ 'filament_schema.json': sneaky });
		vi.stubGlobal('fetch', fetchMock);

		await validate([changes[0]]);
		const urls = fetchMock.mock.calls.map(([u]) => String(u));
		expect(urls.some((u) => u.includes('..') || u.includes('package_schema'))).toBe(false);
	});
});
