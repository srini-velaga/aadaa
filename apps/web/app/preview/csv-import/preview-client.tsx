"use client";
import { useRef, useState } from "react";
import {
  BatchHistory,
  type Batch,
} from "../../components/csv-import/batch-history";
import { CsvImport } from "../../components/csv-import/csv-import";
import type { SampleFile } from "../../components/csv-import/csv-import.validation";

const columns = ["Posted", "Value", "Payee"];
const files: SampleFile[] = [
  {
    name: "December.csv",
    columns,
    rows: [
      { Posted: "2025-12-01", Value: "-12.40", Payee: "Birch Books" },
      { Posted: "2025-12-02", Value: "", Payee: "Cedar Market" },
      { Posted: "2025-12-03", Value: "-6.75", Payee: "Willow Street Coffee" },
    ],
  },
  {
    name: "January.csv",
    columns,
    rows: [
      { Posted: "01/02/2026", Value: "12.40", Payee: "Oak Studio" },
      { Posted: "01/02/2026", Value: "12.400", Payee: "Oak Studio" },
      { Posted: "01/03/2026", Value: "-5.00", Payee: "Oak Studio" },
    ],
  },
  { name: "Headers only.csv", columns, rows: [] },
];
const previous: Batch = {
  id: 1,
  file: "November.csv",
  account: "Pine Checking",
  date: "2025-12-01",
  rows: [{ date: "2025-11-30", amount: "-25.00", merchant: "Fern Supply" }],
};
const scenarios = [
  "Ready",
  "Still loading",
  "No manual accounts",
  "Import fails once",
];

function Workspace({ scenario }: { scenario: string }) {
  const [batches, setBatches] = useState([previous]);
  const next = useRef(2);
  const fail = useRef(scenario === "Import fails once");
  if (scenario === "Still loading")
    return <p role="status">Loading manual accounts…</p>;
  if (scenario === "No manual accounts")
    return (
      <p role="status">No manual accounts yet. Create one before importing.</p>
    );
  const accounts = ["Pine Checking", "Birch Savings"].map((name) => ({
    name,
    existing: [
      ...(name === "Pine Checking"
        ? [{ date: "2025-12-03", amount: "-6.75", merchant: "Willow Cafe" }]
        : []),
      ...batches
        .filter((batch) => batch.account === name)
        .flatMap((batch) => batch.rows),
    ],
  }));
  return (
    <>
      <CsvImport
        files={files}
        accounts={accounts}
        onImport={async (file, account, rows) => {
          await new Promise((resolve) => setTimeout(resolve, 350));
          if (fail.current) {
            fail.current = false;
            throw new Error("Synthetic failure");
          }
          const batch = {
            id: next.current++,
            file,
            account,
            date: "2026-01-05",
            rows,
          };
          setBatches((current) => [batch, ...current]);
        }}
      />
      <BatchHistory
        batches={batches}
        onUndo={(id) =>
          setBatches((current) => current.filter((batch) => batch.id !== id))
        }
      />
    </>
  );
}

export function CsvImportPreviewClient() {
  const [scenario, setScenario] = useState(scenarios[0]);
  return (
    <div className="max-w-3xl">
      <label className="mb-6 flex flex-wrap items-center gap-3 text-sm font-semibold">
        Preview scenario
        <select
          className="rounded-xl border border-muted bg-white p-3 font-normal"
          value={scenario}
          onChange={(e) => setScenario(e.target.value)}
        >
          {scenarios.map((value) => (
            <option key={value}>{value}</option>
          ))}
        </select>
      </label>
      <Workspace key={scenario} scenario={scenario} />
    </div>
  );
}
