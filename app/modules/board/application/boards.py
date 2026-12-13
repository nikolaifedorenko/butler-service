"""Табло дня (§6.3). Кандидаты и сопровождение берутся из общего контекста двух ночей."""
from __future__ import annotations

import datetime as dt
from typing import Any

from app.modules.stays.application.visibility import Level

from ..ports.day import Booking, DayContext, DayFilters, DayReader, Known, Stay


def _status(ctx: DayContext, s: Stay | None, night: dt.date, known: Known, day: dt.date) -> dict:
    """Статус сопровождения брони в ночь night (§6.3): кто — кого / не назначено / подмена."""
    if s is None:
        return {"cover_status": "not_required", "escort_reasons": []}
    reasons = {"escort_reasons": list(s.reasons)}        # почему нужен / не нужен (§4.1)
    if s.declined:
        return {"cover_status": "declined", **reasons}
    if not s.required:
        return {"cover_status": "not_required", **reasons}
    cover = ctx.cover(night)
    pairs: dict[int, list[str]] = {}
    for (rid, g), emps in cover.by_guest.items():
        if rid == s.reservation_id:
            for e in emps:
                pairs.setdefault(e, []).append(ctx.guest_name(g))
    covered = [{"employee_id": e, "name": ctx.name(e), "guests": [n for n in gs if n]} for e, gs in sorted(pairs.items())]
    replacement = s.reservation_id in cover.replacements
    if s.reservation_id in cover.uncovered or replacement:
        return {"cover_status": "replacement" if replacement else "uncovered", "covered": covered,
                "candidates": ctx.candidates(s.reservation_id, known)[:3] if night == day else [], **reasons}
    return {"cover_status": "covered", "covered": covered, **reasons}


def _ooo_today(reader: DayReader, ctx: DayContext, day: dt.date) -> list[dict]:
    """OOO, которые начинаются или заканчиваются в этот день (часть 2 §6) — в «Требуют внимания».
    Причина — без персональных данных. Объект — по фильтрам фонда дня."""
    out = []
    for h in reader.out_of_order(day):
        if not ctx.matches_fund(day, h.unit_id, None):
            continue
        out.append({"kind": "ooo", "id": h.id, "unit_id": h.unit_id, "unit": ctx.unit_label(h.unit_id, day),
                    "title": h.reason, "start": h.start.isoformat(), "end": h.end.isoformat(),
                    "start_half": h.start_half, "end_half": h.end_half, "version": h.version,
                    "events": [e for e, d in (("starts", h.start), ("ends", h.end)) if d == day]})
    return out


def day_board(reader: DayReader, day: dt.date, level: Level, f: DayFilters) -> dict:
    prev = day - dt.timedelta(days=1)
    names = level != "occupancy"
    full = level == "full"
    ctx = reader.context(prev, day, f, names=names, full=full)
    stays_now = ctx.stays_on(day)
    stays_prev = ctx.stays_on(prev)
    no_show = [r for r in reader.no_shows(day) if ctx.matches_fund(day, None, r.category_id)]
    bookings = ctx.bookings()
    rids = [r.id for r in bookings]
    if full and rids:
        logistics = reader.logistics(rids, day)
        companions = reader.companions(rids)
    else:
        logistics, companions = {}, {}
    all_guests = {g for s in stays_now.values() for g in s.guest_ids}
    known = reader.known(all_guests, day) if names and all_guests else {}
    # Родственники среди проживающих в эту и прошлую ночь (§4).
    present = all_guests | {g for s in stays_prev.values() for g in s.guest_ids}
    relatives = {gid: [{"guest_id": o, "title": t, "name": ctx.guest_name(o)} for o, t in rel]
                 for gid, rel in reader.relatives(present).items()} if names else {}

    def row(r: Booking, kind: str) -> dict | None:
        night = prev if kind == "departure" else day
        s = (stays_prev if kind == "departure" else stays_now).get(r.id)
        unit_id, category_id = ctx.unit_of(r.id, night)
        if not ctx.matches_fund(night, unit_id, category_id):
            return None
        guests = ctx.guests_of(r.id, night)
        base: dict[str, Any] = {"reservation_id": r.id, "status": r.status, "unit": ctx.unit_label(unit_id, night),
                **({"overbooked": True} if unit_id is None else {}),
                "time": {"arrival": "РЗ" if r.early else "14:00", "departure": "ПВ" if r.late else "12:00"}.get(kind, ""),
                "guests_count": len(guests) or 1}
        if not names:
            return base
        st = _status(ctx, s, night, known, day)
        if f.escorted_only and st["cover_status"] == "not_required":
            return None
        if f.special and not any(g.special for g in guests):
            return None
        if f.vip_code_ids and r.vip_code_id not in f.vip_code_ids:
            return None
        if f.employee_id and not any(c["employee_id"] == f.employee_id for c in st.get("covered", [])):
            return None
        if not ctx.matches_search(r.id, guests, base["unit"]):
            return None
        out = {**base, **st, "number": r.number, "vip_code": r.vip_code,
               "guests": [{"guest_id": g.id, "name": g.name, "special": g.special, "role": g.role,
                           "relatives": relatives.get(g.id, [])} for g in guests]}
        if full:
            out["details"] = {"logistics": logistics.get(r.id, []), "companions": companions.get(r.id, []),
                              "allergies": [g.allergy for g in guests if g.allergy]}
        return out

    def collect(rs: list[Booking], kind: str) -> list[dict]:
        return [x for r in rs if (x := row(r, kind)) is not None]

    res = sorted(bookings, key=lambda r: (ctx.unit_label(ctx.unit_of(r.id, day)[0], day), r.id))
    arrivals = collect([r for r in res if r.check_in == day], "arrival")
    departures = collect([r for r in res if r.check_out == day], "departure")
    in_house = collect([r for r in res if r.id in stays_now], "in_house")
    out: dict[str, Any] = {"date": day.isoformat(), "visibility": level, "arrivals": arrivals, "departures": departures,
           "in_house": in_house, "no_show": [{"reservation_id": r.id, "status": r.status, **(
               {"number": r.number} if names else {})} for r in no_show]}
    overbooked = [x for x in in_house if x.get("overbooked")]
    totals = {"arrivals": len(arrivals), "departures": len(departures), "in_house": len(in_house),
              "no_show": len(no_show), "overbooked": len(overbooked)}
    if names:
        statuses = [x["cover_status"] for x in in_house]
        special = sum(1 for x in in_house for g in x["guests"] if g["special"])   # «Особый гость» в доме
        totals |= {"covered": statuses.count("covered"), "uncovered": statuses.count("uncovered"),
                   "need_replacement": statuses.count("replacement"), "declined": statuses.count("declined"),
                   "not_required": statuses.count("not_required"), "special": special}
    # «Требуют внимания» — всем уровням (OOO видны всем): овербукинг (бронь без
    # объекта, часть 2 §4.2) и OOO дня; на уровне «занятость» строки броней — без данных гостей,
    # непокрытые и подмены — только с уровня «имена»
    out["attention"] = [x for x in in_house if x.get("overbooked") or (
        names and x["cover_status"] in ("uncovered", "replacement"))] + _ooo_today(reader, ctx, day)
    out["totals"] = totals
    return out
