import type { ReactNode } from "react";
import { Ground } from "../hills/ground";

export const sceneTile =
  "relative flex flex-col overflow-hidden rounded-[1.75rem] bg-peach";
/** With hills in it. */
export const tallTile = "min-h-[22rem] sm:min-h-[26rem]";
export const sceneHead = "relative z-10 p-5 pb-0 sm:p-8 sm:pb-0";

export function Frame({ children }: { children: ReactNode }) {
  return (
    <div className={`${sceneTile} ${tallTile}`}>
      <div className={sceneHead + " max-w-xl"}>{children}</div>
      <div className="relative min-h-32 flex-1">
        <Ground />
      </div>
    </div>
  );
}
