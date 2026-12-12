"""The vendor web service and database ports are private in the cloud image."""
from pathlib import Path

cpf = Path("/usr/irissys/iris.cpf")
settings = cpf.read_bytes()
for old, new in [
    (b"\nWebServer=1\n", b"\nWebServer=0\n"),
    (b"\nDefaultPortBindAddress=\n", b"\nDefaultPortBindAddress=127.0.0.1\n"),
    # The organizer allocates 2 GB per warehouse. Avoid sizing the three main
    # pools from all the RAM on its shared cluster node.
    (b"\nglobals=0,0,0,0,0,0\n", b"\nglobals=0,0,256,0,0,0\n"),
    (b"\nroutines=0\n", b"\nroutines=64\n"),
    (b"\ngmheap=0\n", b"\ngmheap=98304\n"),
]:
    if settings.count(old) != 1:
        raise ValueError(f"Unexpected base image setting: {old.strip()!r}")
    settings = settings.replace(old, new)
cpf.write_bytes(settings)
