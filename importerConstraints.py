# -*- coding: utf-8 -*-
'''
importerConstraints.py
Basic geometric constraints for sketches created by the recognizers (#43): coincident end points,
horizontal / vertical lines, radius / diameter. Kept only if the solver leaves the geometry exactly
where it is (no movement, no conflicts) - otherwise the sketch stays unconstrained.
'''
import Part, Sketcher

TOL = 1e-6


def _ends(g):
	try:
		return [(1, g.StartPoint), (2, g.EndPoint)]
	except Exception:
		return []


def _snapshot(sk):
	pts = []
	for g in sk.Geometry:
		for _k, p in _ends(g):
			pts.append(p)
		if hasattr(g, 'Center'):
			pts.append(g.Center)
	return pts


def add_basic(sk):
	"""Add constraints to sketch `sk`; returns the number kept."""
	before = _snapshot(sk)
	geo = list(sk.Geometry)
	cons = []
	ends = [(i, k, p) for i, g in enumerate(geo) for k, p in _ends(g)]
	used = set()
	have = set()
	for c in sk.Constraints:   # don't duplicate existing constraints (would be redundant)
		if c.Type == 'Coincident':
			have.add(frozenset([(c.First, c.FirstPos), (c.Second, c.SecondPos)]))
		elif c.Type in ('Horizontal', 'Vertical', 'Radius', 'Diameter'):
			have.add((c.Type, c.First))
	for a in range(len(ends)):
		for b in range(a + 1, len(ends)):
			i, k, p = ends[a]
			j, l, q = ends[b]
			if i != j and (i, k) not in used and (j, l) not in used and p.sub(q).Length < TOL:
				used.add((j, l))
				if frozenset([(i, k), (j, l)]) in have:
					continue
				cons.append(Sketcher.Constraint('Coincident', i, k, j, l))
	for i, g in enumerate(geo):
		if isinstance(g, Part.LineSegment):
			d = g.EndPoint.sub(g.StartPoint)
			if abs(d.y) < TOL and abs(d.x) > TOL:
				if ('Horizontal', i) not in have: cons.append(Sketcher.Constraint('Horizontal', i))
			elif abs(d.x) < TOL and abs(d.y) > TOL:
				if ('Vertical', i) not in have: cons.append(Sketcher.Constraint('Vertical', i))
		elif isinstance(g, Part.Circle):
			cons.append(Sketcher.Constraint('Diameter', i, 2 * g.Radius))
		elif isinstance(g, Part.ArcOfCircle):
			cons.append(Sketcher.Constraint('Radius', i, g.Radius))
	if not cons:
		return 0
	n0 = sk.ConstraintCount
	try:
		sk.addConstraint(cons)
		ok = sk.solve() == 0
		after = _snapshot(sk)
		ok = ok and len(after) == len(before) and all(a.sub(b).Length < 1e-6 for a, b in zip(before, after))
		try:
			ok = ok and not sk.ConflictingConstraints and not sk.RedundantConstraints
		except Exception:
			pass
	except Exception:
		ok = False
	if not ok:
		while sk.ConstraintCount > n0:
			sk.delConstraint(sk.ConstraintCount - 1)
		_restore(sk, geo, before)
		return 0
	return sk.ConstraintCount - n0


def _restore(sk, geo, before):
	"""Put the geometry back where it was before solving: removing the rejected constraints does
	not undo what the solver already moved."""
	try:
		sk.Geometry = geo
	except Exception:
		pass
	after = _snapshot(sk)
	if len(after) == len(before) and all(a.sub(b).Length < 1e-9 for a, b in zip(before, after)):
		return
	# fallback: rebuild the sketch from the saved geometry and its own (pre-existing) constraints
	own = list(sk.Constraints)
	sk.deleteAllGeometry()
	sk.addGeometry(geo)
	if own:
		sk.addConstraint(own)
