# -*- coding: utf-8 -*-
'''
importerSafeRead.py
Heavy OpenCASCADE work on converted bodies runs in a helper FreeCADCmd process, never in FreeCAD:
STEP reading (can segfault on malformed B-splines), sewing and shape repair (can take forever, #71).
Per body: read STEP -> close into solids (with repair) -> BREP. A body that crashes the helper or
exceeds the time limit is retried once without repair; if that fails too it is skipped and reported.
Second chance (build_sat_all): bodies whose STEP result is not a closed valid solid are built again via
the SAT route (ACIS faces -> OCC directly), also in the helper process.
'''
import os, sys, subprocess, json, tempfile, time
import Part
try:
	from importerUtils import logInfo, logWarning
except Exception:
	def logInfo(m, *a): pass
	def logWarning(m, *a): print(m % a if a else m)

BODY_TIMEOUT = 120   # seconds per body
_HERE = os.path.dirname(os.path.abspath(__file__))

_HELPER = r"""
import sys, os, json, traceback
sys.path.insert(0, %r)
import Part, importerSolid
files = json.load(open(os.environ['IL_FILES']))
status = os.environ['IL_STATUS']
repair = os.environ.get('IL_REPAIR') == '1'
for f in files:
    open(status, 'a').write('start\t' + f + '\n')
    try:
        s = Part.read(f)
        s, report = importerSolid.makeSolids(s, repair=repair)
        s.exportBrep(f + '.brep')
        json.dump(report, open(f + '.json', 'w'))
    except BaseException:
        open(status + '.err', 'a').write(f + '\n' + traceback.format_exc() + '\n')
        continue   # no 'done' -> treated as failed for this body
    open(status, 'a').write('done\t' + f + '\n')
""" % _HERE

# SAT route per body: one job file = {'sat': dumped .sat file, 'bodies': [indices], 'nbodies': n}
_SAT_HELPER = r"""
import sys, os, json, traceback
sys.path.insert(0, %r)
import Part, importerSolid, importerSAT, Acis
jobs = json.load(open(os.environ['IL_FILES']))
status = os.environ['IL_STATUS']
repair = os.environ.get('IL_REPAIR') == '1'
cache = {}
for job in jobs:
    open(status, 'a').write('start\t' + job + '\n')
    try:
        spec = json.load(open(job))
        sat = spec['sat']
        if sat not in cache:
            cache.clear()
            read = importerSAT.readText if sat.lower().endswith('.sat') else importerSAT.readBinary
            if not read(sat):
                raise ValueError('cannot read ' + sat)
            cache[sat] = importerSAT.resolveNodes(Acis.getReader())
        bodies = cache[sat]
        if len(bodies) != spec['nbodies']:
            raise ValueError('%%d bodies in %%s, expected %%d' %% (len(bodies), sat, spec['nbodies']))
        parts, failed = [], 0
        for k in spec['bodies']:
            sh, n = importerSAT.buildBodyShape(bodies[k])
            failed += n
            if sh is not None:
                parts.append(importerSolid.makeSolids(sh, repair=repair)[0])
        if parts:   # no .brep if no face could be built (result None)
            s = parts[0] if len(parts) == 1 else Part.Compound(parts)
            s.exportBrep(job + '.brep')
        json.dump({'face_failures': failed}, open(job + '.json', 'w'))
    except BaseException:
        open(status + '.err', 'a').write(job + '\n' + traceback.format_exc() + '\n')
        continue
    open(status, 'a').write('done\t' + job + '\n')
""" % _HERE


def _freecadcmd():
	d = os.path.dirname(sys.executable)
	for n in ('FreeCADCmd', 'FreeCADCmd.exe', 'freecadcmd', 'freecadcmd.exe'):
		p = os.path.join(d, n)
		if os.path.isfile(p):
			return p
	return None


def _run(exe, helper, files, work, repair):
	"""Run the helper over `files`; returns (done, failed) with a per-body watchdog."""
	done, failed = set(), set()
	todo = list(files)
	while todo:
		lst = os.path.join(work, 'files.json'); json.dump(todo, open(lst, 'w'))
		status = os.path.join(work, 'status.txt')
		if os.path.exists(status):
			os.remove(status)
		env = dict(os.environ, IL_FILES=lst, IL_STATUS=status, IL_REPAIR='1' if repair else '0')
		# arguments via environment: FreeCADCmd would try to open extra arguments as files
		p = subprocess.Popen([exe, helper], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
		current, since = None, time.time()
		while p.poll() is None:
			time.sleep(0.2)
			started, fin = [], set()
			if os.path.exists(status):
				for line in open(status):
					kind, f = line.rstrip('\n').split('\t', 1)
					(started.append(f) if kind == 'start' else fin.add(f))
			running = [f for f in started if f not in fin]
			cur = running[-1] if running else None
			if cur != current:
				current, since = cur, time.time()
			if current and time.time() - since > BODY_TIMEOUT:
				p.kill(); p.wait()
				break
		started, fin = [], set()
		if os.path.exists(status):
			for line in open(status):
				kind, f = line.rstrip('\n').split('\t', 1)
				(started.append(f) if kind == 'start' else fin.add(f))
		if os.path.exists(status + '.err'):
			logWarning(u"    helper: %s" % open(status + '.err').read()[-400:])
			os.remove(status + '.err')
		done |= fin
		bad = [f for f in started if f not in fin]
		failed |= set(bad)
		rest = [f for f in todo if f not in fin and f not in bad]
		if rest and not started:      # helper did not start at all
			return done, failed, rest
		todo = rest
	return done, failed, []


def read_all(stepfiles, timeout=None):
	"""Return {stepfile: shape (solids where possible) or None}. Without a helper executable the
	files are read in-process (old behaviour)."""
	result = {}
	exe = _freecadcmd()
	if exe is None or not stepfiles:
		import importerSolid
		for f in stepfiles:
			result[f] = importerSolid.makeSolids(Part.read(f))[0]
		return result
	work = tempfile.mkdtemp(prefix='InventorLoader_read_')
	helper = os.path.join(work, 'read_step.py')
	open(helper, 'w').write(_HELPER)
	done, failed, notrun = _run(exe, helper, stepfiles, work, repair=True)
	if failed:   # second chance without shape repair (the usual reason for hangs)
		d2, f2, n2 = _run(exe, helper, sorted(failed), work, repair=False)
		for f in d2:
			logWarning(u"    body %s: imported without shape repair (repair crashed or took > %ds)" % (os.path.basename(f), BODY_TIMEOUT))
		done |= d2
		failed = f2
		notrun += n2
	for f in stepfiles:
		if f in done:
			result[f] = Part.read(f + '.brep')
		elif f in notrun:
			import importerSolid
			result[f] = importerSolid.makeSolids(Part.read(f), repair=False)[0]
		else:
			result[f] = None
			logWarning(u"    body %s could not be converted (crash or time-out) - skipped" % os.path.basename(f))
	return result


def build_sat_all(satfile, jobs, nbodies):
	"""SAT route as a second chance, crash-safe in the helper process.
	`jobs` = {key: [ACIS body indices]} (indices into importerSAT.resolveNodes of `satfile`, which
	must yield `nbodies` bodies). Returns {key: (shape, report) or None}; an empty dict if there is
	no helper executable (the SAT route is not run in-process: a crash there would take FreeCAD down)."""
	exe = _freecadcmd()
	if exe is None or not jobs:
		return {}
	work = tempfile.mkdtemp(prefix='InventorLoader_sat_')
	helper = os.path.join(work, 'build_sat.py')
	open(helper, 'w').write(_SAT_HELPER)
	files = {}
	for i, (key, bodies) in enumerate(jobs.items()):
		jf = os.path.join(work, 'body_%d.job' % (i + 1))
		json.dump({'sat': satfile, 'bodies': list(bodies), 'nbodies': nbodies}, open(jf, 'w'))
		files[jf] = key
	done, failed, notrun = _run(exe, helper, list(files), work, repair=True)
	if failed:   # second try without shape repair
		done |= _run(exe, helper, sorted(failed), work, repair=False)[0]
	result = {}
	for jf, key in files.items():
		result[key] = None
		if jf in done and os.path.isfile(jf + '.brep'):
			try:
				result[key] = (Part.read(jf + '.brep'), json.load(open(jf + '.json')))
			except Exception as e:
				logWarning(u"    SAT route result for %s not readable: %s" % (os.path.basename(key), e))
	return result
