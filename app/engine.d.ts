export interface Entry { vi: string; en: string; [lang: string]: string | undefined }
export const pairs: Entry[];
export function getPairs(lang?: string): Entry[];
export function registerPhrasebook(entries: Entry[]): void;
export interface MTState {
  status: "idle" | "loading" | "ready" | "error";
  progress: number;
  sizeMB: number;
  error: string;
}
export function mtState(from: string, to: string): MTState;
export function prepareMT(from: string, to: string): Promise<boolean>;
export function releaseMT(): void;
export function subscribeMT(listener: () => void): () => void;
export function translate(input: string, from: string, target?: string): Promise<{text: string; mode: "phrase" | "device"} | null>;
export function hasLocalVoice(lang: string): boolean;
/** Resolves once the browser has reported its voice list (one wait per page load, 1.5 s at most). */
export function voicesReady(): Promise<void>;
export function getSpeechSource(lang: string): "browser" | "vosk" | "none";
export function canListen(lang: string): Promise<boolean>;
export function micPackSize(lang: string): number;
export function prepareMic(lang: string): Promise<void>;
export function listen(
  lang: string,
  onStart?: () => void,
  onInterim?: (text: string) => void,
  onFallback?: (reason: string) => void,
): Promise<string>;
export function cancelAudio(): void;
/** Rejects with name "AbortError" when cancelled and with code "no-voice" when the device has
 *  no voice for the language (and the sentence has no recorded clip). */
export function speak(value: string, lang: string, slow?: boolean): Promise<void>;
