"use client";

import { useRef, useState } from "react";
import { RotateCcw, TriangleAlert } from "lucide-react";
import {
  ManualAccountsWorkspace,
  syntheticManualAccounts,
  type ArchiveManualAccountInput,
  type CreateManualAccountInput,
  type ManualAccountActionResult,
  type ManualAccountRecord,
  type RecordDatedBalanceInput,
  type RenameManualAccountInput,
} from "../../components/manual-accounts";

const PREVIEW_DATE = "2026-12-23";
const SIMULATED_DELAY_MS = 1200;

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

function sortSnapshotsNewestFirst(
  snapshots: ManualAccountRecord["balanceHistory"],
): ManualAccountRecord["balanceHistory"] {
  return [...snapshots].sort((a, b) => b.asOfDate.localeCompare(a.asOfDate));
}

export function ManualAccountsPreviewClient() {
  const [accounts, setAccounts] = useState<ManualAccountRecord[]>(() => [
    ...syntheticManualAccounts,
  ]);
  const [simulateFailure, setSimulateFailure] = useState(false);
  const [simulateDelay, setSimulateDelay] = useState(false);
  const [resetVersion, setResetVersion] = useState(0);
  const resetGenerationRef = useRef(0);
  const simulateDelayRef = useRef(false);
  const simulateFailureRef = useRef(false);
  const nextIdRef = useRef(1);

  async function handleCreateAccount(
    input: CreateManualAccountInput,
  ): Promise<ManualAccountActionResult> {
    const startedGeneration = resetGenerationRef.current;
    if (simulateDelayRef.current) {
      await wait(SIMULATED_DELAY_MS);
    }
    if (resetGenerationRef.current !== startedGeneration) {
      return { ok: false, error: "Preview reset." };
    }
    if (simulateFailureRef.current) {
      return {
        ok: false,
        error:
          "Simulated save failure: account was not added. All entered values were kept so you can retry.",
      };
    }

    const id = `acct-synth-new-${nextIdRef.current}`;
    nextIdRef.current += 1;

    const newRecord: ManualAccountRecord = {
      id,
      name: input.name,
      classification: input.classification,
      accountType: input.accountType,
      currency: input.currency,
      institutionName: input.institutionName,
      currentBalance: input.openingBalance,
      balanceHistory: input.openingBalance ? [input.openingBalance] : [],
      archivedAt: null,
    };

    setAccounts((prev) => [newRecord, ...prev]);
    return {
      ok: true,
      message:
        input.openingBalance === null
          ? `Added ${input.name} (${input.currency}) with missing balance.`
          : `Added ${input.name} (${input.currency}) with opening balance ${input.openingBalance.amount} ${input.currency}.`,
    };
  }

  async function handleRenameAccount(
    input: RenameManualAccountInput,
  ): Promise<ManualAccountActionResult> {
    const startedGeneration = resetGenerationRef.current;
    if (simulateDelayRef.current) {
      await wait(SIMULATED_DELAY_MS);
    }
    if (resetGenerationRef.current !== startedGeneration) {
      return { ok: false, error: "Preview reset." };
    }
    if (simulateFailureRef.current) {
      return {
        ok: false,
        error:
          "Simulated save failure: rename was not saved. Your draft name was kept.",
      };
    }

    setAccounts((prev) =>
      prev.map((account) =>
        account.id === input.accountId
          ? { ...account, name: input.name }
          : account,
      ),
    );
    return {
      ok: true,
      message: `Renamed account to ${input.name}.`,
    };
  }

  async function handleRecordBalance(
    input: RecordDatedBalanceInput,
  ): Promise<ManualAccountActionResult> {
    const startedGeneration = resetGenerationRef.current;
    if (simulateDelayRef.current) {
      await wait(SIMULATED_DELAY_MS);
    }
    if (resetGenerationRef.current !== startedGeneration) {
      return { ok: false, error: "Preview reset." };
    }
    if (simulateFailureRef.current) {
      return {
        ok: false,
        error:
          "Simulated save failure: balance snapshot was not saved. Your amount, date, and note were kept.",
      };
    }

    const snapshot = {
      amount: input.amount,
      currency: input.currency,
      asOfDate: input.asOfDate,
      ...(input.note ? { note: input.note } : {}),
    };

    setAccounts((prev) =>
      prev.map((account) => {
        if (account.id !== input.accountId) return account;
        // Preserve every earlier snapshot; place the new snapshot ahead of older entries.
        const updatedHistory = sortSnapshotsNewestFirst([
          snapshot,
          ...account.balanceHistory,
        ]);
        return {
          ...account,
          currentBalance: updatedHistory[0] ?? snapshot,
          balanceHistory: updatedHistory,
        };
      }),
    );
    return {
      ok: true,
      message: `Recorded ${input.amount} ${input.currency} for ${input.asOfDate}. Earlier snapshots were preserved.`,
    };
  }

  async function handleArchiveAccount(
    input: ArchiveManualAccountInput,
  ): Promise<ManualAccountActionResult> {
    const startedGeneration = resetGenerationRef.current;
    if (simulateDelayRef.current) {
      await wait(SIMULATED_DELAY_MS);
    }
    if (resetGenerationRef.current !== startedGeneration) {
      return { ok: false, error: "Preview reset." };
    }
    if (simulateFailureRef.current) {
      return {
        ok: false,
        error:
          "Simulated save failure: account was not archived. No changes were applied.",
      };
    }

    setAccounts((prev) =>
      prev.map((account) =>
        account.id === input.accountId
          ? { ...account, archivedAt: PREVIEW_DATE }
          : account,
      ),
    );
    return {
      ok: true,
      message: "Account archived. Dated balance history is retained.",
    };
  }

  function handleReset() {
    resetGenerationRef.current += 1;
    simulateFailureRef.current = false;
    simulateDelayRef.current = false;
    setAccounts([...syntheticManualAccounts]);
    setSimulateFailure(false);
    setSimulateDelay(false);
    setResetVersion(resetGenerationRef.current);
    nextIdRef.current = 1;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 rounded-3xl border border-[#163e34]/12 bg-white p-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <div className="flex items-start gap-2.5 text-sm text-[#38544b]">
          <TriangleAlert
            size={18}
            className="mt-0.5 shrink-0 text-[#8a4b10]"
            aria-hidden
          />
          <p className="leading-6">
            In-memory preview with synthetic data only. No API calls, storage,
            or totals are computed here.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-full border border-[#163e34]/20 bg-[#fafaf7] px-3.5 py-1.5 text-xs font-medium text-[#163e34] has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-[#163e34]">
            <input
              type="checkbox"
              checked={simulateDelay}
              onChange={(event) => {
                const checked = event.target.checked;
                simulateDelayRef.current = checked;
                setSimulateDelay(checked);
              }}
              className="h-4 w-4 accent-[#163e34]"
            />
            Simulate slow save
          </label>

          <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-full border border-[#163e34]/20 bg-[#fafaf7] px-3.5 py-1.5 text-xs font-medium text-[#163e34] has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-[#163e34]">
            <input
              type="checkbox"
              checked={simulateFailure}
              onChange={(event) => {
                const checked = event.target.checked;
                simulateFailureRef.current = checked;
                setSimulateFailure(checked);
              }}
              className="h-4 w-4 accent-[#8a4b10]"
            />
            Simulate save failure
          </label>

          <button
            type="button"
            onClick={handleReset}
            className="inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-full border border-[#163e34]/20 bg-white px-3.5 py-1.5 text-xs font-medium text-[#163e34] transition-colors hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34]"
          >
            <RotateCcw size={14} aria-hidden />
            Reset fixtures
          </button>
        </div>
      </div>

      <ManualAccountsWorkspace
        key={resetVersion}
        accounts={accounts}
        onCreateAccount={handleCreateAccount}
        onRenameAccount={handleRenameAccount}
        onRecordBalance={handleRecordBalance}
        onArchiveAccount={handleArchiveAccount}
        defaultBalanceDate={PREVIEW_DATE}
      />
    </div>
  );
}
