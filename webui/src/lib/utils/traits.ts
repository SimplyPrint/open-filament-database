/**
 * Trait inheritance, mirroring `ofd/traits.py`.
 *
 * A filament's `traits` apply to every colour. A variant's own `traits` override them:
 * `true` adds a trait for that colour, `false` removes one the filament sets, and a key
 * the variant leaves out is inherited. Anything asking "does this colour have trait X"
 * should go through `effectiveTraits`, or it misses traits that live on the filament.
 */

export type TraitMap = Record<string, boolean>;

/** The `traits` object written on one entity, or `{}`. */
export function ownTraits(entity: { traits?: unknown } | null | undefined): TraitMap {
	const traits = entity?.traits;
	return traits && typeof traits === 'object' && !Array.isArray(traits) ? (traits as TraitMap) : {};
}

/** A colour's traits: the filament's, overlaid with the variant's own (`false` kept). */
export function effectiveTraits(
	filament: { traits?: unknown } | null | undefined,
	variant: { traits?: unknown } | null | undefined
): TraitMap {
	return { ...ownTraits(filament), ...ownTraits(variant) };
}

/** Keys set to `true` in a trait map. */
export function trueKeys(traits: TraitMap | null | undefined): string[] {
	return traits ? Object.keys(traits).filter((key) => traits[key] === true) : [];
}

/** Where a colour's trait comes from, for display. */
export type TraitOrigin =
	/** Set to true on the variant itself. */
	| 'own'
	/** Inherited from the filament, not overridden. */
	| 'inherited'
	/** The filament sets it, the variant turns it off. */
	| 'removed';

export interface TraitEntry {
	key: string;
	origin: TraitOrigin;
}

/**
 * Every trait worth showing for a colour, in display order: its own, then the ones it
 * inherits, then the inherited ones it turns off. A `false` with nothing to turn off
 * is listed as removed too, so it stays visible and can be cleared.
 */
export function traitEntries(own: TraitMap, inherited: TraitMap = {}): TraitEntry[] {
	const entries: TraitEntry[] = [];
	for (const key of Object.keys(own)) {
		if (own[key] === true && inherited[key] !== true) entries.push({ key, origin: 'own' });
	}
	for (const key of Object.keys(inherited)) {
		if (inherited[key] === true && own[key] !== false) entries.push({ key, origin: 'inherited' });
	}
	for (const key of Object.keys(own)) {
		if (own[key] === false) entries.push({ key, origin: 'removed' });
	}
	return entries;
}

/**
 * The dataset's variant `traits` are resolved (the filament's, overridden by the
 * colour's), with what variant.json itself says in `own_traits`. The editor edits the
 * overrides, so put those back in `traits`; otherwise saving would copy every inherited
 * trait into the variant. A dataset without `own_traits` predates filament traits, and
 * its `traits` are already the variant's own.
 */
export function foldCloudTraits<T>(variant: T): T {
	if (!variant || typeof variant !== 'object' || !('own_traits' in variant)) return variant;
	const { own_traits: own, ...rest } = variant as Record<string, unknown>;
	if (own && typeof own === 'object' && Object.keys(own).length > 0) rest.traits = own;
	else delete rest.traits;
	return rest as T;
}

/**
 * The overrides a colour needs under `filament` to end up with `effective`: every key
 * whose value differs from the filament's. Used when a colour copied with its resolved
 * traits is pasted under a filament (the same one or another).
 */
export function overridesAgainst(effective: TraitMap, filament: TraitMap = {}): TraitMap {
	const out: TraitMap = {};
	for (const [key, value] of Object.entries(effective)) {
		if ((filament[key] === true) !== (value === true)) out[key] = value === true;
	}
	return out;
}
