# -*- coding: utf-8 -*-

'''
InitGui.py
prepare required modules to be installed.
'''
__author__     = 'Jens M. Plonka'
__copyright__  = 'Copyright 2018, Germany'
__url__        = "https://www.github.com/jmplonka/InventorLoader"

def checkImports():
	# Dependencies: olefile is required and bundled (used from libs/ if not installed); ezdxf and
	# xlrd/xlwt/xlutils are optional and handled on demand by importerDeps (no pip at startup).
	import os, sys, traceback, FreeCAD, FreeCADGui, EmptyFile
	try:
		if (not hasattr(FreeCADGui, 'InventorLoaderPrefs')):
			addinpath = os.path.abspath(os.path.dirname(EmptyFile.__file__))
			FreeCADGui.addIconPath(os.path.join(addinpath, 'Resources'))
			FreeCADGui.addPreferencePage(os.path.join(addinpath, 'Resources/ui/PrefsInventorLoader.ui'), 'Import-Export')
			FreeCADGui.InventorImporterPrefs = True
	except:
		FreeCAD.Console.PrintError(">E: %s\n"% traceback.format_exc())

	import importerDeps
	importerDeps.target_dir()       # FreeCAD's AdditionalPythonPackages folder on sys.path
	importerDeps.ensure_olefile()

	import importerUtils
	try:
		import SheetMetalCmd
		importerUtils.setUseSheetMetal(True)
	except:
		importerUtils.setUseSheetMetal(False)

	from InventorWorkbench import InventorWorkbench
	Gui.addWorkbench(InventorWorkbench)

checkImports()