# Development notes (branch `improvements-2026-12`)

Open items for the Inventor → native FreeCAD recognition. Each note says what happens today,
where the code is, and how to pick it up.

## Contour flanges with arcs or splines in the sketch (parked 2026-12-09)

**Status:** not needed yet. Pick it up when there is a real Inventor test part.

**What Inventor allows:** a contour flange sketch is an open profile. Besides straight lines it may
contain arcs (tangent or not) and splines. Inventor gives the profile the plate thickness, puts
the bend radius on sharp line–line corners, and extrudes it over a length (or "to"/"from–to").

**What the plugin does today** (`importerContourFlange.py`):
- `_sharp_polyline()` accepts only **lines plus bend arcs**. A bend arc is an arc whose radius
  is R or R+T between two lines, and it is turned back into a sharp corner. Any other arc, any
  spline, or a side that doesn't start and end with a line → `return None`.
- The part then falls through to `importerSheetMetal` (plate + flanges) and
  `importerRecognize` (Sketch + Pad). A curved profile still imports exactly, as a PartDesign
  Sketch + Pad with the arc and spline in the sketch, but not as a contour flange, so there is
  no SheetMetal unfold.

**How to extend:**
1. In `_chains()`, the two sides are already paired element by element (lines parallel at
   distance T, arcs concentric with ΔR = T). For splines, add a pairing test: offset distance T
   between the two curves, checked by sampling points.
2. In `_sharp_polyline()`, keep the **design arcs**: radius ≠ R and ≠ R+T, or tangent to a
   neighbour with no line–line corner to restore. Add them to the sketch as `Part.ArcOfCircle`,
   using the radius of the chosen side (inner or outer). Only arcs that are bends become
   sharp corners. Rule of thumb: an arc between two lines whose radius equals the part's bend
   radius (R inside, R+T outside) is a bend. Otherwise it's geometry.
3. Splines: copy the B-spline of the chosen side into the sketch (`edge.Curve` trimmed). The
   sketch side must then be the side Inventor sketched, because an offset spline is generally
   not the same spline. Use the Inventor sketch data (step 5) to choose, or test both sides.
4. `_build()` currently adds only `Part.LineSegment`s plus coincident constraints. It needs
   to add arcs and B-splines with coincident (and tangent, where applicable) constraints.
5. Inventor data: `collect()` reads only `Line2D` lengths from the contour flange's
   `Sketch2D`. Extend it to `Arc2D` / `Circle2D` (radius, sweep) and `BSplineCurve2D`
   (control points), so the side choice can compare full geometry instead of line lengths.
   The node type names are in `importerSegNode.py` / `importerFreeCAD.py` (`Create_Arc2D`,
   `Create_BSplineCurve2D`).
6. Check whether the SheetMetal workbench's `SMBaseBend` accepts arcs and splines in an open
   sketch (it extrudes the offset wire). If splines fail there, fall back to PartDesign: offset
   the sketch by T (`Part.Wire.makeOffset2D`, open, one side) + Pad. That is still a native
   sketch, but without SheetMetal unfold.

**Verification** stays as it is: the rebuilt part must match the imported solid exactly
(volume and both boolean differences < 1e-3 mm³), otherwise the next recognizer is tried.

**Test data needed:** Inventor parts with a contour flange containing (a) a tangent arc,
(b) a non-tangent arc between lines, (c) a spline. Ideally also one made "to"/"from–to"
instead of a distance.

## Corner rule for edge flanges (done 2026-12-09, uncommitted)
`importerSheetMetal.py` (`_corner_pairs`, `_corner_zones`, `_diff`). Two flanges that meet at a convex plate
corner are no longer copied from Inventor's corner, where both stop short of it. They are built in
sequence with native bends: the longer flange starts at the corner (blank to the mould line there,
'Material Inside'), and the other is made after it on the edge the first bend leaves, so it stops
where that bend begins. Same rule as the hand rebuild in `FreeCAD_native/parts_3942_native.py`
(bug log #44: the earlier hand rebuild left a loose piece).
- Inventor's relief notch at a corner flange's far end is filled in the blank and made again as the
  wall's own relief (`reliefw`/`reliefd` measured from the notch). SheetMetal puts a 'Material Inside'
  wall on the wrong segment when the selected edge is interrupted by a notch.
- Verification is still exact *outside* the corner zones (a 3·(R+T) square around each corner).
  Inside them the difference is reported (log + `CornerRule` property) and never corrected back.
- The native SheetMetal result must be **one solid before any correction**. A Part::Cut correction
  may never be what removes a loose piece.
- 3942_P_0015: +971.4 mm³ at the corner, otherwise identical to Inventor, and identical to the hand
  rebuild (1 190 265.8 mm³). 19 other sheet-metal/plate test parts give identical results to before.
- Limits: the far-end notch fill assumes the plate continues past the flange end (true for relief
  notches). If it doesn't, verification fails and the imported solid is kept. Only pairs at convex
  corners within 3·(R+T) of both flange ends are handled.

## Holes and threads in sheet metal (done 2026-12-09, commit ba50eb1)
`importerHoles.py`: through-holes in the plate or in flanges are found (full-circle cylinders),
filled while the sheet-metal features are recognised, and cut back as `Part::Cylinder` cuts.
Threaded holes (diameter = an Inventor thread's core) get the designation in the label and
`InventorThread` / `InventorCoreDiameter` / `ThreadDiameter` properties.
Limits: SheetMetal parts are not PartDesign bodies, so these are not `PartDesign::Hole`s and there
is no cosmetic-thread display in 3D. In TechDraw, add a cosmetic thread or hole note from the
properties. Only through-holes are handled (blind holes, counterbores and countersinks in sheet metal
are not). Tested on modified copies of P_0013/P_0015; real Inventor test parts are still needed.

## Test round 2 (test_data, 2026-12-09) – done and open
Done: saddle cuts (PartDesign::SubtractiveCylinder), end face at either end, threaded holes in
PartDesign parts with several holes, exactness via boolean differences, '8125151_8' → 8125151.ipt.
Open:
- **Tube & Pipe** (skipped by user request): map run occurrences ("Route 02", "Pipe Segment 7") to
  files by the occurrence → document-descriptor reference instead of by name; bent pipe segments
  (sweep along a route) need a Sweep/Pipe recognizer; route .ipt files only contain sketches.
- **Occurrence → file mapping by reference**, generally: today it's by name with a suffix fallback.
- STEP-derived parts whose ACIS→STEP conversion crashes OCC (9103395): SAT second chance done (see
  "SAT route as second chance" below), but the SAT route cannot close this part either.

## SAT route as second chance (2026-12-12)
STEP strategy (`importerSAT.convertModel` → `_addStep` → `_satSecondChance`): every body whose STEP
result is not a closed valid solid (open shells, invalid, helper crash or time-out) is built again via
the SAT route (`importerSAT.buildBodyShape`) in the helper process (`importerSafeRead.build_sat_all`,
same per-body time limit and retry without repair). The helper reads the original binary ACIS stream
(`<dump>/<name>_route.sab`); the SAT text dump does not read back completely (record gaps, precision).
Rules: the SAT result replaces STEP only if it is a closed valid solid; if STEP gave nothing at all, a
partial SAT result is used (valid solids shown, open surfaces hidden). Otherwise STEP is kept. Every
body logs its route ("body X: STEP route (closed solid)" / "SAT route used" / "STEP route kept").
Not used for the SAT strategy's own STEP fallback or F3D (no body mapping passed there).
Results: 9103395 (OCC crashes on the STEP file in `Part.read`): before nothing, now a partial SAT
result (1 small solid, 6 open surface groups hidden; SAT: 25/31 faces trimmed, ellipse/intcurve edges
of this STEP-derived body do not meet). #83: STEP kept (SAT: 1 solid + 59 open faces, worse).
Remaining SAT-route weaknesses (Acis.py): `Face.buildCoEdges` uses only the first loop; trimming via
generalFuse + `eliminateOuterFaces` fails on many faces of STEP-derived bodies.

## Upstream issues (github.com/jmplonka/InventorLoader, checked 2026-12-09)
Tested with the attached files (original master vs this branch, default import):
- #95, #90, #85: master crashes (SAT) / gives one open shell (STEP); branch: one valid solid. **Resolved.**
- #83: master crashes / 12 open shells; branch: main body one valid closed solid (101 faces,
  24844 mm³) + the 5 knock-out discs. **Resolved** (see issue round 2).
Addressed by this branch, not re-tested with the reporter's file: #52 (.iam import), #80 / #59 (crashes:
crash-safe STEP reading), #70 (untrimmed faces now fall back to STEP), #92 (ezdxf: installed by hand).
Still open and related: #91 / #108 (dependency installer; fix: pip --target AdditionalPythonPackages,
list deps in package.xml), #43 (sketch constraints), #89 (Inventor 2009), #71 (GFA hang: needs a timeout),
#109 (native mode). Upstream maintainer inactive since 2025 (#114).

## Issue round 2 (2026-12-09)
| Issue | Status | How verified |
|---|---|---|
| #91, #92, #108 dependencies | fixed | fresh FreeCAD profile: IPT import with bundled olefile, ezdxf installed on demand |
| #109 native "Body: object is not allowed" | fixed | reproduced with original code (active Body + Part::Extrusion), passes now |
| #59 crash (f3d ball bearing) | fixed | reporter's file: 1 valid solid (F3D now uses the crash-safe STEP path) |
| #71 GFA hang | hang fixed; helix surfaces still not converted | reporter's file: finishes in < 2 s with a clear message (ACIS `helix_spl_circ` unsupported in Acis2Step) |
| #43 sketch constraints | improved | recognizer sketches get coincident / horizontal / vertical / radius / diameter; kept only if the solver does not move anything |
| #89 Inventor 2009 | attempted, untested | v11..13 (2006–2009) are now tried with a warning instead of refused; no test file |
| #83 sheet-metal box | fixed | hole bores whose notch cut (plane ∩ cylinder = ellipse) touches the rim circle tangentially: the ACIS loop runs through the closed rim-circle edge's vertex twice and OCC's wire check confuses the two parameters of that vertex ("self-intersecting wire"). Acis2Step now splits such closed circle/ellipse edges at the opposite point. Also: recognizer booleans changed tolerances of the imported shape in place -> `_recognize` restores a copy |
Heavy OCC work (STEP read, sewing, repair) now runs in the helper with a per-body time limit (120 s) and a
retry without repair.

## Related open items
- Flanges on flanges for parts that are **not** a single contour flange (e.g. a face plus edge
  flanges on several levels): `importerSheetMetal` handles only flanges attached to the base
  face.
- Assembly constraints: parts are placed at the Inventor positions and grounded; Inventor's
  Mate/Flush/Angle constraints (AmDcSegment `Constraint` nodes) are not converted into joints yet.
- Threaded holes: FreeCAD resets the core diameter to its thread table (G1: 30.75 mm instead of
  Inventor's 30.291 mm). Inventor's value is kept as property `InventorCoreDiameter`.
- Excluded from testing (broken or STEP-derived, not Inventor-native): DIG142-D4, J22 sailboat,
  PMP.
