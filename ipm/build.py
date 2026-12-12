"""Build the private local IPM archive. No container, registry, or network connection is used."""
import argparse
import ast
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import tarfile
from xml.etree import ElementTree

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
NAME="crunchco-hilltop"
VERSION="1.0.3"
PY="python/crunchco_hilltop_v1/"


def assets():
    files={"module.xml":(HERE/"module.xml").read_bytes(),
           "src/cls/CrunchCo/Hilltop.cls":(HERE/"src/cls/CrunchCo/Hilltop.cls").read_bytes(),
           PY+"__init__.py":b'"""Embedded Python for the private CrunchCo Hilltop exercise."""\n',
           "src/cls/CrunchCo/HilltopCheck.cls":(HERE/"src/cls/CrunchCo/HilltopCheck.cls").read_bytes(),
           PY+"audit.py":(HERE/"audit.py").read_bytes(),
           PY+"score.py":(HERE/"score.py").read_bytes(),
           PY+"incoming_stock.sql":(ROOT/"incoming_stock.sql").read_bytes(),
           PY+"runtime.py":(HERE/"runtime.py").read_bytes(),
           PY+"dashboard.py":(HERE/"dashboard.py").read_bytes(),
           PY+"bootstrap/prepare.py":(HERE/"prepare.py").read_bytes(),
           PY+"bootstrap/crew-reports.json":(ROOT/"data/inspection/crew-reports.json").read_bytes(),
           PY+"APPLICATION-LICENSE.txt":(ROOT/"LICENSE").read_bytes(),
           PY+"DATA-LICENSE.txt":(ROOT/"data/LICENSE").read_bytes(),
           PY+"DATA-NOTES.txt":("Inventory, reference data, recipes and open order lines derive from the organizers' contest dataset.\n"
                                 "https://github.com/isc-chlangle/sc-developer-contest-setup/tree/90f15b90705043aab2cd79092db925acc3604a62/dataset\n"
                                 "Two synthetic warehouse crew reports illustrate receiving and inspection decisions. "
                                 "No people were contacted and no product was harmed.\n").encode()}
    for name in ("contest_fetch.py","contest_fixtures.py","data/contest-lock.json","data/recovery/extract.py"):
        files[PY+"bootstrap/"+name]=(ROOT/name).read_bytes()
    for name in ("expiry_lots.sql","supplier_receipts.sql"):
        files[PY+name]=(ROOT/name).read_bytes()
    with (ROOT/"data/weather/KCXY.csv").open(encoding="utf-8",newline="") as source:
        files[PY+"KCXY.json"]=json.dumps(list(csv.DictReader(source)),separators=(",",":")).encode()
    files[PY+"WEATHER-NOTES.md"]=(ROOT/"data/weather/README.md").read_bytes()
    # Reuse the same order projection as the browser. No CSVs or serialized
    # order book are loaded or included when constructing this archive.
    s=(ROOT/"recovery_data.py").read_text(encoding="utf-8")
    nodes=[n for n in ast.parse(s).body if isinstance(n,ast.FunctionDef) and n.name in {"rows","order_snapshot"}]
    files[PY+"bootstrap/order_book.py"]=("import csv\nfrom pathlib import Path\nDATA=Path(__file__).parent/'data'\n\n"+
                                          "\n\n".join(ast.get_source_segment(s,n) for n in nodes)+"\n").encode()
    for name in ("HumidityIssue","HumidityReading","InspectionDecision","InspectionReportEvent","InspectionChange"):
        files["src/cls/Holiday/"+name+".cls"]=(ROOT/"src/Holiday"/(name+".cls")).read_bytes()
    for name in ("order_recovery","receiving_queue","inspection_impact"):
        s=(ROOT/(name+".py")).read_text(encoding="utf8")
        for local in ("order_recovery","receiving_queue"):
            s=s.replace("from "+local+" import ", "from ."+local+" import ")
        files[PY+name+".py"]=s.encode()
    # Use the original native report implementation; leave unrelated REST-only imports out of this module.
    s=(ROOT/"inspection_iris.py").read_text(encoding="utf8")
    tree=ast.parse(s)
    keep=[n for n in tree.body if isinstance(n,(ast.Import,ast.ImportFrom,ast.Assign))
          or isinstance(n,ast.FunctionDef) and n.name in {"crew_report","_issue_record","reconcile_legacy_counted_releases"}]
    files[PY+"inspection_iris.py"]=("\n\n".join(ast.get_source_segment(s,n) for n in keep)+"\n").encode()
    return {k:v.replace(b"\r\n",b"\n") for k,v in files.items()}


def build(out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    files=assets()
    manifest=ElementTree.fromstring(files["module.xml"]).find(".//Module")
    assert manifest.findtext("Name")==NAME and manifest.findtext("Version")==VERSION
    tree=out/"module"
    if tree.exists() and any(f.relative_to(tree).as_posix() not in files for f in tree.rglob("*") if f.is_file()):
        raise ValueError("The build module directory contains unrelated files. Choose another output directory.")
    archive=out/f"{NAME}-{VERSION}.tgz"
    with archive.open("wb") as target, gzip.GzipFile(filename="",mode="wb",fileobj=target,mtime=0,compresslevel=9) as gz:
        with tarfile.open(fileobj=gz,mode="w|",format=tarfile.USTAR_FORMAT) as tar:
            for key in sorted(files):
                path=tree/key;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(files[key])
                info=tarfile.TarInfo(key);info.size=len(files[key]);info.mode=0o644;info.mtime=0
                tar.addfile(info,io.BytesIO(files[key]))
    digest=hashlib.sha256(archive.read_bytes()).hexdigest()
    (out/(archive.name+".sha256")).write_bytes(f"{digest}  {archive.name}\n".encode("ascii"))
    print(f"{archive} ({len(files)} files)\nSHA-256 {digest}")
    return archive


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    build(p.parse_args().output)
