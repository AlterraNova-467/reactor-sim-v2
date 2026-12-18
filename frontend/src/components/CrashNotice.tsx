import React from "react";

export interface CrashNoticeData {
  runId: string;
  primaryReason: string;
  restartCount: number;
  maxRestarts: number;
  isTerminal: boolean;
  diagnosticLog: string;
}

export interface CrashNoticeProps {
  notice: CrashNoticeData | null;
  onDismiss?: () => void;
}

export const CrashNotice: React.FC<CrashNoticeProps> = ({ notice, onDismiss }) => {
  if (!notice) {
    return null;
  }

  const heading = notice.isTerminal
    ? "Worker Interrupted (restart limit " +
      String(notice.restartCount) +
      "/" +
      String(notice.maxRestarts) +
      " reached)"
    : "Worker Crashed - Automatic Restart " +
      String(notice.restartCount) +
      "/" +
      String(notice.maxRestarts);

  return (
    <div
      role="alert"
      data-testid="crash-notice"
      className={
        notice.isTerminal
          ? "border-b border-rose-800 bg-rose-950/90 px-4 py-3 text-xs text-rose-100"
          : "border-b border-amber-800 bg-amber-950/90 px-4 py-3 text-xs text-amber-100"
      }
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="font-semibold uppercase tracking-wider">{heading}</div>
          <p data-testid="crash-primary-reason" className="mt-1 text-xs">
            Run {notice.runId}: {notice.primaryReason}
          </p>
          <details
            data-testid="crash-diagnostic-details"
            className="mt-2 rounded border border-slate-700/80 bg-slate-950/60 p-2"
          >
            <summary className="cursor-pointer font-mono text-[11px] text-slate-300">
              Diagnostic log
            </summary>
            <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-slate-300">
              {notice.diagnosticLog}
            </pre>
          </details>
        </div>

        {onDismiss ? (
          <button
            type="button"
            onClick={onDismiss}
            className="shrink-0 rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
          >
            Dismiss
          </button>
        ) : null}
      </div>
    </div>
  );
};
