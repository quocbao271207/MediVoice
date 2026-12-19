export function initFeedback(opts?: {
  mode?: "home" | "app";
  getLang?: () => "vi" | "en";
  isBusy?: () => boolean;
}): void;
export function openFeedback(opts?: { reason?: string }): void;
export function openFeedbackExport(): void;
export function pauseFeedbackTimer(): void;
export function resumeFeedbackTimer(): void;
