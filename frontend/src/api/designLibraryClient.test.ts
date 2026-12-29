import { describe, expect, it, vi } from "vitest";
import {
  computeDesignHash,
  DesignLibraryError,
  getDesign,
  isDesignDirty,
  listDesigns,
  preRunDiskCheck,
  saveDesign,
} from "./designLibraryClient";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("designLibraryClient (M5-T02)", () => {
  it("lists user designs from the localhost API", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        kind: "user",
        usable_as_starter_template: false,
        designs: [
          {
            design_id: "core-a",
            name: "core-a",
            kind: "user",
            schema_version: "1.0.0",
            schema_status: "current",
            read_only: false,
            usable_as_starter_template: false,
            content_hash: "a".repeat(64),
            run_blocked: false,
          },
        ],
      }),
    ) as unknown as typeof fetch;
    const listed = await listDesigns("user", { transport: "http-localhost", fetchImpl });
    expect(listed.designs).toHaveLength(1);
    expect(listed.usable_as_starter_template).toBe(false);
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/library/user/designs");
  });

  it("saves a user design with PUT", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        design_id: "core-a",
        kind: "user",
        path: "/tmp/core-a.json",
        schema_version: "1.0.0",
        schema_status: "current",
        read_only: false,
        usable_as_starter_template: false,
        run_blocked: false,
        content_hash: "b".repeat(64),
        design: { design_id: "core-a" },
      }),
    ) as unknown as typeof fetch;
    const saved = await saveDesign(
      "core-a",
      { design_id: "core-a", schema_version: "1.0.0" },
      { transport: "http-localhost", fetchImpl },
    );
    expect(saved.content_hash).toHaveLength(64);
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/library/user/designs/core-a");
    expect(call[1].method).toBe("PUT");
  });

  it("raises a read-only error when an example design cannot be loaded as writable", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(403, {
        error: "example design bench is read-only and cannot be overwritten or deleted",
        error_code: "example_design_read_only",
        design_id: "bench",
        kind: "example",
      }),
    ) as unknown as typeof fetch;
    await expect(
      getDesign("example", "bench", { transport: "http-localhost", fetchImpl }),
    ).rejects.toSatisfy(
      (err: unknown) =>
        err instanceof DesignLibraryError && err.readOnlyExample && err.httpStatus === 403,
    );
  });

  it("computes a content hash and reports dirty state", async () => {
    const fetchImpl = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/library/hash")) {
        return jsonResponse(200, {
          content_hash: "c".repeat(64),
          algorithm: "SHA-256",
          canonicalization: "recursive_key_sort_excluding_top_level_content_hash",
        });
      }
      return jsonResponse(200, {
        dirty: true,
        current_hash: "d".repeat(64),
        saved_hash: "c".repeat(64),
        design_id: "core-a",
      });
    }) as unknown as typeof fetch;
    const hash = await computeDesignHash({ name: "core" }, { transport: "http-localhost", fetchImpl });
    expect(hash.algorithm).toBe("SHA-256");
    const dirty = await isDesignDirty(
      { name: "changed" },
      hash.content_hash,
      "core-a",
      { transport: "http-localhost", fetchImpl },
    );
    expect(dirty.dirty).toBe(true);
  });

  it("returns a blocked pre-run disk-space result", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        path: "/tmp/jobs",
        free_bytes: 8,
        total_bytes: 64,
        required_bytes: 32,
        warning_bytes: 48,
        preset: "quick",
        estimate: false,
        estimate_basis: "caller_supplied_required_bytes",
        blocked: true,
        low_space_warning: true,
        cleanup_suggestions: [
          {
            action: "compact_old_statepoint_hdf5",
            detail: "Compact or archive old OpenMC statepoint HDF5 files under the jobs directory to reclaim measured disk space.",
            reclaimable_bytes: 16,
            paths: ["/tmp/jobs/run-a/statepoint.100.h5"],
          },
        ],
        hdf5_file_count: 1,
        hdf5_bytes: 16,
      }),
    ) as unknown as typeof fetch;
    const result = await preRunDiskCheck(
      { preset: "quick", required_bytes: 32 },
      { transport: "http-localhost", fetchImpl },
    );
    expect(result.blocked).toBe(true);
    expect(result.low_space_warning).toBe(true);
    expect(result.cleanup_suggestions[0].action).toBe("compact_old_statepoint_hdf5");
  });
});
