# -*- coding: utf-8 -*-
'''
importerSheetMetal.py
Rebuild imported sheet-metal solids (flat base + 90 deg edge flanges) as SheetMetal workbench
features: BaseBend (blank to the outer mould line) + one Bend wall per flange.

Everything is derived from the geometry (thickness, bend radius, flange lengths and extents).
Small Inventor-specific details SheetMetal cannot produce (corner reliefs, flange overhangs) are
applied as one exact correction (Part::Cut / Part::Fuse with the measured difference). The result is
verified against the imported solid; on any mismatch the caller keeps the solid.
'''
import math
import FreeCAD, Part
from FreeCAD import Vector as V

TOL = 1e-6
VOL_TOL = 1e-3
MAX_CORRECTION = 0.01   # corrections may be at most 1 % of the part volume


def _log(msg):
	try:
		from importerUtils import logInfo
		logInfo(msg)
	except Exception:
		pass


def available():
	try:
		import SheetMetalBaseCmd, SheetMetalCmd  # noqa
		return True
	except Exception:
		return False


def _parallel(a, b, tol=1e-7):
	return a.cross(b).Length < tol


# ---------------------------------------------------------------- analysis
def _snap(x, grid=1e-7):
	return round(x / grid) * grid


def _flat(shape, inv):
	"""Copy of a planar shape in local coordinates with z forced to exactly 0."""
	loc = shape.copy()
	loc.transformShape(inv)
	wires = []
	for w in loc.Wires:
		pts = []
		edges = []
		for e in w.Edges:
			c = e.Curve
			p, q = e.Vertexes[0].Point, e.Vertexes[-1].Point
			p, q = V(_snap(p.x), _snap(p.y), 0), V(_snap(q.x), _snap(q.y), 0)
			if isinstance(c, (Part.Line, Part.LineSegment)):
				edges.append(Part.LineSegment(p, q).toShape())
			elif isinstance(c, Part.Circle):
				m = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
				edges.append(Part.Arc(p, V(m.x, m.y, 0), q).toShape() if not e.isClosed()
				             else Part.Circle(V(_snap(c.Center.x), _snap(c.Center.y), 0), V(0, 0, 1), c.Radius).toShape())
			else:
				edges.append(e)
		wires.append(Part.Wire(Part.__sortEdges__(edges)))
	return wires


def _merge_planar(base, strips, n):
	"""Union of coplanar faces as ONE face (done in the plane's own frame, exact z=0)."""
	from importerRecognize import _placement_for
	pl = _placement_for(n, base.Surface.Position)
	inv = pl.inverse().toMatrix()
	ws = _flat(base, inv)
	outer = ws[0] if ws[0].isSame(ws[0]) else ws[0]
	# outer wire = the one with the largest bound box
	ws.sort(key=lambda w: -w.BoundBox.DiagonalLength)
	f = Part.Face(ws[0])
	for w in ws[1:]:
		f = f.cut(Part.Face(w))
	for st in strips:
		f = f.fuse(Part.Face(_flat(st, inv)[0])).removeSplitter()
		if len(f.Faces) != 1:
			return None
		f = f.Faces[0]
	if len(f.Faces) != 1:
		return None
	g = f.Faces[0].copy()
	g.transformShape(pl.toMatrix())
	return g


def _bends(solid):
	"""Coaxial cylinder pairs (r, r+T) = bends. Returns list of dicts and thickness T."""
	cyls = [f for f in solid.Faces if isinstance(f.Surface, Part.Cylinder)]
	pairs = []
	for i, a in enumerate(cyls):
		for b in cyls[i + 1:]:
			sa, sb = a.Surface, b.Surface
			if not _parallel(sa.Axis, sb.Axis):
				continue
			if sa.Center.sub(sb.Center).cross(sa.Axis).Length > 1e-6:
				continue
			if abs(sa.Radius - sb.Radius) < 1e-6:
				continue
			inner, outer = (a, b) if sa.Radius < sb.Radius else (b, a)
			pairs.append({"inner": inner, "outer": outer, "R": inner.Surface.Radius,
			              "T": outer.Surface.Radius - inner.Surface.Radius})
	if not pairs:
		return [], None
	T = pairs[0]["T"]
	pairs = [p for p in pairs if abs(p["T"] - T) < 1e-6]
	return pairs, T


def analyse(shape):
	if shape is None or shape.isNull() or len(shape.Solids) != 1:
		return None
	solid = shape.Solids[0]
	bends, T = _bends(solid)
	if not bends:
		return None
	R = bends[0]["R"]
	planes = sorted([f for f in solid.Faces if isinstance(f.Surface, Part.Plane)], key=lambda f: -f.Area)
	for base in planes[:4]:
		n = V(base.Surface.Axis); n.normalize()
		p0 = base.Surface.Position
		# bends attached to this face: axis in the plane, centre at R+T from it (outer face)
		att = []
		for b in bends:
			s = b["outer"].Surface
			if abs(s.Axis.dot(n)) > 1e-7:
				continue
			dist = s.Center.sub(p0).dot(n)
			if abs(abs(dist) - (b["R"] + T)) < 1e-6:
				att.append((b, dist))
		if not att:
			continue
		sides = set(1 if d > 0 else -1 for _, d in att)
		if len(sides) != 1:
			continue
		nin = n * sides.pop()          # into the material / direction the flanges go
		# the opposite plate face must exist at distance T
		if not any(isinstance(f.Surface, Part.Plane) and _parallel(f.Surface.Axis, n)
		           and abs(f.Surface.Position.sub(p0).dot(nin) - T) < 1e-6 for f in planes):
			continue
		flanges, strips = [], []
		for b, _d in att:
			ax = V(b["outer"].Surface.Axis); ax.normalize()
			c = b["outer"].Surface.Center
			# tangent line of the bend on the base plane
			foot = c - nin * (b["R"] + T)
			u = ax.cross(n); u.normalize()
			# u must point away from the base face material
			probe = foot - u * 1e-3
			if base.isInside(probe, 1e-6, True):
				pass
			else:
				u = -u
			ts = [v.Point.sub(foot).dot(ax) for v in b["outer"].Vertexes]
			a0, a1 = min(ts), max(ts)
			# flange length (outer sharp): farthest material from the base plane within the strip
			L = 0.0
			for v in solid.Vertexes:
				p = v.Point.sub(foot)
				along, out = p.dot(ax), p.dot(u)
				if a0 - 1e-6 <= along <= a1 + 1e-6 and b["R"] + T - 1e-6 - T <= out <= b["R"] + T + 1e-6:
					L = max(L, p.dot(nin))
			if L <= T + b["R"]:
				continue
			sharp = foot + u * (b["R"] + T)
			# flange plate faces (normal along u, at R or R+T from the tangent line)
			f0, f1 = a0, a1
			for f in solid.Faces:
				if isinstance(f.Surface, Part.Plane) and _parallel(f.Surface.Axis, u):
					off = f.Surface.Position.sub(foot).dot(u)
					if abs(off - b["R"]) < 1e-6 or abs(off - b["R"] - T) < 1e-6:
						fs = [v.Point.sub(foot).dot(ax) for v in f.Vertexes]
						if max(fs) > a0 - 1e-6 and min(fs) < a1 + 1e-6:
							f0, f1 = min(f0, min(fs)), max(f1, max(fs))
			flanges.append({"axis": ax, "u": u, "a0": a0, "a1": a1, "f0": f0, "f1": f1, "foot": foot,
			                "sharp": sharp, "length": L, "R": b["R"]})
			p1, p2 = foot + ax * a0, foot + ax * a1
			w = Part.makePolygon([p1, p2, p2 + u * (b["R"] + T), p1 + u * (b["R"] + T), p1])
			strips.append(Part.Face(w))
		if not flanges:
			continue
		blank = base   # plate ends at the bend tangent lines; walls are built 'Material Outside'
		return {"T": T, "R": R, "base": base, "nin": nin, "blank": blank, "flanges": flanges}
	return None


# ---------------------------------------------------------------- building
def _edge_for(shape, fl, T, nin):
	"""Name of the blank edge on the inner face (offset T) along the flange's sharp line."""
	best = None
	for i, e in enumerate(shape.Edges):
		if not isinstance(e.Curve, (Part.Line, Part.LineSegment)):
			continue
		p, q = e.Vertexes[0].Point, e.Vertexes[-1].Point
		d = q.sub(p)
		if d.Length < TOL or not _parallel(d, fl["axis"], 1e-6):
			continue
		ok = True
		for pt in (p, q):
			rel = pt.sub(fl["foot"])
			if abs(rel.dot(nin) - T) > 1e-6 or abs(rel.dot(fl["u"])) > 1e-6:
				ok = False
		if ok:
			t = sorted([p.sub(fl["foot"]).dot(fl["axis"]), q.sub(fl["foot"]).dot(fl["axis"])])
			best = ("Edge%d" % (i + 1), t)
	return best


def _wall(doc, name, base, edge, fl, T, R, g1, g2):
	import SheetMetalCmd
	w = doc.addObject("Part::FeaturePython", name)
	SheetMetalCmd.SMBendWall(w, base, [edge])
	try:
		SheetMetalCmd.SMViewProviderTree(w.ViewObject)
	except Exception:
		pass
	w.radius = R
	w.angle = 90
	w.length = fl["length"]
	w.LengthSpec = "Outer Sharp"
	w.BendType = "Material Outside"
	w.gap1, w.gap2 = g1, g2
	doc.recompute()
	return w


def _bend_extent(shape, fl, R):
	best = None
	for f in shape.Faces:
		s = f.Surface
		if isinstance(s, Part.Cylinder) and _parallel(s.Axis, fl["axis"]) and abs(s.Radius - R) < 1e-6:
			# centre of this bend: inside the strip of this flange
			rel = s.Center.sub(fl["foot"])
			if abs(rel.dot(fl["u"])) < 1e-6 or abs(rel.cross(fl["axis"]).Length - R - fl["T"]) < 1e-3:
				ts = [v.Point.sub(fl["foot"]).dot(fl["axis"]) for v in f.Vertexes]
				lo, hi = min(ts), max(ts)
				best = (lo, hi) if best is None else (min(best[0], lo), max(best[1], hi))
	return best


def _extend_flanges(doc, walls, recipe, target):
	"""Inventor flanges may extend past their bend (f0..f1 vs a0..a1): set extend1/extend2,
	picking the end assignment that matches the target shape best."""
	for w, fl in walls:
		e_lo, e_hi = fl["a0"] - fl["f0"], fl["f1"] - fl["a1"]
		if e_lo < 1e-6 and e_hi < 1e-6:
			continue
		if not hasattr(w, "extend1"):
			continue
		best = None
		for x1, x2 in ((e_lo, e_hi), (e_hi, e_lo)):
			w.extend1, w.extend2 = x1, x2
			doc.recompute()
			try:
				sh = walls[-1][0].Shape
				err = sh.cut(target).Volume + target.cut(sh).Volume
			except Exception:
				err = float('inf')
			if best is None or err < best[0]:
				best = (err, x1, x2)
		w.extend1, w.extend2 = best[1], best[2]
		doc.recompute()


def build(doc, recipe, label, group=None, target=None):
	"""Create BaseBend + walls (+ correction). Returns (final_object, created_objects)."""
	import SheetMetalBaseCmd
	from importerRecognize import _sketch_from_face, _placement_for
	T, R, nin = recipe["T"], recipe["R"], recipe["nin"]
	created = []
	blank = recipe["blank"]
	pl = _placement_for(nin, blank.Surface.Position if hasattr(blank.Surface, 'Position') else blank.CenterOfMass)
	sk = doc.addObject("Sketcher::SketchObject", "Blank_Sketch")
	sk.Placement = pl
	_sketch_from_face(sk, blank, pl)
	created.append(sk)
	base = doc.addObject("Part::FeaturePython", "BaseBend")
	SheetMetalBaseCmd.SMBaseBend(base, sk)
	try:
		SheetMetalBaseCmd.SMBaseViewProvider(base.ViewObject)
	except Exception:
		pass
	base.Thickness = T
	base.Radius = R
	created.append(base)
	doc.recompute()
	# plate must grow into +nin from the blank plane
	plane0 = blank.CenterOfMass.dot(nin)
	ts = [v.Point.dot(nin) for v in base.Shape.Vertexes]
	if min(ts) < plane0 - 1e-6:
		base.Reverse = True
		doc.recompute()
	cur = base
	walls = []
	for k, fl in enumerate(recipe["flanges"]):
		fl["T"] = T
		e = _edge_for(cur.Shape, fl, T, nin)
		if e is None:
			_log(u"    sheet metal: no blank edge for flange %d" % (k + 1))
			return None, created
		ename, (e0, e1) = e
		w = _wall(doc, "Flange%d" % (k + 1), cur, ename, fl, T, R, 0.0, 0.0)

		def measure(g1, g2):
			w.gap1, w.gap2 = g1, g2
			doc.recompute()
			return _bend_extent(w.Shape, fl, R)

		# SheetMetal's gap1/gap2 are not measured from the selected edge's ends (bug #30), so
		# calibrate: measure how both bend ends react to each gap, solve the 2x2 system.
		g = [0.0, 0.0]
		e0 = measure(*g)
		for _round in range(3):
			if e0 is None:
				break
			err = (fl["a0"] - e0[0], fl["a1"] - e0[1])
			if abs(err[0]) < 1e-6 and abs(err[1]) < 1e-6:
				break
			ea = measure(g[0] + 1.0, g[1])
			eb = measure(g[0], g[1] + 1.0)
			if ea is None or eb is None:
				break
			m = [[ea[0] - e0[0], eb[0] - e0[0]], [ea[1] - e0[1], eb[1] - e0[1]]]
			det = m[0][0] * m[1][1] - m[0][1] * m[1][0]
			if abs(det) < 1e-9:
				break
			dg1 = (err[0] * m[1][1] - m[0][1] * err[1]) / det
			dg2 = (m[0][0] * err[1] - err[0] * m[1][0]) / det
			g = [g[0] + dg1, g[1] + dg2]
			e0 = measure(*g)
		created.append(w)
		walls.append((w, fl))
		if w.ViewObject is not None and cur.ViewObject is not None:
			cur.ViewObject.Visibility = False
		cur = w
	if target is not None and walls:
		_extend_flanges(doc, walls, recipe, target)
	return cur, created


def rebuild(doc, obj, group=None):
	"""Replace solid `obj` by SheetMetal features if they reproduce it (exactly, after a small
	correction). Returns the final feature or None."""
	if not available():
		return None
	original = obj.Shape
	if original.isNull() or len(original.Solids) != 1:
		return None
	# through-holes (plate or flange): recognise the sheet without them, cut them back afterwards
	import importerHoles
	try:
		holes = importerHoles.find(original.Solids[0])
		shape = importerHoles.fill(original.Solids[0], holes) if holes else original
	except Exception as e:
		_log(u"    sheet metal hole detection failed: %s" % e)
		holes, shape = [], original
	try:
		recipe = analyse(shape)
	except Exception as e:
		_log(u"    sheet metal analysis failed: %s" % e)
		recipe = None
	if recipe is None:
		return None
	final, created = None, []
	try:
		final, created = build(doc, recipe, obj.Label, group, target=shape)
	except Exception as e:
		_log(u"    sheet metal build failed: %s" % e)
		final = None
	ok = False
	if final is not None and not final.Shape.isNull() and final.Shape.isValid():
		res = final.Shape
		try:
			extra = res.cut(shape)
			missing = shape.cut(res)
			corr = extra.Volume + missing.Volume
			if corr <= MAX_CORRECTION * shape.Volume:
				if extra.Volume > VOL_TOL:
					t = doc.addObject("Part::Feature", "Inventor_Reliefs")
					t.Shape = extra
					t.Label = "Inventor reliefs (exact)"
					c = doc.addObject("Part::Cut", "Body")
					c.Base, c.Tool = final, t
					created += [t, c]
					doc.recompute()
					final = c
				if missing.Volume > VOL_TOL:
					t = doc.addObject("Part::Feature", "Inventor_Details")
					t.Shape = missing
					t.Label = "Inventor details (exact)"
					f = doc.addObject("Part::MultiFuse", "Body_")
					f.Shapes = [final, t]
					created += [t, f]
					doc.recompute()
					try:
						f.Refine = True
						doc.recompute()
					except Exception:
						pass
					final = f
				res = final.Shape
				ok = (res.isValid() and len(res.Solids) == 1
				      and abs(res.Volume - shape.Volume) < max(VOL_TOL, 1e-7 * shape.Volume)
				      and res.cut(shape).Volume < VOL_TOL and shape.cut(res).Volume < VOL_TOL)
				if ok:
					_log(u"    '%s': rebuilt as SheetMetal (t=%.3g, R=%.3g, %d flange(s)); correction %.1f mm3"
					     % (obj.Label, recipe["T"], recipe["R"], len(recipe["flanges"]), corr))
		except Exception as e:
			_log(u"    sheet metal verification failed: %s" % e)
			ok = False
	if ok and holes:
		try:
			final, more = importerHoles.cut(doc, final, holes)
			created += more
			res = final.Shape
			ok = (res.isValid() and len(res.Solids) == 1
			      and abs(res.Volume - original.Volume) < max(VOL_TOL, 1e-7 * original.Volume)
			      and res.cut(original).Volume < VOL_TOL and original.cut(res).Volume < VOL_TOL)
			if ok:
				_log(u"    + %d hole(s)" % len(holes))
		except Exception as e:
			_log(u"    sheet metal holes failed: %s" % e)
			ok = False
	if not ok:
		for o in reversed(created):
			try:
				doc.removeObject(o.Name)
			except Exception:
				pass
		return None
	for o in created:
		if group is not None and hasattr(group, "addObject") and o.getParentGeoFeatureGroup() is None:
			try:
				group.addObject(o)
			except Exception:
				pass
		if o is not final and o.ViewObject is not None:
			o.ViewObject.Visibility = False
	return final
