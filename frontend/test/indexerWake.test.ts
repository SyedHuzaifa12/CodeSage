import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { pingIndexerDirectly } from "@/components/domain/OnboardingNarrative";

/**
 * ADR-041: a sleeping hosted indexer only reliably wakes from a real browser request, not from the
 * backend's own server-to-server wake call — these tests cover the pure browser-side nudge function,
 * not the component's timing (which needs the full react-query/router provider stack to render).
 */
describe("pingIndexerDirectly", () => {
  const originalEnv = process.env.NEXT_PUBLIC_INDEXER_HEALTH_URL;
  let fetchSpy: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchSpy = vi.fn().mockResolvedValue(new Response(null));
    vi.stubGlobal("fetch", fetchSpy);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    if (originalEnv === undefined) delete process.env.NEXT_PUBLIC_INDEXER_HEALTH_URL;
    else process.env.NEXT_PUBLIC_INDEXER_HEALTH_URL = originalEnv;
  });

  it("does nothing when NEXT_PUBLIC_INDEXER_HEALTH_URL is unset (local development)", () => {
    delete process.env.NEXT_PUBLIC_INDEXER_HEALTH_URL;
    pingIndexerDirectly();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("fires a no-cors request to <url>/health/live when the env var is set", () => {
    process.env.NEXT_PUBLIC_INDEXER_HEALTH_URL = "https://codesage-indexer.onrender.com";
    pingIndexerDirectly();
    expect(fetchSpy).toHaveBeenCalledWith(
      "https://codesage-indexer.onrender.com/health/live",
      expect.objectContaining({ mode: "no-cors", cache: "no-store" }),
    );
  });

  it("strips a trailing slash from the configured URL before appending the path", () => {
    process.env.NEXT_PUBLIC_INDEXER_HEALTH_URL = "https://codesage-indexer.onrender.com/";
    pingIndexerDirectly();
    expect(fetchSpy).toHaveBeenCalledWith("https://codesage-indexer.onrender.com/health/live", expect.anything());
  });

  it("never throws even if the request itself fails (best-effort only)", async () => {
    process.env.NEXT_PUBLIC_INDEXER_HEALTH_URL = "https://codesage-indexer.onrender.com";
    fetchSpy.mockRejectedValue(new TypeError("Failed to fetch"));
    expect(() => pingIndexerDirectly()).not.toThrow();
    // let the rejected promise's .catch() run before the test completes
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
});
