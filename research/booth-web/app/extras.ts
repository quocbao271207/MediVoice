import { clearHealth, healthRequest } from "./healthLocal";

window.addEventListener("booth-reset", clearHealth);

export async function extraRequest(path: string, body?: unknown): Promise<unknown> {
  if (path.startsWith("/api/health/")) return healthRequest(path, body);
  if (path.startsWith("/api/learn/")) return (await import("./learnLocal")).learnRequest(path, body);
  if (path.startsWith("/api/sign/")) return (await import("./signLocal")).signRequest(path, body);
  if (path.startsWith("/api/summary")) return (await import("./summaryLocal")).summaryRequest(path, body);
  if (path.startsWith("/api/longform/")) return (await import("./longformLocal")).longformRequest(path, body);
  return undefined;
}
