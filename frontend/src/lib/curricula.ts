// Dropdown grouping: top-5 most recently updated, then the full list A→Z
// (recents repeat in the alphabetical group by design).
export function curriculumGroups(curricula: any[]) {
  const recent = [...curricula]
    .sort((a, b) => String(b.updated_at ?? '').localeCompare(String(a.updated_at ?? '')))
    .slice(0, 5);
  const all = [...curricula].sort((a, b) =>
    a.title.localeCompare(b.title, undefined, { sensitivity: 'base' })
  );
  return { recent, all };
}
