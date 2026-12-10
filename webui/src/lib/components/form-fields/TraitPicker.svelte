<script lang="ts">
	/**
	 * Trait pills plus an "Add" dropdown, for a filament's traits or a variant's.
	 *
	 * `value` is the entity's own `traits` object. When `inherited` is given (a variant,
	 * whose filament has traits), the filament's traits are shown greyed out: clicking
	 * one writes `false` to turn it off for this colour, and clicking a turned-off one
	 * deletes the override so it is inherited again. See `$lib/utils/traits.ts`.
	 */
	import type { Snippet } from 'svelte';
	import { TRAIT_CATEGORIES, findTraitByKey } from '$lib/config/traitConfig';
	import { PlusIcon, CloseIcon, ChevronDownIcon } from '$lib/components/icons';
	import { Button } from '$lib/components/ui';
	import { toggleSetItem } from '$lib/utils/setHelpers';
	import { traitEntries, type TraitMap } from '$lib/utils/traits';
	import Tooltip from './Tooltip.svelte';

	interface Props {
		value: TraitMap;
		/** The filament's traits, when editing a variant. Leave out for a filament. */
		inherited?: TraitMap;
		tooltip?: string;
		/** Rendered between the header and the pills (suggestions, conflict hints). */
		children?: Snippet;
	}

	let { value = $bindable({}), inherited, tooltip, children }: Props = $props();

	// A filament inherits nothing, so a `false` on it means nothing and isn't shown.
	let entries = $derived(
		inherited
			? traitEntries(value, inherited)
			: traitEntries(value).filter((e) => e.origin !== 'removed')
	);
	let hasInherited = $derived(Object.values(inherited ?? {}).some((v) => v === true));
	/** Keys this entity effectively carries, hidden from the Add dropdown. */
	let carried = $derived(new Set(entries.filter((e) => e.origin !== 'removed').map((e) => e.key)));

	function setValue(next: TraitMap) {
		value = next;
	}

	function without(key: string): TraitMap {
		const rest = { ...value };
		delete rest[key];
		return rest;
	}

	/** Own trait: drop it. Inherited: turn it off here. Turned off: inherit it again. */
	function toggle(key: string, origin: 'own' | 'inherited' | 'removed') {
		if (origin === 'inherited') setValue({ ...value, [key]: false });
		else setValue(without(key));
	}

	/** Adding a trait the filament already has just clears the override. */
	function addTrait(key: string) {
		setValue(inherited?.[key] === true ? without(key) : { ...value, [key]: true });
	}

	// Dropdown + search state
	let traitSearch = $state('');
	let expandedCategories = $state<Set<string>>(new Set(['appearance']));
	let showTraitDropdown = $state(false);
	let addButtonRef = $state<HTMLSpanElement | null>(null);
	let dropdownPosition = $state({ top: 0, right: 0 });

	let filteredCategories = $derived.by(() => {
		if (!traitSearch.trim()) return TRAIT_CATEGORIES;
		const search = traitSearch.toLowerCase();
		const filtered: typeof TRAIT_CATEGORIES = {};
		for (const [catKey, category] of Object.entries(TRAIT_CATEGORIES)) {
			const matching = category.traits.filter(
				(t) =>
					t.label.toLowerCase().includes(search) || t.description.toLowerCase().includes(search)
			);
			if (matching.length > 0) filtered[catKey] = { ...category, traits: matching };
		}
		return filtered;
	});

	function toggleTraitDropdown() {
		if (!showTraitDropdown && addButtonRef) {
			const rect = addButtonRef.getBoundingClientRect();
			dropdownPosition = { top: rect.bottom + 4, right: window.innerWidth - rect.right };
		}
		showTraitDropdown = !showTraitDropdown;
		if (showTraitDropdown) traitSearch = '';
	}
</script>

<svelte:window
	onkeydown={(e) => {
		if (e.key === 'Escape' && showTraitDropdown) {
			e.stopImmediatePropagation();
			showTraitDropdown = false;
		}
	}}
/>

<div class="mb-3 flex items-center justify-between">
	<h3 class="flex items-center text-sm font-medium text-foreground">
		Traits
		{#if tooltip}<Tooltip text={tooltip} />{/if}
	</h3>
	<span bind:this={addButtonRef}>
		<Button variant="outline" size="sm" onclick={toggleTraitDropdown} class="border-dashed">
			<PlusIcon class="h-3 w-3" />
			Add
		</Button>
	</span>
</div>

{@render children?.()}

<div class="flex flex-wrap gap-1.5">
	{#each entries as { key, origin } (key)}
		{@const info = findTraitByKey(key)}
		{#if origin === 'own'}
			<Button
				variant="secondary"
				size="sm"
				onclick={() => toggle(key, origin)}
				class="h-7 rounded-full px-3 text-xs"
				title="Click to remove: {info?.description}"
			>
				{info?.label || key}
				<CloseIcon class="h-3 w-3" />
			</Button>
		{:else if origin === 'inherited'}
			<Button
				variant="outline"
				size="sm"
				onclick={() => toggle(key, origin)}
				class="h-7 rounded-full border-dashed px-3 text-xs text-muted-foreground opacity-70 hover:opacity-100"
				title="From the filament. Click to turn it off for this colour. {info?.description ?? ''}"
			>
				{info?.label || key}
			</Button>
		{:else}
			<Button
				variant="outline"
				size="sm"
				onclick={() => toggle(key, origin)}
				class="h-7 rounded-full border-dashed px-3 text-xs text-muted-foreground line-through opacity-60 hover:opacity-100"
				title="Turned off for this colour. Click to inherit it from the filament again."
			>
				{info?.label || key}
			</Button>
		{/if}
	{/each}
	{#if entries.length === 0}
		<span class="text-xs text-muted-foreground">No traits selected</span>
	{/if}
</div>

{#if hasInherited}
	<p class="mt-2 text-xs text-muted-foreground">
		Greyed traits come from the filament. Click one to turn it off for just this colour.
	</p>
{/if}

{#if showTraitDropdown}
	<!-- svelte-ignore a11y_no_static_element_interactions a11y_click_events_have_key_events -->
	<div class="fixed inset-0 z-[99]" onclick={() => (showTraitDropdown = false)}></div>
	<div
		class="fixed z-100 flex max-h-80 w-72 flex-col overflow-hidden rounded-lg border border-border bg-popover shadow-lg"
		style="top: {dropdownPosition.top}px; right: {dropdownPosition.right}px;"
		role="listbox"
		aria-label="Select traits"
	>
		<div class="border-b border-border p-2">
			<input
				type="text"
				bind:value={traitSearch}
				placeholder="Search traits..."
				class="w-full rounded border border-border bg-background px-2 py-1.5 text-sm text-foreground focus:border-ring focus:ring-1 focus:ring-ring"
			/>
		</div>

		<div class="flex-1 overflow-y-auto p-1">
			{#each Object.entries(filteredCategories) as [catKey, category] (catKey)}
				{@const addable = category.traits.filter((t) => !carried.has(t.key))}
				{#if addable.length > 0}
					<div class="mb-1">
						<Button
							variant="ghost"
							size="sm"
							onclick={() => (expandedCategories = toggleSetItem(expandedCategories, catKey))}
							class="h-auto w-full justify-between px-2 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground"
						>
							<span>{category.label}</span>
							<ChevronDownIcon
								class="h-3 w-3 transition-transform {expandedCategories.has(catKey)
									? 'rotate-180'
									: ''}"
							/>
						</Button>
						{#if expandedCategories.has(catKey)}
							<div class="space-y-0.5 py-1 pl-2">
								{#each addable as trait (trait.key)}
									<Button
										variant="ghost"
										size="sm"
										onclick={() => addTrait(trait.key)}
										class="h-auto w-full justify-start px-2 py-1 text-xs hover:bg-primary/10"
										title={trait.description}
									>
										<PlusIcon class="h-3 w-3 text-muted-foreground" />
										{trait.label}
									</Button>
								{/each}
							</div>
						{/if}
					</div>
				{/if}
			{/each}

			{#if Object.keys(filteredCategories).length === 0}
				<div class="py-4 text-center text-sm text-muted-foreground">No traits found</div>
			{/if}
		</div>
	</div>
{/if}
