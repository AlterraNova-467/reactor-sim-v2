import { describe, expect, it, vi } from "vitest";
import {
  getMaterial,
  listMaterials,
  MaterialsCatalogError,
} from "./materialsCatalogClient";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

const uo2 = {
  id: "fuel.uo2",
  material_id: "fuel.uo2",
  name: "Uranium Dioxide (UO2)",
  category: "fuel",
  density: { value: 10.96, unit: "g/cm^3", source_citation: "PNNL-15870 Rev. 2" },
  nominal_density_g_cm3: { value: 10.96, unit: "g/cm^3" },
  composition: { basis: "wt%", entries: [] },
  isotopics_or_composition: { basis: "wt%", entries: [] },
  source_citation: "PNNL-15870 Rev. 2",
  source_page_or_table: "Material #372 (Uranium Dioxide)",
  date_added: "2026-12-18",
  verified_by: "Nuclear engineer",
  record: { material_id: "fuel.uo2" },
  read_only: true,
};

describe("materialsCatalogClient (M5-T43)", () => {
  it("lists catalog materials from the localhost API", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        read_only: true,
        material_count: 1,
        materials: [uo2],
      }),
    ) as unknown as typeof fetch;
    const listed = await listMaterials({ transport: "http-localhost", fetchImpl });
    expect(listed.read_only).toBe(true);
    expect(listed.materials).toHaveLength(1);
    expect(listed.materials[0].source_citation).toBe("PNNL-15870 Rev. 2");
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/materials");
    expect(call[1].method).toBe("GET");
  });

  it("gets one catalog material by id", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, uo2)) as unknown as typeof fetch;
    const material = await getMaterial("fuel.uo2", {
      transport: "http-localhost",
      fetchImpl,
    });
    expect(material.material_id).toBe("fuel.uo2");
    expect(material.density?.value).toBe(10.96);
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/materials/fuel.uo2");
  });

  it("raises material_not_found for an unknown id", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(404, {
        error: "Material 'fuel.missing' not found in catalog",
        error_code: "material_not_found",
        material_id: "fuel.missing",
      }),
    ) as unknown as typeof fetch;
    await expect(
      getMaterial("fuel.missing", { transport: "http-localhost", fetchImpl }),
    ).rejects.toMatchObject({
      name: "MaterialsCatalogError",
      code: "material_not_found",
      httpStatus: 404,
    } satisfies Partial<MaterialsCatalogError>);
  });
});
