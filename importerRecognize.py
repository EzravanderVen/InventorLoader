# -*- coding: utf-8 -*-
'''
importerRecognize.py
Rebuild imported solids as native, editable PartDesign features.

Recognised (and verified against the imported solid; on any mismatch the solid is kept):
- prismatic parts: one profile extruded along an axis (plates, bent sheet-metal profiles, tubes,
  brackets) -> Sketch (lines/arcs/circles of the end face) + Pad
- cylindrical holes across the prism (any direction)   -> Sketch circle + Pocket (through all)
'''
import math
import FreeCAD, Part
from FreeCAD import Vector as V

TOL = 1e-6
VOL_TOL = 1e-3   # mm^3 allowed difference between imported solid and rebuilt features


def _log(msg):
	try:
		from importerUtils import logInfo
		logInfo(msg)
	except Exception:
		pass


def _parallel(a, b, tol=1e-7):
	return a.cross(b).Length < tol


def _axes(shape):
	"""Candidate extrusion axes: normals of planar faces, biggest total cap area first."""
	cand = []
	for f in shape.Faces:
		if isinstance(f.Surface, Part.Plane):
			n = f.Surface.Axis
			for c in cand:
				if _parallel(c[0], n):
					c[1] += f.Area
					break
			else:
				cand.append([V(n), f.Area])
	cand.sort(key=lambda c: -c[1])
	return [c[0] for c in cand]


def _is_side(face, d):
	s = face.Surface
	if isinstance(s, Part.Plane):
		return abs(s.Axis.dot(d)) < 1e-7
	if isinstance(s, (Part.Cylinder, Part.SurfaceOfExtrusion)):
		ax = s.Axis if isinstance(s, Part.Cylinder) else s.Direction
		return _parallel(ax, d)
	return False


def _cylinder_hole(solid):
	"""If `solid` (material removed from the prism) is a straight cylinder, return
	(centre_point, axis, radius, length)."""
	cyls = [f for f in solid.Faces if isinstance(f.Surface, Part.Cylinder)]
	if not cyls:
		return None
	c = cyls[0].Surface
	ax = V(c.Axis); ax.normalize()
	r = c.Radius
	for f in cyls:
		if not (_parallel(f.Surface.Axis, ax) and abs(f.Surface.Radius - r) < 1e-6
		        and f.Surface.Center.sub(c.Center).cross(ax).Length < 1e-6):
			return None
	ts = [v.Point.sub(c.Center).dot(ax) for v in solid.Vertexes]
	t0, t1 = min(ts), max(ts)
	h = t1 - t0
	# the removed piece fits inside the cylinder r x h and is (nearly) as big -> a drilled hole
	if solid.Volume > math.pi * r * r * h * 1.0001:
		return None
	centre = c.Center + ax * ((t0 + t1) / 2.0)
	return centre, ax, r, h


def _strip_threaded_bores(cap):
	"""Inner circular wires whose diameter is a thread's core diameter are removed from the
	profile; they come back as threaded Hole features."""
	try:
		import importerThreads
	except Exception:
		return cap
	inner = [w for w in cap.Wires if not w.isSame(cap.OuterWire)]
	keep, dropped = [], 0
	for w in inner:
		es = w.Edges
		circ = all(isinstance(e.Curve, Part.Circle) for e in es)
		if circ and abs(sum(e.Length for e in es) - 2 * math.pi * es[0].Curve.Radius) < 1e-6 \
		   and all(e.Curve.Center.sub(es[0].Curve.Center).Length < 1e-6 for e in es) \
		   and importerThreads.match(2 * es[0].Curve.Radius):
			dropped += 1
			continue
		keep.append(w)
	if not dropped:
		return cap
	f = Part.Face(cap.Surface, cap.OuterWire)
	for w in keep:
		f = f.cut(Part.Face(cap.Surface, w))
	return f.Faces[0] if f.Faces else cap


def analyse(shape):
	"""Return a recipe dict or None."""
	if shape is None or shape.isNull() or len(shape.Solids) != 1:
		return None
	solid = shape.Solids[0]
	for d in _axes(solid)[:6]:
		d = V(d); d.normalize()
		ts = [v.Point.dot(d) for v in solid.Vertexes]
		tmin, tmax = min(ts), max(ts)
		L = tmax - tmin
		if L < TOL:
			continue
		caps = [f for f in solid.Faces if isinstance(f.Surface, Part.Plane) and _parallel(f.Surface.Axis, d)
		        and abs(f.CenterOfMass.dot(d) - tmin) < 1e-6]
		if not caps:
			continue
		if len(caps) == 1:
			cap = caps[0]
		else:   # end face stored as several coplanar faces -> merge
			try:
				merged = Part.Shell(caps).removeSplitter()
				if len(merged.Faces) != 1:
					continue
				cap = merged.Faces[0]
			except Exception:
				continue
		cap = _strip_threaded_bores(cap)
		try:
			base = cap.extrude(d * L)
			missing = solid.cut(base).Volume
			if missing > VOL_TOL:
				continue
			extra = base.cut(solid)
		except Exception:
			continue
		holes = []
		ok = True
		for piece in extra.Solids:
			if piece.Volume < VOL_TOL:
				continue
			h = _cylinder_hole(piece)
			if h is None:
				ok = False
				break
			holes.append(h)
		if not ok:
			continue
		return {"axis": d, "tmin": tmin, "length": L, "cap": cap, "holes": holes}
	return None


def _placement_for(normal, origin):
	rot = FreeCAD.Rotation(V(0, 0, 1), normal)
	return FreeCAD.Placement(origin, rot)


def _sketch_from_face(sk, face, placement):
	"""Add the face's edges (in sketch coordinates) to sketch `sk`."""
	local = face.copy()
	local.transformShape(placement.inverse().toMatrix())   # rigid: keeps lines/circles exact
	for e in local.Edges:
		c = e.Curve
		if isinstance(c, (Part.Line, Part.LineSegment)):
			p1, p2 = e.Vertexes[0].Point, e.Vertexes[-1].Point
			sk.addGeometry(Part.LineSegment(V(p1.x, p1.y, 0), V(p2.x, p2.y, 0)))
		elif isinstance(c, Part.Circle):
			circ = Part.Circle(V(c.Center.x, c.Center.y, 0), V(0, 0, 1), c.Radius)
			if e.isClosed():
				sk.addGeometry(circ)
			else:
				# re-express the arc on a +Z circle so its direction is consistent
				p1, pm, p2 = e.Vertexes[0].Point, e.valueAt(sum(e.ParameterRange) / 2), e.Vertexes[-1].Point
				sk.addGeometry(Part.Arc(V(p1.x, p1.y, 0), V(pm.x, pm.y, 0), V(p2.x, p2.y, 0)))
		else:
			g = c.trim(*e.ParameterRange) if hasattr(c, 'trim') else e.Curve
			sk.addGeometry(g)


def build(doc, recipe, name, group=None):
	"""Create Body + Sketch + Pad (+ hole Pockets). Returns the Body."""
	d = recipe["axis"]
	cap = recipe["cap"]
	body = doc.addObject("PartDesign::Body", name)
	if group is not None and hasattr(group, "addObject"):
		group.addObject(body)
	origin = d * recipe["tmin"]
	pl = _placement_for(d, origin)
	sk = body.newObject("Sketcher::SketchObject", "Profile")
	sk.MapMode = "Deactivated"
	sk.Placement = pl
	_sketch_from_face(sk, cap, pl)
	pad = body.newObject("PartDesign::Pad", "Pad")
	pad.Profile = sk
	pad.Length = recipe["length"]
	doc.recompute()
	ts = [v.Point.dot(d) for v in pad.Shape.Vertexes] if not pad.Shape.isNull() else [0]
	if min(ts) < recipe["tmin"] - 1e-6:
		pad.Reversed = True
		doc.recompute()
	if sk.ViewObject is not None:
		sk.ViewObject.Visibility = False
	try:
		import importerThreads
	except Exception:
		importerThreads = None
	threaded = []
	for k, (centre, ax, r, h) in enumerate(recipe["holes"]):
		t = importerThreads.match(2 * r) if importerThreads else None
		hs = body.newObject("Sketcher::SketchObject", "Hole%d_Sketch" % (k + 1))
		hs.MapMode = "Deactivated"
		if t:
			# sketch on the hole's end, normal pointing out: the Hole drills back through all
			hs.Placement = _placement_for(ax, centre + ax * (h / 2.0))
			hs.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), r))
			hole, ft, std = importerThreads.make_hole(body, hs, t, 2 * r, "Hole%d %s" % (k + 1, t["designation"]))
			threaded.append((hole, std))
			_log(u"    hole %d: %s (%s) -> %s" % (k + 1, t["designation"], t["standard"], ft or "plain hole, thread type not available"))
		else:
			hs.Placement = _placement_for(ax, centre)
			hs.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), r))
			pk = body.newObject("PartDesign::Pocket", "Hole%d" % (k + 1))
			pk.Profile = hs
			pk.Type = "ThroughAll"
			pk.Midplane = True
		if hs.ViewObject is not None:
			hs.ViewObject.Visibility = False
	doc.recompute()
	return body, threaded


def rebuild(doc, obj, group=None):
	"""Try to replace Part::Feature `obj` by native features. Returns the Body or None (obj kept)."""
	shape = obj.Shape
	recipe = analyse(shape)
	if recipe is None:
		return None
	body, threaded = build(doc, recipe, "Body", group)
	ok = False
	try:
		res = body.Shape
		ok = (res.isValid() and len(res.Solids) == 1
		      and abs(res.Volume - shape.Volume) < max(VOL_TOL, 1e-7 * shape.Volume)
		      and res.cut(shape).Volume < VOL_TOL and shape.cut(res).Volume < VOL_TOL)
	except Exception:
		ok = False
	if not ok:
		for o in reversed(body.Group):
			doc.removeObject(o.Name)
		doc.removeObject(body.Name)
		_log(u"    '%s': feature rebuild did not match, keeping imported solid" % obj.Label)
		return None
	body.Label = obj.Label
	if threaded:
		import importerThreads
		importerThreads.to_freecad_core(doc, threaded)
		for h, std in threaded:
			if std:
				_log(u"    %s: core %.3f mm (Inventor) -> %.3f mm (FreeCAD standard tap drill)" % (h.Label, h.InventorCoreDiameter.Value, std))
	_log(u"    '%s': rebuilt as Sketch + Pad + %d hole feature(s)" % (obj.Label, len(recipe["holes"])))
	return body
