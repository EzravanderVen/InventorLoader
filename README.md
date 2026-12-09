# InventorLoader – fork EzravanderVen/InventorLoader

> **About this fork.** A maintained continuation of
> [jmplonka/InventorLoader](https://github.com/jmplonka/InventorLoader) (original author Jens M. Plonka),
> whose development stopped in 2025. Version 1.6.0 adds:
> - **Inventor 2024+** files, **assemblies (`.iam`)** at their Inventor positions
> - **no crashes or hangs** on broken geometry (helper process with time limit), valid solids instead of shells
> - **native, editable features** from the imported geometry, each verified exact: Sketch + Pad/Pocket,
>   Hole features with **threads**, **SheetMetal contour flanges and flanges** (unfoldable)
> - dependencies that **install themselves** (olefile bundled; ezdxf/xlrd optional, on demand)
>
> Details: [CHANGELOG.md](CHANGELOG.md) · open items: [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md) ·
> issues: [github.com/EzravanderVen/InventorLoader/issues](https://github.com/EzravanderVen/InventorLoader/issues)
>
> **Install this fork:** `git clone -b improvements-2026-12 https://github.com/EzravanderVen/InventorLoader.git` into FreeCAD's
> user `Mod` folder (e.g. `~/.local/share/FreeCAD/Mod` on Linux, `%APPDATA%\FreeCAD\Mod` on Windows) and
> restart FreeCAD. Recommended: the SheetMetal workbench (for sheet-metal parts).
>
> **How it was made:** engineered with Claude (Anthropic) using Claude Code, directed and tested by EVV
> on real Inventor files.
>
> **Licence:** unchanged from the original. Note that the original repository states GPL-2.0 in
> `LICENSE` and LGPL-3.0-or-later in `package.xml` (see upstream issue #115).

---

## Original README
Loads/Imports: Autodesk (R) Inventor (R) files into FreeCAD (v0.18 or greater). 
Until now only Parts (IPT) but not assemblies (IAM) or drawings (IDW) or presentations (IPN) can be displayed.

As Inventor files contains a complete ACIS model representation, SAT and SAB files can also be 
imported into FreeCAD.

As Fusion360 files contains a complete ACIS model representation these files can also be opened in FreeCAD.
## Status:
**1.6.0** (fork, branch `improvements-2026-12`)

## Screenshots
Inventor files imported with this fork: native, editable FreeCAD features.

<table>
  <tr>
    <td align="center"><img src="Docu/screenshots/01_3942_A_0009_freecad.png" alt="3942_A_0009 assembly"><br><sub><b>3942_A_0009</b>: assembly (.iam) at the Inventor positions</sub></td>
    <td align="center"><img src="Docu/screenshots/02_3942_P_0013_freecad.png" alt="3942_P_0013 contour flange"><br><sub><b>3942_P_0013</b>: SheetMetal contour flange with holes</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="Docu/screenshots/03_3942_P_0015_freecad.png" alt="3942_P_0015 sheet metal flanges"><br><sub><b>3942_P_0015</b>: SheetMetal plate with two flanges</sub></td>
    <td align="center"><img src="Docu/screenshots/04_BSP_2_inch_socket_freecad.png" alt="BSP 2 inch socket"><br><sub><b>BSP 2 inch socket</b>: Pad, saddle cut and threaded hole G 2</sub></td>
  </tr>
</table>

More examples of the original addon: [Demo-Status](Demo-Status/).

## Installation
### Automatic Install (recommended)
Installable via the FreeCAD [Addon Manager](https://www.freecadweb.org/wiki/Std_AddonMgr).  
Requires a restart after downloading this addon.  

### Manual Install
1. Create a directory in either two locations where FreeCAD searches for
addons:  
  a. FreeCAD's `bin` folder, or  
  b. in the user's application data (`%APPDATA%` on Windows) or home (`~/`) folder (on Linux/MacOS).  
2. Create a `Mod` subdirectory if one doesn't exist and/or move in to it. 
3. Download the InventorLoader repository as either:  
  a. [ZIP archive](https://github.com/jmplonka/InventorLoader/archive/master.zip), or via  
  b.`git clone https://github.com/jmplonka/InventorLoader.git`  
and expand its content directly into the
FreeCAD subdirectory named `Mod`.  
3. Start (or restart) FreeCAD  

The next time FreeCAD starts new import formats for ACIS' SAT (\*.sat) files and Autodesk 
Inventor's IPT (\*.ipt) files as will be available and supported import formats.

**Note:** Please pre-install the [Prerequisite](https://github.com/jmplonka/InventorLoader#prerequisites) python libraries 
so that the new packages become available.

### Solving installation problems
Sometimes it can happen that the packages can't be installed.
1. Navigate to the InventorLoader plugin (ILP) folder with your file-browser (e.g.
   Windows-Explorer)
2. Extract the libs.zip into the ILP's folder (a new subfolder `libs` should be created).
3. Open a command shell (e.g. `cmd` on windows or `sh` on linux)
   1. Adapt the `PATH` variable to point to FreeCAD's python: `set PATH="<PATH-TO-FREECAD>\bin";%PATH%`
      (on linux you have to export the `PATH` variable). **Note**: Linux and MAC users
      should use '/' instead of '\'!
   2. Change the working folder to ILP's `libs` folder (e.g. `cd <PATH-TO-FREECAD>\Mod\InventorLoader-master\libs`)
   3. Run the installation script: `python ./installLibs.py`
      This should install the required packages.
4. Restart FreeCAD

#### Constraints in Native-IPT Import:
Please disable Dimension constraints in user.cfg:
```xml
<FCBool Name="Sketch.Constraint.Dimension.Angle2Line" Value="0"/>
<FCBool Name="Sketch.Constraint.Dimension.Angle3Point" Value="0"/>
```

## History
**1.6.0** (2026-12-09): fork release – see [CHANGELOG.md](CHANGELOG.md).

## Roadmap (in no particular order)
* Features like Grave, etc.
* Features like Draft, etc.
* Preferences page
