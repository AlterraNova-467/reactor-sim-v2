import React from "react";

export interface CloseConfirmModalProps {
  activeRunIds: string[];
  onConfirmExit: () => void;
  onCancelClose: () => void;
}

export const CloseConfirmModal: React.FC<CloseConfirmModalProps> = ({
  activeRunIds,
  onConfirmExit,
  onCancelClose,
}) => {
  if (activeRunIds.length === 0) {
    return null;
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="close-confirm-title"
      data-testid="close-confirm-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/90 p-6"
    >
      <div className="w-full max-w-md rounded border border-slate-700 bg-slate-900 p-5 shadow-xl">
        <h2
          id="close-confirm-title"
          className="text-sm font-semibold uppercase tracking-wider text-amber-300"
        >
          Active Simulation Runs In Progress
        </h2>
        <p className="mt-2 text-xs text-slate-300">
          Closing Reactor Sim v2 will terminate all active physics workers and discard partial outputs for:
        </p>
        <ul className="mt-2 list-disc pl-5 font-mono text-xs text-slate-200">
          {activeRunIds.map((id) => (
            <li key={id}>{id}</li>
          ))}
        </ul>
        <div className="mt-4 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={onCancelClose}
            className="rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
          >
            Keep running
          </button>
          <button
            type="button"
            onClick={onConfirmExit}
            className="rounded border border-rose-700 bg-rose-900/70 px-3 py-1.5 text-xs font-medium text-rose-100 hover:bg-rose-800"
          >
            Terminate runs and exit
          </button>
        </div>
      </div>
    </div>
  );
};
