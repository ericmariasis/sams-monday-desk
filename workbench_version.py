"""Verify the SCO Workbench version endpoint using the disposable contest analyst."""

import json

from supplier_analytics import ANALYST
from verify_iris import literal, session
from verify_rest import docker


VERSION_TABLE = "SC_Core.Version"


def native(sco, commands):
    result = session(sco, "\n".join([*commands, 'write !,"VB_COMPLETE",!', "halt"]) + "\n")
    lines = result.stdout.splitlines()
    if result.returncode or "VB_COMPLETE" not in lines or any(line.startswith("VB_ERROR|") for line in lines):
        failure = next((line[9:] for line in lines if line.startswith("VB_ERROR|")), "no completion marker")
        raise RuntimeError(f"Version metadata query failed: {failure[:120]}")
    return [line[8:] for line in lines if line.startswith("VB_DATA|")]


def version_status(workbench):
    # Use the installed Workbench account and normal HTTP endpoint. Password stays in its container.
    code = """const e=process.env;
    const url='http://'+e.SCO_HOST+':'+e.SCO_WEB_PORT+'/api/'+encodeURIComponent(e.SCO_NAMESPACE)+'/scdata/v1/backend-version';
    fetch(url,{headers:{Accept:'text/plain',Authorization:'Basic '+Buffer.from(e.SCO_USER+':'+e.SCO_PASSWORD).toString('base64')},
    signal:AbortSignal.timeout(10000)}).then(async r=>{const s=(await r.text()).trim();
    console.log(JSON.stringify({status:r.status,version:/^[0-9.]+$/.test(s)?s:null,
    denied:r.status===500&&/SQLCODE:\\s*-99\\b/i.test(s)}))}).catch(()=>process.exit(1))"""
    return json.loads(docker("exec", workbench, "node", "-e", code))


def set_version_grant(sco, grant):
    sql = ("GRANT SELECT ON " + VERSION_TABLE + " TO " + ANALYST if grant else
           "REVOKE SELECT ON " + VERSION_TABLE + " FROM " + ANALYST)
    native(sco, ['set rs=##class(%SQL.Statement).%ExecDirect(,' + literal(sql) + ')',
                 'if rs.%SQLCODE<0 write !,"VB_ERROR|SQLCODE ",rs.%SQLCODE,! halt'])


def ensure_version(sco, workbench):
    """Grant the single metadata read required by Workbench 1.7.3's authenticated startup check."""
    result = version_status(workbench)
    if result.get("status") == 200 and result.get("version") == "1.7.3":
        return
    if not result.get("denied"):
        raise RuntimeError(f"SCO version GET returned HTTP {result['status']} without the expected version.")
    # Confirm the class-to-table mapping before granting a privilege on the disposable analyst.
    check = native(sco, [
        'set rs=##class(%SQL.Statement).%ExecDirect(,"SELECT CLASSNAME FROM INFORMATION_SCHEMA.TABLES '
        "WHERE TABLE_SCHEMA='SC_Core' AND TABLE_NAME='Version'" + '")',
        'if rs.%Next() write !,"VB_DATA|",rs.%GetData(1),!',
        'set p=$system.SQL.Security.CheckPrivilege(' + literal(ANALYST) + ',1,' + literal(VERSION_TABLE) + ',"s")',
        """if (p'=0)&&(p'=1) write !,"VB_ERROR|could not confirm existing grant",! halt""",
        'write !,"VB_DATA|",p,!',
    ])
    if check != ["SC.Core.Version", "0"]:
        raise RuntimeError("Could not confirm that the analyst needs SELECT on the native SCO version table.")
    set_version_grant(sco, True)
    verified = False
    try:
        result = version_status(workbench)
        verified = result.get("status") == 200 and result.get("version") == "1.7.3"
        if not verified:
            raise RuntimeError("The version check still failed after granting the metadata read.")
        print(f"Verified real SCO version 1.7.3 using SELECT on {VERSION_TABLE}.", flush=True)
    finally:
        if not verified:
            set_version_grant(sco, False)
