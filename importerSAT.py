# -*- coding: utf-8 -*-

'''
importerSAT.py:
Collection of classes necessary to read and analyse Autodesk (R) Invetor (R) files.
'''

import os, FreeCAD, Part, io   # no GUI modules: also used by the console helper (importerSafeRead)
from importerSolid import makeSolids, addShape
import Acis
from importerUtils   import logInfo, logWarning, logAlways, chooseImportStrategyAcis, STRATEGY_SAT, STRATEGY_NATIVE, STRATEGY_STEP, setDumpFolder, getDumpFolder
from Acis2Step       import export
from Acis            import TAG_ENTITY_REF, getReader, setReader, AcisReader, createEntity, init

__author__     = 'Jens M. Plonka'
__copyright__  = 'Copyright 2018, Germany'
__url__        = "https://www.github.com/jmplonka/InventorLoader"

def _getSatFileName(name):
	return  os.path.join(getDumpFolder(), name)

def resolveEntityReferences(entities, lst, history):
#	progress = FreeCAD.Base.ProgressIndicator()
#	progress.start("Resolving references...", len(lst))
	map = entities
	for entity in lst:
#		progress.next()
		if (entity.name == "Begin-of-ACIS-History-Data"):
			map = history.delta_states # History shell never be None at this point!
		elif (entity.name == "End-of-ACIS-History-Section"):
			map = entities
		for chunk in entity.chunks:
			if (chunk.tag == TAG_ENTITY_REF):
				ref = chunk.val
				try:
					ref.entity = map[ref.index]
				except:
					ref.entity = None
#	progress.stop()
	return

_currentColor = (0xBE/255.0, 0xBE/255.0, 0xBE/255.0)
def setCurrentColor(entity):
	if (entity is not None):
		color = entity.getColor()
		if (color is not None):
			global _currentColor
			_currentColor = color

def createBody(root, name, shape, transform):
	if (shape is not None):
		shape, report = makeSolids(shape)
		placement = transform.getPlacement() if (transform is not None) else None
		addShape(FreeCAD.ActiveDocument, root, name, shape, placement)
		return report
	return None

def buildFaces(shells, root, name, transform):
	faces = []
	failures_before = Acis.FACE_FAILURES[0]

	for shell in shells:
		for face in shell.getFaces():
			try:
				surface = face.build()
			except Exception as e:
				logWarning(u"    face %s not built: %s" % (getattr(face, 'index', '?'), e))
				surface = None
			if (surface):
				faces.extend(surface.Faces if hasattr(surface, 'Faces') else [surface])
		for wire in shell.getWires():
			buildWire(root, wire, transform)

	if (Acis.FACE_FAILURES[0] > failures_before):
		_failedLumps.append(name)   # untrimmed faces: don't show anything, use STEP instead
		return
	if (len(faces) > 0):
		report = createBody(root, name, Part.Compound(faces), transform)
		if report is not None and (report["open_shells"] or report["invalid"]):
			_failedLumps.append(name)
	return

def buildWires(coedges, root, name, transform):
	edges = []

	for index in coedges:
		coedge = coedges[index]
		edge = coedge.build()
		if (edge is not None):
			edges.append(edge)

	if (len(edges) > 0):
		logInfo(u"        ... %d edges!", len(edges))
		createBody(root, name, edges[0].fuse(edges[1:]) if (len(edges) > 1) else edges[0], transform)
	return

def buildLump(root, lump, transform):
	name = "Lump-%d" %(lump.index)
	logInfo(u"    building lump '%s'...", name)

	setCurrentColor(lump)

	buildFaces(lump.getShells(), root, name, transform)

	return True

def buildWire(root, wire, transform):
	name = "Wire-%d" %(wire.index)
	logInfo(u"    building wire '%s'...", name)

	buildWires(wire.getCoEdges(), root, name, transform)

	return True

def buildBody(root, node):
	if (node.index >= 0 ):
		transform = node.getTransform()
		setCurrentColor(node)

		for lump in node.getLumps():
			buildLump(root, lump, transform)
		for wire in node.getWires():
			buildWire(root, wire, transform)
	return

def buildBodyShape(body):
	"""SAT route for one ACIS body without a document (used by the console helper process, see
	importerSafeRead.build_sat_all): the faces of all lumps, placed by the body's transform.
	Returns (shape or None, number of faces that could not be trimmed)."""
	failures_before = Acis.FACE_FAILURES[0]
	faces = []
	for lump in body.getLumps():
		for shell in lump.getShells():
			for face in shell.getFaces():
				try:
					surface = face.build()
				except Exception as e:
					logWarning(u"    face %s not built: %s" % (getattr(face, 'index', '?'), e))
					surface = None
				if (surface):
					faces.extend(surface.Faces if hasattr(surface, 'Faces') else [surface])
	failed = Acis.FACE_FAILURES[0] - failures_before
	if (not faces):
		return None, failed
	shape = Part.Compound(faces)
	transform = body.getTransform()
	if (transform is not None):
		shape.Placement = transform.getPlacement()
	return shape, failed

def resolveNodes(acis):
	init()
	bodies = []
	setReader(acis)

	if (getDumpFolder()[-3:].lower() != 'sat'):
		name = _getSatFileName(acis.name)
		dumpSat(name, acis)
	for record in acis.getRecords():
		if (record is None):   # gap in the record indices (SAT text file read back)
			continue
		if (record.name in ['Begin-of-ACIS-History-Data', 'End-of-ACIS-History-Section', 'End-of-ACIS-data']):
			break
		entity = createEntity(record)
		if (record.name == 'body'):
			bodies.append(entity)

	return bodies

_failedLumps = []

def importModel(root):
	"""SAT strategy: build faces directly. If a lump cannot be closed into a valid solid, the
	STEP conversion (written *before* building, since building modifies the ACIS entities) is used
	instead, so no broken geometry is shown."""
	global _failedLumps
	_failedLumps = []
	acis = getReader()
	bodies = resolveNodes(acis)
	stepfiles = _exportPerBody(acis, bodies)
	doc = FreeCAD.ActiveDocument
	before = set(o.Name for o in doc.Objects)
	for body in bodies:
		buildBody(root, body)
	if _failedLumps:
		logWarning(u"    %d lump(s) not closed via SAT (%s) - using STEP conversion" % (len(_failedLumps), ", ".join(_failedLumps[:5])))
		for n in [o.Name for o in doc.Objects if o.Name not in before and o.TypeId == "Part::Feature"]:
			doc.removeObject(n)
		_addStep(root, doc, acis.name, stepfiles)
	return

def _isClosedSolid(shape):
	"""True if every face of `shape` belongs to a solid and the shape is valid."""
	if shape is None or shape.isNull() or not shape.Solids:
		return False
	if sum(len(so.Faces) for so in shape.Solids) != len(shape.Faces):
		return False
	return shape.isValid()

def _describe(shape):
	if shape is None:
		return u"crash or time-out"
	nso = len(shape.Solids)
	owned = set(f.hashCode() for so in shape.Solids for f in so.Faces)
	loose = len([f for f in shape.Faces if f.hashCode() not in owned])
	return u"%d solid(s), %d face(s) not closed%s" % (nso, loose, u"" if shape.isValid() else u", invalid")

def _satSecondChance(shapes, stepfiles, bodysets, satfile, nbodies, partial=None):
	"""Bodies whose STEP result is not a closed valid solid (open shells, invalid, crash or
	time-out) are built again via the SAT route in the helper process. The SAT result replaces
	the STEP result only if it is a closed valid solid. If STEP gave nothing and SAT only part of
	the body, that part goes into `partial` (shown hidden, never as the part itself)."""
	import importerSafeRead
	# bodies without faces (wire / sketch bodies) are no candidates; a crash or time-out (None) is one
	bad = [f for f in stepfiles if not _isClosedSolid(shapes.get(f))
	       and (shapes.get(f) is None or (not shapes[f].isNull() and shapes[f].Faces))]
	for f in stepfiles:
		if f not in bad:
			logInfo(u"    body %s: STEP route (closed solid)" % os.path.basename(f))
	if not bad:
		return shapes
	if callable(satfile):
		satfile = satfile()
	if not satfile or not os.path.isfile(satfile):
		logWarning(u"    SAT second chance not possible (no SAT file) for %s" % ", ".join(os.path.basename(f) for f in bad))
		return shapes
	logInfo(u"    %d body(ies) not closed via STEP - trying the SAT route" % len(bad))
	sat = importerSafeRead.build_sat_all(satfile, dict((f, bodysets[stepfiles.index(f)]) for f in bad), nbodies)
	for f in bad:
		b, step, res = os.path.basename(f), shapes.get(f), sat.get(f)
		shape, report = res if res is not None else (None, {})
		ok = _isClosedSolid(shape)
		if not ok and step is None and partial is not None and shape is not None and not shape.isNull() and shape.Faces:
			partial[f] = shape
			logWarning(u"    body %s: STEP route failed, SAT route only partly (%s) - kept hidden as '(partial SAT)'"
			           % (b, _describe(shape)))
		elif ok:
			shapes[f] = shape
			logWarning(u"    body %s: SAT route used (STEP: %s; SAT: %s%s)" % (b, _describe(step), _describe(shape),
			           u", %d untrimmed face(s)" % report.get('face_failures', 0) if report.get('face_failures') else u""))
		elif step is None:
			logWarning(u"    body %s: STEP and SAT route failed (SAT: %s)" % (b, _describe(shape)))
		else:
			logWarning(u"    body %s: STEP route kept (STEP: %s; SAT: %s)" % (b, _describe(step), _describe(shape)))
	return shapes

def _addStep(group, doc, name, stepfiles, bodysets=None, satfile=None, nbodies=0):
	"""Read the STEP file(s) crash-safe (helper process), close into solids, add to doc.
	With `bodysets` (ACIS body indices per STEP file) and `satfile` (ACIS data file, or a function
	that writes it), bodies that do not become closed solids get a second chance via the SAT route."""
	import importerSafeRead
	if isinstance(stepfiles, str):
		stepfiles = [stepfiles]
	shapes = importerSafeRead.read_all(stepfiles)
	partial = {}
	if bodysets is not None:
		try:
			shapes = _satSecondChance(shapes, stepfiles, bodysets, satfile, nbodies, partial)
		except Exception as e:
			logWarning(u"    SAT second chance failed: %s" % e)
	if partial:
		# incomplete bodies: available for inspection, but hidden so they cannot pass for the part
		plabel = (group.Label if group is not None else doc.Label).lstrip('_')
		pl = list(partial.values())
		r = addShape(doc, group, name + "_partial", pl[0] if len(pl) == 1 else Part.Compound(pl),
		             label=plabel + " (partial SAT)")
		if r.ViewObject is not None:
			r.ViewObject.Visibility = False
	parts = [sh for sh in (shapes.get(f) for f in stepfiles) if sh is not None and not sh.isNull()]
	skipped = len([f for f in stepfiles if shapes.get(f) is None])
	if not parts:
		logWarning(u"    no geometry could be converted for %s" % name)
		return
	shape = parts[0] if len(parts) == 1 else Part.Compound(parts)
	shape, report = makeSolids(shape, repair=False)   # repair already done in the helper process
	logInfo(u"    STEP: %(solids)d solid(s), %(open_shells)d open shell(s), %(fixed)d fixed" % report)
	if skipped:
		logWarning(u"    %d of %d bodies skipped (see warnings above)" % (skipped, len(stepfiles)))
	label = (group.Label if group is not None else doc.Label).lstrip('_')   # part (file) name
	solids = shape.Solids if shape.Solids else []
	if solids and not report["open_shells"] and len(solids) > 1:
		for k, so in enumerate(solids):
			o = addShape(doc, group, "%s_%d" % (name, k + 1), so, label="%s_%d" % (label, k + 1))
	elif solids and report["open_shells"]:
		# partly closed: show the valid solids, keep the open surfaces hidden and say so
		good = Part.Compound(solids) if len(solids) > 1 else solids[0]
		o = addShape(doc, group, name, good, label=label)
		o.Label = label
		rest = Part.Compound([sh for sh in shape.Shells if not any(sh.isSame(x) for so in solids for x in so.Shells)])
		r = addShape(doc, group, name + "_open", rest, label=label + " (open surfaces)")
		if r.ViewObject is not None:
			r.ViewObject.Visibility = False
		logWarning(u"    %s: %d open surface group(s) could not be closed into a solid - kept hidden as '%s (open surfaces)'"
		           % (label, report["open_shells"], label))
	else:
		o = addShape(doc, group, name, shape, label=label)
		o.Label = label

def _exportPerBody(acis, bodies):
	"""One STEP file per ACIS body, so a single bad body cannot spoil the rest."""
	if len(bodies) <= 1:
		return [export(acis.name, acis.header, bodies)]
	# '.sat' is stripped again by export(); without it a dot in the name (F3D: 'BREP.<uid>') would
	# swallow the suffix and all bodies would be written to the same STEP file (#79)
	return [export("%s_%d.sat" % (acis.name, k + 1), acis.header, [b]) for k, b in enumerate(bodies)]

def convertModel(group, docName):
	"""STEP strategy: ACIS -> STEP -> OCC reader (no GUI importer), then sew/close into solids."""
	acis = getReader()
	bodies = resolveNodes(acis)
	stepfiles = _exportPerBody(acis, bodies)
	bodysets = [list(range(len(bodies)))] if len(bodies) <= 1 else [[k] for k in range(len(bodies))]
	_addStep(group, FreeCAD.getDocument(docName), acis.name, stepfiles, bodysets, lambda: _satSource(acis), len(bodies))

def _satSource(acis):
	"""The ACIS data as a file for the helper process: the original binary stream (exact; the SAT
	text dump loses precision and does not read back completely), else the imported file itself."""
	data = getattr(acis, '_data', None)
	if isinstance(data, (bytes, bytearray)) and getDumpFolder():
		try:
			sab = os.path.join(getDumpFolder(), "%s_route.sab" % acis.name)
			with open(sab, 'wb') as f:
				f.write(data)
			return sab
		except Exception as e:
			logWarning(u"    can't write the ACIS data for the SAT route: %s" % e)
	src = globals().get('_fileName')
	if src and os.path.splitext(src)[1].lower() in ('.sat', '.sab') and os.path.isfile(src):
		return src
	return None

def readText(fileName):
	global _fileName
	_fileName = fileName

	result = False
	setDumpFolder(fileName)
	with open(fileName, 'r') as file:
		reader = AcisReader(file)
		reader.name, trash = os.path.splitext(os.path.basename(fileName))
		result = reader.readText()
	return result

def readBinary(fileName):
	global _fileName
	_fileName = fileName

	result = False
	setDumpFolder(fileName)
	with open(fileName, 'rb') as file:
		reader = AcisReader(file)
		reader.name, trash = os.path.splitext(os.path.basename(fileName))
		result = reader.readBinary()
	return result

def create3dModel(group, doc):
	strategy = chooseImportStrategyAcis()
	if (strategy in (STRATEGY_SAT, STRATEGY_NATIVE)):
		importModel(group)
	elif (strategy == STRATEGY_STEP):
		convertModel(group, doc.Name)
	setReader(None)
	return

def dumpSat(name, acis, use_dump_folder = True):
	header     = acis.header
	history    = acis.history
	dumpFolder = getDumpFolder()
	historyIdx = None

	if (history):
		historyIdx = history.index

	if (dumpFolder):
		if (use_dump_folder):
			satFile = os.path.join(dumpFolder, "%s.sat" %(name))
		else:
			satFile = name
		with io.open(satFile, 'wt', encoding='utf-8') as sat:
			sat.write(header.__str__())
			for record in acis.getRecords():
				if (record.index == historyIdx):
					sat.write(u"%r\n"%(history.getRecord()))
					for ds in history.delta_states:
						sat.write(u"%s\n"%(ds.getRecord()))
					sat.write(u"End-of-ACIS-History-Section\n")
				sat.write(u"%s\n"%(record))
			sat.write(u"End-of-ACIS-data\n")
	return
