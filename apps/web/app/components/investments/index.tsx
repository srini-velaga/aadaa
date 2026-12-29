"use client";

import { useMemo } from "react";
import { formatExactAmount, UNAVAILABLE } from "../charts/charts-format";
import { FieldScene, LoadingScene, SceneFrame } from "../fields/field-scene";
import { SCENE_NOTE_CLASS } from "../fields/scene-note";
import { TILE_CLASS } from "../transactions/transactions.styles";
import { formatTransactionDate as date } from "../transactions/transactions.format";
import type { InvestmentsData, InvestmentsProps } from "./investments.types";
import { type Holding, readHoldings } from "./parts";
import { PositionsTile } from "./positions";
import { PricedTile } from "./priced";

export type { InvestmentsData, InvestmentsProps } from "./investments.types";

/** What the holdings are, or why there is nothing to list. */
function emptyText(data: InvestmentsData, holdings: readonly Holding[]) {
  if (!data.holdingsAsOf)
    return "Holdings are unknown. No complete snapshot has been reported.";
  if (holdings.length > 1) return null;
  if (data.cash === null)
    return "No positions were reported. Cash was not reported.";
  if (/[1-9]/.test(data.cash)) return null;
  return `This account holds nothing. There are no positions and cash is ${formatExactAmount(data.cash, data.currency, "en-US") ?? UNAVAILABLE}.`;
}

function Holdings({
  name,
  data,
  beside,
  inline,
}: {
  name: string;
  data: InvestmentsData;
  beside: boolean;
  inline?: boolean;
}) {
  const { holdings, fields, below } = useMemo(() => readHoldings(data), [data]);
  const { currency, accountValue, accountAsOf, holdingsAsOf } = data;
  const empty = emptyText(data, holdings);
  return (
    <div className="grid grid-cols-1 gap-4 wrap-anywhere">
      {!inline && (
        <FieldScene
          size="high"
          title={name}
          amount={accountValue}
          currency={currency}
          note={
            accountAsOf ? (
              <>
                Reported account value,{" "}
                <time dateTime={accountAsOf}>{date(accountAsOf)}</time>
              </>
            ) : (
              "The account value was not reported"
            )
          }
          fields={fields}
          label={`Holdings in ${name}`}
        />
      )}
      <p
        className={
          inline
            ? "text-sm text-muted"
            : SCENE_NOTE_CLASS[beside ? "beside" : "below"]
        }
      >
        {holdingsAsOf ? (
          <>
            Positions and cash as of{" "}
            <time dateTime={holdingsAsOf}>{date(holdingsAsOf)}</time>, in{" "}
            {currency}
          </>
        ) : (
          `In ${currency}`
        )}
      </p>
      {empty ? (
        <p className={inline ? undefined : TILE_CLASS}>{empty}</p>
      ) : (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <PositionsTile
            inline={inline}
            holdings={holdings}
            currency={currency}
          />
          <PricedTile
            inline={inline}
            holdings={holdings}
            below={below}
            accountValue={accountValue}
            currency={currency}
          />
        </div>
      )}
    </div>
  );
}

export function Investments(props: InvestmentsProps) {
  switch (props.state) {
    case "loading":
      return <LoadingScene size="high" name="investments" />;
    case "failed":
      return (
        <SceneFrame size="high">
          <p role="alert">Investments could not be loaded.</p>
        </SceneFrame>
      );
    case "empty":
      return <h2 className="text-2xl font-bold">No holdings yet</h2>;
    case "ready":
      return (
        <Holdings
          inline={props.inline}
          name={props.name}
          data={props.data}
          beside={props.beside ?? false}
        />
      );
  }
}
