import { describe, expect, it, vi } from "vitest";
import {
  fetchMesh3dFluxHeating,
  fetchRunField,
  fetchRunFields,
  fetchTemperatureFields,
  TEMPERATURE_REQUIRES_COUPLED_RUN,
} from "./runFieldsClient";
import { RunFeedbackError } from "./runFeedbackClient";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("runFieldsClient (M5-T41)", () => {
  it("lists field metadata from the localhost API", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "r-fields",
        status: "completed",
        fields: {
          mesh_3d_flux_heating: {
            available: true,
            source: "tally_summary.json",
            field_id: "mesh_3d_flux_heating",
            units: { flux: "n/(cm^2*s)", fission_power: "W", heating_local: "W" },
            mesh: {
              dimension_xyz: [2, 2, 2],
              lower_left_cm: [-10, -10, -20],
              upper_right_cm: [10, 10, 20],
              voxel_volume_cm3: 1000,
              index_order: "z_y_x",
            },
            normalization: { basis: "thermal_power_W" },
          },
          temperature_fields: {
            available: false,
            reason: TEMPERATURE_REQUIRES_COUPLED_RUN,
          },
        },
      }),
    ) as unknown as typeof fetch;
    const list = await fetchRunFields("r-fields", { transport: "http-localhost", fetchImpl });
    expect(list.fields.mesh_3d_flux_heating?.available).toBe(true);
    expect(list.fields.mesh_3d_flux_heating?.units?.flux).toBe("n/(cm^2*s)");
    expect(list.fields.temperature_fields?.available).toBe(false);
    expect(list.fields.temperature_fields?.reason).toBe(TEMPERATURE_REQUIRES_COUPLED_RUN);
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/runs/r-fields/fields");
  });

  it("returns mesh_3d_flux_heating values, units and mesh copied from the job folder", async () => {
    const meshField = {
      mesh: {
        lower_left_cm: [-10, -10, -20],
        upper_right_cm: [10, 10, 20],
        dimension_xyz: [2, 2, 2],
        shape_zyx: [2, 2, 2],
        index_order: "z_y_x",
        voxel_volume_cm3: 1000,
        x_edges_cm: [-10, 0, 10],
        y_edges_cm: [-10, 0, 10],
        z_edges_cm: [-20, 0, 20],
      },
      flux: { unit: "n/(cm^2*s)", mean: [1.1, 1.2], std_dev: [0.01, 0.02] },
      fission_power: { unit: "W", mean: [2.1, 2.2], std_dev: [0.11, 0.12] },
      heating_local: { unit: "W", mean: [3.1, 3.2], std_dev: [0.21, 0.22] },
    };
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "r-fields",
        status: "completed",
        field_id: "mesh_3d_flux_heating",
        available: true,
        source: "tally_summary.json",
        mesh_3d_flux_heating: meshField,
        mesh: meshField.mesh,
        units: { flux: "n/(cm^2*s)", fission_power: "W", heating_local: "W" },
        normalization: { basis: "thermal_power_W", flux_unit: "n/(cm^2*s)", power_unit: "W" },
      }),
    ) as unknown as typeof fetch;
    const data = await fetchMesh3dFluxHeating("r-fields", {
      transport: "http-localhost",
      fetchImpl,
    });
    expect(data.available).toBe(true);
    expect(data.mesh_3d_flux_heating).toEqual(meshField);
    expect(data.units?.fission_power).toBe("W");
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe(
      "http://127.0.0.1:18420/api/v1/runs/r-fields/fields/mesh_3d_flux_heating",
    );
  });

  it("keeps an unavailable temperature field reason and does not invent values", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "r-fields",
        status: "completed",
        field_id: "temperature_fields",
        available: false,
        reason: TEMPERATURE_REQUIRES_COUPLED_RUN,
      }),
    ) as unknown as typeof fetch;
    const data = await fetchTemperatureFields("r-fields", {
      transport: "http-localhost",
      fetchImpl,
    });
    expect(data.available).toBe(false);
    expect(data.reason).toBe("requires coupled run (M5-T45)");
    expect(data.temperature_fields).toBeUndefined();
  });

  it("raises a cancelled error instead of returning field data", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(410, {
        error: "run r-cancel was cancelled; partial fields were discarded and are not returned",
        error_code: "run_cancelled",
        run_id: "r-cancel",
        status: "cancelled",
        results_discarded: true,
      }),
    ) as unknown as typeof fetch;
    await expect(
      fetchRunField("r-cancel", "mesh_3d_flux_heating", {
        transport: "http-localhost",
        fetchImpl,
      }),
    ).rejects.toSatisfy(
      (err: unknown) =>
        err instanceof RunFeedbackError && err.cancelled && err.httpStatus === 410,
    );
  });
});
