"""Реестр модулей и инъекция провайдеров в core (composition root).

SQLAlchemy создаёт таблицы по Base.metadata — если модель не импортирована до create_all,
её таблица молча не создастся. Модели, роутеры, права, заголовки аудита и разделы
уведомлений модули объявляют в манифестах (ADR-0012, bootstrap/modules.py); wire()
регистрирует их в core и дополнительно внедряет провайдеры, которые core не может
импортировать сам (R5): «прочие правила объекта» для лимитов медиа, запрет удаления фото
закрытого отчёта, загрузчик сотрудника.
"""
from __future__ import annotations


def ensure_models() -> None:
    """Импортировать все ORM-модели (регистрация в Base.metadata). Идемпотентно.

    Список моделей — из манифестов модулей (ADR-0012): ядро + `models` каждого модуля.
    """
    from . import modules

    modules.import_models(modules.discover())


def wire_delivery() -> None:
    """Одинаковые зависимости доставки для запросов и фоновых задач."""
    from app.modules.notify.adapters import attachments, secrets
    from app.modules.notify.adapters.transports.email import send_mail
    from app.modules.notify.adapters.transports.telegram import TelegramBot
    from app.modules.notify.application.services import set_delivery_services
    from app.modules.notify.ports.delivery import DeliveryServices
    from app.modules.task_push.adapters.config import push_client
    from app.modules.task_push.adapters.validation import validate_subscription
    from app.modules.task_push.application.config import set_push_services
    from app.modules.task_push.ports.delivery import PushServices

    set_delivery_services(DeliveryServices(
        telegram=TelegramBot, send_mail=send_mail, attachment=attachments.attachment,
        email_parts=attachments.email_parts, telegram_api=secrets.telegram_api, secrets=secrets,
    ))
    set_push_services(PushServices(client=push_client, validate=validate_subscription))


def wire() -> None:
    """Инъекция провайдеров прикладного слоя в core. Идемпотентно, дёргается из
    main.py при импорте и из init_db (тесты/скрипты)."""
    ensure_models()
    from app.core import auth as core_auth
    from app.core import manifest, permissions

    from . import modules

    found = modules.discover()
    manifest.register(found)
    permissions.load_catalog(p for m in found for p in m.permissions)
    manifest.set_overview_checks(modules.overview_checks(found))
    from sqlalchemy.orm import Session

    from app.core import media, security
    from app.core.config import settings
    from app.core.operation import Commit
    from app.core.passwords import PasswordWriter
    from app.core.startup_lock import try_lock
    from app.modules.access.adapters.auth import SqlAuthStore
    from app.modules.access.adapters.factors import FactorCrypto, SqlFactorStore
    from app.modules.access.adapters.grants import SqlGrants
    from app.modules.access.adapters.rights import SqlRightsStore
    from app.modules.access.application import factors
    from app.modules.access.application.auth import set_auth_store
    from app.modules.access.application.contacts import configure as configure_contacts
    from app.modules.access.application.factors import configure as configure_factors
    from app.modules.access.application.rights import set_rights_store
    from app.modules.access.interface import readers as access_readers
    from app.modules.access.ports.auth import AuthServices
    from app.modules.access.public import confirm_telegram
    from app.modules.audit.adapters.journal import SqlJournalReader
    from app.modules.audit.interface.audit_api import set_journal_reader
    from app.modules.board.adapters.bookings import SqlBookingReader
    from app.modules.board.adapters.butlers import SqlButlerReader
    from app.modules.board.adapters.day import SqlDayReader
    from app.modules.board.adapters.export import SqlExportOperation, SqlExportReader
    from app.modules.board.adapters.guest_calendar import SqlCalendarReader
    from app.modules.board.adapters.guests import SqlGuestReader
    from app.modules.board.adapters.views import SqlViewReader
    from app.modules.board.interface import readers
    from app.modules.board.interface.boards_api import set_day_reader
    from app.modules.cars.adapters.store import SqlCarStore
    from app.modules.cars.interface import cars_api
    from app.modules.docs.adapters.statements import SqlStatementStore
    from app.modules.docs.adapters.templates import DocumentFiles
    from app.modules.docs.application.catalog import statement_kind_exists
    from app.modules.docs.interface.docs_api import set_statement_resources
    from app.modules.docs.ports.statements import StatementResources
    from app.modules.employees.adapters.store import SqlEmployeeStore
    from app.modules.employees.interface.employees import set_employee_store
    from app.modules.fund.adapters.drafts import SqlDraftStore
    from app.modules.fund.adapters.read import SqlFundReader
    from app.modules.fund.application import fund_versions
    from app.modules.fund.application.fund import set_draft_store
    from app.modules.fund.application.fund_versions import set_version_reader
    from app.modules.fund.interface.fund_api import set_fund_reader
    from app.modules.guests.adapters.dictionaries import SqlGuestDictionaries
    from app.modules.guests.application import guests
    from app.modules.guests.ports.profiles import Guest
    from app.modules.jobs.adapters.queue import SqlQueueStore
    from app.modules.night.adapters.dictionaries import SqlDictionaryStore
    from app.modules.night.adapters.reports import SqlReportStore
    from app.modules.night.application import night
    from app.modules.night.application.night import photo_delete_blocker
    from app.modules.night.application.night_notify import register_dispatch_hooks, set_dispatch_lock
    from app.modules.night.interface import night_dicts_api
    from app.modules.notify.adapters.store import SqlNotifyStore
    from app.modules.notify.application.chats import set_chat_confirmation
    from app.modules.notify.application.dispatch import set_notify_store
    from app.modules.notify.application.settings import set_config_verifier
    from app.modules.people.adapters.employment import SqlEmploymentStore
    from app.modules.people.adapters.orm import Employee
    from app.modules.settings.interface.settings_api import set_template_settings
    from app.modules.stays.adapters.allocation import SqlAllocationStore
    from app.modules.stays.adapters.availability import SqlAvailabilityStore
    from app.modules.stays.adapters.backups import LocalBackups
    from app.modules.stays.adapters.coverage import SqlCoverageStore
    from app.modules.stays.adapters.dictionaries import SqlStayCatalog
    from app.modules.stays.adapters.duty_timesheet import TimesheetDuty
    from app.modules.stays.adapters.edit_lease import SqlEditLeaseStore
    from app.modules.stays.adapters.guest_directory import SqlGuestDirectory
    from app.modules.stays.adapters.guest_history import SqlGuestHistory
    from app.modules.stays.adapters.guest_profile import SqlGuestProfile, link_guests
    from app.modules.stays.adapters.reservation_groups import SqlGroupStore
    from app.modules.stays.adapters.reservation_status import SqlStatusRosterStore
    from app.modules.stays.adapters.reservations import SqlReservationStore
    from app.modules.stays.application import (
        allocation,
        context,
        coverage,
        guest_edit,
        guest_merge,
        mine,
        reservations,
    )
    from app.modules.stays.application.availability import Availability
    from app.modules.stays.application.fund_reset import set_backups, set_task_links_provider
    from app.modules.stays.application.stays_directories import Directories
    from app.modules.stays.interface import _ops, directories_api
    from app.modules.stays.ports.guest_reads import GuestAccess, GuestReaders
    from app.modules.task_push.adapters.store import SqlPushStore
    from app.modules.task_push.interface.api import set_push_store
    from app.modules.tasks.adapters.store import SqlTaskStore
    from app.modules.tasks.application.notifications import TaskResources
    from app.modules.tasks.application.sources import repoint_guest_sources, stay_links
    from app.modules.tasks.interface import providers as task_providers
    from app.modules.timesheet import composition as time_composition
    from app.modules.timesheet.adapters.sql_entries import SqlBankEntries
    from app.modules.timesheet.adapters.sql_grid import SqlGridStore
    from app.modules.timesheet.adapters.sql_screens import SqlScreenReader
    from app.modules.timesheet.adapters.sql_shift_dictionary import SqlShiftDictionary
    from app.modules.timesheet.application import schedule_helpers, statement_kinds
    from app.modules.timesheet.interface import readers as time_readers
    from app.modules.timesheet.ports.calculations import PunchReaders

    def session_of(operation: Commit) -> Session:
        # Контекст запроса или фоновой задачи передаётся во все адаптеры без второй сессии.
        assert isinstance(operation, Session)
        return operation

    _ops.duty = TimesheetDuty
    _ops.leases = SqlEditLeaseStore
    _ops.groups = SqlGroupStore
    _ops.roster = SqlStatusRosterStore
    set_version_reader(lambda db: SqlFundReader(session_of(db)))
    from app.modules.exchange.composition import configure as configure_exchange

    configure_exchange()
    from app.modules.guests.adapters.profiles import SqlProfiles
    from app.modules.guests.application.profiles_access import configure as configure_profiles

    configure_profiles(lambda db: SqlProfiles(session_of(db)))
    from app.modules.stays.adapters.occupancy import SqlOccupancy
    from app.modules.stays.application.occupancy_access import configure as configure_occupancy

    configure_occupancy(lambda db: SqlOccupancy(session_of(db)))
    from app.modules.stays.adapters.ownership import SqlOwnership
    from app.modules.stays.application.ownership_access import configure as configure_ownership

    configure_ownership(lambda db: SqlOwnership(session_of(db)))
    from app.modules.stays.adapters.merges import SqlMergeStore
    from app.modules.stays.application.merges_access import configure as configure_merges

    configure_merges(lambda db: SqlMergeStore(session_of(db)))
    from app.modules.stays.adapters.replacement import SqlReplacement
    from app.modules.stays.application.replacement_access import configure as configure_replacement

    configure_replacement(lambda db: SqlReplacement(session_of(db)))
    set_fund_reader(SqlFundReader)
    set_draft_store(lambda db: SqlDraftStore(session_of(db)))
    access_readers.plan = SqlScreenReader
    time_readers.screens = SqlScreenReader
    time_readers.calendar = SqlScreenReader
    time_readers.shift_dictionary = SqlShiftDictionary
    time_readers.schedule = lambda db: SqlGridStore(db, SqlEmploymentStore(db))
    time_readers.punches = lambda db: PunchReaders(SqlScreenReader(db), SqlBankEntries(db))
    set_rights_store(lambda db: SqlRightsStore(session_of(db)))
    configure_contacts(lambda db: SqlGrants(session_of(db)))
    from app.modules.access.adapters.passwords import SqlPasswordStore
    from app.modules.access.application import passwords as pw
    from app.modules.access.domain.passwords import validate_login
    pw.set_password_store(lambda db: SqlPasswordStore(session_of(db)))
    passwords = PasswordWriter(pw.install, pw.expired, pw.prepare, validate_login,
                               security.hash_password)
    configure_factors(lambda db: SqlFactorStore(session_of(db)), FactorCrypto(settings.factor_encryption_key), passwords)
    set_auth_store(lambda db: SqlAuthStore(session_of(db)), AuthServices(
        passwords=passwords, verify=security.verify_password, needs_rehash=security.needs_rehash,
        dummy_hash=security.hash_password("dummy-password-for-timing"),
        allow_impersonation=lambda: settings.allow_impersonation,
    ))
    wire_delivery()
    set_chat_confirmation(confirm_telegram)
    set_notify_store(lambda db: SqlNotifyStore(session_of(db)))
    set_config_verifier(lambda db, actor, code: factors.verify_admin_factor(db, actor, code, factors.clock()))
    set_push_store(SqlPushStore)
    task_providers.resources = lambda db: TaskResources(SqlTaskStore(db), SqlPushStore(db), SqlQueueStore(db))
    set_journal_reader(SqlJournalReader)

    guests.set_guest_dictionaries(lambda db: SqlGuestDictionaries(session_of(db)))
    context.set_catalog_store(lambda db: SqlStayCatalog(session_of(db)))
    context.set_allocation_store(lambda db: SqlAllocationStore[allocation.AllocationState](session_of(db)))

    def coverage_resources(db: Session) -> coverage.Resources:
        store = context.allocation_store(db)
        duty = TimesheetDuty(db)
        return coverage.Resources(
            store=SqlCoverageStore(db, store.invalidate),
            state=lambda: allocation.current_state(store),
            context=lambda first, last, duty: context.load_context(db, first, last, duty),
            fund=lambda first, last: fund_versions.fund_for(db, first, last),
            duty=duty, writer=duty,
        )

    _ops.set_coverage(coverage_resources)

    def booking_resources(db: Session) -> reservations.Resources:
        store = context.allocation_store(db)
        return reservations.Resources(
            store=SqlReservationStore(db, store.invalidate),
            state=lambda: allocation.current_state(store),
            context=lambda first, last, duty: context.load_context(db, first, last, duty),
            fund=lambda first, last: fund_versions.fund_for(db, first, last),
            dictionaries=SqlGuestDictionaries(db),
            fund_on=lambda day: fund_versions.fund_on(db, day),
            fund_for_stays=lambda first, last: fund_versions.fund_for_stays(db, first, last),
            category_exists=lambda cid: fund_versions.category_exists(db, cid),
            unit_exists=lambda uid: fund_versions.unit_exists(db, uid),
            version_cuts=lambda: fund_versions.version_cuts(db),
            validate_fields=lambda fields: guests.validate_fields(db, "reservation", fields),
            searchable_codes=lambda: guests.searchable_codes(db, "reservation"),
            allocate=lambda: allocation.run_allocation(store),
            escort=lambda row: context.reservation_escort(db, row),
            cleanup=lambda rid, group: coverage.cleanup_lines(coverage_resources(db), rid, group),
            owns_reservation=lambda eid, rid: mine.owns_reservation(db, eid, rid),
            check_change=lambda current, doc: mine.check_reservation_change(db, current, doc),
            owned_among=lambda eid, ids: mine.owned_among(db, eid, ids),
            check_no_gained=lambda eid, had, owned: mine.check_no_gained_guests(db, eid, had, owned),
        )

    def availability(db: Session) -> Availability:
        booking = booking_resources(db)
        return Availability(SqlAvailabilityStore(db), booking, booking.allocate, booking.unit_exists)

    _ops.set_availability(availability)
    context.set_booking_resources(lambda db: booking_resources(session_of(db)))
    directories_api.set_resources(lambda db: Directories(
        SqlStayCatalog(db), SqlGuestDictionaries(db),
        lambda: guests.reindex_search(db), lambda: reservations.reindex_search(booking_resources(db)),
        booking_resources(db).store.vip_code_in_use,
    ))

    def guest_readers(db: Session) -> GuestReaders[Guest]:
        access = GuestAccess(
            lambda employee, gid: mine.owns_guest(db, employee, gid),
            lambda link_id: link_guests(db, link_id),
            lambda employee: mine.my_reservation_ids(db, employee),
        )
        return GuestReaders(
            SqlGuestDirectory(db), SqlGuestHistory(db), access,
            lambda g: SqlGuestProfile(db, g, lambda session, guest: reservations.guest_profile_extra(
                booking_resources(session), guest.id, guest.vip_code_id,
            )),
        )

    def view_reader(db: Session) -> SqlViewReader:
        return SqlViewReader(db, TimesheetDuty(db), guest_readers(db))

    guest_edit.set_guest_readers(lambda db: guest_readers(session_of(db)))
    readers.calendar = SqlCalendarReader
    readers.views = view_reader
    readers.butlers = lambda db: SqlButlerReader(db, TimesheetDuty(db))
    readers.bookings = SqlBookingReader
    readers.booking_export = lambda db: SqlExportOperation(db, readers.bookings(db))
    readers.view_export = lambda db: SqlExportOperation(db, readers.views(db))
    readers.export = lambda db: SqlExportOperation(db, SqlExportReader(db, view_reader(db)))
    readers.guests = lambda db: SqlGuestReader(db, TimesheetDuty(db), guest_readers(db))
    set_day_reader(lambda db: SqlDayReader(db, coverage_resources(db)))
    cars_api.set_car_store(SqlCarStore)
    set_employee_store(lambda db: SqlEmployeeStore(db, SqlEmploymentStore(db), SqlCarStore(db), SqlBankEntries(db)))
    time_composition.set_employment_store(SqlEmploymentStore)
    set_dispatch_lock(lambda: try_lock("night-dispatch"))
    night.set_report_store(lambda db: SqlReportStore(session_of(db)))
    night.set_car_store(lambda db: SqlCarStore(session_of(db)))
    night.set_dictionary_store(lambda db: SqlDictionaryStore(session_of(db)))
    night_dicts_api.set_dictionary_store(SqlDictionaryStore)
    media.set_rules_provider(lambda db: schedule_helpers.load_rules(time_composition.schedule_config(db)))
    media.set_delete_guard(photo_delete_blocker)
    register_dispatch_hooks()
    core_auth.set_employee_loader(lambda db, pk: db.get(Employee, pk))
    set_statement_resources(lambda db: StatementResources(SqlStatementStore(db), DocumentFiles()))
    set_template_settings(SqlStatementStore)
    statement_kinds.set_lookup(lambda db, code: statement_kind_exists(SqlStatementStore(db), code))
    set_backups(LocalBackups())
    set_task_links_provider(lambda db: stay_links(SqlTaskStore(session_of(db))))
    guest_merge.set_task_guest_repoint(lambda db, keep, drop: repoint_guest_sources(SqlTaskStore(session_of(db)), keep, drop))
