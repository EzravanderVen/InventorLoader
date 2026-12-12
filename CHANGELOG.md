# Changelog

## 1.6.0 (2026-12-09) – fork EzravanderVen/InventorLoader

Based on jmplonka/InventorLoader 1.5.1 (commit e94bdf5). Tested with FreeCAD 1.1-dev / 27.1-dev,
OpenCASCADE 7.9, Python 3.14 on Linux.

### Installation and dependencies (#91, #92, #108)
- `olefile` (the only required package) is bundled and used directly from `libs/` if it is not
  installed: no pip needed for IPT/IAM import.
- `ezdxf` (DXF/F3D) and `xlrd`/`xlwt`/`xlutils` (embedded Excel tables) are optional and loaded on
  demand; a missing optional package no longer breaks IPT import.
- Installer: Python matching FreeCAD's version, arguments as a list (no shell string), target
  `<UserAppData>/AdditionalPythonPackages/pyXY`, only missing sub-dependencies (numpy never
  reinstalled), exact manual command in the log on failure.
- `package.xml`: Python dependencies declared as `type="python"`, optional ones marked optional.

### File support
- Inventor 2024 and newer: Zstandard-compressed data blocks and the new property-set header.
- Inventor 2006–2009 files (v11–13) are tried with a warning instead of refused (#89; untested).
- Assemblies (`.iam`) are imported: every occurrence as a link at its Inventor position inside an
  Assembly (grounded joints), components found next to the assembly (#52).

### Robustness – no crashes, no hangs
- STEP is the default strategy; the converted geometry is read, sewn, closed into solids and repaired
  in a helper process (FreeCADCmd) with a time limit per body. A body that crashes or hangs the helper
  is retried without repair or skipped with a message – FreeCAD itself does not crash or hang
  (#59, #71, #80, #95, #90, #85).
- SAT strategy: untrimmed faces are no longer shown (they crashed the mesher); such lumps fall back to
  the STEP route (#70).
- Invalid shapes are added hidden; valid solids of a partly closed import are shown, open surfaces
  kept hidden separately (#83, improved).
- Native strategy: objects a PartDesign Body does not accept (e.g. `Part::Extrusion`) are no longer
  added to it (#109).
- Working/dump files go to the system temp folder instead of next to the imported file.
- STEP strategy: a body that does not become a closed valid solid (open shells, crash, time-out) gets a
  second chance via the SAT route in the helper process; the SAT result is used only if it is a closed
  valid solid (or STEP gave nothing). The log names the route used per body.

### Native features from the imported geometry (verified exact against the imported solid)
- Prismatic parts → Sketch + Pad, cross holes → Pocket, saddle cuts → SubtractiveCylinder.
- Inventor Hole features → PartDesign Hole; tapped holes with their thread (BSP, NPT, ISO metric,
  UNC/UNF/UNEF) as cosmetic thread; Inventor's core diameter kept as property.
- Sheet metal (SheetMetal workbench): contour flanges (open sketch + thickness + length, Inventor's own
  sketch side and feature name), flat base + 90° flanges, holes and threads in sheet metal.
- Generated sketches get basic constraints (coincident, horizontal/vertical, radius/diameter) (#43).
- Warning when a part with bends was saved with the flat pattern active (only the flat pattern is
  stored in such files).
- Labels keep the Inventor part names (no renumbering by FreeCAD's duplicate-label rule).

### Known limitations
See `DEVELOPMENT_NOTES.md`: helix surfaces (#71), one face type in #83, contour flanges with arcs or
splines, flanges on flanges, assembly constraints → joints, Tube & Pipe runs.
