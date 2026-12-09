# -*- coding: utf-8 -*-
'''
importerDeps.py
Python dependencies of InventorLoader.

required : olefile  - bundled (libs/olefile-0.46.zip), imported straight from the zip if it is not
                      installed: no pip needed (fixes first-run failures, #91/#108)
optional : ezdxf    - only for DXF / F3D 3D-solid import (#92)
           xlrd, xlwt, xlutils - only to dump embedded Excel tables for debugging

Optional packages are imported on demand. If missing, they are installed into FreeCAD's own
package folder <UserAppData>/AdditionalPythonPackages/py<XY> (the Addon Manager's folder) with the
Python interpreter that matches FreeCAD's, arguments passed as a list (no shell quoting), and only
the sub-dependencies that are really missing (numpy is never reinstalled).
'''
import os, sys, shutil, subprocess, importlib

_LIBS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'libs')
_BUNDLED = {'xlrd': 'xlrd-1.2.0.tar.gz', 'xlwt': 'xlwt-1.3.0.tar.gz', 'xlutils': 'xlutils-2.0.0.tar.gz'}
_PYPI_DEPS = {'ezdxf': ['pyparsing', 'typing_extensions', 'fontTools'], 'xlutils': ['xlrd', 'xlwt']}
_failed = set()


def _log(msg, warn=False):
	try:
		import FreeCAD
		(FreeCAD.Console.PrintWarning if warn else FreeCAD.Console.PrintMessage)(u"InventorLoader: %s\n" % msg)
	except Exception:
		print(msg)


def target_dir():
	"""<UserAppData>/AdditionalPythonPackages/py<major><minor> (same as the Addon Manager)."""
	try:
		import FreeCAD
		base = FreeCAD.getUserAppDataDir()
	except Exception:
		base = os.path.expanduser('~')
	d = os.path.join(base, 'AdditionalPythonPackages', 'py%d%d' % sys.version_info[:2])
	if d not in sys.path:
		sys.path.append(d)
	return d


def python_exe():
	"""Python interpreter with the same major.minor version as FreeCAD's embedded Python."""
	cands = []
	try:
		import FreeCAD
		p = FreeCAD.ParamGet('User parameter:BaseApp/Preferences/Addons').GetString('PythonExecutableForPip', '')
		if p:
			cands.append(p)
	except Exception:
		pass
	here = os.path.dirname(sys.executable)
	for n in ('python3', 'python', 'python.exe', 'python3.exe'):
		cands.append(os.path.join(here, n))
	for n in ('python%d.%d' % sys.version_info[:2], 'python3', 'python'):
		w = shutil.which(n)
		if w:
			cands.append(w)
	want = '%d.%d' % sys.version_info[:2]
	for c in cands:
		if not (c and os.path.isfile(c)):
			continue
		try:
			r = subprocess.run([c, '-c', 'import sys;print("%d.%d" % sys.version_info[:2])'],
			                   capture_output=True, text=True, timeout=30)
			if r.stdout.strip() == want:
				return c
		except Exception:
			pass
	return None


def ensure_olefile():
	"""olefile is required; use the installed one or the bundled zip."""
	try:
		import olefile  # noqa
		return True
	except ImportError:
		pass
	path = os.path.join(_LIBS, 'olefile-0.46.zip', 'olefile-0.46')
	if path not in sys.path:
		sys.path.insert(0, path)
	try:
		importlib.invalidate_caches()
		import olefile  # noqa
		return True
	except ImportError as e:
		_log(u"required package 'olefile' not available: %s" % e, True)
		return False


def _missing(mod):
	try:
		importlib.import_module(mod)
		return False
	except ImportError:
		return True


def install(pkg):
	"""Install optional package `pkg` (and only its missing sub-dependencies). True on success."""
	tgt = target_dir()
	py = python_exe()
	specs = []
	for dep in _PYPI_DEPS.get(pkg, []):
		if _missing(dep if dep != 'fontTools' else 'fontTools'):
			specs.append(os.path.join(_LIBS, _BUNDLED[dep]) if dep in _BUNDLED else dep)
	specs.append(os.path.join(_LIBS, _BUNDLED[pkg]) if pkg in _BUNDLED else pkg)
	cmd = [py or 'python3', '-m', 'pip', 'install', '--disable-pip-version-check', '--no-deps', '--target', tgt] + specs
	hint = ' '.join('"%s"' % c if ' ' in c else c for c in cmd)
	if py is None:
		_log(u"can't find a Python %d.%d interpreter to install '%s'. Run manually:\n    %s" % (sys.version_info[0], sys.version_info[1], pkg, hint), True)
		return False
	_log(u"installing '%s' into %s ..." % (pkg, tgt))
	try:
		r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
	except Exception as e:
		_log(u"installing '%s' failed: %s\n    run manually: %s" % (pkg, e, hint), True)
		return False
	if r.returncode != 0:
		_log(u"installing '%s' failed (pip exit %d):\n%s\n    run manually: %s" % (pkg, r.returncode, (r.stderr or r.stdout)[-800:], hint), True)
		return False
	importlib.invalidate_caches()
	return not _missing(pkg)


def optional(pkg, purpose=''):
	"""Import optional package, installing it on first use. Returns the module or None."""
	target_dir()
	try:
		return importlib.import_module(pkg)
	except ImportError:
		pass
	if pkg in _failed:
		return None
	if install(pkg):
		return importlib.import_module(pkg)
	_failed.add(pkg)
	_log(u"'%s' is not available%s." % (pkg, (' - ' + purpose) if purpose else ''), True)
	return None
