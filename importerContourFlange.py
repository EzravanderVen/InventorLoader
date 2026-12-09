# -*- coding: utf-8 -*-
'''
importerContourFlange.py
Recognise Inventor-style contour flanges: an open line sketch given a thickness and extruded over a
length (bends at the sketch corners). Rebuilt as a SheetMetal Base Wall from an open sketch
(FreeCAD's contour flange), plus through-holes as cuts. Verified exactly, otherwise None.
'''
import math
import FreeCAD, Part
from FreeCAD import Vector as V

VOL_TOL = 1e-3
FEATURES = []   # Inventor contour-flange features of the current file (names), set on import


def _log(msg):
	try:
		from importerUtils import logInfo
		logInfo(msg)
	except Exception:
		pass


def collect(model):
	"""Inventor contour flanges: [{'name', 'lengths': sorted sketch line lengths in mm}]."""
	out = []
	try:
		seg = model.RSeMetaData.get('PmDCSegment')
	except Exception:
		seg = None
	if seg is None:
		return out
	for node in seg.elementNodes.values():
		if getattr(node, 'typeName', '') != 'FxAttrLabel':
			continue
		owner = node.get('owner')
		ow = owner.node if hasattr(owner, 'node') else owner
		if ow is None:
			continue
		tn = getattr(ow, 'typeName', '')
		kind = None
		try:
			kind = owner.get('Feature')
		except Exception:
			pass
		if not (tn == 'FxFlangeContour' or kind == 'FlangeContour' or 'FlangeContour' in str(owner)[:80]):
			continue
		lengths = []
		for part in (node.get('participants') or []):
			pn = part.node if hasattr(part, 'node') else part
			if getattr(pn, 'typeName', '') != 'Sketch2D':
				continue
			for e in (part.get('entities') or []):
				en = e.node if hasattr(e, 'node') else e
				if getattr(en, 'typeName', '') != 'Line2D':
					continue
				try:
					pts = e.get('points')
					a, b = pts[0].get('pos'), pts[1].get('pos')
					lengths.append(round((a - b).Length * 10.0, 4))
				except Exception:
					pass
		out.append({'name': ow.name or 'Contour Flange', 'lengths': sorted(lengths)})
	return out


def _side_lengths(pts):
	return sorted(round(pts[k + 1].sub(pts[k]).Length, 4) for k in range(len(pts) - 1))


def _is_line(e):
	return isinstance(e.Curve, (Part.Line, Part.LineSegment))


def _chains(cap, T):
	"""Split the cap face outline into the two sides of the strip. Returns (sideA, sideB) as
	lists of edges in order, or None."""
	if len(cap.Wires) != 1:
		return None
	edges = Part.__sortEdges__(cap.OuterWire.Edges)
	n = len(edges)
	if n < 4 or n % 2:
		return None
	ends = [i for i, e in enumerate(edges) if _is_line(e) and abs(e.Length - T) < 1e-6]
	for i in ends:
		j = (i + n // 2) % n
		if j not in ends:
			continue
		a = [edges[(i + 1 + k) % n] for k in range(n // 2 - 1)]
		b = [edges[(j + 1 + k) % n] for k in range(n // 2 - 1)]
		b = list(reversed(b))
		if len(a) != len(b):
			continue
		ok = True
		for ea, eb in zip(a, b):
			if _is_line(ea) != _is_line(eb):
				ok = False; break
			if _is_line(ea):
				da = ea.Vertexes[-1].Point.sub(ea.Vertexes[0].Point)
				db = eb.Vertexes[-1].Point.sub(eb.Vertexes[0].Point)
				if da.cross(db).Length > 1e-6 * da.Length * db.Length:
					ok = False; break
				x = eb.Vertexes[0].Point.sub(ea.Vertexes[0].Point)
				if abs(x.cross(da).Length / da.Length - T) > 1e-6:
					ok = False; break
			else:
				if not (isinstance(ea.Curve, Part.Circle) and isinstance(eb.Curve, Part.Circle)):
					ok = False; break
				if ea.Curve.Center.sub(eb.Curve.Center).Length > 1e-6 or abs(abs(ea.Curve.Radius - eb.Curve.Radius) - T) > 1e-6:
					ok = False; break
		if ok:
			return a, b
	return None


def _intersect(p1, d1, p2, d2):
	"""Intersection of two coplanar lines (point + direction)."""
	n = d1.cross(d2)
	if n.Length < 1e-12:
		return None
	t = (p2 - p1).cross(d2).dot(n) / n.dot(n)
	return p1 + d1 * t


def _sharp_polyline(side):
	"""Lines of one strip side with bend arcs replaced by sharp corners."""
	lines = [e for e in side if _is_line(e)]
	arcs = [e for e in side if not _is_line(e)]
	if not lines or any(not isinstance(a.Curve, Part.Circle) for a in arcs):
		return None
	# order: side alternates line, arc, line ...
	if not (_is_line(side[0]) and _is_line(side[-1])):
		return None
	pts = []
	first = side[0]
	# free end of the first line = the end not touching the next element
	nxt = side[1] if len(side) > 1 else None
	p0, p1 = first.Vertexes[0].Point, first.Vertexes[-1].Point
	if nxt is not None and min(p0.sub(v.Point).Length for v in nxt.Vertexes) < min(p1.sub(v.Point).Length for v in nxt.Vertexes):
		p0, p1 = p1, p0
	pts.append(p0)
	prev = (p0, p1.sub(p0))
	for e in side[1:]:
		if not _is_line(e):
			continue
		q0, q1 = e.Vertexes[0].Point, e.Vertexes[-1].Point
		x = _intersect(prev[0], prev[1], q0, q1.sub(q0))
		if x is None:
			return None
		pts.append(x)
		# orient this line away from the corner
		if q1.sub(x).Length < q0.sub(x).Length:
			q0, q1 = q1, q0
		prev = (q0, q1.sub(q0))
		last_end = q1
	pts.append(last_end if len(lines) > 1 else p1)
	return pts


def analyse(shape):
	from importerRecognize import analyse as prism
	recipe = prism(shape)
	if recipe is None:
		return None
	cap = recipe["cap"]
	# thickness: distance between the two sides' first lines
	edges = cap.OuterWire.Edges
	arcs = [e for e in edges if isinstance(e.Curve, Part.Circle) and not e.isClosed()]
	if not arcs:
		return None
	radii = sorted(set(round(a.Curve.Radius, 6) for a in arcs))
	if len(radii) != 2:
		return None
	R, T = radii[0], radii[1] - radii[0]
	ch = _chains(cap, T)
	if ch is None:
		return None
	sides = []
	for side in ch:
		pts = _sharp_polyline(side)
		if pts is None:
			return None
		sides.append(pts)
	return {"T": T, "R": R, "axis": recipe["axis"], "tmin": recipe["tmin"], "length": recipe["length"],
	        "sides": sides, "holes": recipe["holes"]}


def _build(doc, rc, pts, bendside, reverse):
	import SheetMetalBaseCmd
	from importerRecognize import _placement_for
	d = rc["axis"]
	pl = _placement_for(d, d * rc["tmin"])
	inv = pl.inverse()
	sk = doc.addObject("Sketcher::SketchObject", "Contour_Sketch")
	sk.Placement = pl
	loc = [inv.multVec(p) for p in pts]
	import Sketcher
	for k in range(len(loc) - 1):
		sk.addGeometry(Part.LineSegment(V(loc[k].x, loc[k].y, 0), V(loc[k + 1].x, loc[k + 1].y, 0)))
		if k:
			sk.addConstraint(Sketcher.Constraint("Coincident", k - 1, 2, k, 1))
	b = doc.addObject("Part::FeaturePython", "ContourFlange")
	SheetMetalBaseCmd.SMBaseBend(b, sk)
	try:
		SheetMetalBaseCmd.SMBaseViewProvider(b.ViewObject)
	except Exception:
		pass
	b.Thickness = rc["T"]
	b.Radius = rc["R"]
	b.Length = rc["length"]
	b.BendSide = bendside
	b.Reverse = reverse
	doc.recompute()
	return sk, b


def rebuild(doc, obj, group=None):
	try:
		import SheetMetalBaseCmd  # noqa
	except Exception:
		return None
	shape = obj.Shape
	try:
		rc = analyse(shape)
	except Exception as e:
		_log(u"    contour flange analysis failed: %s" % e)
		return None
	if rc is None:
		return None
	solid = shape.Solids[0]
	# base shape without holes, to choose sketch side / bend side / direction exactly
	target = solid
	for (c, ax, r, h) in rc["holes"]:
		target = target.fuse(Part.makeCylinder(r, h, c - ax * (h / 2.0), ax))
	try:
		target = target.removeSplitter()
	except Exception:
		pass
	best = None
	sides = list(rc["sides"])
	inv = FEATURES[0] if FEATURES else None
	if inv and inv.get('lengths'):
		sides.sort(key=lambda pts: 0 if _side_lengths(pts) == inv['lengths'] else 1)
	for si, pts in enumerate(sides):
		for bs in ("Outside", "Inside", "Middle"):
			for rev in (False, True):
				sk, b = _build(doc, rc, pts, bs, rev)
				ok = False
				try:
					sh = b.Shape
					err = sh.cut(target).Volume + target.cut(sh).Volume
					ok = sh.isValid() and err < VOL_TOL
				except Exception:
					err = None
				if ok:
					best = (sk, b)
					break
				doc.removeObject(b.Name); doc.removeObject(sk.Name)
			if best: break
		if best: break
	if best is None:
		return None
	sk, final = best
	created = [sk, final]
	name = FEATURES[0]['name'] if FEATURES else "Contour Flange"
	final.Label = name
	if rc["holes"]:
		cyls = []
		for k, (c, ax, r, h) in enumerate(rc["holes"]):
			cy = doc.addObject("Part::Cylinder", "Hole%d" % (k + 1))
			cy.Radius = r
			cy.Height = h + 2.0
			cy.Placement = FreeCAD.Placement(c - ax * (h / 2.0 + 1.0), FreeCAD.Rotation(V(0, 0, 1), ax))
			cy.Label = u"Hole%d Ø%g" % (k + 1, round(2 * r, 3))
			cyls.append(cy)
		tools = doc.addObject("Part::MultiFuse", "Holes")
		tools.Shapes = cyls
		cut = doc.addObject("Part::Cut", "Body")
		cut.Base, cut.Tool = final, tools
		doc.recompute()
		created += cyls + [tools, cut]
		final = cut
	res = final.Shape
	ok = (res.isValid() and len(res.Solids) == 1 and abs(res.Volume - shape.Volume) < max(VOL_TOL, 1e-7 * shape.Volume)
	      and res.cut(shape).Volume < VOL_TOL and shape.cut(res).Volume < VOL_TOL)
	if not ok:
		for o in reversed(created):
			try: doc.removeObject(o.Name)
			except Exception: pass
		return None
	for o in created:
		if group is not None and hasattr(group, "addObject"):
			try: group.addObject(o)
			except Exception: pass
		if o is not final and o.ViewObject is not None:
			o.ViewObject.Visibility = False
	_log(u"    '%s': rebuilt as contour flange (%d sketch lines %s, t=%g, R=%g, length %g) + %d hole(s)%s"
	     % (obj.Label, len(pts) - 1, _side_lengths(pts), rc["T"], rc["R"], rc["length"], len(rc["holes"]),
	        " - sketch side as in Inventor" if inv and _side_lengths(pts) == inv.get('lengths') else ""))
	return final
