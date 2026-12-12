# -*- coding: utf-8 -*-
'''
importerSheetMetal.py
Rebuild imported sheet-metal solids (flat base + 90 deg edge flanges) as SheetMetal workbench
features: BaseBend (blank to the outer mould line) + one Bend wall per flange.

Everything is derived from the geometry (thickness, bend radius, flange lengths and extents).
Small Inventor-specific details SheetMetal cannot produce (corner reliefs, flange overhangs) are
applied as one exact correction (Part::Cut / Part::Fuse with the measured difference). The result is
verified against the imported solid; on any mismatch the caller keeps the solid.

Corner rule: two flanges that meet at a convex plate corner are built one after the other with
native bends only. The longer one starts at the corner (blank to the outer mould line there,
'Material Inside'); the other is made afterwards on the edge the first bend leaves, so it stops
where that bend begins. This deliberately differs from Inventor's corner (both flanges short of
the corner): the difference is allowed only inside the corner zone, is never 'corrected' back, and
is reported. The SheetMetal result must be one solid before any correction, so a correction can
never hide a loose piece.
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


def _label(obj):
	try:
		from importerSolid import label_of
		return label_of(obj)
	except Exception:
		return obj.Label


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
		# plate ends at the bend tangent lines; walls are built 'Material Outside' ...
		blank = base
		# ... except flanges meeting at a corner: blank to the mould line there, 'Material Inside'
		corners = _corner_pairs(flanges, T)
		if corners:
			def rect(fl, s0, s1, o0, o1):
				q = [fl["foot"] + fl["axis"] * s + fl["u"] * o for s, o in ((s0, o0), (s1, o0), (s1, o1), (s0, o1), (s0, o0))]
				return Part.Face(Part.makePolygon(q))
			cstrips = []
			for fl in flanges:
				if fl.get("inside"):
					cstrips.append(rect(fl, fl["t0"], fl["t1"], 0.0, fl["R"] + T))
			# Inventor's relief notch at the far (non-corner) end: SheetMetal places a 'Material
			# Inside' wall unpredictably on an edge interrupted by a notch, so fill the notch in the
			# blank and let the wall cut it again as its own (native) relief of the measured size.
			fills = []
			for fl in flanges:
				if not fl.get("inside"):
					continue
				F = 2 * (fl["R"] + T)
				fl["relief"] = (0.0, 0.0)
				for end in ("lo", "hi"):
					if end in fl["corner_end"]:
						continue
					s0, s1 = (fl["t0"] - F, fl["t0"]) if end == "lo" else (fl["t1"], fl["t1"] + F)
					fill = rect(fl, s0, s1, -F, fl["R"] + T)
					try:
						notch = fill.cut(base)
						for st in cstrips:
							notch = notch.cut(st)
					except Exception:
						continue
					if notch.Area < 1e-6:
						continue
					al = [v.Point.sub(fl["foot"]).dot(fl["axis"]) for v in notch.Vertexes]
					ou = [v.Point.sub(fl["foot"]).dot(fl["u"]) for v in notch.Vertexes]
					w, d = max(al) - min(al), max(0.0, -min(ou))
					fl["relief"] = (max(fl["relief"][0], w), max(fl["relief"][1], d))
					fills.append(fill)
			merged = _merge_planar(base, cstrips + fills, n)
			if merged is None:
				_log(u"    sheet metal: corner blank could not be merged, keeping Inventor's corners")
				for fl in flanges:
					for k in ("inside", "t0", "t1", "corner_end", "after", "relief"):
						fl.pop(k, None)
				corners = []
			else:
				blank = merged
		return {"T": T, "R": R, "base": base, "nin": nin, "blank": blank, "flanges": flanges,
		        "corners": corners}
	return None


def _corner_pairs(flanges, T):
	"""Find flange pairs meeting at a convex plate corner and apply the corner rule to them:
	the longer flange ('first') gets its corner end moved to the corner; the other ('after') gets
	its corner end at the first flange's bend tangent line, i.e. where the first bend begins.
	Sets fl['inside'], fl['t0'], fl['t1'] (target bend extent), fl['corner_end'] and returns
	[{'C', 'first', 'second', 'd', 'L'}] for verification."""
	pairs, used = [], set()
	for i, A in enumerate(flanges):
		for j in range(i + 1, len(flanges)):
			B = flanges[j]
			if abs(A["axis"].dot(B["axis"])) > 1e-6 or abs(A["R"] - B["R"]) > 1e-6:
				continue
			# intersection of the two sharp lines (coplanar, perpendicular)
			C = A["sharp"] + A["axis"] * B["sharp"].sub(A["sharp"]).dot(A["axis"])
			if C.sub(B["sharp"]).cross(B["axis"]).Length > 1e-6:
				continue
			lim = 3 * (A["R"] + T)
			ends = []
			for fl in (A, B):
				s = C.sub(fl["foot"]).dot(fl["axis"])
				if s >= fl["a1"] - 1e-6 and s - fl["a1"] <= lim:
					ends.append((s, "hi"))
				elif s <= fl["a0"] + 1e-6 and fl["a0"] - s <= lim:
					ends.append((s, "lo"))
				else:
					ends.append(None)
			if None in ends:
				continue
			# convex corner: each flange bends away from the other one's material
			if C.sub(A["foot"] + A["axis"] * (A["a0"] + A["a1"]) / 2).dot(B["u"]) <= 0:
				continue
			if C.sub(B["foot"] + B["axis"] * (B["a0"] + B["a1"]) / 2).dot(A["u"]) <= 0:
				continue
			if (i, ends[0][1]) in used or (j, ends[1][1]) in used:
				continue
			used.update({(i, ends[0][1]), (j, ends[1][1])})
			(first, (sf, ef)), (second, (ss, es)) = sorted(
				((A, ends[0]), (B, ends[1])), key=lambda x: -(x[0]["a1"] - x[0]["a0"]))
			# second stops at the first flange's bend tangent line
			stop = C.sub(first["u"] * (first["R"] + T)).sub(second["foot"]).dot(second["axis"])
			for fl, end, val in ((first, ef, sf), (second, es, stop)):
				fl["inside"] = True
				fl.setdefault("t0", fl["a0"])
				fl.setdefault("t1", fl["a1"])
				fl["t1" if end == "hi" else "t0"] = val
				fl.setdefault("corner_end", set()).add(end)
			second["after"] = True
			pairs.append({"C": C, "first": first, "second": second, "d": lim,
			              "L": max(first["length"], second["length"])})
	return pairs


def _corner_zones(recipe):
	"""Solids around each corner where the corner rule may differ from Inventor."""
	zs = []
	nin, T = recipe["nin"], recipe["T"]
	for cp in recipe.get("corners", []):
		a, b, d, C = cp["first"]["axis"], cp["second"]["axis"], cp["d"], cp["C"]
		base = C - nin * nin.dot(C.sub(cp["first"]["foot"])) - nin * T
		pts = [base + a * x + b * y for x, y in ((-d, -d), (d, -d), (d, d), (-d, d), (-d, -d))]
		zs.append(Part.Face(Part.makePolygon(pts)).extrude(nin * (cp["L"] + 3 * T)))
	if not zs:
		return None
	z = zs[0]
	for o in zs[1:]:
		z = z.fuse(o)
	return z


def _diff(res, target, zones):
	"""(extra, missing) between result and target, ignoring the corner-rule zones."""
	extra, missing = res.cut(target), target.cut(res)
	if zones is not None:
		extra, missing = extra.cut(zones), missing.cut(zones)
	return extra, missing


# ---------------------------------------------------------------- building
def _edge_for(shape, fl, T, nin):
	"""Name of the blank edge on the inner face (offset T) along the flange's bend line: the
	tangent line for 'Material Outside' walls, the sharp line for corner-rule ('inside') walls."""
	off = (fl["R"] + T) if fl.get("inside") else 0.0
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
			if abs(rel.dot(nin) - T) > 1e-6 or abs(rel.dot(fl["u"]) - off) > 1e-6:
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
	w.BendType = "Material Inside" if fl.get("inside") else "Material Outside"
	if fl.get("inside") and fl.get("relief", (0, 0))[0] > 1e-6:
		w.reliefType = "Rectangle"
		w.reliefw, w.reliefd = fl["relief"]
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


def _extend_flanges(doc, walls, recipe, target, zones=None):
	"""Inventor flanges may extend past their bend (f0..f1 vs a0..a1): set extend1/extend2,
	picking the end assignment that matches the target shape best."""
	for w, fl in walls:
		ce = fl.get("corner_end", ())
		# no overhang at a corner-rule end: the wall ends with its bend there
		e_lo = 0.0 if "lo" in ce else max(0.0, fl.get("t0", fl["a0"]) - fl["f0"])
		e_hi = 0.0 if "hi" in ce else max(0.0, fl["f1"] - fl.get("t1", fl["a1"]))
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
				ex, mi = _diff(sh, target, zones)
				err = ex.Volume + mi.Volume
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
	# corner rule: a flange that has to stop at another flange's bend is built after it
	order = [fl for fl in recipe["flanges"] if not fl.get("after")] + \
	        [fl for fl in recipe["flanges"] if fl.get("after")]
	for k, fl in enumerate(order):
		fl["T"] = T
		t0, t1 = fl.get("t0", fl["a0"]), fl.get("t1", fl["a1"])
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
			err = (t0 - e0[0], t1 - e0[1])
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
		if e0 is None or abs(t0 - e0[0]) > 1e-4 or abs(t1 - e0[1]) > 1e-4:
			_log(u"    sheet metal: flange %d bend %s, wanted %.3f..%.3f" % (k + 1, e0, t0, t1))
	if target is not None and walls:
		_extend_flanges(doc, walls, recipe, target, _corner_zones(recipe))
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
		final, created = build(doc, recipe, _label(obj), group, target=shape)
	except Exception as e:
		_log(u"    sheet metal build failed: %s" % e)
		final = None
	ok = False
	zones = None
	note = None
	try:
		zones = _corner_zones(recipe)
	except Exception as e:
		_log(u"    sheet metal corner zones failed: %s" % e)
		final = None

	def matches(res, target):
		"""Exact outside the corner zones; inside them the corner rule may differ (bounded)."""
		if not (res.isValid() and len(res.Solids) == 1):
			return False
		ex, mi = _diff(res, target, zones)
		if ex.Volume >= VOL_TOL or mi.Volume >= VOL_TOL:
			return False
		if zones is None:
			return abs(res.Volume - target.Volume) < max(VOL_TOL, 1e-3 * target.Volume)
		return abs(res.Volume - target.Volume) <= MAX_CORRECTION * target.Volume

	# the native SheetMetal result itself must be ONE solid: a correction may never be what removes
	# a loose piece (3942_P_0015, bug log #44)
	if final is not None and not final.Shape.isNull() and final.Shape.isValid() \
	   and len(final.Shape.Solids) == 1:
		res = final.Shape
		try:
			extra, missing = _diff(res, shape, zones)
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
				ok = matches(final.Shape, shape)
				if ok:
					_log(u"    '%s': rebuilt as SheetMetal (t=%.3g, R=%.3g, %d flange(s)); correction %.1f mm3"
					     % (_label(obj), recipe["T"], recipe["R"], len(recipe["flanges"]), corr))
					if zones is not None:
						res = final.Shape
						dev = res.cut(shape).common(zones).Volume + shape.cut(res).common(zones).Volume
						note = (u"%d corner(s) built with native bends: the longer flange starts at the "
						        u"corner, the other stops at its bend. Differs from Inventor's corner by "
						        u"%.1f mm3." % (len(recipe["corners"]), dev))
						_log(u"    corner rule: " + note)
		except Exception as e:
			_log(u"    sheet metal verification failed: %s" % e)
			ok = False
	elif final is not None and not final.Shape.isNull():
		_log(u"    sheet metal: native result has %d solids, keeping the imported solid" % len(final.Shape.Solids))
	if ok and holes:
		try:
			final, more = importerHoles.cut(doc, final, holes)
			created += more
			ok = matches(final.Shape, original)
			if ok:
				_log(u"    + %d hole(s)" % len(holes))
		except Exception as e:
			_log(u"    sheet metal holes failed: %s" % e)
			ok = False
	if ok and note:
		try:
			final.addProperty("App::PropertyString", "CornerRule", "Inventor", "Corner rule note")
			final.CornerRule = note
		except Exception:
			pass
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
