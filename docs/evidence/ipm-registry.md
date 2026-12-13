# Verify the Hilltop component with IPM

Use a fresh **Supply Chain Orchestrator** practice instance with IPM available in namespace `SC`. The component installs the inspection logic, field history and pick ticket there. The [browser desk](../../README.md#start-with-hilltop) is a separate option. Use practice data only.

## Install from a registry carrying version 1.0.3

Run these commands in an IRIS terminal. Data setup needs internet access to download and verify the pinned organizer inputs.

```objectscript
zn "SC"
zpm "install crunchco-hilltop 1.0.3"
zpm "list"
write ##class(CrunchCo.Hilltop).PrepareData(),!
do ##class(CrunchCo.HilltopCheck).Show()
```

Find `crunchco-hilltop 1.0.3` in the list. After the data-ready message, look for Hilltop’s December 19 ticket. It should be one peppermint bark pack short, with 1,530 B02 packs held, zero available, 82 of 200 orders ready and no recorded departure.

If your registry does not carry this version, the [bundled package walkthrough](../../ipm/README.md) provides a separate local installation.

## Save and reopen the case

Run this once in the fresh practice warehouse to record the wet-carton precaution, count and pack choice.

```objectscript
set shift=##class(%DynamicObject).%FromJSON(##class(CrunchCo.Hilltop).OpenShift())
set uid=shift.issueUid
set hold=##class(CrunchCo.Hilltop).Save(uid,"precaution","1530")
set counted=##class(CrunchCo.Hilltop).Save(uid,"counted","1")
set pick=##class(CrunchCo.Hilltop).ChoosePack(uid,"B02")
do ##class(CrunchCo.HilltopCheck).Show()
```

In a new terminal session, open the same warehouse and run the last check again.

```objectscript
zn "SC"
do ##class(CrunchCo.HilltopCheck).Show()
```

The January 27 B02 pack qualifies for Hilltop. One pack stays held and 1,529 are available. This terminal exercise applies the count to Friday’s December 11 shipping plan, taking 82 orders to 92 ready. If the backlog waits until Monday, use the [full desk](../../README.md#get-the-project). It shows 91 ready and one new call to Evergreen Grocers. No departure is recorded. [Why both observations matter](b02-history.md) · [Root module manifest](../../module.xml) · [Verification method](../../ipm/registry/src/cls/CrunchCo/HilltopCheck.cls)

