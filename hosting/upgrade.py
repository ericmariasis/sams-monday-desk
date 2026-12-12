"""Offline RC30 label conversion for the hosted per-judge warehouses."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tempfile

UID = r"[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}"
ORDER = "3760cbee-dbec-426d-b4cf-cfc5b3079987"
METHOD = '##class(%Dictionary.CompiledMethod).%ExistsId("CrunchCo.Hilltop||ChoosePack")'


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def inventory(directory, claimed):
    labels = {}
    if directory.exists():
        require(directory.is_dir() and not directory.is_symlink(), "Unexpected label folder")
        for entry in directory.iterdir():
            match = re.fullmatch(r"crunchco-label-("+UID+r")\.txt", entry.name)
            require(match and entry.is_file() and not entry.is_symlink() and entry.stat().st_size == 3,
                    "Unrecognized choice file")
            issue = match[1]
            require(issue in claimed.values(), "Unmatched inspection ID on a choice file")
            value = entry.read_text(encoding="ascii")
            require(value in ("B01","B02"), "Unrecognized label")
            labels[issue] = value
    return labels


def case(native, seat, issue):
    state = json.loads(native(seat, f'##class(CrunchCo.Hilltop).State("{issue}")'))
    require(state.get("issueUid") == issue and state.get("orderId") == ORDER,
            f"{seat} inspection or store order changed")
    return state


def preflight(seats, claimed, labels, native):
    require(set(claimed) <= set(seats) and len(set(claimed.values())) == len(claimed),
            "Overlapping or missing judge assignments")
    install, records = [], {}
    for seat in seats:
        require(re.fullmatch(r"HCJ[0-9]{2}", seat), "Unknown namespace")
        # Reading the native ID avoids OpenShift, which creates an inspection when absent.
        status = native(seat, METHOD+'_"|"_$get(^CrunchCo.HilltopCase("issueUid"))')
        version, actual = status.split("|", 1)
        require(version in ("0","1"), f"{seat} installation could not be read")
        if version == "0":
            install.append(seat)
        require(actual == claimed.get(seat,""), f"{seat} invitation does not match its inspection")
        if not actual:
            continue
        require(re.fullmatch(UID,actual), f"{seat} invalid inspection")
        state = case(native,seat,actual)
        current = state.pop("savedPackBin",None)
        legacy = labels.get(actual)
        require(current in (None,"B01","B02"), f"{seat} unrecognized native choice")
        require(not (current and legacy and current != legacy), f"{seat} label conflict")
        if legacy or current:
            require(state["activeReport"] == "counted" and any(h["reportId"]=="counted" for h in state["history"]),
                    f"{seat} choice without a saved crew count")
        records[seat] = (actual,state,current,legacy)
    return install, records


def compile_existing(seats, native):
    if not seats:
        return
    from compose.start import checked, session
    # Existing databases keep their data. Apply the same class as the new template.
    text = Path("/opt/crunchco/ipm/src/cls/CrunchCo/Hilltop.cls").read_text(encoding="utf8")
    old = 'if $namespace\'="SC" {'
    hosted = 'if ($namespace\'="SC")&&($namespace\'?1"HCJ"2N) {'
    require(text.count(old)==1, "Hilltop namespace check changed")
    with tempfile.TemporaryDirectory(prefix="hilltop-") as staging:
        cls = Path(staging)/"CrunchCo.Hilltop.cls"
        cls.write_text(text.replace(old,hosted),encoding="utf8")
        for seat in seats:
            session(seat,checked(f'$system.OBJ.Load("{cls}","ck")'))
            require(native(seat,METHOD)=="1", f"{seat} class update failed")


def apply_records(records, native):
    imported, unchanged, still_open = [], [], []
    for seat,(issue,before,current,legacy) in records.items():
        if legacy and current is None:
            # ChoosePack validates the current inspection and count and commits only the first choice.
            result=json.loads(native(seat,f'##class(CrunchCo.Hilltop).ChoosePack("{issue}","{legacy}")'))
            require(result.get("issueUid")==issue and result.get("savedPackBin")==legacy,
                    f"{seat} failed to save the recorded choice")
            imported.append(seat)
        elif current:
            unchanged.append(seat)
        else:
            still_open.append(seat)
        after=case(native,seat,issue)
        require(after.pop("savedPackBin",None)==(legacy or current) and after==before,
                f"{seat} original ticket or crew history changed")
    return dict(imported=imported,retained=unchanged,noSelection=still_open)


def run(root, sessions, native):
    pending,archive = root/"pack-choices", root/"pack-choices.rc30"
    require(not (pending.exists() and archive.exists()),"Resolve duplicate legacy label folders before continuing")
    with closing(sessions.db()) as db:
        claimed = dict(db.execute("SELECT seat,issue FROM attempts"))
    labels=inventory(pending,claimed)
    seats=list(sessions.config["grants"])
    install,records=preflight(seats,claimed,labels,native)
    compile_existing(install,native)
    results=apply_records(records,native)
    if pending.exists():
        # Retire the inputs only after every read-back. A retry reuses already committed matches.
        require(inventory(pending,claimed)==labels,"Label inputs changed during conversion")
        pending.rename(archive)
    summary=dict(utc=datetime.now(timezone.utc).isoformat(),total=len(seats),compiled=install,
                 unused=len(seats)-len(claimed),files=len(labels),**results)
    with (root/"choice-import.jsonl").open("a",encoding="utf8") as log:
        log.write(json.dumps(summary)+"\n")
    print("Hilltop choice upgrade verified",json.dumps(summary),flush=True)
