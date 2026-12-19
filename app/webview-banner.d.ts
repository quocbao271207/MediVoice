export function mountWebviewBanner(opts?: {
  lang?: string;
  getLang?: () => string;
  parent?: HTMLElement;
}): { el: HTMLDivElement; updateLang(nextLang: string): void } | null;
