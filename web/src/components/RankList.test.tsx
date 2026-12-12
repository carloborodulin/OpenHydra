import { render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import { describe, expect, it } from "vitest";
import { RankList } from "./RankList";

const rows = (pairs: [string, number | null][]) =>
  pairs.map(([label, value]) => ({ category: "force", label, value }));

describe("RankList", () => {
  it("puts rank 1 first, keeps ties, and drops answers without a rank", () => {
    // The FBI 2022 national "Force applied" group: Canine and Taser tie at 3.
    const data = rows([
      ["Other", 5],
      ["Canine", 3],
      ["Firearm", 1],
      ["Hands-fists-feet", 2],
      ["Electronic control weapon (Taser®)", 3],
      ["Unknown", null],
    ]);
    render(<RankList data={data} label="Type of Force, 2022" />);
    const table = screen.getByRole("table", { name: "Type of Force, 2022" });
    const body = within(table).getAllByRole("row").slice(1);
    expect(body.map((r) => r.textContent)).toEqual([
      "1Firearm",
      "2Hands-fists-feet",
      "3Canine",
      "3Electronic control weapon (Taser®)",
      "5Other",
    ]);
    expect(screen.getByText(/^5 categories · Rank 1 is the most frequent/)).toBeInTheDocument();
  });

  it("shows only the top ranks and says so", () => {
    const data = rows(Array.from({ length: 13 }, (_, i) => [`Answer ${i + 1}`, i + 1]));
    render(<RankList data={data} label="Means of Resistance, 2021" />);
    expect(screen.getAllByRole("row")).toHaveLength(7); // header + top 6
    expect(screen.getByText(/^Top 6 of 13 categories/)).toBeInTheDocument();
    expect(screen.queryByText("Answer 7")).not.toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = render(
      <RankList data={rows([["Firearm", 1]])} label="Type of Force, 2022" />,
    );
    const result = await axe.run(container, {
      rules: { "color-contrast": { enabled: false }, region: { enabled: false } },
    });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });
});
