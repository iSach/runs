export function latestOnlySelection(filteredRunIds) {
  if (!filteredRunIds || filteredRunIds.length === 0) return [];
  return [filteredRunIds[0]];
}

export function reconcileSelectedRuns(prevSelected, newOrderedIds, prevOrderedIds) {
  const prev = prevSelected ?? [];
  const ordered = newOrderedIds ?? [];
  const prevOrdered = prevOrderedIds ?? [];
  const newIdSet = new Set(ordered);
  const kept = prev.filter((r) => newIdSet.has(r));

  if (prev.length === 0 || kept.length === 0) {
    // Keep first load bounded; users can still select all runs explicitly.
    return ordered.slice(0, 5);
  }

  // The default five-run window follows newly arrived runs. A manual partial
  // selection that differs from the previous newest five remains untouched.
  const defaultWindow = prev.length === Math.min(5, prevOrdered.length)
    && prev.length > 0
    && prev.every((id, index) => id === prevOrdered[index]);
  if (defaultWindow && ordered.length > 5) {
    return ordered.slice(0, 5);
  }

  const allPrevSelected =
    prevOrdered.length > 0 && prev.length === prevOrdered.length;
  if (allPrevSelected) {
    const keptSet = new Set(kept);
    const additions = ordered.filter((r) => !keptSet.has(r));
    return [...kept, ...additions];
  }

  return kept;
}
