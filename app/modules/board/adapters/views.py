"""Пакетное чтение сетки, загрузки и карточки. Модели SQL остаются внутри сессии запроса."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.modules.fund.application.catalog import UnitFlag
from app.modules.fund.application.fund_versions import FundTimeline, fund_for, version_cuts
from app.modules.guests.application import family
from app.modules.guests.application.catalog import Guest
from app.modules.guests.application.guests import TextSearch, guest_dictionaries, short_name
from app.modules.stays.application import allocation, history
from app.modules.stays.application.catalog import (
    Assignment,
    Block,
    BlockNight,
    Companion,
    Label,
    Logistics,
    Move,
    Occupant,
    Ooo,
    Reservation,
)
from app.modules.stays.application.context import (
    StaysContext,
    allocation_store,
    butlers_on,
    load_context,
    reservation_escort,
)
from app.modules.stays.application.guest_access import my_reservations
from app.modules.stays.application.reservations import vip_code_of
from app.modules.stays.application.rules import PIECE_BASE, Piece, pieces, scorer, segments
from app.modules.stays.application.visibility import Level, required_level
from app.modules.stays.ports.duty import DutyPort
from app.modules.stays.ports.guest_reads import GuestReaders

from ..ports import views as port
from ..ports.day import OutOfOrder
from ..ports.placement import Label as LabelData
from .placement import SqlPlacement, guest, occupant, reservation


def _night(ctx: StaysContext, r: Reservation, day: dt.date) -> port.Night:
    assigned = {gid: emps for (rid, gid), emps in ctx.cover(day).by_guest.items() if rid == r.id}
    lines = [port.Line(ln.id, ln.employee_id, ln.overnight) for ln in ctx.lines_on(day)
             if ln.reservation_id == r.id or (ln.group_id is not None and ln.group_id == r.group_id)]
    warnings = [port.Warning(w.kind, w.employee_id, w.reservation_id, ctx.warning_text(w))
                for w in ctx.warnings(day) if w.reservation_id in (r.id, None)]
    return port.Night(day, assigned, lines, warnings)


class SqlViewReader(SqlPlacement):
    def __init__(self, db: Session, duty: DutyPort, reader: GuestReaders[Guest]) -> None:
        self._reader = reader
        super().__init__(db)
        self._duty = duty

    def required_level(self, principal: Principal) -> Level:
        return required_level(self._db, principal)

    def mine(self, principal: Principal) -> set[int] | None:
        return my_reservations(self._reader.access, principal)

    def history(self, rid: int, level: Level) -> list[dict]:
        return history.reservation_history(self._reader.history, rid, level)

    def fund(self, first: dt.date, last: dt.date) -> FundTimeline:
        return fund_for(self._db, first, last)

    def stays(self, first: dt.date, last: dt.date, fund: FundTimeline, *, window_only: bool, names: bool,
              search: TextSearch | None, on_day: dt.date | None) -> port.Stays[Piece]:
        db = self._db
        cuts = None if window_only else version_cuts(db)
        res = list(db.scalars(select(Reservation).where(Reservation.status.in_(allocation.OCCUPYING),
                                                        Reservation.check_in <= last,
                                                        Reservation.check_out >= first)
                              .order_by(Reservation.id)))
        if cuts is None:
            cuts = version_cuts(db, (min(r.check_in for r in res), max(r.check_out for r in res))) if res else []
        rids = [r.id for r in res]
        moves: dict[int, list] = {rid: [] for rid in rids}
        asg: dict[tuple[int, int], int | None] = {}
        starts: dict[int, list[int]] = {}
        occ: dict[int, list[Occupant]] = {rid: [] for rid in rids}
        if rids:
            for m in db.scalars(select(Move).where(Move.reservation_id.in_(rids))):
                moves[m.reservation_id].append((m.move_date, m.category_id))
            for a in db.scalars(select(Assignment).where(Assignment.reservation_id.in_(rids))):
                asg[(a.reservation_id, a.seg_index)] = a.unit_id
                if a.start_pos is not None:
                    starts.setdefault(a.reservation_id, []).append(a.start_pos)
            for o in db.scalars(select(Occupant).where(Occupant.reservation_id.in_(rids))
                                .order_by(Occupant.date_from, Occupant.id)):
                occ[o.reservation_id].append(o)
        segs = {r.id: segments(r.check_in, r.check_out, r.early, r.late, r.category_id, moves[r.id]) for r in res}
        parts = {rid: pieces(ss, allocation.own_cuts(cuts, starts, rid)) for rid, ss in segs.items()}
        guests = {}
        labels = {}
        if names:
            gids = {o.guest_id for os in occ.values() for o in os}
            guests = self._guests(gids)
            labels = {lb.id: LabelData(lb.title, lb.color) for lb in db.scalars(select(Label))}
        on_duty = butlers_on(db, on_day, res, parts, asg, occ, guests, fund) if on_day is not None else {}
        return port.Stays([reservation(r, search) for r in res], asg,
                          {rid: [occupant(o) for o in os] for rid, os in occ.items()},
                          {rid: (ss[0].start_pos, ss[-1].end_pos) for rid, ss in segs.items()}, parts,
                          {gid: guest(g, search) for gid, g in guests.items()}, labels, on_duty)

    def _guests(self, ids: set[int]) -> dict[int, Guest]:
        return {g.id: g for g in self._db.scalars(select(Guest).where(Guest.id.in_(ids)))} if ids else {}

    def flags(self, ids: tuple[int, ...]) -> dict[int, str]:
        return dict(self._db.execute(select(UnitFlag.id, UnitFlag.title).where(UnitFlag.id.in_(ids))).all())

    def holds(self, first: dt.date, last: dt.date) -> list[OutOfOrder]:
        return [OutOfOrder(h.id, h.unit_id, h.reason, h.start, h.end, h.start_half, h.end_half, h.version)
                for h in self._db.scalars(select(Ooo).where(Ooo.start <= last, Ooo.end >= first))]

    def block_titles(self, ids: set[int]) -> dict[int, str]:
        return dict(self._db.execute(select(Block.id, Block.title).where(Block.id.in_(ids))).all())

    def past_blocks(self, first: dt.date, stop: dt.date) -> dict[tuple[int, dt.date], int]:
        stmt = (select(BlockNight.category_id, BlockNight.night, func.sum(BlockNight.quantity))
                .where(BlockNight.night >= first, BlockNight.night < stop)
                .group_by(BlockNight.category_id, BlockNight.night))
        return {(cid, night): qty for cid, night, qty in self._db.execute(stmt)}

    def _relatives(self, r: Reservation, guests: dict[int, Guest]) -> dict[int, list[dict]]:
        if not guests:
            return {}
        db = self._db
        present = set(db.scalars(select(Occupant.guest_id).join(Reservation, Reservation.id == Occupant.reservation_id)
                                 .where(Reservation.status.in_(allocation.OCCUPYING),
                                        Occupant.date_from < r.check_out, Occupant.date_to > r.check_in)))
        kin = family.kin_among(db, present | set(guests), set(guests))
        others = {o for rel in kin.values() for o, _ in rel} - set(guests)
        known = self._guests(others) | guests
        return {gid: [{"guest_id": o, "title": t, "name": short_name(known[o])} for o, t in rel] for gid, rel in kin.items()}

    def card(self, rid: int, *, relatives: bool) -> port.Card[FundTimeline] | None:
        db = self._db
        r = db.get(Reservation, rid)
        if r is None:
            return None
        moves = sorted((m.move_date, m.category_id) for m in db.scalars(select(Move).where(Move.reservation_id == rid)))
        # Объект сегмента — его первой части (части режутся границами версий фонда).
        asg = {a.seg_index // PIECE_BASE: a.unit_id for a in db.scalars(
            select(Assignment).where(Assignment.reservation_id == rid)) if a.seg_index % PIECE_BASE == 0}
        fund = self.fund_for_stays(r.check_in, r.check_out)
        occ = list(db.scalars(select(Occupant).where(Occupant.reservation_id == rid)
                              .order_by(Occupant.date_from, Occupant.id)))
        guests = self._guests({o.guest_id for o in occ})
        lb = db.get(Label, r.label_id) if r.label_id else None
        kin = self._relatives(r, guests) if relatives else {}
        ctx = (load_context(db, r.check_in, r.check_out - dt.timedelta(days=1), self._duty)
               if r.status in allocation.OCCUPYING else None)
        return port.Card(reservation(r, None), moves, asg, fund, [occupant(o) for o in occ],
                         {gid: guest(g, None) for gid, g in guests.items()}, LabelData(lb.title, lb.color) if lb else None,
                         kin, vip_code_of(guest_dictionaries(db), r.vip_code_id), reservation_escort(db, r, ctx),
                         [_night(ctx, r, day) for day in ctx.days()] if ctx else None, ctx.staff if ctx else {})

    def preference_score(self, rid: int) -> port.Score | None:
        prefs, heirs = allocation.load_prefs(allocation_store(self._db), [rid])
        return scorer(prefs[rid], heirs) if rid in prefs else None

    def assignments(self, rid: int) -> list[tuple[int | None, int | None]]:
        return [(a.start_pos, a.unit_id) for a in self._db.scalars(select(Assignment).where(Assignment.reservation_id == rid))]

    def companions(self, rid: int) -> list[dict[str, str]]:
        return [{"kind": c.kind, "description": c.description}
                for c in self._db.scalars(select(Companion).where(Companion.reservation_id == rid))]

    def trips(self, rid: int) -> list[port.Trip]:
        rows = self._db.scalars(select(Logistics).where(Logistics.reservation_id == rid)
                                .order_by(Logistics.date, Logistics.id))
        return [port.Trip(rid, lg.kind, lg.date, lg.time, lg.description) for lg in rows]
