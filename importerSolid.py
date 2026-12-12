# -*- coding: utf-8 -*-
'''
importerSolid.py
Turn imported B-rep data (faces / shells / STEP compounds) into valid FreeCAD solids, and keep
invalid geometry away from the 3D view (OCC's mesher can segfault on broken faces).
'''
import FreeCAD, Part
try:
	from importerUtils import logInfo, logWarning
except Exception:   # console helper process (no GUI modules)
	def logInfo(msg, *a): FreeCAD.Console.PrintLog((msg % a if a else msg) + "\n")
	def logWarning(msg, *a): FreeCAD.Console.PrintWarning((msg % a if a else msg) + "\n")

SEW_TOLERANCE = 1e-3  # mm (Inventor/ACIS data is exact to ~1e-6; 1 um closes rounding gaps)


def _orient(solid):
	if solid.Volume < 0:
		solid.reverse()
	return solid


def makeSolids(shape, tol=SEW_TOLERANCE, repair=True):
	try:
		return _makeSolids(shape, tol, repair)
	except BaseException as e:   # never lose the geometry because closing failed
		logWarning(u"    closing into solids failed: %s" % e)
		return shape, {"solids": len(shape.Solids), "open_shells": len(shape.Shells), "fixed": 0, "invalid": 0 if shape.isValid() else 1}


def _makeSolids(shape, tol, repair):
	"""Return (shape, report). Solids already in `shape` are kept (fixed if needed); free faces and
	shells are sewn, closed shells become solids. Anything that cannot be closed stays a shell and is
	reported. The result is a single solid, a compound of solids, or (fallback) the sewn shells."""
	report = {"solids": 0, "open_shells": 0, "fixed": 0, "invalid": 0}
	if shape is None or shape.isNull():
		return shape, report
	solids = []
	for so in shape.Solids:
		if not so.isValid():
			if repair:
				so = so.copy(); so.fix(tol, tol, tol); report["fixed"] += 1
		solids.append(_orient(so))
	# faces that do not belong to a solid
	loose = []
	if solids:
		owned = set()
		for so in solids:
			for f in so.Faces:
				owned.add(f.hashCode())
		loose = [f for f in shape.Faces if f.hashCode() not in owned]
	else:
		loose = list(shape.Faces)
	open_shells = []
	if loose:
		sewn = Part.Shape(Part.Compound(loose)).copy()
		try:
			sewn.sewShape(tol)
		except Exception as e:
			logWarning(u"    sewing failed: %s" % e)
		shells = sewn.Shells or [Part.Shell(sewn.Faces)]
		for sh in shells:
			if sh.isClosed():
				try:
					so = _orient(Part.Solid(sh))
					if not so.isValid() and repair:
						so.fix(tol, tol, tol); report["fixed"] += 1
					if so.isValid():
						solids.append(so)
						continue
				except Exception as e:
					logWarning(u"    shell -> solid failed: %s" % e)
			open_shells.append(sh)
	report["solids"] = len(solids)
	report["open_shells"] = len(open_shells)
	parts = solids + open_shells
	if not parts:
		return shape, report
	result = parts[0] if len(parts) == 1 else Part.Compound(parts)
	if not result.isValid():
		report["invalid"] = 1
	return result, report


def addShape(doc, root, name, shape, placement=None, label=None):
	"""Create a Part::Feature for `shape`. Invalid shapes are added hidden (so the GUI never
	tessellates them) and logged, instead of crashing FreeCAD."""
	obj = doc.addObject("Part::Feature", name)
	if label:
		obj.Label = label
		if obj.Label != label:
			# FreeCAD made the label unique by counting up its trailing digits (the part's
			# group carries the same name): remember the real part name for messages/labels
			INTENDED[obj.Name] = label
	if root is not None:
		root.addObject(obj)
	valid = shape.isValid()
	if not valid and obj.ViewObject is not None:
		obj.ViewObject.Visibility = False   # set before Shape: no tessellation of bad faces
	obj.Shape = shape
	if placement is not None:
		obj.Placement = placement
	if not valid:
		logWarning(u"    '%s' has invalid geometry - hidden; check with Part > Check geometry" % name)
		return obj
	return _recognize(doc, root, obj)


LABELS = {}   # object name -> part label (re-applied after GUI updates, see importerIL._open)
INTENDED = {} # object name -> label it was given, when FreeCAD changed it to make it unique


def label_of(obj):
	"""The part name `obj` was created with (obj.Label may carry FreeCAD's uniqueness counter)."""
	return INTENDED.get(obj.Name, obj.Label)


def relabel(doc):
	for name, label in list(LABELS.items()):
		o = doc.getObject(name)
		if o is not None and o.Label != label:
			o.Label = label
	LABELS.clear()
	INTENDED.clear()


def _recognize(doc, root, obj):
	"""Replace the imported solid by native PartDesign features when they reproduce it exactly
	(preference Mod/InventorLoader/recognizeFeatures, default on)."""
	prm = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/InventorLoader")
	if not prm.GetBool("recognizeFeatures", True):
		return obj
	body = None
	# booleans in the recognizers (e.g. filling holes) can raise tolerances of the input shape in
	# place (shared TShapes); keep an independent copy to restore the imported geometry (#83)
	saved = obj.Shape.copy()
	# order: contour flange (as Inventor models it) -> base + flanges -> prismatic PartDesign
	for modname in ('importerContourFlange', 'importerSheetMetal', 'importerRecognize'):
		if body is not None:
			break
		try:
			mod = __import__(modname)
			body = mod.rebuild(doc, obj, root)
		except Exception as e:
			logWarning(u"    %s failed for '%s': %s" % (modname, label_of(obj), e))
			body = None
	if body is None:
		obj.Shape = saved
		return obj
	label = label_of(obj)
	INTENDED.pop(obj.Name, None)
	doc.removeObject(obj.Name)
	body.Label = label
	LABELS[body.Name] = label
	return body
