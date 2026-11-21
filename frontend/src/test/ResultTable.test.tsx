/**
 * Task 9.6 — ResultTable: null vs zero vs empty rendering.
 */
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ResultTable } from "@/components/ResultTable";

describe("ResultTable", () => {
  it("renders column headers and row data", () => {
    render(
      <ResultTable
        columns={["currency", "total_sales"]}
        rows={[["USD", "31965.91"]]}
        rowCount={1}
        truncated={false}
      />
    );
    expect(screen.getByText("currency")).toBeInTheDocument();
    expect(screen.getByText("31965.91")).toBeInTheDocument();
    expect(screen.getByText("1 row")).toBeInTheDocument();
  });

  it("renders NULL cell distinctly as 'NULL' text", () => {
    render(
      <ResultTable
        columns={["total"]}
        rows={[[null]]}
        rowCount={1}
        truncated={false}
      />
    );
    expect(screen.getByText("NULL")).toBeInTheDocument();
    expect(screen.queryByText("0")).not.toBeInTheDocument();
  });

  it("renders genuine zero as '0.00', not NULL", () => {
    render(
      <ResultTable
        columns={["currency", "total_sales"]}
        rows={[["USD", "0.00"]]}
        rowCount={1}
        truncated={false}
      />
    );
    expect(screen.getByText("0.00")).toBeInTheDocument();
    expect(screen.queryByText("NULL")).not.toBeInTheDocument();
  });

  it("shows no-results message for an empty row array", () => {
    render(
      <ResultTable
        columns={["currency", "total_sales"]}
        rows={[]}
        rowCount={0}
        truncated={false}
      />
    );
    expect(screen.getByText(/No results returned/i)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("shows truncation notice when truncated is true", () => {
    render(
      <ResultTable
        columns={["id"]}
        rows={[["1"]]}
        rowCount={1000}
        truncated={true}
      />
    );
    expect(screen.getByText(/truncated/i)).toBeInTheDocument();
  });

  it("renders nothing when columns array is empty", () => {
    const { container } = render(
      <ResultTable columns={[]} rows={[]} rowCount={0} truncated={false} />
    );
    expect(container.firstChild).toBeNull();
  });
});
