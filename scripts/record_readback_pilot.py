"""Record the one supervised reader's status in a separate private pilot receipt."""
from hashlib import sha256
import json
import os
from pathlib import Path
import stat

READER_SHA = "4aff302ccb9dcdcbb515b3f4c8114744aaef82c110451afac3ff8483ddd59a84"
RESULT_NAME = "Resultado de lectura.txt"
RECEIPT_NAME = "Constancia local de lectura.json"


def _read(fd, name, limit):
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as file:
        info = os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise ValueError("No se admite evidencia fuera del registro privado.")
        raw = file.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Formato de evidencia no admitido.")
    return raw


def record(root, reader_sha):
    if reader_sha != READER_SHA:
        raise ValueError("Huella de lector fuera del piloto.")
    root = Path(root)
    if not root.is_absolute() or root.resolve() != root:
        raise ValueError("La carpeta debe ser local y privada.")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("La carpeta debe ser local y privada.")
        raw = _read(fd, RESULT_NAME, 128)
        if raw != b"readback_verified exit=0\n":
            # No receipt, authorization or exception output derived from an
            # unverified result. Never request another write/read as a retry.
            return "requires_review"
        evidence = json.dumps({"schema":"am-hub-supervised-pilot-readback-v1",
                               "status":"verified_existing_draft", "exit":0,
                               "reader_sha256":reader_sha, "output_sha256":sha256(raw).hexdigest(),
                               "provenance":"operator-supervised-local-result-not-signed",
                               "fiscal_effect":"none", "retry_create":False},sort_keys=True).encode()+b"\n"
        temp = ".readback-receipt-" + os.urandom(12).hex()
        with os.fdopen(os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600,dir_fd=fd),"wb") as out:
            out.write(evidence)
            out.flush()
            os.fsync(out.fileno())
        try:
            try:
                os.link(temp,RECEIPT_NAME,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
            except FileExistsError:
                if _read(fd,RECEIPT_NAME,1024) != evidence:
                    raise ValueError("La constancia local existente no coincide.")
                return "already_recorded"
        finally:
            os.unlink(temp,dir_fd=fd)
        return "recorded"
    finally:
        os.close(fd)
