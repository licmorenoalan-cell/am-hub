"""Compose the archive index from exact operator-selected existing files.

Only called after the independently reviewed already-filed observation. This
is a name-to-pin bridge; it neither authenticates a tax filing nor asserts
payment, mailbox delivery, or permission to perform an external action.
"""
from dataclasses import dataclass, field
from datetime import date
import re

from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_capture_selection import _Selections, _need
from am_hub_fiscal_iva_documentary_lifecycle import ADDRESS, MAX_MAIL

FORMAT="AMHUB-IVA-ARCHIVE-SELECTION-1"


@dataclass(frozen=True,repr=False)
class ArchiveSelection:
    index: dict = field(repr=False)
    _reader: _Selections = field(repr=False)

    def recheck(self):
        self._reader.recheck()


def assemble_archive_selection(archive_dir, selection_raw, *, scope_sha256, today,
                               reported_status, reserved_pins):
    """Compose in memory; fail closed before reading any archive if not filed."""
    _need(reported_status=="already_filed" and type(today) is date and archive_dir is not None)
    obj=read_unique_json(selection_raw)
    _need(type(obj) is dict and set(obj)=={"format","scope_sha256","reference","observed_on","files","mail"}
          and obj["format"]==FORMAT and obj["scope_sha256"]==scope_sha256
          and type(obj["reference"]) is str and re.fullmatch(r"[0-9]{1,32}",obj["reference"]))
    obs=date.fromisoformat(obj["observed_on"])
    _need(obs.isoformat()==obj["observed_on"] and obs<=today)
    files=obj["files"]
    _need(type(files) is dict and {"ddjj","acuse"}<=set(files)<={"ddjj","acuse","payment","vep","sct_movement"}
          and all(type(v) is str and v.lower().endswith(".pdf") for v in files.values()))
    mail=obj["mail"]
    if mail is not None:
        _need(type(mail) is dict and set(mail)=={"folder","sender","recipient","file","folder_review"}
              and mail["folder"] in ("drafts","sent")
              and all(type(mail[k]) is str and re.fullmatch(ADDRESS,mail[k]) for k in ("sender","recipient"))
              and type(mail["file"]) is str and mail["file"].lower().endswith(".eml")
              and type(mail["folder_review"]) is str)
    reader=_Selections()
    reader.pins.update(reserved_pins)
    refs={}
    for role in ("ddjj","acuse","payment","vep","sct_movement"):
        if role in files:
            _,refs[role]=reader.read(archive_dir,files[role],extension=".pdf")
    bound_mail=None
    if mail is not None:
        _,review=reader.read(archive_dir,mail["folder_review"])
        _,msg=reader.read(archive_dir,mail["file"],limit=MAX_MAIL,extension=".eml")
        bound_mail={**mail,"file":msg,"folder_review":review}
    reader.recheck()
    return ArchiveSelection(dict(scope_sha256=scope_sha256,reference=obj["reference"],
               observed_on=obj["observed_on"],files=refs,mail=bound_mail),reader)
