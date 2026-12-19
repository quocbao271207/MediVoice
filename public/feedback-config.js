// MediVoice Edge QR Web — Feedback popup configuration.
// To receive visitor feedback in Google Sheets or Formspree, paste your endpoint URL below.
// Leave webhookUrl empty to store feedback locally in this browser (view via ?feedback=export).
window.MEDIVOICE_FEEDBACK_CONFIG = {
  webhookUrl: '',
  autoDelayMs: 60_000,
  snoozeMs: 5 * 60_000,
};
