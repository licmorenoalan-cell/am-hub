"""Supervised Mis Comprobantes acquisition contract for a supported CUA operator.

No browser transport is embedded here. The caller executes only an explicitly
authorized action via the supported visible operator surface and supplies the
actual next observation. Neither an observation nor this contract is a live
authorization, authentication proof, scheduler, or filing operation.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
import json
import re
from urllib.parse import urlsplit

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_iva_prefiling_readiness import SCOPE_NAME, decode_prefiling_scope
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_mc_capture_review import _window, _workbook, _query, QUERY_FORMAT, LIMIT, MAX_MANIFEST, HOLD
from am_hub_fiscal_onboarding import validate_cuit
from scripts import fiscal_capture_mc_handoff as handoff

SURFACE = "CUA_OPERATOR_VISIBLE"
VERSION = "2.2.7"
HOST = "fes.afip.gob.ar"
SIDES = ("ventas", "compras")
BUTTONS = {"ventas":"#btnEmitidos","compras":"#btnRecibidos"}
VIEWS = {"ventas":"Comprobantes Emitidos","compras":"Comprobantes Recibidos"}
LABELS = {"ventas":"Emisor","compras":"Receptor"}
FILTERS = ("#fechaEmision","#cuitConsultada","#buscarComprobantes")
RESULTS = ("#tabResultados","#tablaDataTables_wrapper","#tablaDataTables")
COMMON = {"surface","tab","url","at","session_state","authenticated_owner","represented_owner","version","kind"}
COUNT = re.compile(r"Mostrando registros (?:del )?([0-9.]+) al ([0-9.]+) de un total de ([0-9.]+)(?: registros)?\Z")


class WindowInactive(ValueError):
    pass


def need(value):
    if not value:
        raise ValueError("unverified_mc_operator_observation")


def encoded(data):
    return json.dumps(data,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()


def digest(data):
    return sha256(data).hexdigest()


def _origin(url):
    if not isinstance(url,str):
        return False
    p=urlsplit(url)
    return (p.scheme=="https" and p.hostname==HOST and p.port in (None,443)
            and p.username is None and p.password is None
            and p.path.startswith("/mcmp/") and not p.fragment)


def _dt(value):
    need(isinstance(value,str) and len(value)<=40)
    dt=datetime.fromisoformat(value)
    need(dt.utcoffset() is not None)
    return dt


def _total(text):
    need(isinstance(text,str) and len(text)<160)
    m=COUNT.fullmatch(" ".join(text.split()))
    need(m is not None)
    def number(s):
        need(bool(re.fullmatch(r"(?:0|[1-9]\d{0,4}|[1-9]\d{0,2}(?:\.\d{3})+)",s)))
        return int(s.replace(".",""))
    first,last,total=map(number,m.groups())
    need(0<=total<=20000 and ((first==last==total==0) or 1<=first<=last<=total))
    return total


@dataclass(frozen=True)
class Action:
    """An allowlisted visible CUA action, not a command executed by Python."""
    action: str
    selector: str = ""
    label: str = ""


class SupervisedMC:
    def __init__(self, case_dir, source_dir, *, scope_pin, approved_windows, operator_role,
                 surface, now=None):
        self.phase="stopped"
        self.stage="invalid_or_unavailable_operator_scope"
        self.live=now is None
        self._clock=lambda:datetime.now(TZ)
        self.sources={}
        self.pins={}
        self.tab=None
        self.last=None
        self.side_index=0
        self._day=None
        try:
            if surface!=SURFACE:
                self.stage="unsupported_operator_surface"
                return
            need(operator_role=="admin_general")
            self.case_dir=handoff._private_folder(case_dir)
            self.source_dir=handoff._private_folder(source_dir)
            self.scope_raw=read_private(self.case_dir,SCOPE_NAME,limit=MAX_MANIFEST)
            need(scope_pin==digest(self.scope_raw))
            self.scope=decode_prefiling_scope(self.scope_raw)
            self.owner=self.scope.owner
            need(validate_cuit(self.owner)==self.owner)
            instant=self._instant(now)
            self._day=instant.astimezone(TZ).date()
            self.start,self.through,end=_window(self.scope.period,self._day)
            # Only the observed Mes Pasado control is supported. No custom
            # date widget manipulation or arithmetic fallback for older periods.
            previous=(self._day.replace(day=1)-timedelta(days=1)).strftime("%Y-%m")
            need(self.scope.period==previous and self.through==end)
            need(isinstance(approved_windows,dict) and set(approved_windows)=={"read","download"})
            self.windows={}
            for op,w in approved_windows.items():
                need(isinstance(w,dict) and set(w)=={"from","until"})
                a,b=_dt(w["from"]),_dt(w["until"])
                need(a<=b and b-a<=handoff.MAX_WINDOW)
                if not a<=instant<=b:
                    raise WindowInactive()
                self.windows[op]=(a,b)
            self.approved={op:dict(value) for op,value in approved_windows.items()}
            self.phase="menu"
            self.stage="waiting_operator_menu"
        except WindowInactive:
            self.stage="operator_approval_window_inactive"
        except Exception:
            # No file path, CUIT, raw DOM or private errors in public status.
            pass

    def _instant(self, override):
        now=self._clock() if override is None else override
        need(isinstance(now,datetime) and now.utcoffset() is not None)
        return now

    def _stop(self,stage):
        self.phase="stopped"
        self.stage=stage
        return None

    @property
    def side(self):
        return SIDES[self.side_index]

    def status(self):
        return dict(mode="MC_SUPERVISED_OPERATOR_CONTRACT",stage=self.stage,disposition="HOLD",
                    source_session_operator_attested_only=True,approval_operator_attested_only=True,
                    supported_driver_embedded=False,**HOLD)

    def _window_ok(self, op, instant):
        start,end=self.windows[op]
        if not (start<=instant<=end and instant.astimezone(TZ).date()==self._day):
            raise WindowInactive()

    def _common(self,o,extra,instant,op):
        need(type(o) is dict and set(o)==COMMON|extra and o["surface"]==SURFACE)
        need(o["session_state"]=="authenticated_observed" and _origin(o["url"]) and o["version"]==VERSION)
        need(type(o["tab"]) is str and 0<len(o["tab"])<=128)
        if self.tab is None:
            self.tab=o["tab"]
        need(o["tab"]==self.tab)
        need(validate_cuit(o["authenticated_owner"])==o["authenticated_owner"]
             and o["represented_owner"]==self.owner)
        if hasattr(self,"authenticated_owner"):
            need(o["authenticated_owner"]==self.authenticated_owner)
        at=_dt(o["at"])
        self._window_ok(op,instant)
        self._window_ok(op,at)
        need(at<=instant and (self.last is None or self.last<=at))
        self.last=at
        return at

    @staticmethod
    def _controls(o,expected):
        need(type(o) is dict and set(o)==set(expected)
             and all(type(o[k]) is int and o[k]==1 for k in expected))

    def _range(self,o):
        need(o["view"]==VIEWS[self.side] and o["owner_filter"]==LABELS[self.side]
             and o["owner_filter_value"]==self.owner and o["extra_filters"] is False)
        return (o["from_date"]==self.start.strftime("%d/%m/%Y") and
                o["through_date"]==self.through.strftime("%d/%m/%Y"))

    def observe(self, observation, *, now=None):
        """Return next safe visible step or None/HOLD; actual action is external.

        A blocked/expired/unsupported surface stops immediately, never retries.
        Only after the operator has executed the previous returned action may
        they submit the next actual visible observation.
        """
        if self.phase in ("stopped","complete"):
            return None
        try:
            instant=self._instant(now)
            if self.live and now is not None:
                return self._stop("unsupported_clock_override")
            if type(observation) is dict and observation.get("session_state") in {"expired","login","mfa","captcha"}:
                return self._stop("session_paused_operator_reported")
            if type(observation) is dict and observation.get("session_state")!="authenticated_observed":
                return self._stop("unsupported_or_blocked_surface")
            if self.phase=="menu":
                at=self._common(observation,{"controls"},instant,"read")
                need(observation["kind"]=="menu")
                self._controls(observation["controls"],[BUTTONS[self.side]])
                if self.side_index==0:
                    self.authenticated_owner=observation["authenticated_owner"]
                    self.session_at=at.isoformat()
                self.phase="filters"
                self.stage="waiting_operator_filters"
                return Action("click",BUTTONS[self.side])
            if self.phase=="filters":
                self._common(observation,{"controls","view","owner_filter","owner_filter_value","extra_filters",
                                          "from_date","through_date"},instant,"read")
                need(observation["kind"]=="filters")
                self._controls(observation["controls"],FILTERS)
                if not self._range(observation):
                    self.phase="picker"
                    self.stage="waiting_operator_date_picker"
                    return Action("click","#fechaEmision")
                self.phase="results"
                self.stage="waiting_operator_results"
                return Action("click","#buscarComprobantes")
            if self.phase=="picker":
                self._common(observation,{"visible_mes_pasado_count"},instant,"read")
                need(observation["kind"]=="picker" and type(observation["visible_mes_pasado_count"]) is int
                     and observation["visible_mes_pasado_count"]==1)
                self.phase="filters_after_picker"
                self.stage="waiting_operator_filters"
                return Action("click_visible_label",label="Mes Pasado")
            if self.phase=="filters_after_picker":
                self._common(observation,{"controls","view","owner_filter","owner_filter_value","extra_filters",
                                          "from_date","through_date"},instant,"read")
                need(observation["kind"]=="filters")
                self._controls(observation["controls"],FILTERS)
                need(self._range(observation))
                self.phase="results"
                self.stage="waiting_operator_results"
                return Action("click","#buscarComprobantes")
            if self.phase=="results":
                at=self._common(observation,{"controls","view","owner_filter","owner_filter_value","extra_filters",
                    "from_date","through_date","total_text","availability_text","visible_excel_count"},instant,"read")
                need(observation["kind"]=="results")
                self._controls(observation["controls"],RESULTS)
                need(self._range(observation))
                need(type(observation["availability_text"]) is str and
                     "hasta el día de ayer inclusive" in observation["availability_text"].casefold())
                count=_total(observation["total_text"])
                if not (type(observation["visible_excel_count"]) is int and observation["visible_excel_count"]==1):
                    return self._stop("native_excel_control_unavailable")
                self._window_ok("download",instant)
                self.query=dict(format=QUERY_FORMAT,owner=self.owner,represented_owner=self.owner,
                    source="Mis Comprobantes",view=VIEWS[self.side],version=VERSION,role=self.side,
                    period=self.scope.period,observed_on=self._day.isoformat(),from_date=self.start.isoformat(),
                    through_date=self.through.isoformat(),owner_filter=LABELS[self.side],extra_filters=False,
                    availability="hasta_el_dia_de_ayer_inclusive",export_method="native_excel",row_count=count)
                self.query_at=at.isoformat()
                self.phase="download"
                self.stage="waiting_operator_native_excel"
                return Action("click_visible_button",label="Excel")
            if self.phase=="download":
                # Explicit blocked native export is a hard stop. No URL
                # reconstruction, CSV fallback, retry or alternative driver.
                if observation.get("download_status") in ("blocked","unsupported","cancelled"):
                    return self._stop("native_download_blocked_or_unavailable")
                at=self._common(observation,{"download_status","name","sha256","native_event_observed",
                    "event_at","path_available","new_local_file_observed","original_size"},instant,"download")
                need(observation["kind"]=="download" and observation["download_status"]=="downloaded_native_excel"
                     and observation["native_event_observed"] is True
                     and type(observation["path_available"]) is bool
                     and type(observation["new_local_file_observed"]) is bool)
                # A supported CUA event may have a null driver download path.
                # In that case require independent observation of the new
                # actual local original, not a guessed/pre-existing filename.
                need(observation["path_available"] or observation["new_local_file_observed"])
                event_at=_dt(observation["event_at"])
                self._window_ok("download",event_at)
                need(_dt(self.query_at)<=event_at<=at)
                name=observation["name"]
                need(type(name) is str and name.lower().endswith(".xlsx") and name==Path(name).name)
                need(name.casefold() not in {s["name"].casefold() for s in self.sources.values()})
                payload=read_private(self.source_dir,name,limit=LIMIT)
                pin=digest(payload)
                need(type(observation["original_size"]) is int and observation["original_size"]==len(payload)
                     and observation["sha256"]==pin and pin not in self.pins.values())
                try:
                    _query(encoded(self.query),owner=self.owner,side=self.side,period=self.scope.period,
                           observed_on=self._day,start=self.start,through=self.through)
                    _workbook(payload,owner=self.owner,side=self.side,start=self.start,through=self.through,count=self.query["row_count"])
                except Exception:
                    return self._stop("native_capture_unverified")
                self.sources[self.side]=dict(name=name,query=self.query,queried_at=self.query_at,downloaded_at=at.isoformat())
                self.pins[self.side]=pin
                if self.side_index==0:
                    self.side_index=1
                    self.phase="menu"
                    self.stage="waiting_operator_menu"
                    # No guessed back URL; reobserve the legitimate menu.
                    return Action("observe_official_menu")
                self.phase="complete"
                self.stage="native_pair_ready_for_handoff"
                return None
            return self._stop("invalid_or_unavailable_operator_observation")
        except WindowInactive:
            return self._stop("operator_approval_window_inactive")
        except Exception:
            return self._stop("invalid_or_unavailable_operator_observation")

    def finish(self, *, now=None, retain=False):
        """Use existing strict native receiver, never fabricate fiscal evidence."""
        if self.phase!="complete":
            return self.status()
        try:
            need(type(retain) is bool)
            instant=self._instant(now)
            if self.live and now is not None:
                self._stop("unsupported_clock_override")
                return self.status()
            self._window_ok("read",instant); self._window_ok("download",instant)
            need(read_private(self.case_dir,SCOPE_NAME,limit=MAX_MANIFEST)==self.scope_raw)
            for side in SIDES:
                need(digest(read_private(self.source_dir,self.sources[side]["name"],limit=LIMIT))==self.pins[side])
            packet=encoded(dict(format=handoff.FORMAT,scope_sha256=digest(self.scope_raw),period=self.scope.period,
                       operator_role="admin_general",approved_windows=self.approved,
                       session_observation=dict(state="authenticated_observed",observed_at=self.session_at,
                                                authenticated_owner=self.authenticated_owner,represented_owner=self.owner),
                       sources=self.sources))
            # Existing receiver checks the original SHA pin supplied from the
            # exact observed download as well as its own physical parser.
            result=handoff.receive(self.case_dir,self.source_dir,packet,now=None if self.live else instant,
                                   retain=retain,expected_original_pins=self.pins)
            self.stage=result["stage"]
            return result
        except WindowInactive:
            self._stop("operator_approval_window_inactive")
            return self.status()
        except Exception:
            self._stop("invalid_or_unavailable_operator_handoff")
            return self.status()
