"""Ingress UI and optional bearer-authenticated local REST API."""

import hmac
import json
import logging
import os
import signal
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from controller import ControlError, Controller, HomeAssistant, temperature
from insights import Insights, control_history
from energy import change_comparisons, meter_error
from savings import action_periods, degree_cost
from myuplink import MyUplink
from community import DEFAULT_URL as COMMUNITY_URL, Community, Reporter

LOG = logging.getLogger("nibe_comfort")
STATIC = Path(__file__).parent / "static"
# NIBE_COMMUNITY_URL="" turns the count and the anonymous ping off (development and test copies).
COMMUNITY_BASE = os.environ.get("NIBE_COMMUNITY_URL", COMMUNITY_URL)
COMMUNITY = Community(COMMUNITY_BASE)
LOOP_RETRIES = 3
LOOP_RETRY_SECONDS = 300


class CloudAlarmCache:
    """Fetch optional cloud alarms without holding up Home Assistant views."""

    def __init__(self, myuplink):
        self.myuplink = myuplink
        self.lock = threading.Lock()
        self.result = None
        self.loading = False
        self.last_attempt = None
        self.generation = 0

    def invalidate(self):
        with self.lock:
            self.result = None
            self.last_attempt = None
            self.generation += 1

    def get(self):
        with self.lock:
            now = time.monotonic()
            if not self.loading and (self.last_attempt is None or now - self.last_attempt >= 60):
                self.loading = True
                self.last_attempt = now
                threading.Thread(target=self.load, args=(self.generation,), daemon=True).start()
            return self.result

    def load(self, generation):
        result = None
        try:
            result = self.myuplink.report()
        except (ControlError, OSError, ValueError) as exc:
            LOG.warning("myUplink-larm kunde inte läsas: %s", exc)
        except Exception:
            LOG.exception("Oväntat fel vid läsning av myUplink-larm")
        finally:
            with self.lock:
                if generation == self.generation:
                    self.result = result
                self.loading = False


class AutoAlarmResetMonitor:
    """One-shot 229 reset only after a clear baseline and a complete diagnostic window."""

    def __init__(self, controller, myuplink):
        self.controller = controller
        self.myuplink = myuplink
        self.armed_since = None
        self.last_checked_at = None
        self.observed_alarm = False
        self.last_error = None

    def tick(self):
        diagnostics = self.controller.compressor_diagnostics
        try:
            report = self.myuplink.report()
            if not report.get("configured"):
                self.armed_since = self.last_checked_at = None
                self.observed_alarm = False
                return
            checked_at = report.get("checked_at")
            system_id, device_id = report.get("system_id"), report.get("device_id")
            if (not isinstance(checked_at, (int, float)) or isinstance(checked_at, bool)
                    or not isinstance(system_id, str) or not isinstance(device_id, str)):
                raise ControlError("myUplink gav ingen verifierad system-, enhets- eller kontrolltid.")

            if self.last_checked_at is not None and checked_at - self.last_checked_at > 120:
                diagnostics.auto_reset_block_pending(
                    system_id, device_id, checked_at, "Övervakningen hade en lucka; automatisk kvittering spärrad.",
                )
                self.armed_since = None
                self.observed_alarm = False
            self.last_checked_at = checked_at
            active_229 = [alarm for alarm in report.get("alarms", []) if alarm.get("code") == 229]
            if not active_229:
                diagnostics.auto_reset_cancel_pending(system_id, device_id, checked_at)
                if self.observed_alarm or self.armed_since is None:
                    self.armed_since = checked_at
                self.observed_alarm = False
                self.last_error = None
                return

            self.observed_alarm = True
            if len(active_229) != 1 or active_229[0].get("status") != "Active" or not active_229[0].get("can_reset"):
                for alarm in active_229:
                    diagnostics.auto_reset_block(
                        system_id, device_id, str(alarm.get("id", "invalid")),
                        checked_at, "Endast ett entydigt aktivt larm 229 med verifierat numeriskt ID kan kvitteras.",
                    )
                self.armed_since = None
                return

            alarm = active_229[0]
            alarm_id = alarm["id"]
            if self.armed_since is None or checked_at - self.armed_since < 1800:
                diagnostics.auto_reset_block(
                    system_id, device_id, alarm_id, checked_at,
                    "Larmet var redan aktivt eller saknar 30 minuters verifierad larmfri förhistorik; ingen automatisk kvittering.",
                )
                self.armed_since = None
                return

            first_seen, state = diagnostics.begin_auto_reset(system_id, device_id, alarm_id, checked_at)
            if state != "pending":
                return
            elapsed = checked_at - first_seen
            if elapsed < 600:
                diagnostics.auto_reset_update_pending(
                    system_id, device_id, alarm_id, checked_at,
                    f"Väntar på efterloggning: {max(0, round((600 - elapsed) / 60))} minuter kvar.",
                )
                return

            analysis = diagnostics.analyze_alarm_window(first_seen, checked_at, self.controller.settings())
            if not analysis["ready"]:
                message = f"Automatisk kvittering spärrad: {analysis['reason']}"
                diagnostics.auto_reset_finish(system_id, device_id, alarm_id, checked_at, "blocked", message, analysis)
                self.controller.events.add(
                    "alarm_auto_reset_blocked", message, system_id=system_id, device_id=device_id,
                    notification_id=alarm_id, code=229,
                )
                return
            if self.controller.events.alarm_reset_attempted(system_id, device_id, alarm_id):
                message = "Automatisk kvittering spärrad: en kvittering har redan begärts för detta larm-ID."
                diagnostics.auto_reset_finish(system_id, device_id, alarm_id, checked_at, "blocked", message, analysis)
                return
            if not diagnostics.auto_reset_claim(system_id, device_id, alarm_id, checked_at, analysis):
                return
            summary = " ".join(analysis["recommendations"])
            try:
                result = self.myuplink.reset(
                    alarm_id, self.controller.events, system_id, device_id,
                    automatic=True, analysis_summary=summary,
                )
            except (ControlError, OSError, ValueError) as exc:
                message = f"Engångsbegäran misslyckades; ingen automatisk återförsökning görs: {exc}"
                diagnostics.auto_reset_finish(system_id, device_id, alarm_id, time.time(), "failed", message, analysis)
                LOG.warning("%s", message)
            else:
                message = result["message"]
                diagnostics.auto_reset_finish(system_id, device_id, alarm_id, time.time(), "submitted", message, analysis)
                LOG.warning("Automatisk kvittering begärd för aktivt larm 229; kontrollera pumpen.")
            self.last_error = None
        except (ControlError, OSError, ValueError, TypeError) as exc:
            if str(exc) != self.last_error:
                LOG.warning("Automatisk larmövervakning pausad: %s", exc)
                self.last_error = str(exc)
            self.armed_since = None
            self.observed_alarm = False
        except Exception:
            LOG.exception("Oväntat fel i automatisk larmövervakning")
            self.armed_since = None
            self.observed_alarm = False

    def run(self, stop, interval=60):
        while not stop.is_set():
            self.tick()
            if stop.wait(interval):
                return


def run_control_loop(controller, stop, interval=60, retries=LOOP_RETRIES, retry_seconds=LOOP_RETRY_SECONDS):
    """Run control rounds until stopped. An unexpected error is reported to Home Assistant and retried
    a few times; after that the loop stops and says so instead of leaving stale "Styr" sensors."""
    failures = 0
    while not stop.is_set():
        try:
            controller.tick()
            failures = 0
        except ControlError as exc:
            LOG.warning("%s", exc)
            failures = 0
            # Without a full control round the house temperature is unknown: never keep the heater limited.
            lift_aux_limit(controller, "styrningen saknar aktuella värden", outage=True)
        except Exception:
            failures += 1
            final = failures > retries
            LOG.exception("Oväntat fel i styrloopen (%s av %s)", failures, retries + 1)
            message = ("Styrloopen har stoppats efter upprepade interna fel. Starta om tillägget och granska loggen."
                       if final else f"Internt fel. Försöker igen om {round(retry_seconds / 60)} minuter "
                       f"(försök {failures} av {retries}).")
            with controller.lock:
                controller.status = {"error_message": message, "message": "Styrloopen stoppad." if final else "Styrloopen pausad.",
                                     "stopped": True}
            lift_aux_limit(controller, "internt fel i styrloopen")
            try:
                controller.events.add("fatal", message)
            except (OSError, sqlite3.Error):
                LOG.exception("Kunde inte spara felet i ändringsloggen")
            try:
                config = controller.settings()
                controller.notify("NIBE Comfort: internt fel", f"{message} Pumpen behåller sin nuvarande kurvförskjutning.",
                                  config, create=True)
                controller.publish(controller.snapshot(), config)
            except Exception:  # Home Assistant may be the problem; the log above already has the error
                LOG.exception("Kunde inte rapportera felet till Home Assistant")
            if final:
                # The control loop is stopped, but an outstanding heater restore still needs retries.
                while controller.aux_limited is True and not stop.wait(300):
                    try:
                        with controller.lock:
                            report = controller.aux_limit_step(controller.ha.states(), time.time(), {}, {}, True)
                        if report.get("error"):
                            LOG.warning("%s", report["error"])
                    except Exception:
                        LOG.exception("Elpatronens återställning väntar efter internt fel; kontrollera pumpen")
                return
            stop.wait(retry_seconds)
            continue
        stop.wait(interval)


def lift_aux_limit(controller, reason, timeout=None, outage=False):
    """Best effort: a failure here must never stop the loop or the shutdown. With outage, a short
    loss of values keeps the limit (see AUX_OUTAGE_GRACE_SECONDS)."""
    try:
        if not controller.lock.acquire(timeout=3):
            LOG.error("Kunde inte påbörja återställning av elpatronen: styrningen är upptagen. Kontrollera pumpen.")
            return
        try:
            if outage:
                error = controller.lift_aux_limit_after_outage(reason)
            elif timeout is None:
                error = controller.lift_aux_limit(reason)
            else:
                error = controller.lift_aux_limit(reason, timeout=timeout)
            if error:
                LOG.warning("%s", error)
        finally:
            controller.lock.release()
    except Exception:
        LOG.exception("Kunde inte återställa elpatronens max eltillsats")


def read_json(handler, limit=1024):
    """The request body as JSON, or {} when it is empty or larger than the limit."""
    length = int(handler.headers.get("Content-Length", "0"))
    return json.loads(handler.rfile.read(length)) if 0 < length <= limit else {}


def handler_for(controller, api_token=None, insights=None, myuplink=None):
    if myuplink is None:
        myuplink = MyUplink({})
    if insights is None:
        insights = Insights(controller.ha, getattr(controller, "data_dir", None))
    insights.fireplace_provider = controller.fireplace_observations
    cloud_alarms = CloudAlarmCache(myuplink)
    if getattr(controller, "preheat_provider", 1) is None:
        controller.preheat_provider = insights.control_preheat
    if getattr(controller, "habit_provider", 1) is None:
        controller.habit_provider = insights.control_habits

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(20)

        def log_message(self, format_string, *args):
            LOG.info("%s %s", self.address_string(), format_string % args)

        def respond(self, status, value, content_type="application/json; charset=utf-8"):
            body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode() if isinstance(value, (dict, list)) else value
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'self'")
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            if api_token is None and self.client_address[0] != "172.30.32.2":
                self.respond(403, {"error": "Använd Home Assistants ingress för webbgränssnittet."})
                return False
            if api_token is not None:
                supplied = self.headers.get("Authorization", "").encode()
                if not hmac.compare_digest(supplied, f"Bearer {api_token}".encode()):
                    self.respond(401, {"error": "Giltig Bearer-token krävs."})
                    return False
            # Browsers cannot submit cross-origin settings using a simple form.
            if self.command == "PUT" and self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                self.respond(415, {"error": "Content-Type application/json krävs."})
                return False
            return True

        def do_GET(self):
            if not self.authorized():
                return
            path = urlsplit(self.path).path
            try:
                if path == "/api/settings":
                    self.respond(200, controller.settings())
                elif path == "/api/test":
                    self.respond(200, controller.test_status())
                elif path == "/api/version":
                    self.respond(200, {"version": os.environ.get("NIBE_COMFORT_VERSION", "dev")})
                elif path == "/api/community":
                    self.respond(200, {"community": COMMUNITY.get()})
                elif path == "/api/status":
                    self.respond(200, controller.snapshot())
                elif path == "/api/discovery":
                    selected = parse_qs(urlsplit(self.path).query, keep_blank_values=True).get("offset_entity")
                    if selected is not None and len(selected) != 1:
                        raise ControlError("Ange högst en kurvförskjutningsentitet.")
                    self.respond(200, controller.ha.discover(selected[0] if selected and selected[0] else None))
                elif path == "/api/overview":
                    self.respond(200, insights.overview(controller.settings(), cloud_alarms.get()))
                elif path == "/api/alarms":
                    self.respond(200, insights.alarms(controller.settings(), cloud_alarms.get()))
                elif path == "/api/compressor-diagnostics":
                    values = parse_qs(urlsplit(self.path).query, keep_blank_values=True).get("hours", ["72"])
                    if len(values) != 1 or values[0] not in ("6", "24", "72"):
                        self.respond(400, {"error": "Välj 6, 24 eller 72 timmar."})
                        return
                    report = controller.compressor_diagnostics.report(int(values[0]))
                    report["auto_reset_enabled"] = bool(getattr(controller, "auto_reset_enabled", False))
                    self.respond(200, report)
                elif path == "/api/hot-water-monitor":
                    values = parse_qs(urlsplit(self.path).query, keep_blank_values=True).get("hours", ["72"])
                    if len(values) != 1 or values[0] not in ("24", "72", "168"):
                        self.respond(400, {"error": "Välj 24, 72 eller 168 timmar."})
                        return
                    report = controller.compressor_diagnostics.hot_water_monitor(int(values[0]))
                    report["price_control_enabled"] = controller.settings()["hot_water_price_enabled"]
                    self.respond(200, report)
                elif path == "/api/myuplink/alarms":
                    self.respond(200, myuplink.report())
                elif path == "/api/myuplink/discovery":
                    self.respond(200, myuplink.discovery())
                elif path == "/api/hotwater":
                    self.respond(200, insights.hot_water(controller.settings()))
                elif path == "/api/auxiliary":
                    self.respond(200, insights.auxiliary(controller.settings()))
                elif path == "/api/sources":
                    self.respond(200, insights.sources(controller.settings()))
                elif path == "/api/savings":
                    values = parse_qs(urlsplit(self.path).query, keep_blank_values=True).get("days", ["30"])
                    if len(values) != 1 or not values[0].isascii() or not values[0].isdigit() or int(values[0]) not in (7, 30, 90):
                        self.respond(400, {"error": "Välj en period på 7, 30 eller 90 dagar."})
                        return
                    days = int(values[0])
                    config = controller.settings()
                    report = insights.energy(config, days)
                    heater = None
                    heater_error = None
                    try:
                        heater = insights.auxiliary(config, days)
                    except ControlError as exc:
                        heater_error = str(exc)
                    actions, action_error, settings_changes = {
                        "by_kind": [], "daily": [], "monthly": [], "items": [], "observations": 0,
                    }, None, []
                    settings_error = None
                    try:
                        events = controller.events.history(report["start"], report["end"])
                        changes = [
                            {**change, "timestamp": change["outcome_at"]}
                            for change in control_history(events, config, report["start"], report["end"])
                            if change["status"] == "confirmed" and change.get("outcome_at") is not None
                            and report["start"] <= change["outcome_at"] <= report["end"]
                        ]
                        actions = action_periods(change_comparisons(report["hours"], changes, limit=None))
                        settings_changes = [
                            {"timestamp": event["timestamp"], "message": event["message"],
                             "changes": event["details"].get("changes", {})}
                            for event in events if event["kind"] == "settings_saved"
                            and report["start"] <= event["timestamp"] <= report["end"]
                            and event["details"].get("changes")
                        ]
                    except (sqlite3.Error, OSError):
                        LOG.exception("Kunde inte läsa ändringsloggen för besparingskalkylen")
                        action_error = "Ändringsloggen kunde inte läsas; åtgärdernas före/efter-uppskattning saknas."
                        settings_error = "Ändringsloggen kunde inte läsas; inställningshistoriken saknas."
                    result = {
                        "days": days, "start": report["start"], "end": report["end"],
                        "energy": {
                            "meter": report["meter"], "method": report["method"], "currency": report["currency"],
                            "price_error": report["price_error"], "daily": report["daily"], "monthly": report["monthly"],
                        },
                        "heater": ({
                            "meter": heater["meter"], "daily": heater["daily"], "monthly": heater["monthly"],
                            "totals": heater["totals"], "runtime_seconds": heater["runtime_seconds"],
                            "run_count": len(heater["runs"]), "runs": list(reversed(heater["runs"][-50:])),
                            "runs_truncated": len(heater["runs"]) > 50, "price_error": heater["price_error"],
                            "context_sources": heater.get("context_sources", {}), "start": heater.get("start"),
                        } if heater else None),
                        "heater_error": heater_error, "actions": actions, "action_error": action_error,
                        "settings_changes": settings_changes, "settings_error": settings_error,
                        "degree_cost": None,
                    }
                    try:
                        model = insights.house_model(config)
                        result["degree_cost"] = degree_cost(report["daily"], model.get("indoor") or {},
                                                            model.get("outdoor") or {}, insights.fireplace_intervals())
                    except Exception:  # an extra estimate; the savings report must not fail because of it
                        LOG.exception("Kunde inte uppskatta vad en grad kostar")
                    self.respond(200, result)
                elif path == "/api/energy":
                    config = controller.settings()
                    report = insights.energy(config)
                    try:
                        events = controller.events.history(report["start"], report["end"])
                        report["changes"] = [
                            {**change, "timestamp": change["outcome_at"] if change["status"] == "confirmed" else change["timestamp"]}
                            for change in control_history(events, config, report["start"], report["end"])
                            if report["start"] <= (change.get("outcome_at") if change["status"] == "confirmed" else change["timestamp"]) <= report["end"]
                        ]
                        report["settings_changes"] = [
                            {"timestamp": e["timestamp"], "kind": "settings", "status": "saved",
                             "label": e["message"]}
                            for e in events if e["kind"] == "settings_saved"
                            and report["start"] <= e["timestamp"] <= report["end"]
                        ]
                        report["comparisons"] = change_comparisons(report["hours"], report["changes"] + report["settings_changes"])
                        report["changes_error"] = None
                    except (sqlite3.Error, OSError):
                        LOG.exception("Kunde inte läsa ändringsloggen för elförbrukningen")
                        report.update(changes=[], settings_changes=[], comparisons=[],
                                      changes_error="Ändringsloggen kunde inte läsas. Förbrukningen visas utan styrmarkeringar.")
                    self.respond(200, report)
                elif path == "/api/history":
                    config = controller.settings()
                    history = insights.history(config)
                    try:
                        history["changes"] = control_history(
                            controller.events.history(history["start"], history["end"]),
                            config, history["start"], history["end"])
                        history["changes_error"] = None
                    except (sqlite3.Error, OSError):
                        LOG.exception("Kunde inte läsa ändringsloggen för temperaturhistoriken")
                        history["changes"] = []
                        history["changes_error"] = "Ändringsloggen kunde inte läsas. Temperaturhistoriken visas utan styrmarkeringar."
                    self.respond(200, history)
                elif path == "/api/forecast":
                    self.respond(200, insights.forecast(controller.settings()["forecast_entity"]))
                elif path == "/api/plan":
                    self.respond(200, insights.plan(controller.settings(), controller.snapshot(), controller.events.recent()))
                elif path == "/api/fireplace-savings":
                    values = parse_qs(urlsplit(self.path).query, keep_blank_values=True).get("days", ["30"])
                    if len(values) != 1 or not values[0].isascii() or not values[0].isdigit() or int(values[0]) not in (7, 30, 90):
                        self.respond(400, {"error": "Välj en period på 7, 30 eller 90 dagar."})
                        return
                    self.respond(200, insights.fireplace_savings(controller.settings(), int(values[0])))
                elif path == "/api/learning":
                    self.respond(200, insights.learning(controller.settings(), controller.snapshot(), controller.events.recent()))
                elif path == "/api/events":
                    before = parse_qs(urlsplit(self.path).query).get("before", [None])[0]
                    if before is not None and (not before.isascii() or not before.isdigit() or len(before) > 19
                                               or not 0 < int(before) < 9223372036854775807):
                        self.respond(400, {"error": "before måste vara ett positivt logg-ID."})
                        return
                    self.respond(200, controller.events.recent(None if before is None else int(before)))
                elif path == "/api/entities":
                    entities = []
                    for entity in controller.ha.states():
                        if entity["entity_id"].startswith(("sensor.", "number.", "weather.", "climate.", "select.")):
                            attrs = entity.get("attributes", {})
                            current = None
                            temperature_error = None
                            if entity["entity_id"].startswith("climate."):
                                try:
                                    current = temperature(entity)
                                except ControlError as exc:
                                    temperature_error = str(exc)
                            entities.append({
                                "entity_id": entity["entity_id"],
                                "name": attrs.get("friendly_name", entity["entity_id"]),
                                "state": entity.get("state"),
                                "unit": attrs.get("unit_of_measurement", ""),
                                "device_class": attrs.get("device_class", ""),
                                "state_class": attrs.get("state_class", ""),
                                "energy_meter_error": meter_error(entity),
                                "min": attrs.get("min"), "max": attrs.get("max"), "step": attrs.get("step"),
                                "current_temperature": current, "temperature_error": temperature_error,
                                "setpoint": attrs.get("temperature") if entity["entity_id"].startswith("climate.") else None,
                                "temperature_unit": attrs.get("temperature_unit"),
                                "target_temp_step": attrs.get("target_temp_step"),
                                "options": [str(o) for o in attrs.get("options") or []][:50]
                                if entity["entity_id"].startswith("select.") and isinstance(attrs.get("options"), list) else None,
                            })
                    self.respond(200, entities)
                elif path == "/api/areas":
                    self.respond(200, controller.ha.entity_areas(controller.settings()["room_sensors"]))
                elif path == "/api/notify":
                    self.respond(200, {"services": controller.ha.notify_services()})
                elif api_token is None and path in ("/", "/index.html", "/app.js", "/theme.js", "/style.css"):
                    name = "index.html" if path == "/" else path[1:]
                    mime = {"html": "text/html", "js": "text/javascript", "css": "text/css"}[name.rsplit(".", 1)[1]]
                    self.respond(200, (STATIC / name).read_bytes(), mime + "; charset=utf-8")
                else:
                    self.respond(404, {"error": "Sökvägen finns inte."})
            except ControlError as exc:
                if path == "/api/myuplink/discovery":
                    LOG.warning("myUplink-upptäckt misslyckades: %s", exc)
                    self.respond(422, {"error": str(exc)})
                else:
                    # 422, not 502: proxies in front of Home Assistant (e.g. a Cloudflare tunnel) replace 5xx
                    # bodies with their own HTML error page, and the page could then not show the reason.
                    self.respond(422, {"error": str(exc)})
            except (OSError, sqlite3.Error):
                LOG.exception("Kunde inte läsa tilläggets data")
                self.respond(500, {"error": "Kunde inte läsa tilläggets data. Kontrollera logg och lagringsutrymme."})
            except Exception:
                # An unexpected bug must give the page a readable error, not a dropped connection.
                LOG.exception("Oväntat fel vid %s", path)
                self.respond(500, {"error": "Oväntat fel i tillägget. Se tilläggsloggen."})

        def do_PUT(self):
            try:
                self.handle_put()
            except Exception:
                LOG.exception("Oväntat fel vid %s", urlsplit(self.path).path)
                self.respond(500, {"error": "Oväntat fel i tillägget. Se tilläggsloggen."})

        def handle_put(self):
            if not self.authorized():
                return
            path = urlsplit(self.path).path
            if path == "/api/aux-recovery":
                try:
                    body = read_json(self)
                    if (not isinstance(body, dict) or set(body) != {"confirmed", "entity_id", "normal"}
                            or body["confirmed"] is not True or not isinstance(body["entity_id"], str)
                            or not isinstance(body["normal"], str)):
                        raise ControlError("Manuell kontroll kräver confirmed=true, entity_id och normal.")
                    self.respond(200, controller.acknowledge_aux_recovery(body["entity_id"], body["normal"]))
                except (ValueError, ControlError) as exc:
                    self.respond(400, {"error": str(exc) or "Ogiltig begäran."})
                except (OSError, sqlite3.Error):
                    LOG.exception("Kunde inte spara kontroll av elpatronen")
                    self.respond(500, {"error": "Kontrollen kunde inte sparas. Kontrollera pumpen och loggen."})
                return
            if path == "/api/notify":
                try:
                    body = read_json(self)
                    if not isinstance(body, dict) or set(body) != {"service"}:
                        raise ControlError("Ange service.")
                    self.respond(200, controller.test_notify(body["service"]))
                except (ValueError, ControlError) as exc:
                    self.respond(400, {"error": str(exc) or "Ogiltig begäran."})
                return
            if path == "/api/fireplace":
                try:
                    body = read_json(self)
                    if body.get("action") != "start":
                        raise ControlError("action måste vara start.")
                    plan = controller.start_manual_fireplace()
                    self.respond(200, {"manual": plan})
                except (ValueError, AttributeError, ControlError) as exc:
                    self.respond(400, {"error": str(exc) or "Ogiltig begäran."})
                except (OSError, sqlite3.Error):
                    LOG.exception("Kunde inte spara eldningen")
                    self.respond(500, {"error": "Eldningen kunde inte sparas på disk."})
                return
            if path == "/api/myuplink/discovery":
                try:
                    body = read_json(self)
                    if not isinstance(body, dict) or set(body) != {"system_id", "device_id"}:
                        raise ControlError("Ange system_id och device_id från upptäckten.")
                    try:
                        result = myuplink.select_device(body["system_id"], body["device_id"], controller.events)
                    finally:
                        cloud_alarms.invalidate()
                    self.respond(200, result)
                except (ValueError, ControlError) as exc:
                    self.respond(400, {"error": str(exc) or "Ogiltigt pumpval."})
                except (OSError, sqlite3.Error):
                    LOG.exception("Kunde inte spara myUplink-pumpval")
                    self.respond(500, {"error": "Pumpvalet kunde inte sparas eller loggas. Uppdatera vyn och kontrollera valet."})
                return
            if path == "/api/myuplink/alarms":
                try:
                    body = read_json(self)
                    if (not isinstance(body, dict) or set(body) != {"action", "id", "confirmed", "system_id", "device_id"}
                            or body["action"] != "reset" or body["confirmed"] is not True
                            or not isinstance(body["system_id"], str) or not body["system_id"]
                            or not isinstance(body["device_id"], str) or not body["device_id"]):
                        raise ControlError("Manuell kvittering kräver action=reset, larm-ID, system_id, device_id och confirmed=true.")
                    try:
                        result = myuplink.reset(body["id"], controller.events, body["system_id"], body["device_id"])
                    finally:
                        cloud_alarms.invalidate()
                    self.respond(200, result)
                except (ValueError, ControlError) as exc:
                    self.respond(400, {"error": str(exc) or "Ogiltig begäran."})
                except (OSError, sqlite3.Error):
                    LOG.exception("Kunde inte logga myUplink-kvittering")
                    self.respond(500, {"error": "Kvitteringen kunde inte loggas. Begäran kan ha skickats; kontrollera pumpen innan ett nytt försök."})
                return
            if path == "/api/alarms":
                try:
                    if read_json(self) != {"action": "pause_thermostats"}:
                        raise ControlError("Endast pause_thermostats stöds. Larm återställs inte automatiskt.")
                    self.respond(200, controller.pause_alarm_thermostats())
                except (ValueError, AttributeError, ControlError) as exc:
                    self.respond(400, {"error": str(exc) or "Ogiltig begäran."})
                except (OSError, sqlite3.Error):
                    LOG.exception("Kunde inte spara larmåtgärden")
                    self.respond(500, {"error": "Larmåtgärden kunde inte sparas. Kontrollera loggen."})
                return
            if path == "/api/test":
                try:
                    action = read_json(self).get("action")
                    if action == "start":
                        controller.start_test()
                    elif action == "stop":
                        controller.stop_test()
                    else:
                        self.respond(400, {"error": "action måste vara start eller stop."})
                        return
                    self.respond(200, controller.test_status())
                except (ValueError, AttributeError, ControlError) as exc:
                    self.respond(400, {"error": str(exc) or "Ogiltig begäran."})
                except (OSError, sqlite3.Error):
                    LOG.exception("Kunde inte spara testläget")
                    self.respond(500, {"error": "Testläget kunde inte sparas på disk."})
                return
            if path == "/api/vacation":
                try:
                    body = read_json(self)
                    action = body.get("action")
                    if action == "schedule":
                        plan = controller.schedule_vacation(body.get("start"), body.get("end"))
                    elif action == "cancel":
                        plan = controller.cancel_vacation()
                    else:
                        self.respond(400, {"error": "action måste vara schedule eller cancel."})
                        return
                    self.respond(200, {"vacation": plan})
                except (ValueError, AttributeError, ControlError) as exc:
                    self.respond(400, {"error": str(exc) or "Ogiltig begäran."})
                except (OSError, sqlite3.Error):
                    LOG.exception("Kunde inte spara semesterperioden")
                    self.respond(500, {"error": "Semesterperioden kunde inte sparas på disk."})
                return
            if path != "/api/settings":
                self.respond(404, {"error": "Sökvägen finns inte."})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16384:
                    self.respond(413, {"error": "Konfigurationen måste vara 1–16384 byte."})
                    return
                config = json.loads(self.rfile.read(length))
                controller.save(config)
                self.respond(200, controller.settings())
            except (ValueError, ControlError) as exc:
                self.respond(400, {"error": str(exc)})
            except (OSError, sqlite3.Error):
                LOG.exception("Kunde inte spara konfigurationen")
                self.respond(500, {"error": "Konfigurationen kunde inte sparas på disk."})

    return Handler


def usage_loop(controller, reporter, stop, interval=60):
    stop.wait(120)  # let the add-on settle first
    while not stop.is_set():
        try:
            reporter.tick(controller.config["share_usage"])
        except Exception:
            LOG.exception("Oväntat fel i användningsstatistiken")
        stop.wait(interval)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise RuntimeError("SUPERVISOR_TOKEN saknas. Kör som ett Home Assistant-tillägg.")
    options = json.loads(Path("/data/options.json").read_text())
    local_token = options.get("api_token", "")
    if local_token and len(local_token) < 32:
        raise RuntimeError("api_token måste vara minst 32 tecken.")
    controller = Controller(HomeAssistant(token), "/data")
    stop = threading.Event()

    insights = Insights(controller.ha, controller.data_dir)
    myuplink = MyUplink(options, controller.data_dir)
    controller.auto_reset_enabled = options.get("myuplink_auto_reset_229", False) is True
    servers = [ThreadingHTTPServer(("0.0.0.0", 8098), handler_for(controller, insights=insights, myuplink=myuplink))]
    if local_token:
        servers.append(ThreadingHTTPServer(("0.0.0.0", 8099), handler_for(controller, local_token, insights, myuplink)))
    for server in servers:
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=run_control_loop, args=(controller, stop), daemon=True).start()
    if controller.auto_reset_enabled:
        monitor = AutoAlarmResetMonitor(controller, myuplink)
        threading.Thread(target=monitor.run, args=(stop,), daemon=True).start()
    reporter = Reporter(COMMUNITY_BASE, os.environ.get("NIBE_COMFORT_VERSION", "dev"), controller.data_dir)
    threading.Thread(target=usage_loop, args=(controller, reporter, stop), daemon=True).start()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    LOG.info("NIBE Comfort startad; lokalt API %s", "aktiverat" if local_token else "avstängt")
    stop.wait()
    # A stopped add-on must not leave the electric heater limited for the rest of the winter.
    lift_aux_limit(controller, "tillägget stoppas", timeout=10)
    # Opt-in: a temporary price reduction must not stay on the pump while nothing steers it.
    try:
        error = controller.restore_base_offset("tillägget stoppas", timeout=5)
        if error:
            LOG.warning("%s", error)
    except Exception:
        LOG.exception("Kunde inte återställa kurvförskjutningen")
    # Likewise, a throttled radiator must not stay throttled while nothing watches the room.
    try:
        for error in controller.restore_radiators("tillägget stoppas", timeout=5):
            LOG.warning("Radiatortermostat kunde inte återställas: %s", error)
    except Exception:
        LOG.exception("Kunde inte återställa radiatortermostaterna")
    for server in servers:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
