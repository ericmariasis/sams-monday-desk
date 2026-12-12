# Install Hilltop’s warehouse

Can Hilltop ship its December 19 order after the crew counts the wet carton? Use the bundled IPM package to take Sam’s shift in a fresh copy of InterSystems IRIS for Supply Chain Orchestrator. The exercise runs in the terminal. It covers the inspection and ticket for this order. Sam’s full browser desk, the film and SCO Workbench are separate options in the full project release.

## What you need

Use Python 3.10 or newer and Docker with Linux containers. Allow several minutes and internet access to GitHub for the contest data, even when the official contest image is cached. Extract the complete release ZIP. In PowerShell, open the extracted folder containing `install_hilltop.py`. You do not need the source checkout, a registry account, an invitation or an existing IRIS database.

```powershell
python --version
docker version
```

Check that Docker shows a **Server** version. If it only shows **Client**, start Docker Desktop with Linux containers selected and try again.

The ZIP includes the [official IPM 0.10.7 client](https://github.com/intersystems/ipm/releases/tag/v0.10.7) and its license. After loading the package, the installer obtains the organizer’s pinned data and verifies the file checksums before preparing Hilltop. No contest source rows are included in the package. No judge data or application files are uploaded.

## Install and take the shift

```powershell
python -B install_hilltop.py
```

The installer checks the archive’s SHA-256, starts the official contest image, and confirms the Hilltop application is absent from its `SC` namespace. It then loads the archive with InterSystems Package Manager. Look for `crunchco-hilltop` version `1.0.0` in IPM’s installed module list. The local IPM shell command is `load /tmp/crunchco-hilltop-1.0.0.tgz`. The installer takes care of the file copy and namespace. The exercise uses no public port.

1. Read Hilltop General Store’s December 19 pick ticket. One 8 oz peppermint bark pack is missing.
2. Follow the prompts to record the precautionary hold and read the second crew report. Enter the number of packs that still need to be held.
3. Read the ticket again. Can the January 9 pack ship on December 19? Does the January 27 pack qualify? Compare the assigned lot with the answer below.

## Check the result without prompts

To reproduce the entire shift automatically on another fresh instance, run this in the same folder.

```powershell
python -B install_hilltop.py --verify --evidence hilltop-proof.json
```

The first report holds all 1,530 B02 packs. After the count, one pack remains on hold and 1,529 are available. Hilltop needs 22 days of shelf life on December 19. B01 expires January 9 with only 21 days remaining. B02 expires January 27 with 39 days remaining. The reopened ticket should say ready to ship and assign one B02 pack. Both crew reports remain in IRIS, physical stock stays at 1,530, and no shipment is created.

The command exits with an error if a check fails. On success, `hilltop-proof.json` contains the live results. The installer normally removes its temporary database on exit. To keep the successful installation for inspection, add `--keep` to either install command. It prints the exact commands to reopen the case and remove that database when you finish.
