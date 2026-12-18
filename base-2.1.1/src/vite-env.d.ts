/// <reference types="vite/client" />

// Build-time flags (vite --mode <name> reads web/.env.<name>).
interface ImportMetaEnv {
  /** "1" in the Quay kí hiệu build (pnpm build:quay, web/.env.quay): Tập kí gets Quay / Kết thúc. */
  readonly VITE_SIGN_RECORD?: string;
}
