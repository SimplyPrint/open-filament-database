import { describe, it, expect } from 'vitest';
import {
	effectiveTraits,
	foldCloudTraits,
	overridesAgainst,
	ownTraits,
	traitEntries,
	trueKeys
} from '../traits';

describe('effectiveTraits', () => {
	it('overlays the variant on the filament, keeping false', () => {
		const filament = { traits: { silk: true, matte: true } };
		const variant = { traits: { matte: false, glow: true } };
		expect(effectiveTraits(filament, variant)).toEqual({ silk: true, matte: false, glow: true });
		expect(trueKeys(effectiveTraits(filament, variant))).toEqual(['silk', 'glow']);
	});

	it('treats missing or malformed traits as empty', () => {
		expect(effectiveTraits(null, undefined)).toEqual({});
		expect(ownTraits({ traits: ['silk'] })).toEqual({});
	});
});

describe('traitEntries', () => {
	it('lists own, then inherited, then turned-off traits', () => {
		expect(traitEntries({ glow: true, matte: false }, { silk: true, matte: true })).toEqual([
			{ key: 'glow', origin: 'own' },
			{ key: 'silk', origin: 'inherited' },
			{ key: 'matte', origin: 'removed' }
		]);
	});

	it('shows a redundant own trait once, as inherited', () => {
		expect(traitEntries({ silk: true }, { silk: true })).toEqual([
			{ key: 'silk', origin: 'inherited' }
		]);
	});
});

describe('foldCloudTraits', () => {
	it('replaces resolved traits with the variant’s own', () => {
		const folded = foldCloudTraits({
			name: 'Red',
			traits: { silk: true, matte: false },
			own_traits: { matte: false }
		});
		expect(folded).toEqual({ name: 'Red', traits: { matte: false } });
	});

	it('drops traits when the variant has none of its own', () => {
		expect(foldCloudTraits({ traits: { silk: true }, own_traits: {} })).toEqual({});
	});

	it('leaves a dataset without own_traits alone', () => {
		expect(foldCloudTraits({ traits: { silk: true } })).toEqual({ traits: { silk: true } });
	});
});

describe('overridesAgainst', () => {
	it('keeps only what differs from the target filament', () => {
		const effective = { silk: true, matte: false, glow: true };
		expect(overridesAgainst(effective, { silk: true, matte: true })).toEqual({
			matte: false,
			glow: true
		});
	});

	it('round-trips a colour pasted back under its own filament', () => {
		const filament = { silk: true, matte: true };
		const own = { matte: false, glow: true };
		expect(
			overridesAgainst(effectiveTraits({ traits: filament }, { traits: own }), filament)
		).toEqual(own);
	});

	it('drops a false with nothing to turn off', () => {
		expect(overridesAgainst({ matte: false }, {})).toEqual({});
	});
});
