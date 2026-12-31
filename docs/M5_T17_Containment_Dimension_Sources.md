# M5-T17 Containment and vessel-internals dimension source register

Track A, docs only. This register lists public documents that give dimensions for the new containment and vessel-internals sub-parts. No dimension in this file is a fixture, schema, or code input.

v2.0 is steady-state only. This register records geometric and normal design dimensions. Transient and LOCA analysis sources are not required for this ticket.

## Confirmation rule

For BWR/4 Mark I and AP1000, a document is listed as a confirmed source only when the PDF was opened from NRC ADAMS (`https://www.nrc.gov/docs/MLXXXX/MLXXXXXXXX.pdf`) or another public NRC PDF, and the cited section, table, or figure was read.

For RBMK-1000 only, Astra allowed cited non-NRC public sources on 30 December 2026: IAEA, OECD/NEA, and Soviet/Russian design papers. Those sources are confirmed on the same rule: the document was opened and the dimension was read. BWR/4 and AP1000 remain NRC-only.

Scanned pages were read as page images when the text extract was unreliable.

A quoted value appears only with its exact table, section, or figure reference, and only because it was read in the opened document. Conflicting values from different documents are recorded separately. They are not reconciled.

Where no opened document supplied a requested dimension, the entry is `source to be identified`.

Documents that were not opened, or were opened without confirming the requested dimension, are listed under `Candidates, not verified`.

## Count rule used in this register

One entry is one requested sub-part for one plant.

- Confirmed: at least one geometric dimension for that sub-part was read in an opened document allowed for that plant.
- Missing: the sub-part is requested or named, and no geometric dimension was confirmed. The entry is `source to be identified`.
- Not named: opened sources for that plant do not describe the BWR sub-part, and no equivalent is assumed.
- Unverified: a candidate document that was not confirmed. Unverified items are counted as documents, not as confirmed sources.

| Plant | Confirmed | Missing | Not named | Unverified candidate documents |
| --- | --- | --- | --- | --- |
| BWR/4 Mark I | 6 | 1 | 0 | 5 |
| AP1000 | 8 | 0 | 4 | 4 |
| RBMK-1000 | 5 | 0 | 3 | 6 |

Partial dimension gaps inside a confirmed sub-part are listed in the gaps section. They are not counted again as missing sub-parts.

## Starting-candidate identity check

The ticket named these accessions as unchecked starting candidates. Each was opened. The ADAMS title is recorded as returned by the opened PDF.

| Accession | Ticket label | Title of the opened PDF | Containment or internals dimension confirmed |
| --- | --- | --- | --- |
| ML022830867 | NRC BWR/4 Technology Manual | Part 1 of 4 - BWR/4 Technology Manual (R-104B). | No containment diameter, height, or volume table was found. The text describes jet pumps, steam separators, steam dryers, and two external recirculation loops. |
| ML022830833 | NRC GE systems manual, Mark I containment | Part 2 of 4 - BWR/4 Technology Manual (R-104B). Opened pages are headed General Electric Technology Manual, Chapter 4.1, Primary Containment System. | Yes. Table 4.1-1 and Section 4.1.2. |
| ML19298B510 | Browns Ferry FSAR, reactor coolant system | Browns Ferry Nuclear Plant, Units 1, 2 & 3, Amendment 28 to Updated Final Safety Analysis Report, Chapter 4, Reactor Coolant System | Yes. Table 4.2-2 and Table 4.3-1. |
| ML20129D737 | Browns Ferry containment design data | Rev 2 to "Design Data Base for Application of Revised DBA Source Term to TVA Browns Ferry Nuclear Power Plant." | Yes. Items 3.1 through 3.4 and Item 7.5, read from page images. |
| ML063060046 | AP1000 DCD Tier 2 Chapter 4 | WCAP-16652-NP, Rev 0, "AP1000 Core & Fuel Design Technical Report." Later pages in the same PDF include Table 4.1-1 pages headed AP1000 Design Control Document, Revision 14. | Core barrel ID/OD only. No containment, shield-building, IRWST, or reactor-coolant-pump dimension was found. |
| ML17172A268 | VEGP 3&4 UFSAR Chapter 4 | Vogtle Electric Generating Plant, Units 3 and 4, Revision 6 to Updated Final Safety Analysis Report, Chapter 4, Reactor. | Core barrel ID/OD only. No containment dimension was found. |
| ML11221A079 | AP1000 DCD Tier 2 Section 2 figures | 0968 - R107P - AP1000 Intro to Diffs - 02 - Core & Vessel Figs. | Figure 2-2 reactor vessel dimensions. This is a training figure set. |

`SOURCES.md` already labels ML063060046 as AP1000 DCD Tier 2 Chapter 4 Rev. 14 and ML11221A079 as AP1000 DCD Tier 2 figures. Those existing lines are unchanged. This register records the titles of the PDFs that were opened for M5-T17.

## BWR/4 Mark I

Plants used: Browns Ferry and Peach Bottom, both Mark I. Training-manual values are labeled typical by the manual and are not treated as plant-specific.

| Sub-part | Document title | NRC ADAMS | Section, table, or figure | Dimensions supplied | Opened and confirmed | Values read |
| --- | --- | --- | --- | --- | --- | --- |
| Drywell | Part 2 of 4 - BWR/4 Technology Manual (R-104B). | ML022830833 | Table 4.1-1, Mark I Containment Typical Specifications | Spherical diameter, cylindrical diameter, height, free air volume | Yes | Diameter (Spherical Section) 67 feet; Diameter (Cylindrical Section) 38 feet 6 inches; Height 115 feet; Free Air Volume 159,000 ft3. |
| Drywell | Same | ML022830833 | Section 4.1.2.1 | Drywell-to-concrete gap | Yes | The drywell gap is stated as approximately two inches. |
| Drywell | Browns Ferry UFSAR Amendment 27, Section 5.2 Primary Containment | ML18022A236 | Section 5.2.3.2 | Spherical diameter, cylindrical diameter, overall height | Yes | Spherical lower portion 67 feet in diameter; cylindrical upper portion 38 feet 6 inches in diameter; overall height approximately 115 feet. |
| Drywell | Browns Ferry UFSAR Amendment 27, Table 5.2-1 | ML18022A237 | Table 5.2-1 Sheet 1 | Drywell free volume | Yes | Drywell free volume 159,000 ft3 (pre-uprated); 171,000 ft3 (uprated, max). |
| Drywell | Rev 2 Design Data Base for Application of Revised DBA Source Term to TVA Browns Ferry | ML20129D737 | Item 3.1; Item 7.5 | Drywell volume; cylinder diameter; cylinder height; sphere sidewall height; sphere diameter | Yes, page images | Item 3.1 Volume of Drywell - 159000 ft3. Item 7.5: Diameter of Drywell Cylinder - 38.5 feet; Height of Drywell Cylinder - 55 feet; Height of Drywell Sphere Sidewall - 50 feet; Diameter of Drywell Sphere - 67 feet. Item 7.5 cites TVA Browns Ferry Dwg. General Plans and Sections, Sheet 2. That drawing was not opened. |
| Drywell | Peach Bottom UFSAR Revision 28, Chapter 5 | ML21109A107 | Section 5.2.3.2; Table 5.2.1 | Spherical diameter, cylindrical diameter, overall height, drywell free volume | Yes | Section 5.2.3.2: spherical lower portion 67 ft in diameter; cylindrical upper portion 38 ft 6 inch in diameter; overall height approximately 114 ft. Table 5.2.1: Drywell free volume 159,000 cu ft min; 175,800 cu ft max. |
| Drywell | Peach Bottom UFSAR Revision 28, Appendix M | ML23062A428 | Table M.3.1 | Section diameters, section heights, wall plate thickness, vent-pipe diameter | Yes | Spherical section 67' 0" diameter and 58' 4 3/8" height; knuckle height 5' 10 3/8"; cylindrical section 38' 6" to 32' 4" diameter and 34' 2 1/4" height; spherical shell thickness 0.645" to 1 1/4"; eight vent pipes, internal diameter 6' 9". |
| Drywell | GE BWR/4 Advanced Technology, Chapter 6.2 Primary Containment | ML14140A181 | Table 6.2-1, Mark I column labeled BFNP | Drywell thickness, upper diameter, lower diameter, height, free air volume | Yes | Drywell Thickness 0.17 ft; Drywell Upper Diameter 39 ft; Drywell Lower Diameter 67 ft; Drywell Height 115 ft; Drywell Free Air Volume 159,000 ft3. The upper diameter 39 ft differs from the FSAR cylindrical diameter 38 feet 6 inches. Both are recorded. |
| Torus / suppression pool | Part 2 of 4 - BWR/4 Technology Manual (R-104B). | ML022830833 | Table 4.1-1; Section 4.1.2.2 | Major diameter, minor diameter, water volume, free air volume, vent-pipe diameter, vent-header diameter, downcomer inside diameter, downcomer exit depth | Yes | Table 4.1-1: Major Diameter 111 feet; Minor Diameter 31 feet; Water Volume 135,000 ft3; Free Air Volume 119,000 ft3; Vent Pipes (8) 81 inches. Section 4.1.2.2: 81 inch diameter vent pipes; 57 inch diameter vent header; 96 downcomer pipes, each 24 inch inside diameter; pipe exit approximately three feet below the pool water level. |
| Torus / suppression pool | Browns Ferry UFSAR Amendment 27, Section 5.2 | ML18022A236 | Section 5.2.3 text after 5.2.3.2 | Vent-pipe diameter, torus centerline diameter, cross-sectional diameter, maximum water volume, vent-header diameter, downcomer diameter, downcomer termination below pool surface | Yes | Eight vent pipes, each 6.75 feet diameter. Torus centerline diameter approximately 111 feet; cross-sectional diameter 31 feet. Maximum torus water volume approximately 127,800 ft3 (pre-uprated) or 131,400 ft3 (uprated). Vent header 4-foot, 9-inch diameter. 96 downcomers, 24 inches in diameter, terminating approximately 3 feet (pre-uprated) or 3 feet 10 inches (maximum, uprated) below the pool water surface. |
| Torus / suppression pool | Browns Ferry UFSAR Amendment 27, Table 5.2-1 | ML18022A237 | Table 5.2-1 Sheet 1 and Note 1 | Suppression-chamber free volume, pool water volume, vent submergence, high-water-level limit | Yes | Suppression chamber free volume (min.) 126,200 ft3 (pre-uprated); 119,400 ft3 (uprated). Pool water volume (max.) Note 1 (pre-uprated); 131,400 ft3 (uprated). Submergence normal 3 ft (pre-uprated); high water level 3.83 ft (uprated). Note 1: maximum pool volume approximately 127,800 ft3 with, and approximately 128,800 ft3 without, differential pressure control at the high water level limit of -1.0 inches. |
| Torus / suppression pool | Browns Ferry UFSAR Amendment 29, Table 14.12-1 | ML21286A570 | Table 14.12-1 | Drywell free volume, downcomer submergence, downcomer internal diameter, pool volume, wetwell air volume | Yes | Drywell free volume 159,000 to 171,000 ft3. Downcomer submergence low water level 2.92 ft; high water level 3.83 ft. Downcomer internal diameter 1.958 ft. Pool volume including water in vents: low water level 122,940 ft3; high water level 131,400 ft3. Wetwell air volume: low water level 135,000 ft3; high water level 119,400 ft3. |
| Torus / suppression pool | Rev 2 Browns Ferry design data base | ML20129D737 | Items 3.2, 3.3, and 7.5 | Torus airspace volume, suppression-pool volume, major torus diameter, minor torus diameter | Yes, page images | Item 3.2 Volume of Torus Airspace - 124000 ft3. Item 3.3 Volume of Suppression Pool - 127800 ft3. Item 7.5: Major Torus Diameter - 111.5 feet; Minor Torus Diameter - 31 feet. |
| Torus / suppression pool | Peach Bottom UFSAR Revision 28, Chapter 5 | ML21109A107 | Section 5.2.3.3; Table 5.2.1 | Centerline diameter, cross-sectional diameter, water volume, vent-header diameter, free volume, pool water volume, vent submergence | Yes | Section 5.2.3.3: centerline diameter approximately 111 ft; cross-sectional diameter 31 ft; approximately 125,000 cu ft of water; vent header 4 ft 10 in diameter. Table 5.2.1: suppression chamber free volume 127,700 to 132,000 cu ft (approx); pool water volume 122,900 to 127,300 cu ft (approx); vent submergence 4-4.4 ft. |
| Torus / suppression pool | Peach Bottom Appendix M | ML23062A428 | Table M.3.1 | Chamber inner diameter, torus major diameter, downcomer count and inside diameter, submergence | Yes | Chamber Inner Diameter 31' 0"; Torus Major Diameter 111' 6"; 96 downcomers; Internal Diameter 1' 11 5/8"; Submergence Below Suppression Pool Water Level 4' 0". |
| Torus / suppression pool | GE BWR/4 Advanced Technology, Chapter 6.2 | ML14140A181 | Table 6.2-1, Mark I column labeled BFNP | Suppression-chamber thickness, diameter, height, free air volume, total suppression pool volume | Yes | Thickness 0.17 ft; Diameter 111 ft; Height 31 ft; Free Air Volume 119,000 ft3; Total Suppression Pool Volume 135,000 ft3. |
| Reactor building | Rev 2 Browns Ferry design data base | ML20129D737 | Item 3.4 | Reactor building volume | Yes, page image | Item 3.4 Volume of Reactor Building (RB) - 1.932E6 ft3. The item cites TVA Bid Spec. That specification was not opened. |
| Reactor building | Browns Ferry UFSAR Amendment 27, Section 5.3 | ML18022A232 | Section 5.3 | Secondary-containment description; blowout-panel area | Yes, for the text that was read | The opened section describes the reactor building as secondary containment. No overall building length, width, height, or free volume was found in the text search of this accession. Panel area is given, including a total panel area of 3200 square feet. |
| Reactor building | Peach Bottom UFSAR Revision 28, Chapter 5 | ML21109A107 | Section 5.3 | Reactor-building description | Yes, for the excerpt that was read | No reactor-building length, width, height, or free volume was found in the excerpt read. |
| Reactor building | Part 2 of 4 - BWR/4 Technology Manual | ML022830833 | Section 4.2 | Reactor-building description | Yes, for the text search | No reactor-building volume or overall dimension was found. |
| Jet pumps | Browns Ferry UFSAR Amendment 28, Chapter 4 | ML19298B510 | Table 4.3-1 | Jet-pump count, throat ID, diffuser ID, nozzle ID | Yes | Number 20; Throat I.D. 8.18 in; Diffuser I.D. 19.0 in; Nozzle I.D. 3.14 in (representative). |
| Jet pumps | Browns Ferry UFSAR Amendment 27, Table 4.3-1a | ML18022A205 | Table 4.3-1a | Same jet-pump dimensions, pre-uprated table | Yes | Number 20; Throat I.D. 8.18 in; Diffuser I.D. 19.0 in; Nozzle I.D. 3.14 in (representative). |
| Jet pumps | Browns Ferry UFSAR Amendment 27, Table 3.3-1 | ML18022A155 | Table 3.3-1 | Jet-pump count and throat diameter | Yes | Number 20; Throat Diameter 8.18 in. |
| Steam separators | Browns Ferry UFSAR Amendment 27, Table 3.3-1 | ML18022A155 | Table 3.3-1 | Separator count, separator OD, standpipe ID and OD, shroud-head thickness | Yes | Number of Separators 211; Separator o.d. 12.75 in; Standpipe i.d. 6.065 in; Standpipe o.d. 6.625 in; Head Thickness 2.0 in. |
| Steam dryer | Browns Ferry UFSAR Amendment 27, Table 3.3-1 | ML18022A155 | Table 3.3-1 | Dryer weight only | Yes, for weight | Steam Dryers Weight 90,000 lb. No dryer diameter, height, or vane dimension was found. Geometric dimensions: source to be identified. |
| Steam dryer | Browns Ferry UFSAR Amendment 27, Section 3.3 | ML18022A174 | Section 3.3.4.5 | Dryer description | Yes, for the description | The section describes the steam dryer. No dryer diameter or height was found. |
| Recirculation loops | Browns Ferry UFSAR Amendment 28, Chapter 4 | ML19298B510 | Table 4.2-2; Table 4.3-1 | Recirculation nozzle sizes; loop count; pipe nominal OD | Yes | Table 4.2-2: Recirculation Outlet 2-36 in. to 28 in.; Recirculation Inlet 10-12 in. Table 4.3-1: 2 loops; Pump Suction 28 in; Pump Discharge 28 in; Discharge Manifold 22 in (Units 1 and 2), 12 and 22 in (Unit 3); Recirculation Inlet Line 12 in; Equalizer Line 22 in (Unit 2 only). |
| Recirculation loops | Browns Ferry UFSAR Amendment 27, Table 4.3-1a | ML18022A205 | Table 4.3-1a | Loop count and pipe nominal OD | Yes | Same pipe sizes as Table 4.3-1 above, labeled pre-uprated. |
| Recirculation pumps | Browns Ferry UFSAR Amendment 27, Table 4.3-1a | ML18022A205 | Table 4.3-1a | Pump suction and discharge pipe size; warranted flow and head | Yes | Pump suction and discharge 28 in nominal OD. Warranted flow and head are operating data, not casing dimensions. Pump casing diameter, height, and wall thickness: source to be identified. |

BWR/4 Mark I sub-part status: drywell confirmed; torus/suppression pool confirmed; reactor building confirmed for volume; jet pumps confirmed; steam separators confirmed; steam dryer missing for geometric dimensions; recirculation loops confirmed.

## AP1000

Equivalents are named only where an opened source names them. Opened AP1000 sources name the steel containment vessel, the shield building, the in-containment refueling water storage tank (IRWST), the reactor coolant pumps, the reactor coolant loops, the steam generators, the reactor vessel, and the core barrel. They do not name jet pumps, BWR steam separators, a BWR steam dryer, or a Mark I torus.

| Sub-part | Document title | NRC ADAMS | Section, table, or figure | Dimensions supplied | Opened and confirmed | Values read |
| --- | --- | --- | --- | --- | --- | --- |
| Steel containment vessel | AP1000 DCD Rev. 19, Tier 2, Section 3.8 | ML11171A431 | Section 3.8.2 design-characteristics list | Diameter, height, cylinder wall thickness, lowest-course thickness, head thickness, head major diameter, head height, equipment-hatch inside diameter | Yes | Diameter 130 feet; Height 215 feet 4 inches. Wall thickness in most of the cylinder 1.75 inches; lowest course 1.875 inches; heads 1.625 inches. Heads ellipsoidal, major diameter 130 feet, height 37 feet 7.5 inches. Equipment hatches inside diameter 16 feet. |
| Steel containment vessel | AP1000 DCD Rev. 18, Tier 2, Section 3.8 | ML103480517 | Same design-characteristics list | Diameter, height, wall thickness | Yes | Diameter 130 feet; Height 215 feet 4 inches; most of the cylinder 1.75 inches; lowest course 1.875 inches; heads 1.625 inches. |
| Steel containment vessel | AP1000 DCD Rev. 19, Section 6.2 | ML11171A458 | Table 6.2.1.1-2 | Net free volume | Yes | Net Free Volume 2.06E+06 ft3. |
| Steel containment vessel | NUREG-1793 Chapter 3, AP1000 FSER | ML033290034 | Chapter 3 design-parameter list; later restatement of the DCD characteristics | Height, free volume, shell and dome thickness, equipment-hatch inside diameter, diameter | Yes | Height 65.63 m (215'-4"); containment free volume 58,572 m3 (2,068,467 ft3); vessel thickness cylindrical shell and dome 4.44 cm (1.75 in.); main equipment hatch inside diameter 4.88 m (16 ft). Later text: Diameter 130 ft [39.62 m]; Height 215 feet 4 in. |
| Steel containment vessel | NUREG-1793 Chapter 6, AP1000 FSER | ML033290054 | Section 6.2.1; comparison table | Diameter, nominal wall thickness, transition thickness, net free volume | Yes | 39.62 m (130 ft) diameter; nominal wall 4.45 cm (1.75 in.); transition 4.76 cm (1.875 in.); net free volume 58,333 m3 (2,060,000 ft3). The comparison table also prints free volume 5.8 E+4 m3 (2.06E+6 ft3). These free-volume figures differ from the Chapter 3 free volume. Each is recorded with its source. |
| Shield building | AP1000 DCD Rev. 19, Appendix 3H | ML11171A441 | Appendix 3H shield-wall description | Cylindrical shield-wall outside radius and thickness | Yes | Outside radius 72.5 feet; thickness 36 inches. |
| Shield building | AP1000 DCD Rev. 19, Section 3.8.4.1.1 | ML11171A431 | Section 3.8.4.1.1 | Shield-building description | Yes, for the description | The section names the shield building as the structure and annulus around the containment. No shield-building diameter or height was found in that section text. |
| Shield building | NUREG-1793 Chapter 3 | ML033290034 | Shield Building / Auxiliary Building list | Shield-building height | Yes | Height of shield building 101.7 m (333'-9"). Shield-building diameter: source to be identified in the NUREG-1793 pages that were read. The DCD Appendix 3H radius is the confirmed diameter-related dimension. |
| IRWST | AP1000 DCD Rev. 19, Section 6.3 | ML11171A459 | Table 6.3-2 Sheet 2 of 2 | Minimum water volume | Yes | IRWST Volume, minimum water 73,100 cubic feet. The table states the IRWST is integral to the containment internal structure. |
| IRWST | NUREG-1793 Chapter 3 | ML033290034 | Containment Internal Structures list | Minimum water height and minimum water volume | Yes | Minimum water height 8.71 m (28'-7"); minimum water volume 2,234 m3 (78,900 ft3). The volume differs from DCD Table 6.3-2. Both are recorded. |
| IRWST | AP1000 DCD Rev. 19, Section 6.2 | ML11171A458 | Section 6.2 text cited through NUREG-1793 Chapter 6 | Name of the tank | Yes, for the name | NUREG-1793 Section 6.2.1 states that the primary containment encloses the IRWST. Tank length, width, and overall height: source to be identified. |
| Reactor coolant pumps | AP1000 DCD Rev. 19, Section 5.1 | ML11171A450 | Section 5.1.3.3 | Pump count and arrangement | Yes | Four pumps, two coupled with each steam generator. Canned-motor pumps integrated into the steam generator channel head. The crossover leg is eliminated. |
| Reactor coolant pumps | AP1000 DCD Rev. 19, Section 5.4 | ML11171A454 | Table 5.4-1 | Estimated overall height, discharge-nozzle ID, suction-nozzle ID | Yes | Estimated Unit overall height 22 ft; discharge nozzle inside diameter 22 inches; suction nozzle inside diameter 26 inches. |
| Reactor coolant pumps | NUREG-1793 Chapter 3 | ML033290034 | Major Components list | Overall height | Yes | Overall height of reactor coolant pump 3.87 m (18'-8.33"). This differs from DCD Table 5.4-1 estimated overall height 22 ft. Both are recorded. |
| Reactor coolant loops | AP1000 DCD Rev. 19, Section 5.1 | ML11171A450 | Section 5.1.3.4 | Loop count, hot-leg ID, cold-leg ID | Yes | Two identical main coolant loops. Each hot leg 31-inch inside diameter. Two 22-inch inside diameter cold legs in each loop. |
| Reactor coolant loops | AP1000 DCD Rev. 19, Section 5.4 | ML11171A454 | Table 5.4-7 | Reactor inlet and outlet piping ID and nominal wall thickness | Yes | Reactor Inlet Piping ID 22, nominal wall thickness 2.56. Reactor Outlet Piping ID 31, nominal wall thickness 3.25. The table prints these as inside diameter and nominal wall thickness; the inch unit is the table heading context for the piping dimensions. |
| Steam generators | NUREG-1793 Chapter 3 | ML033290034 | Major Components list | Overall height, upper-shell ID/OD, lower-shell ID/OD | Yes | Overall height 22.54 m (73'-11.23"); upper shell I.D./O.D. 561.3 cm/584.2 cm (221 in./230 in.); lower shell I.D./O.D. 422.4 cm/441.4 cm (166.3 in./173.8 in.). |
| Core barrel | AP1000 DCD Rev. 19, Section 4.1 | ML11171A443 | Table 4.1-1 Sheet 3 of 3 | Core barrel ID/OD | Yes | Core barrel ID/OD 133.75/137.75 in. |
| Core barrel | WCAP-16652-NP Rev. 0, with Table 4.1-1 pages inside the PDF | ML063060046 | Table 4.1-1 | Core barrel ID/OD | Yes | Core barrel ID/OD 133.75/137.75 in. No containment dimension was found. |
| Core barrel | VEGP 3 and 4 UFSAR Revision 6, Chapter 4 | ML17172A268 | Table 4.1-1 Sheet 3 of 3 | Core barrel ID/OD | Yes | Core barrel ID/OD 133.75/137.75 in. No containment dimension was found. |
| Reactor vessel | AP1000 DCD Rev. 19, Section 5.3 | ML11171A453 | Table 5.3-5 | Overall height, shell OD and ID, nozzle IDs, beltline and head thickness | Yes | Overall height of vessel and closure head 45-9 ft-in; outside diameter at shell 176 in; inside diameter at shell 159 in; inlet nozzle ID 22 in; outlet nozzle ID 31 in; vessel beltline thickness minimum 8 in; closure head thickness 6.25 in. The table is labeled approximate values. |
| Reactor vessel | AP1000 training figures, Core and Vessel Figs | ML11221A079 | Figure 2-2, AP1000 Reactor Vessel Dimensions | Vessel ID, OD, wall, overall height, and other labeled inch dimensions | Yes, figure image | Figure note: all dimensions are in inches. ID 159.00; OD 176.24; wall 8.46; overall height 480.65. Other labeled dimensions on the figure include 216.00, 76.84, 146.38, 127.06, and 125.60. |
| Reactor vessel | NUREG-1793 Chapter 3 | ML033290034 | Major Components list | Overall height | Yes | Overall height of reactor vessel 28.89 m (94'-9.31"). This differs from DCD Table 5.3-5 and from Figure 2-2. Each value is recorded with its source. |
| Jet pumps | Opened AP1000 DCD and NUREG-1793 sections listed above | Not applicable | Sections 5.1, 5.4, and NUREG-1793 Chapters 3 and 6 | None | Yes, searched | Not named. The opened sources describe reactor coolant pumps. No jet-pump equivalent is assumed. |
| Steam separators | Same | Not applicable | Same | None | Yes, searched | Not named. The opened sources describe steam generators. |
| Steam dryer | Same | Not applicable | Same | None | Yes, searched | Not named. No BWR-type steam dryer was found in the opened AP1000 sources. |
| Torus / suppression pool | Same | Not applicable | Same | None | Yes, searched | Not named. The opened sources describe the IRWST and containment free volume. No Mark I torus is assumed. |

AP1000 confirmed sub-parts: steel containment vessel, shield building, IRWST, reactor coolant pumps, reactor coolant loops, steam generators, core barrel, reactor vessel. Not named: jet pumps, steam separators, steam dryer, torus.

## RBMK-1000

Opened sources do not describe a Mark I drywell, a Mark I torus, BWR jet pumps, or a separate BWR-type steam dryer. They name a reactor pit or cavity, a cylindrical shroud, a reactor building, drum-type steam separators, main circulating pumps and loops, and an accident-localization pressure-suppression pool.

NUREG/CR-6736 is an NRC NUREG/CR. It was opened. It does not supply the containment or internals-equivalent dimensions requested here.

For RBMK-1000, cited IAEA, OECD/NEA, and Soviet/Russian design papers are allowed when opened and verified.

| Sub-part | Document title | NRC ADAMS | Section, table, or figure | Dimensions supplied | Opened and confirmed | Values read |
| --- | --- | --- | --- | --- | --- | --- |
| Reactor cavity / pit | NUREG-1250, Report on the Accident at the Chernobyl Nuclear Power Station | ML071690245 | Section 2.1.2.1, printed page 2-11 | Cavity length, width, and depth | Yes, page image | The reactor is located in a cavity 21.6 m x 21.6 m x 25.5 m deep (71 ft x 71 ft x 84 ft). The same page gives the sealed cylindrical vessel as 14.52 m diameter x 9.75 m high (47.6 ft x 32 ft), and the vessel shell thickness as 16 mm (0.63 in.). |
| Reactor cavity / pit | Design Features of Soviet RBMK-1000/Chernobyl-4 Reactor | ML20202G309 | Printed page -5- | Pit cross-section and depth | Yes, page image | Concrete pit with a square cross-section 21.6 x 21.6 m and a depth of 25.5 m. |
| Reactor cavity / shroud | Soviet Report on the Chernobyl Accident | ML15365A567 | Section 2.1.4, printed page -14- and printed page -15- | Biological-shield tank diameters and wall thickness; upper metal-structure diameter and height; lower metal-structure diameter and height; cylindrical-shell diameter, height, and wall thickness | Yes, page images | Printed page -14-: biological shielding vessel outside diameter 19 m and inside diameter 16.6 m, 30-mm-thick plate. Printed page -14a-: upper metal structure cylinder 17 m in diameter, 3 m high. Printed page -15-: lower metal structure 14.5 m in diameter and 2 m high; cylindrical shell inside diameter 14.52 m, height 9.75 m, 16-mm-thick plate. The NRC page prints inside diameter for the 14.52 m shell. |
| Reactor cavity / shroud | The Accident at the Chernobyl Nuclear Power Plant and Its Consequences, Part II, Annexes 2 and 7, draft working document for the IAEA Experts Meeting, August 1986 | Not an NRC accession. Opened public PDF copy. | Section 2.1.4, printed pages -6- and -7-; Section 2.1.6, printed page -9- | Shield-tank diameters and wall thickness; upper and lower metal-structure dimensions; shroud outside diameter, height, and wall thickness; reactor-vault wall thickness | Yes, page images | Printed page -6-: annular biological shielding tank 19 m outside diameter and 16.6 m inside diameter. Printed page -7-: tank sheeting 30 mm thick; top metal structure cylinder 17 m in diameter and 3 m high; bottom metal structure 14.5 m in diameter and 2 m high; cylindrical shroud outside diameter 14.52 m and height 9.75 m, steel sheeting 16 mm thick. Printed page -9-: reactor vault walls of building concrete, wall thickness 2000 mm. The opened copy prints outside diameter for the 14.52 m shroud. That differs from the NRC Soviet Report inside-diameter wording. Both are recorded. |
| Reactor cavity / shroud | NUREG-1250 | ML071690245 | Section 2.1.2.1, printed page 2-11 | Sealed-vessel diameter, height, and shell thickness | Yes, page image | Sealed cylindrical vessel 14.52 m diameter x 9.75 m high. Vessel shell thickness 16 mm. |
| Reactor building | NUREG-1250 | ML071690245 | Section 2.1.4, printed page 2-15 | Overall width, length, and height, excluding the turbine generator hall | Yes, page image | About 72 m wide x 160 m long x 50 m high (236 ft x 525 ft x 164 ft). The distance from ground elevation to the top of the high bay is 71 m (233 ft). Figure 2.7 is a layout drawing; dimensions on that figure were not used. |
| Accident localization pressure-suppression pool | Soviet Report on the Chernobyl Accident | ML15365A567 | Section 2.10.2.4, printed page -165- | Water-layer thickness, total water volume, air-space volume | Yes, page image | Two story reinforced concrete volume with a metal liner. Water layer on each story 100 mm. Total water volume on both stories 3200 m3. Air space volume 3700 m3. |
| Accident localization pressure-suppression pool | The Accident at the Chernobyl Nuclear Power Plant and Its Consequences, Part II, Annexes 2 and 7 | Not an NRC accession. Opened public PDF copy. | Section 2.10.2.4, printed page -127- | Water-layer thickness, total water volume, air-space volume, overflow-pipe diameter | Yes, page image | Two-storey reinforced concrete tank with a metal lining. Water layer in each storey 1200 mm. Total volume of water in the two storeys 3200 m3. Air space 3700 m3. Upper-storey vertical overflow pipes diameter 800 mm. The 1200 mm water layer differs from the 100 mm water layer printed in NRC ML15365A567. Both are recorded. |
| Accident localization system | Revised Chernobyl implications note for Fort St. Vrain | ML20214X368 | Section 2.4 text | Design pressures of the reactor enclosure and the pressure-suppression containment | Yes | Low-pressure reactor enclosure 0.08 MPa. Pressure suppression type containment 0.25 MPa, stated to accommodate failure of only a limited number of pressure tubes. No compartment length, diameter, or volume was found in this accession. |
| Steam separator drums | NUREG-1250 | ML071690245 | Table 2.2 continued, printed page 2-6 | Collector count, inside diameter, and length | Yes, page image | Number of collectors 4 total, 2 per loop. Collector (ID x length) 2.6 x 30.984 m (8.5 x 101.7 ft). |
| Steam separator drums | Soviet Report on the Chernobyl Accident | ML15365A567 | Main steam separator dimensions, printed page -70- | Length, inner housing diameter, minimum base-metal wall thickness | Yes, page image | Length, mm - 30.984. Inner housing diameter, mm - 2,600. Minimum base metal wall thickness, mm - 110. The length is quoted exactly as printed. |
| Steam separator drums | The Accident at the Chernobyl Nuclear Power Plant and Its Consequences, Part II, Annexes 2 and 7 | Not an NRC accession. Opened public PDF copy. | Section 2.2, printed page -19-; steam-separator basic dimensions, printed page -52- | Separator inside diameter; length; inner body diameter; minimum wall thickness | Yes, page images | Printed page -19-: 2 drum-type steam separators per loop, int. diam. = 2600 mm. Printed page -52-: length, mm 30 984; inner diameter of body, mm 2600; minimum wall thickness of main metal, mm 110. |
| Steam separator drums | IAEA Safety Series No. 75-INSAG-7, The Chernobyl Accident: Updating of INSAG-1 | Not an NRC accession. Opened IAEA PDF. | Annex II, Table II-II, printed page 109 | Separator count and mass | Yes, page image | Steam separator drum: 4 per unit; mass 278 t. Geometric diameter and length are not in this table. |
| Steam separator drums | Soviet Report on the Chernobyl Accident | ML15365A567 | Section 2.2, printed page -22- | Steam-drum inside diameter | Yes, page image | Two steam drums, ID = 2,600 mm, in each loop description. |
| Main circulation loops and pumps | NUREG-1250 | ML071690245 | Table 2.2 continued, printed page 2-5 | Loop count, pump count, header diameter, inlet and outlet pipe OD and wall | Yes, page image | Independent flow loops 2. Pumps 8 total, 6 normally operating. Main pump suction and discharge header diameters 90 cm (35.4 in.). Individual pressure tube inlet piping 5.7 x 0.35 cm (OD x wall). Individual pressure tube outlet piping 7.6 x 0.4 cm (OD x wall). |
| Main circulation loops and pumps | Soviet Report on the Chernobyl Accident | ML15365A567 | Section 2.2, printed page -22- | Downpipe size, pump count, intake-pipe ID, pressure-header ID, distribution-header size, waterline size, steam-water line size | Yes, page image | Downpipes 325 x 16. Four main circulating pumps. Intake pipes ID = 900 mm. Pressure headers ID = 900 mm. Grouped distribution headers 325 x 15 mm. Waterlines 57 x 3.5 mm. Steam-water lines 76 x 4 mm. |
| Main circulation loops | Design Features of Soviet RBMK-1000/Chernobyl-4 Reactor | ML20202G309 | Section 4.1, printed page -13- | Inlet and outlet pigtail OD and wall | Yes, page image | Inlet pigtails outside diameter 57 mm and wall thickness 3.5 mm. Outlet pigtails 76x4 mm. |
| Main circulation loops and pumps | The Accident at the Chernobyl Nuclear Power Plant and Its Consequences, Part II, Annexes 2 and 7 | Not an NRC accession. Opened public PDF copy. | Section 2.2, printed page -19- | Loop count, separator inside diameter, downpipe size, pump count, suction-pipe inside diameter, pressure-header inside diameter, distribution-header size, water-line size, steam-line size | Yes, page image | Two loops. Per loop: 2 drum-type steam separators, int. diam. = 2600 mm; downpipes 325 x 16; 4 main circulation pumps; MCP suction pipes int. diam. = 752 mm; MCP pressure header int. diam. = 900 mm; distributing headers 325 x 15 mm; water lines 57 x 3.5 mm; steam lines 76 x 4 mm. Three of the four pumps operate at normal power, with one held in reserve. |
| Main circulation pumps | Same | Not an NRC accession. Opened public PDF copy. | Main circulation pump characteristics, printed pages -52- and -53- | Pump type and operating characteristics | Yes, page images | Centrifugal vertical single-stage pump. Delivery 8000 m3/h. Head 200 m of water column. No pump-casing diameter or height was printed on those pages. Casing diameter and height: source to be identified. |
| Main circulation loops and pumps | IAEA Safety Series No. 75-INSAG-7 | Not an NRC accession. Opened IAEA PDF. | Annex II, Table II-II, printed page 109 | Pump count and mass; header, valve, downcomer, and circuit nominal bores | Yes, page image | TsVN-8 main circulating pump: 8 per unit; mass 67 t. Main isolation valve, 800 mm nominal bore. Downcomers, 300 mm nominal bore. Main coolant circuit 800 mm nominal bore piping. |
| Reactor building | IAEA Safety Series No. 75-INSAG-7 | Not an NRC accession. Opened IAEA PDF. | Annex II, FIG. II-2, printed page 108 | Building-section elevation and plan labels | Yes, page image | The caption states that dimensions are given in metres. Elevation labels read on the figure include +71.50, +43.00, +37.90, +32.70, +21.50, +12.00, 0.00, and -6.20. Plan-dimension labels read on the figure include 23.00, 28.00, 13.05, 3.05, 6.00, 73.45, and 48.00. A +150.00 label is also printed near the upper reactor-hall structure. Bay assignment of each plan label was not independently scaled beyond the printed labels. |
| Jet pumps | Opened RBMK documents listed above | Not applicable | NUREG-1250 Table 2.2; Soviet Report Section 2.2; INSAG-7 Annex II | None | Yes, searched | Not named. The opened sources describe main circulating pumps. |
| Steam dryer | Opened RBMK documents listed above | Not applicable | Same | None | Yes, searched | Not named as a separate reactor steam dryer. The opened sources name drum-type steam separators that separate steam from the steam-water mixture. INSAG-7 Table II-II item 33 names a moisture separator/reheater, type 500, 8 per unit; that item is machine-hall equipment, and no geometric dimension for it was read. |
| Mark I drywell and torus | Opened RBMK documents listed above | Not applicable | Same | None | Yes, searched | Not named. The opened sources describe a reactor cavity and an accident-localization pressure-suppression pool. |

RBMK-1000 confirmed sub-parts: reactor cavity/pit and shroud, reactor building, accident-localization pressure-suppression pool, steam separator drums, main circulation loops and pumps. Not named: jet pumps, separate steam dryer, Mark I drywell and torus.

`SOURCES.md` already cites INSAG-7 Annex II under the title Design Features of the Soviet RBMK-1000/Chernobyl-4 Reactor. The INSAG-7 PDF opened for this ticket is Safety Series No. 75-INSAG-7. The existing `SOURCES.md` line is unchanged. The NRC accession ML20202G309 is the document whose opened title is Design Features of Soviet RBMK-1000/Chernobyl-4 Reactor.

The official INIS PDF URLs for the 1986 Annex 2 file returned HTTP 404. The Part II dimensions above were read from a public PDF copy of the titled working document, opened at `https://www.dissident-media.org/infonucleaire/THE%20ACCIDENT%20AT%20THE%20CHERNOBYL%20NUCLEAR%20POWER%20PLANT%20AND%20ITS%20CONSEQUENCES%20IAEA%20Experts%20Meeting%2025-29%20August%201986%20Vienna%20PART%20II.pdf`. The NRC accession ML15365A567 is a separate opened English text of the Soviet report and is cited on its own page readings.

## Gaps

### BWR/4 Mark I

- Steam dryer diameter, height, and other geometric dimensions: `source to be identified`. Table 3.3-1 gives dryer weight only.
- Reactor building overall length, width, and height: `source to be identified`. Browns Ferry reactor-building volume is confirmed in ML20129D737 Item 3.4.
- Absolute suppression-pool water-surface elevation: `source to be identified`. Confirmed sources give vent submergence and, in Table 5.2-1 Note 1, a high water level limit of -1.0 inches.
- Recirculation-pump casing diameter, height, and wall thickness: `source to be identified`. Confirmed sources give suction and discharge pipe size and pump operating data.
- Peach Bottom steam-separator and steam-dryer geometric tables were not confirmed in the Peach Bottom Chapter 5 PDF that was opened. Browns Ferry tables supply the confirmed internals dimensions.
- ML14140A181 Table 6.2-1 Mark I upper drywell diameter is 39 ft. Browns Ferry and Peach Bottom FSAR text give 38 feet 6 inches. Both values are recorded.

### AP1000

- IRWST overall tank length, width, and height: `source to be identified`. Minimum water volume and, in NUREG-1793, minimum water height are confirmed.
- Shield-building height is confirmed in NUREG-1793 Chapter 3. Shield-wall outside radius and thickness are confirmed in DCD Appendix 3H. A single shield-building outside diameter was not read as a labeled diameter in the DCD Section 3.8 text.
- Jet pumps, BWR steam separators, BWR steam dryer, and Mark I torus: not named in the opened AP1000 sources.
- NUREG-1793 Chapter 3 containment free volume 58,572 m3 (2,068,467 ft3) differs from NUREG-1793 Chapter 6 net free volume 58,333 m3 (2,060,000 ft3) and from DCD Table 6.2.1.1-2 net free volume 2.06E+06 ft3.
- NUREG-1793 IRWST minimum water volume 78,900 ft3 differs from DCD Table 6.3-2 minimum water volume 73,100 cubic feet.
- NUREG-1793 reactor-coolant-pump overall height 18 ft-8.33 in differs from DCD Table 5.4-1 estimated overall height 22 ft.
- Reactor-vessel overall height differs among DCD Table 5.3-5, Figure 2-2, and NUREG-1793 Chapter 3.

### RBMK-1000

- Separate reactor steam dryer: not named in the opened sources. Drum-type steam separators are the named steam-separation equipment.
- Accident-localization compartment length, width, and height: `source to be identified`. Pool water volume, air volume, and water-layer thickness are confirmed. The NRC Soviet Report prints a 100 mm water layer. The opened 1986 Part II copy prints a 1200 mm water layer. Both are recorded.
- Cylindrical shell or shroud diameter wording differs: NRC ML15365A567 printed page -15- prints inside diameter 14.52 m. The opened 1986 Part II copy printed page -7- prints outside diameter 14.52 m. NUREG-1250 prints diameter 14.52 m. Each wording is recorded with its source.
- Main-circulating-pump casing diameter and height: `source to be identified`. Header and pipe sizes are confirmed.
- Jet pumps: not named.
- Mark I drywell and torus: not named.
- NUREG/CR-6736 Table 2.1 gives RBMK-1000 fuel-element dimensions only. It does not supply the containment or internals-equivalent dimensions requested here.
- OECD/NEA Chernobyl: Assessment of Radiological and Health Impacts, 2002 Update, was opened. The RBMK-1000 section states that the core is about 7 m high and about 12 m in diameter, and that there are four main coolant circulating pumps, one of which is always on standby. Those statements are approximate or operational. No containment, separator, building, or loop-pipe geometric dimension requested here was confirmed in that report.
- IAEA Safety Reports Series No. 43 was opened. It names the reactor cavity, drum separators, main circulation pumps, and the accident localization system. Table 3 gives operating limits. No requested geometric dimension was confirmed in the pages read. Transient and LOCA analysis content in that report is outside the v2.0 steady-state scope.

## Candidates, not verified

| Candidate | Reason not confirmed |
| --- | --- |
| NUREG-1793 Volume 1, ML043450344 | Downloaded and text-extracted. The full volume was not reviewed page by page for containment dimensions. Chapter 3 excerpt ML033290034 and Chapter 6 excerpt ML033290054 were opened and are listed as confirmed sources. |
| NUREG-1793 Supplement 2, ML112061231 | Opened far enough to read that Revision 17 reduces shield-building height by 1.52 m (5 ft). Other dimensions in the supplement were not fully reviewed. |
| AP1000 DCD Rev. 19 Section 1.2, ML11171A330 | Opened. The text names the containment vessel, shield building, and IRWST and points to figures. Those figures were not visually read for dimensions. |
| AP1000 DCD Rev. 19 Tier 1 buildings, ML11171A319 | Opened and text-searched. No shield-building overall diameter was confirmed in the extracted text. Figures were not visually read. |
| TVA Browns Ferry drawing, General Plans and Sections, Sheet 2 | Cited by ML20129D737 Item 7.5. The drawing itself was not opened. |
| NEDO-24580 Rev. 2, Table BF 4.1.1-1 | Cited by ML20129D737 Item 3.1. The NEDO report was not opened. |
| BFNP UFSAR Table 5.2-1, Amendment 9 | Cited by ML20129D737 Item 3.3. Amendment 27 Table 5.2-1 was opened as ML18022A237. Amendment 9 was not opened. |
| TVA Bid Spec | Cited by ML20129D737 Item 3.4 for reactor-building volume. The bid specification was not opened. |
| Dubrovsky, 1981, and other works cited by NUREG-1250 | Not opened. |
| IAEA INIS 18002704, Design of the reactor plant, Annex 2 | The official INIS PDF URL returned HTTP 404. That file was not opened. Dimensions from the related 1986 Part II working document were read from a separate public PDF copy and are cited to that opened copy. |
| IAEA-EBP-RBMK-04, RBMK Nuclear Power Plants: Generic Safety Issues | The INIS PDF URL returned HTTP 404. The document was not opened. |
| IAEA INIS 18082425, The Chernobyl-4 Reactor and the Possible Causes of the Accident | The INIS PDF URL returned HTTP 404. The document was not opened. |
| INIS 25028966, Russian RBMK Reactor Design Information | The INIS PDF URL returned HTTP 404. The document was not opened. |
| ML20202G309 Figure 1 and Figure 12 | The figures were viewed. Figure 1 is a vertical section with elevation marks that were not clear enough to quote. Figure 12 is captioned as a Smolensk vertical section. Those figure dimensions are not confirmed for this register. Figure 13 is captioned RBMKP-2400 and is not used as an RBMK-1000 dimension source. |
| GE BWR technology manual Chapter 4.1, ML11258A322 | Opened. Table 4.1-2 gives drywell free air volume 192,500 ft3, internal design pressure 48 psig, and drywell floor design differential pressure 30 psid. Those values are not Mark I Table 4.1-1 values. This accession is not used as a Mark I dimension source. |

## Documents opened and found not to supply a requested containment dimension

- ML022830867, Part 1 of 4, BWR/4 Technology Manual: system descriptions only, for the searches performed.
- ML063060046 and ML17172A268: core and vessel-internals comparison data; no containment dimensions found.
- ML18022A232 and the Peach Bottom Section 5.3 excerpt: reactor-building descriptions without confirmed overall building dimensions.
- ML020390418 and ML020390433, NUREG/CR-6736: fuel and core-element dimensions; no containment, separator, building, drum, or pump dimension found in the searches performed.
- ML20211P804: text search found containment discussion without a confirmed RBMK containment dimension.
- ML21286A301: text search found drywell references without a confirmed containment dimension table.
- OECD/NEA, Chernobyl: Assessment of Radiological and Health Impacts, 2002 Update: opened. No requested RBMK containment or internals geometric dimension was confirmed.
- OECD/NEA Figure 2, The RBMK reactor: opened. The figure is diagrammatic and carries no dimensions.
- IAEA Safety Reports Series No. 43, Accident Analysis for Nuclear Power Plants with Graphite Moderated Boiling Water RBMK Reactors: opened. Equipment names and operating limits were read. No requested geometric dimension was confirmed.
