import powerPlantIcon from "../../assets/purpose/power_plant.svg?raw";
import transmutationIcon from "../../assets/purpose/transmutation.svg?raw";
import multiPurposeIcon from "../../assets/purpose/multi_purpose.svg?raw";
import processHeatIcon from "../../assets/purpose/process_heat.svg?raw";
import spaceBasedIcon from "../../assets/purpose/space_based.svg?raw";
import type { PurposeId, SpaceMissionRoleId } from "../../state/setupSession";

export interface PurposeDefinition {
  id: PurposeId;
  label: string;
  description: string;
  iconSvg: string;
  availableInV2: boolean;
}

export const PURPOSE_CATALOG: PurposeDefinition[] = [
  {
    id: "power_plant",
    label: "Power Plant",
    description: "Electric power generation",
    iconSvg: powerPlantIcon,
    availableInV2: true,
  },
  {
    id: "transmutation",
    label: "Transmutation",
    description: "Breeding, waste burning, isotopes",
    iconSvg: transmutationIcon,
    availableInV2: true,
  },
  {
    id: "multi_purpose",
    label: "Multi-purpose",
    description: "",
    iconSvg: multiPurposeIcon,
    availableInV2: true,
  },
  {
    id: "process_heat",
    label: "Process Heat",
    description: "Industrial steam & thermal",
    iconSvg: processHeatIcon,
    availableInV2: false,
  },
  {
    id: "space_based",
    label: "Space-based",
    description: "Orbital & surface fission",
    iconSvg: spaceBasedIcon,
    availableInV2: false,
  },
];

export const MULTI_PURPOSE_ROWS: PurposeDefinition[] = PURPOSE_CATALOG.filter(
  (item) => item.id !== "multi_purpose"
);

export interface SpaceMissionRole {
  id: SpaceMissionRoleId;
  label: string;
  description: string;
}

export const SPACE_MISSION_ROLES: SpaceMissionRole[] = [
  {
    id: "space_power",
    label: "Space Power",
    description: "Orbital or surface electric generation",
  },
  {
    id: "ntp",
    label: "Nuclear Thermal Propulsion (NTP)",
    description: "Direct propellant heating & high thrust",
  },
  {
    id: "nep",
    label: "Nuclear Electric Propulsion (NEP)",
    description: "Reactor-driven ion or Hall thrusters",
  },
];

export function purposeById(id: PurposeId): PurposeDefinition {
  const found = PURPOSE_CATALOG.find((item) => item.id === id);
  if (!found) {
    throw new Error("Unknown purpose: " + id);
  }
  return found;
}
