# -*- coding: utf-8 -*-
'''
importerHoles.py
Through-holes in sheet-metal parts (plate or flange): find them, fill them (so the sheet-metal
recognizers see a clean plate), and cut them back as parametric features. Holes whose diameter
equals an Inventor thread's core diameter carry the thread (designation in the label, properties
InventorThread / InventorCoreDiameter / ThreadSize, like PartDesign threaded holes).
'''
import math
import FreeCAD, Part
from FreeCAD import Vector as V

TOL = 1e-6


def _parallel(a, b, tol=1e-7):
	return a.cross(b).Length < tol


def find(solid, T=None, bend_radii=()):
	"""Return [(centre, axis, radius, depth)] of full-circle cylindrical through-holes.
	A hole = cylindrical faces on one axis line + radius covering 360 deg, depth <= T (if given).
	Bend cylinders (partial, radius in bend_radii) are never full circles and are skipped."""
	groups = []
	for f in solid.Faces:
		s = f.Surface
		if not isinstance(s, Part.Cylinder):
			continue
		ax = V(s.Axis); ax.normalize()
		for g in groups:
			if (_parallel(g["axis"], ax) and abs(g["r"] - s.Radius) < TOL
			        and s.Center.sub(g["c"]).cross(g["axis"]).Length < 1e-6):
				g["faces"].append(f)
				break
		else:
			groups.append({"axis": ax, "r": s.Radius, "c": V(s.Center), "faces": [f]})
	holes = []
	for g in groups:
		ang = 0.0
		for f in g["faces"]:
			u0, u1, _v0, _v1 = f.ParameterRange
			ang += abs(u1 - u0)
		if ang < 2 * math.pi - 1e-6:
			continue                       # partial cylinder: bend, fillet, ...
		# material side: a hole's surface faces its axis (normal points inward)
		f = g["faces"][0]
		u0, u1, v0, v1 = f.ParameterRange
		p = f.valueAt((u0 + u1) / 2, (v0 + v1) / 2)
		nrm = f.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
		radial = p.sub(g["c"]); radial = radial - g["axis"] * radial.dot(g["axis"])
		if nrm.dot(radial) > 0:
			continue                       # outward normal: a boss/pin, not a hole
		ts = [v.Point.sub(g["c"]).dot(g["axis"]) for ff in g["faces"] for v in ff.Vertexes]
		if not ts:
			continue
		t0, t1 = min(ts), max(ts)
		depth = t1 - t0
		if T is not None and depth > T + 1e-6:
			continue
		holes.append((g["c"] + g["axis"] * ((t0 + t1) / 2.0), g["axis"], g["r"], depth))
	return holes


def fill(solid, holes):
	"""Solid with the holes filled (for recognising the plate/flanges)."""
	out = solid
	for c, ax, r, h in holes:
		out = out.fuse(Part.makeCylinder(r, h, c - ax * (h / 2.0), ax))
	try:
		out = out.removeSplitter()
	except Exception:
		pass
	return out.Solids[0] if len(out.Solids) == 1 else out


def cut(doc, base, holes, name="Body"):
	"""Part::Cut of `base` with one Part::Cylinder per hole. Threaded holes get the Inventor
	thread. Returns (cut, created_objects)."""
	try:
		import importerThreads
	except Exception:
		importerThreads = None
	cyls = []
	for k, (c, ax, r, h) in enumerate(holes):
		cy = doc.addObject("Part::Cylinder", "Hole%d" % (k + 1))
		cy.Radius = r
		cy.Height = h + 2.0
		cy.Placement = FreeCAD.Placement(c - ax * (h / 2.0 + 1.0), FreeCAD.Rotation(V(0, 0, 1), ax))
		t = importerThreads.match(2 * r) if importerThreads else None
		if t:
			cy.Label = u"Hole%d (%s)" % (k + 1, t["designation"])
			cy.addProperty("App::PropertyString", "InventorThread", "Inventor", "Thread as defined in Inventor")
			cy.InventorThread = "%s (%s)" % (t["designation"], t["standard"])
			cy.addProperty("App::PropertyLength", "InventorCoreDiameter", "Inventor", "Core diameter modelled in Inventor")
			cy.InventorCoreDiameter = 2 * r
			if t.get("major"):
				cy.addProperty("App::PropertyLength", "ThreadDiameter", "Inventor", "Nominal (major) thread diameter")
				cy.ThreadDiameter = t["major"]
			try:
				from importerUtils import logInfo
				logInfo(u"    hole %d: thread %s (%s), core %.3f mm" % (k + 1, t["designation"], t["standard"], 2 * r))
			except Exception:
				pass
		else:
			cy.Label = u"Hole%d Ø%g" % (k + 1, round(2 * r, 3))
		cyls.append(cy)
	tools = doc.addObject("Part::MultiFuse", "Holes")
	tools.Shapes = cyls
	c = doc.addObject("Part::Cut", name)
	c.Base, c.Tool = base, tools
	doc.recompute()
	for o in cyls + [tools, base]:
		if o.ViewObject is not None:
			o.ViewObject.Visibility = False
	return c, cyls + [tools, c]
