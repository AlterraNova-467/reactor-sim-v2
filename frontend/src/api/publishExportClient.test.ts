import { describe, expect, it, vi } from "vitest";
import {
  publishRun,
  publishRunByExportRoute,
  PublishExportError,
} from "./publishExportClient";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("publishExportClient (M5-T03)", () => {
  it("posts a completed-run publish request to the localhost API", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "runok",
        status: "completed",
        schema_version: "1.0.0",
        bundle_dir: "/tmp/bundle",
        manifest_path: "/tmp/bundle/manifest.json",
        file_count: 8,
        pdf_export: "deferred_later",
        format: "directory",
      }),
    ) as unknown as typeof fetch;
    const result = await publishRun(
      "runok",
      { output_path: "/tmp/bundle", format: "directory" },
      { transport: "http-localhost", fetchImpl },
    );
    expect(result.manifest_path).toContain("manifest.json");
    expect(result.pdf_export).toBe("deferred_later");
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/runs/runok/publish");
    expect(call[1].method).toBe("POST");
  });

  it("uses the export publish route when requested", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "runok",
        status: "completed",
        schema_version: "1.0.0",
        bundle_dir: "/tmp/bundle",
        manifest_path: "/tmp/bundle/manifest.json",
        file_count: 8,
        pdf_export: "deferred_later",
        format: "zip",
        zip_path: "/tmp/bundle.zip",
      }),
    ) as unknown as typeof fetch;
    const result = await publishRunByExportRoute(
      "runok",
      { output_path: "/tmp/bundle.zip", format: "zip" },
      { transport: "http-localhost", fetchImpl },
    );
    expect(result.zip_path).toBe("/tmp/bundle.zip");
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/export/publish");
  });

  it("raises a structured 409 refusal for a cancelled run", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(409, {
        error: "run runok is cancelled and cannot be published.",
        error_code: "run_cancelled",
        run_id: "runok",
        details: { status: "cancelled" },
      }),
    ) as unknown as typeof fetch;
    await expect(
      publishRun(
        "runok",
        { output_path: "/tmp/bundle" },
        { transport: "http-localhost", fetchImpl },
      ),
    ).rejects.toMatchObject({
      code: "run_cancelled",
      httpStatus: 409,
    } satisfies Partial<PublishExportError>);
  });
});
