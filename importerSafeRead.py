# -*- coding: utf-8 -*-
'''
importerSafeRead.py
Read STEP files produced by Acis2Step without risking FreeCAD: a helper FreeCADCmd process converts
each STEP to BREP. If OCC's STEP reader crashes on one body (malformed B-spline data), only that
body is skipped and reported; the rest of the part/assembly is imported.
'''
import os, sys, subprocess, json, tempfile
import Part
from importerUtils import logInfo, logWarning

_HELPER = r"""
import sys, json, Part
files = json.load(open(sys.argv[-2]))
status = sys.argv[-1]
for f in files:
    open(status, 'a').write('start\t' + f + '\n')
    s = Part.read(f)
    s.exportBrep(f + '.brep')
    open(status, 'a').write('done\t' + f + '\n')
"""


def _freecadcmd():
	d = os.path.dirname(sys.executable)
	for n in ('FreeCADCmd', 'FreeCADCmd.exe', 'freecadcmd', 'freecadcmd.exe'):
		p = os.path.join(d, n)
		if os.path.isfile(p):
			return p
	return None


def read_all(stepfiles, timeout=1800):
	"""Return {stepfile: shape or None}. Falls back to in-process reading without a helper."""
	result = {}
	exe = _freecadcmd()
	if exe is None or not stepfiles:
		for f in stepfiles:
			result[f] = Part.read(f)
		return result
	work = tempfile.mkdtemp(prefix='InventorLoader_read_')
	helper = os.path.join(work, 'read_step.py')
	open(helper, 'w').write(_HELPER)
	todo = list(stepfiles)
	while todo:
		lst = os.path.join(work, 'files.json'); json.dump(todo, open(lst, 'w'))
		status = os.path.join(work, 'status.txt')
		if os.path.exists(status):
			os.remove(status)
		try:
			subprocess.run([exe, helper, lst, status], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
		except subprocess.TimeoutExpired:
			logWarning(u"    STEP helper timed out")
		started, done = [], set()
		if os.path.exists(status):
			for line in open(status):
				kind, f = line.rstrip('\n').split('\t', 1)
				(started.append(f) if kind == 'start' else done.add(f))
		for f in todo:
			if f in done:
				result[f] = Part.read(f + '.brep')
		failed = [f for f in started if f not in done]
		for f in failed:
			result[f] = None
			logWarning(u"    body %s could not be converted (STEP reader crashed) - skipped" % os.path.basename(f))
		processed = done.union(failed)
		rest = [f for f in todo if f not in processed]
		if rest and not failed and not done:
			# helper did not start at all -> read in-process
			for f in rest:
				result[f] = Part.read(f)
			break
		todo = rest
	return result
