# -*- coding: utf-8 -*-
'''
importerThreads.py
Inventor thread definitions (FxAttrTappedHole) -> FreeCAD PartDesign::Hole thread settings.
Inventor models tapped holes at the thread's minor diameter and shows the thread cosmetically;
the FreeCAD Hole gets the same thread (cosmetic) and the same core diameter.
'''
import re

THREADS = []   # threads of the file currently being imported
HOLES = []     # diameters (mm) of Inventor Hole features of the current file


def _num(s):
	try:
		return float(str(s).replace(',', '.'))
	except Exception:
		return None


def collect(model):
	"""Read all tapped-hole definitions of the parsed part."""
	out = []
	try:
		seg = model.RSeMetaData.get('PmDCSegment')
	except Exception:
		seg = None
	for node in (getattr(seg, 'elementNodes', {}) or {}).values() if seg is not None else []:
		if getattr(node, 'typeName', '') != 'FxAttrTappedHole':
			continue
		g = lambda k: node.get(k)
		t = {'designation': (g('txt0') or '').strip(), 'standard': (g('standard') or '').strip(),
		     'major': _num(g('txt7')), 'minor': _num(g('txtB')), 'tapdrill': _num(g('txtC')),
		     'tpi': _num(g('txtD'))}
		if t['designation'] and t['minor']:
			out.append(t)
	return out


def collect_holes(model):
	"""Diameters of Inventor Hole features (first Parameter of the feature = hole diameter)."""
	out = []
	try:
		seg = model.RSeMetaData.get('PmDCSegment')
	except Exception:
		seg = None
	for node in (getattr(seg, 'elementNodes', {}) or {}).values() if seg is not None else []:
		if getattr(node, 'typeName', '') != 'Feature':
			continue
		props = str(node.get('properties') or '')
		if "HoleType=" not in props:
			continue
		m = re.search(r"Parameter '[^']*'=([0-9.]+)mm", props)
		if m:
			out.append(float(m.group(1)))
	return out


def match_hole(diameter, tol=0.01):
	return any(abs(d - diameter) < tol for d in HOLES)


def match(diameter, threads=None, tol=0.01):
	"""Thread whose minor (core) diameter equals `diameter`."""
	for t in (THREADS if threads is None else threads):
		if t.get('minor') and abs(t['minor'] - diameter) < tol:
			return t
	return None


def freecad_thread(t, hole):
	"""Return (ThreadType, ThreadSize) valid for PartDesign::Hole `hole`, or None."""
	std = t['standard'].lower()
	des = t['designation']
	cands = []
	if ('bsp' in std) or ('pipe' in std and des.upper().startswith('G')):
		m = re.match(r'\s*G\s*([0-9 /]+?)\s*(-\s*\d+)?\s*$', des, re.I)
		if m:
			cands.append(('BSP', m.group(1).strip()))
	if 'npt' in std or des.upper().endswith('NPT'):
		m = re.match(r'\s*([0-9 /]+?)\s*-\s*\d+\s*NPT', des, re.I)
		if m:
			cands.append(('NPT', m.group(1).strip()))
	if 'metric' in std or des.upper().startswith('M'):
		m = re.match(r'\s*M\s*([0-9.]+)\s*(x\s*([0-9.]+))?', des, re.I)
		if m:
			size = 'M' + m.group(1)
			cands.append(('ISOMetricProfile', size))
			if m.group(3):
				cands.append(('ISOMetricFineProfile', '%sx%s' % (size, m.group(3))))
	m = re.match(r'\s*([#0-9 /]+?)\s*-\s*\d+\s*(UNC|UNF|UNEF)', des, re.I)
	if m:
		cands.append((m.group(2).upper(), m.group(1).strip()))
	types = hole.getEnumerationsOfProperty('ThreadType')
	for ttype, size in cands:
		if ttype not in types:
			continue
		hole.ThreadType = ttype
		sizes = hole.getEnumerationsOfProperty('ThreadSize')
		for s in (size, size.replace('.0', ''), size.replace(' ', '')):
			if s in sizes:
				return ttype, s
	return None


def make_hole(body, sketch, t, core_diameter, label=None):
	"""PartDesign::Hole with Inventor thread `t` (cosmetic), through all, exact core diameter."""
	h = body.newObject('PartDesign::Hole', 'Hole')
	h.Profile = sketch
	ft = freecad_thread(t, h) if t else None
	if ft:
		h.ThreadType, h.ThreadSize = ft
		h.Threaded = True
		h.ModelThread = False
		h.ThreadDepthType = 'Hole Depth'
	h.DepthType = 'ThroughAll'
	std = h.Diameter.Value            # FreeCAD's core (tap drill) for this thread
	h.Diameter = core_diameter        # Inventor's modelled core: used to verify the rebuild exactly
	h.addProperty('App::PropertyString', 'InventorThread', 'Inventor', 'Thread as defined in Inventor')
	h.InventorThread = '%s (%s)' % (t['designation'], t['standard'])
	h.addProperty('App::PropertyLength', 'InventorCoreDiameter', 'Inventor', 'Core diameter modelled in Inventor')
	h.InventorCoreDiameter = core_diameter
	if label:
		h.Label = label
	return h, ft, (std if ft else None)


def make_plain_hole(body, sketch, diameter, label=None):
	"""Inventor drilled hole without thread -> PartDesign::Hole, through all, exact diameter."""
	h = body.newObject('PartDesign::Hole', 'Hole')
	h.Profile = sketch
	h.Threaded = False
	h.DepthType = 'ThroughAll'
	h.Diameter = diameter
	if label:
		h.Label = label
	return h


def to_freecad_core(doc, holes):
	"""After verification: threaded holes take FreeCAD's standard core diameter (FreeCAD
	recomputes it from its thread table on every reload anyway)."""
	for h, std in holes:
		if std and abs(h.Diameter.Value - std) > 1e-9:
			h.Diameter = std
	if holes:
		doc.recompute()
