import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { BlankCellHatch, BlankCellRunWarning } from "./BlankCellHatch";

describe("BlankCellHatch and BlankCellRunWarning (M2-T09)", () => {
  it("renders a conspicuous diagonal hazard hatch and VOID label for unfilled cells", () => {
    const html = renderToStaticMarkup(<BlankCellHatch cellLabel="R0C1" />);
    expect(html).toContain('data-testid="blank-cell-hatch"');
    expect(html).toContain('data-cell-state="void"');
    expect(html).toContain("repeating-linear-gradient(45deg");
    expect(html).toContain("VOID (R0C1)");
  });

  it("renders pre-run blocked warning with quick-fix button when blank cells exist", () => {
    const html = renderToStaticMarkup(<BlankCellRunWarning blankCount={3} />);
    expect(html).toContain('data-testid="blank-cell-run-warning"');
    expect(html).toContain('data-run-blocked="true"');
    expect(html).toContain("Run blocked: 3 unfilled blank cell(s)");
    expect(html).toContain('data-testid="blank-cell-quick-fix"');
    expect(html).toContain("Fill 3 blank cell(s) with user sub-part");
  });

  it("renders nothing when zero blank cells remain", () => {
    const html = renderToStaticMarkup(<BlankCellRunWarning blankCount={0} />);
    expect(html).toBe("");
  });
});
