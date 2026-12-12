import type { ArrestRow } from "../lib/api";

/**
 * Answers that the FBI orders by rank and gives no counts for. Rank 1 is the
 * most frequent answer, and equal ranks are ties. A bar chart draws rank 1 as
 * the shortest bar, so this component shows a table in rank order.
 */
export function RankList({
  data,
  label,
  limit = 6,
}: {
  data: ArrestRow[];
  /** A short description of the table for assistive technology. */
  label: string;
  limit?: number;
}) {
  const ranked = data
    .filter((d): d is ArrestRow & { value: number } => d.value != null)
    .sort((a, b) => a.value - b.value || a.label.localeCompare(b.label));
  const rows = ranked.slice(0, limit);
  const note =
    ranked.length > rows.length
      ? `Top ${rows.length} of ${ranked.length} categories`
      : `${ranked.length} categories`;

  return (
    <div className="flex h-full min-h-0 flex-col gap-1">
      <div className="min-h-0 flex-1 overflow-auto">
        <table className="mono w-full border-collapse text-left text-[0.7rem]">
          <caption className="sr-only">{label}</caption>
          <thead>
            <tr className="text-muted">
              <th scope="col" className="w-16 py-1 pr-2 font-normal">
                FBI rank
              </th>
              <th scope="col" className="py-1 font-normal">
                Category
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((d) => (
              <tr key={d.label} className="border-t border-line">
                <td className="py-1 pr-2 text-ink tabular-nums">{d.value}</td>
                <td className="py-1 text-ink">{d.label}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mono shrink-0 text-[0.6rem] text-muted">
        {note} · Rank 1 is the most frequent · The FBI gives no counts
      </p>
    </div>
  );
}
