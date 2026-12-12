# -*- coding: utf-8 -*-
'''
importerAssembly.py
Build FreeCAD assemblies from Inventor .iam files.

The .iam parser already decodes everything needed; this module only uses it:
- occurrences   : AmDcSegment nodes 90874D61 (label 'PART:n'), linked to their position slot
                  via nodes 90874D60 (lst1 -> occurrence, u32_1 -> slot number)
- positions     : AmDcSegment nodes 216B3A55 (lst0[0] = slot number, transformation in cm)
- referenced files: UTF-16 paths in the UFRxDoc stream
Each referenced part is imported once (any strategy) into a hidden 'Components' group; every
occurrence becomes an App::Link at the Inventor position inside an Assembly (grounded joints).
'''
import os, re, struct, uuid, collections
import FreeCAD
from importerUtils import logInfo, logWarning, logAlways

TF_OCCURRENCE = '90874D61'
TF_SLOT = '90874D60'
TF_POSITION = '216B3A55'


def _nodes(seg):
	return list(getattr(seg, 'elementNodes', {}).values()) if seg is not None else []


def _get(node, name):
	try:
		return node.get(name)
	except Exception:
		return None


def _matrix(tf):
	"""Inventor Transformation3D (cm) -> FreeCAD Matrix (mm)."""
	m = tf.m
	return FreeCAD.Matrix(m[0][0], m[0][1], m[0][2], tf.getX(),
	                      m[1][0], m[1][1], m[1][2], tf.getY(),
	                      m[2][0], m[2][1], m[2][2], tf.getZ(),
	                      0, 0, 0, 1)


def referencedFiles(ufrx_raw):
	"""Paths of referenced documents (.ipt/.iam) stored in the UFRxDoc stream."""
	paths = []
	if not ufrx_raw:
		return paths
	for m in re.findall(rb'(?:[\x20-\x7e]\x00){5,}', ufrx_raw):
		s = m.decode('utf-16le').strip().rstrip("'")
		if re.search(r'\.(ipt|iam)$', s, re.I) and s not in paths:
			paths.append(s)
	return paths


def collect(model, ufrx_raw):
	"""Return {'occurrences': [(label, base_name, Matrix)], 'files': [...]} from a parsed .iam."""
	seg = None
	try:
		seg = model.RSeMetaData.get('AmDcSegment')
	except Exception:
		pass
	if seg is None:
		return None
	slot_of = {}
	for n in _nodes(seg):
		if n.typeName == TF_SLOT:
			occ = _get(n, 'lst1')
			slot = _get(n, 'u32_1')
			if occ and slot is not None:
				slot_of[slot] = occ[0]
	pos_of = {}
	for n in _nodes(seg):
		if n.typeName == TF_POSITION:
			k = _get(n, 'lst0')
			tf = _get(n, 'transformation')
			if k and tf is not None:
				pos_of[k[0]] = tf
	occurrences = []
	table = None
	try:
		table = occurrenceTable(ufrx_raw)
	except Exception as e:
		logWarning(u"    reading the occurrence table failed (%s) - components are found by name" % e)
	if table is not None:
		# by reference: occurrence -> referenced file (UFRxDoc), occurrence id = position slot
		files, occs = table
		for occ_id, file_id, order, inst in sorted(occs, key=lambda e: e[2]):
			path = files[file_id]['path']
			fname = re.split(r'[\\/]', path)[-1]   # exact file: 'X.ipt' and 'x.iam' may both exist
			node = slot_of.get(occ_id)
			label = (node.name if node is not None and node.name else None) or u"%s:%d" % (os.path.splitext(fname)[0], inst)
			tf = pos_of.get(occ_id)
			mat = _matrix(tf) if tf is not None else FreeCAD.Matrix()
			occurrences.append((label, fname, mat))
		logInfo(u"    %d occurrence(s) of %d file(s) mapped by reference" % (len(occurrences), len(files)))
	else:
		for slot in sorted(slot_of):
			occ = slot_of[slot]
			label = occ.name or ('Occurrence%d' % slot)
			base = label.rsplit(':', 1)[0]
			tf = pos_of.get(slot)
			mat = _matrix(tf) if tf is not None else FreeCAD.Matrix()
			occurrences.append((label, base, mat))
	if not occurrences:
		return None
	return {'occurrences': occurrences, 'files': referencedFiles(ufrx_raw)}


def _text16(b, i):
	n = struct.unpack_from('<I', b, i)[0]
	if n > 2000:
		raise ValueError('text length')
	return b[i + 4:i + 4 + 2 * n].decode('utf-16le'), i + 4 + 2 * n


def _invFile(b, i):
	"""One referenced-file record of the UFRxDoc stream (see importerUFRxDoc.readInvFile)."""
	r = {}
	r['path'], i = _text16(b, i)
	i += 4                                         # library id
	r['lib'], i = _text16(b, i)
	i += 2
	if struct.unpack_from('<I', b, i)[0] & 0xFFFF0000:
		i += 2
	_t, i = _text16(b, i)
	c = struct.unpack_from('<I', b, i)[0]
	if c > 1000:
		raise ValueError('list length')
	i += 4 + 6 * c + 4
	r['name'] = str(uuid.UUID(bytes_le=bytes(b[i:i + 16]))).upper()   # the file's internal name
	i += 32                                        # internal name, database id
	r['id'], r['occ'], _version, _flags = struct.unpack_from('<4I', b, i)
	return r, i + 16


def occurrenceTable(ufrx_raw):
	"""Referenced files and occurrences from the UFRxDoc stream, independent of occurrence names
	(which are empty in many assemblies, e.g. weldments).
	Returns ({file_id: {'path', 'name', 'occ'}}, [(occurrence_id, file_id, order, instance)]), or
	None if the stream cannot be read consistently: the occurrences found must match every file's
	occurrence count."""
	if not ufrx_raw:
		return None
	b = bytes(ufrx_raw)
	best = None
	for m in re.finditer(rb'(?:[\x20-\x7e]\x00){5,}', b):
		files, i = {}, m.start() - 4
		while True:
			try:
				r, j = _invFile(b, i)
			except Exception:
				break
			if not re.search(r'\.(ipt|iam|ipn)$', r['path'], re.I) or r['id'] in files:
				break
			files[r['id']] = r
			i = j
		if files and (best is None or len(files) > len(best[0])):
			best = (files, i)
	if best is None:
		return None
	files, i = best
	total = sum(f['occ'] for f in files.values())
	occs, orders = [], set()
	# occurrence records: (0, file id, occurrence id, order, instance), each followed by its sections
	while i < len(b) - 20 and len(occs) < total:
		z, f, o, x, n = struct.unpack_from('<5I', b, i)
		if z == 0 and f in files and 0 < o < 100000 and 0 < x <= total + 16 and 0 < n <= total and x not in orders:
			occs.append((o, f, x, n))
			orders.add(x)
			i += 20
		else:
			i += 1
	count = collections.Counter(f for _o, f, _x, _n in occs)
	if len(occs) != total or any(count[k] != v['occ'] for k, v in files.items()):
		return None
	return files, occs


def resolve(base, stored_paths, iam_dir):
	"""Find the file for component `base`: same folder as the .iam, its sub-folders, then the
	stored (possibly Windows) path."""
	names = []
	if re.search(r'\.(ipt|iam|ipn)$', base, re.I):
		# exact file name (occurrence mapped by reference): only that file, never a namesake
		names = [(base, p) for p in stored_paths if re.split(r'[\\/]', p)[-1].lower() == base.lower()][:1] or [(base, None)]
		bases = []
	else:
		bases = [base]
		# occurrence names may carry an instance suffix ('8125151_8' for 8125151.ipt)
		m = re.match(r'^(.*)_(\d+)$', base)
		if m:
			bases.append(m.group(1))
	for b in bases:
		for p in stored_paths:
			fn = re.split(r'[\\/]', p)[-1]
			if os.path.splitext(fn)[0].lower() == b.lower() and (fn, p) not in names:
				names.append((fn, p))
		if names:
			break
	if not names:
		names = [(b + ext, None) for b in bases for ext in ('.ipt', '.iam')]
	for fn, stored in names:
		cand = os.path.join(iam_dir, fn)
		if os.path.isfile(cand):
			return cand
	for root, _dirs, files in os.walk(iam_dir):
		low = {f.lower(): f for f in files}
		for fn, stored in names:
			if fn.lower() in low:
				return os.path.join(root, low[fn.lower()])
	for fn, stored in names:
		if stored and os.path.isfile(stored):
			return stored
	return None


def build(doc, info, iam_path, import_part):
	"""Create the assembly. `import_part(path, doc)` imports one component file into `doc` and
	returns its container object (group / App::Part)."""
	iam_dir = os.path.dirname(os.path.abspath(iam_path))
	name = os.path.splitext(os.path.basename(iam_path))[0]
	comps = doc.addObject('App::DocumentObjectGroup', 'Components')
	comps.Label = 'Components'
	containers = {}
	me = os.path.normcase(os.path.abspath(iam_path))
	_ACTIVE.append(me)
	try:
		_buildComponents(doc, info, iam_path, iam_dir, import_part, comps, containers)
	finally:
		_ACTIVE.remove(me)
	return _buildAssembly(doc, info, name, containers)


_ACTIVE = []   # assemblies being imported (outermost first): a component must not be one of them


def _buildComponents(doc, info, iam_path, iam_dir, import_part, comps, containers):
	for label, base, _m in info['occurrences']:
		if base in containers:
			continue
		path = resolve(base, info['files'], iam_dir)
		if path is not None and os.path.normcase(os.path.abspath(path)) in _ACTIVE:
			logWarning(u"    component '%s' resolves to %s, which is being imported already - skipped (cyclic reference)" % (base, path))
			containers[base] = None
			continue
		if path is None:
			stem = lambda p: os.path.splitext(re.split(r'[\\/]', p)[-1])[0].lower()
			stored = [p for p in info['files'] if re.split(r'[\\/]', p)[-1].lower() == base.lower() or stem(p) == base.lower()]
			n = len([o for o in info['occurrences'] if o[1] == base])
			logWarning(u"    component '%s' not found next to %s - %d occurrence(s) left out%s"
			           % (base, iam_path, n, (u"; Inventor saved it as %s - copy that file next to the assembly" % stored[0]) if stored else u""))
			containers[base] = None
			continue
		logAlways(u"    component %s <- %s" % (base, path))
		try:
			c = import_part(path, doc)
		except Exception as e:
			logWarning(u"    component '%s' failed: %s" % (base, e))
			c = None
		if c is not None:
			comps.addObject(c)
			if c.ViewObject is not None:
				c.ViewObject.Visibility = False
		containers[base] = c


def _buildAssembly(doc, info, name, containers):
	try:
		import JointObject
		asm = doc.addObject('Assembly::AssemblyObject', 'Assembly')
		asm.Type = 'Assembly'
		joints = asm.newObject('Assembly::JointGroup', 'Joints')
	except Exception:
		asm, joints = doc.addObject('App::Part', 'Assembly'), None
	asm.Label = name
	links = []
	for label, base, mat in info['occurrences']:
		target = containers.get(base)
		if target is None:
			continue
		lnk = asm.newObject('App::Link', 'Link') if hasattr(asm, 'newObject') else doc.addObject('App::Link', 'Link')
		lnk.LinkedObject = target
		lnk.Label = label
		lnk.Placement = FreeCAD.Placement(mat)
		if joints is not None:
			g = joints.newObject('App::FeaturePython', 'Grounded')
			JointObject.GroundedJoint(g, lnk)
			g.Label = 'Grounded ' + label
		links.append(lnk)
	doc.recompute()
	logAlways(u"    assembly '%s': %d occurrence(s), %d component file(s)" % (name, len(links), len([c for c in containers.values() if c])))
	return asm
