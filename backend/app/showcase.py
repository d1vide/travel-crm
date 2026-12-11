"""Populate an isolated local showcase through the application's normal commands."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import get_settings
from app.core.database import Database
from app.modules.bookings.completion import business_date
from app.modules.tours.models import TourOffer
from app.modules.tours.normalization import normalize_destination

# Fictional people, hotels and supplier; no real contact or document data.
CASES = (
    ("Алина Миронова", "new", 0, "Тихий отель у моря, завтраки, прямой перелёт."),
    ("Дмитрий Лесков", "new", 1, "Отпуск вдвоём, номер с видом на море."),
    ("Ольга Ветрова", "new", 2, "Семейный отдых, детский бассейн и трансфер."),
    ("Михаил Рощин", "new", 3, "Короткая поездка на выходные, экскурсия по центру."),
    ("Елена Светлова", "work", 4, "Неспешные прогулки, отель рядом с набережной."),
    ("Артём Берестов", "work", 5, "Горы и экскурсии, без сложных пеших маршрутов."),
    ("Мария Озерова", "work", 6, "Пляж и тёплое море, питание включено."),
    ("Сергей Луговой", "work", 7, "Два отдельных спальных места, удобный вылет."),
    ("Ксения Рябинина", "offer", 0, "Сравнить два отеля, важен собственный пляж."),
    ("Павел Кедров", "offer", 1, "Готов выбрать после обсуждения с супругой."),
    ("Наталья Зорина", "offer", 2, "Семейный номер и анимация для детей."),
    ("Игорь Полянский", "offer", 3, "Нужна подборка для согласования дат отпуска."),
    ("Вера Соколова", "pending", 4, "Тур выбран, ждём номер бронирования от поставщика."),
    ("Андрей Яснов", "pending", 5, "Данные туриста получены, запрос направлен поставщику."),
    ("Дарья Климова", "confirmed", 6, "Бронь подтверждена, можно выставить счёт."),
    ("Роман Волков", "partial", 0, "Внесён аванс 30%, остаток перед поездкой."),
    ("Софья Белова", "paid", 1, "Полная оплата двумя платежами, документы проверены."),
    ("Тимофей Крылов", "failed", 7, "Первая оплата отклонена, нужна повторная попытка."),
    ("Анастасия Липова", "completed", 8, "Поездка завершена, клиенту понравилась экскурсия."),
    ("Виктор Заречный", "completed", 9, "Вернулись из отпуска, планируют следующую поездку."),
    ("Полина Туманова", "cancelled", 2, "Отпуск перенесли, вернутся к подбору позже."),
    ("Максим Гранов", "rejected", 3, "Поставщик не подтвердил наличие номера."),
    ("Екатерина Северова", "refunded", 4, "Поездку отменили, оплата полностью возвращена."),
    ("Никита Речной", "refund_partial", 5, "Отмена подтверждена, оформлена первая часть возврата."),
)
OFFERS = (
    ("Сочи · морской бриз", "Сочи", 28, 7, 2, "98000.00"),
    ("Анталья · лазурный берег", "Турция, Анталья", 42, 9, 2, "186000.00"),
    ("Хургада · семейные каникулы", "Египет, Хургада", 35, 10, 4, "248000.00"),
    ("Казань · город открытий", "Казань", 14, 3, 2, "52000.00"),
    ("Петербург · огни набережных", "Санкт-Петербург", 21, 4, 2, "64000.00"),
    ("Алтай · горные тропы", "Алтай", 60, 6, 1, "79000.00"),
    ("Пхукет · тропический отпуск", "Таиланд, Пхукет", 50, 11, 2, "224000.00"),
    ("Дубай · солнце и город", "ОАЭ, Дубай", 32, 7, 2, "172000.00"),
    ("Казань · осенние выходные", "Казань", -12, 3, 2, "48000.00"),
    ("Сочи · бархатный сезон", "Сочи", -18, 7, 2, "92000.00"),
)
# The first page contains twenty rows. Mix stages so all lanes have examples.
CASE_ORDER = (0, 4, 8, 18, 1, 5, 9, 12, 14, 16, 19, 20, 2, 6, 10, 13, 15, 17, 21, 22, 23, 3, 7, 11)


class ShowcaseError(Exception):
    """Safe diagnostic without credentials or public-link tokens."""


class Journal:
    """Persist command inputs before sending, so interrupted runs can be resumed."""

    def __init__(self, path, today):
        self.path = Path(path)
        self.data = (
            json.loads(self.path.read_text(encoding="utf-8"))
            if self.path.exists()
            else {"date": str(today), "commands": {}, "complete": False}
        )
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)


def seed_catalogue(database, today):
    ids = []
    with database.sessions.begin() as session:
        for index, (title, destination, offset, nights, count, price) in enumerate(OFFERS):
            identity = uuid5(NAMESPACE_URL, f"travelcrm-showcase-v1:offer:{index}")
            starts = today + timedelta(days=offset)
            session.execute(
                insert(TourOffer)
                .values(
                    id=identity,
                    title=title,
                    destination=destination,
                    destination_normalized=normalize_destination(destination),
                    starts_on=starts,
                    ends_on=starts + timedelta(days=nights),
                    tourist_count=count,
                    supplier="Демо-туроператор «Горизонт»",
                    services=["Отель", "Трансфер", "Завтраки", "Экскурсия"],
                    price=Decimal(price),
                    currency="RUB",
                    is_active=True,
                    version=1,
                )
                .on_conflict_do_nothing(index_elements=[TourOffer.id])
            )
            ids.append(str(identity))
    return ids


class Showcase:
    def __init__(self, http, checkout, journal, origin):
        self.http = http
        self.checkout = checkout
        self.journal = journal
        self.origin = origin
        self.headers = {}

    @staticmethod
    def accepted(response, label):
        if response.status_code not in (200, 201, 202):
            raise ShowcaseError(f"{label}: HTTP {response.status_code}")
        return response.json()

    def login(self, password):
        result = self.accepted(
            self.http.post(
                "/api/auth/login",
                json={"email": "manager@example.com", "password": password},
            ),
            "Вход менеджера",
        )
        self.headers = {"Authorization": "Bearer " + result["access_token"]}

    def get(self, path):
        return self.accepted(self.http.get(path, headers=self.headers), "Чтение данных")

    def command(self, label, method, path, body=None):
        commands = self.journal.data["commands"]
        if label not in commands:
            commands[label] = {"method": method, "path": path, "body": body}
            self.journal.save()
        command = commands[label]
        if "result" not in command:
            response = self.http.request(
                command["method"],
                command["path"],
                json=command["body"],
                headers={
                    **self.headers,
                    "Idempotency-Key": str(uuid5(NAMESPACE_URL, "showcase-v1:" + label)),
                },
            )
            if 400 <= response.status_code < 500:
                # A rejected command can be corrected in code before retrying.
                del commands[label]
                self.journal.save()
            command["result"] = self.accepted(response, label)
            self.journal.save()
        return command["result"]

    def action(self, label, collection, row, action, **values):
        return self.command(
            label,
            "POST",
            f"/api/{collection}/{row['id']}/actions/{action}",
            {"version": row["version"], **values},
        )

    def pay(self, label, booking, amount, outcome="succeeded"):
        current = self.get(f"/api/bookings/{booking['id']}")
        payment = self.command(
            label,
            "POST",
            f"/api/bookings/{booking['id']}/payments",
            {"version": current["version"], "amount": amount, "currency": "RUB"},
        )
        payment = self.get(f"/api/payments/{payment['id']}")
        if payment["status"] == "pending":
            if not payment["payment_url"]:
                raise ShowcaseError("Платёжная ссылка ещё не готова; повторите подготовку")
            response = self.checkout.post(
                urlsplit(payment["payment_url"]).path,
                data={"outcome": outcome},
                headers={"Origin": self.origin},
            )
            if response.status_code != 200:
                raise ShowcaseError(f"Тестовая оплата: HTTP {response.status_code}")
            payment = self.get(f"/api/payments/{payment['id']}")
        if payment["status"] != outcome:
            raise ShowcaseError("Не подтверждён ожидаемый результат тестовой оплаты")
        return payment

    def populate_case(self, index, offer):
        name, phase, _, wishes = CASES[index]
        tag = f"case-{index:02}"
        customer = self.command(
            tag + ":client",
            "POST",
            "/api/clients",
            {
                "full_name": name,
                "phone": None,
                "email": f"traveller.{index + 1:02}@example.com",
                "preferences": wishes,
                "note": "Вымышленный клиент демонстрационного стенда.",
                "duplicate_acknowledged": False,
            },
        )
        row = self.command(
            tag + ":request",
            "POST",
            "/api/requests",
            {
                "client_id": customer["id"],
                "manager_id": None,
                **{
                    key: offer[key]
                    for key in ("destination", "starts_on", "ends_on", "tourist_count")
                },
                "budget": str(Decimal(offer["price"]) + Decimal("20000.00")),
                "wishes": wishes,
            },
        )
        for number, (channel, message) in enumerate(
            (
                ("phone", "Обсудили направление и даты отпуска. " + wishes),
                ("messenger", "Зафиксировали пожелания и бюджет. Следующий контакт согласован."),
            )
        ):
            occurred = datetime.combine(
                date.fromisoformat(self.journal.data["date"]) - timedelta(days=2 - number),
                datetime.min.time(),
                tzinfo=UTC,
            ) + timedelta(hours=8 + index % 8)
            self.command(
                tag + f":communication:{number}",
                "POST",
                f"/api/clients/{customer['id']}/communications",
                {
                    "request_id": row["id"],
                    "channel": channel,
                    "text": message,
                    "occurred_at": occurred.isoformat().replace("+00:00", "Z"),
                },
            )
        if phase == "new":
            return
        row = self.action(tag + ":start", "requests", row, "start-work")
        if phase == "work":
            return
        if phase == "cancelled":
            self.action(tag + ":cancel", "requests", row, "cancel", reason=wishes)
            return
        selection = self.command(
            tag + ":selection",
            "POST",
            f"/api/requests/{row['id']}/selections",
            {"version": row["version"], "tour_offer_ids": [offer["id"]]},
        )
        self.command(tag + ":link", "POST", f"/api/selections/{selection['id']}/public-link")
        row = self.get(f"/api/requests/{row['id']}")
        if phase == "offer":
            self.command(tag + ":tourist-link", "POST", f"/api/requests/{row['id']}/tourist-link")
            return
        row = self.command(
            tag + ":choose",
            "PUT",
            f"/api/requests/{row['id']}/selected-tour",
            {"version": row["version"], "selection_item_id": selection["items"][0]["id"]},
        )
        self.command(
            tag + ":tourists",
            "PUT",
            f"/api/requests/{row['id']}/tourists",
            {
                "request_version": row["version"],
                "tourists": [
                    {
                        "id": None,
                        "full_name": name if number == 0 else f"Попутчик {name}",
                        "birth_date": "1993-05-17",
                        "document_type": "passport",
                        "document_number": f"DEMO-{index:02}-{number:02}",
                        "document_expires_on": None,
                    }
                    for number in range(offer["tourist_count"])
                ],
            },
        )
        row = self.get(f"/api/requests/{row['id']}")
        booking = self.command(
            tag + ":booking",
            "POST",
            f"/api/requests/{row['id']}/bookings",
            {"version": row["version"]},
        )
        if phase == "pending":
            return
        if phase == "rejected":
            self.action(tag + ":reject", "bookings", booking, "reject", reason=wishes)
            return
        booking = self.action(
            tag + ":confirm",
            "bookings",
            booking,
            "confirm",
            supplier_booking_number=f"HORIZON-DEMO-{index + 1:04}",
        )
        if phase == "confirmed":
            return
        total = Decimal(offer["price"])
        first_amount = (total * Decimal("0.30")).quantize(Decimal("0.01"))
        first = self.pay(
            tag + ":payment:1",
            booking,
            str(first_amount),
            "failed" if phase == "failed" else "succeeded",
        )
        if phase in ("partial", "failed"):
            return
        second = self.pay(tag + ":payment:2", booking, str(total - first_amount))
        if phase == "completed":
            row = self.get(f"/api/requests/{row['id']}")
            self.action(tag + ":complete", "requests", row, "complete")
        if phase in ("refunded", "refund_partial"):
            booking = self.get(f"/api/bookings/{booking['id']}")
            booking = self.action(
                tag + ":ask-cancel",
                "bookings",
                booking,
                "request-cancellation",
                reason="Клиент перенёс поездку по личным обстоятельствам.",
            )
            self.action(
                tag + ":confirm-cancel",
                "bookings",
                booking,
                "confirm-cancellation",
                supplier_response="Поставщик подтвердил отмену без удержаний.",
            )
            for number, payment in enumerate((first, second) if phase == "refunded" else (first,)):
                refund = self.command(
                    tag + f":refund:{number}",
                    "POST",
                    f"/api/payments/{payment['id']}/refunds",
                    {"amount": payment["amount"], "currency": "RUB"},
                )
                refund = self.get(f"/api/refunds/{refund['id']}")
                if refund["status"] != "succeeded":
                    raise ShowcaseError("Возврат ещё не подтверждён; повторите подготовку")

    def run(self, offers):
        if self.journal.data["complete"]:
            print("Демонстрационные данные уже подготовлены; изменения пользователя сохранены.")
            return
        for position, index in enumerate(CASE_ORDER):
            offer_index = CASES[index][2]
            self.populate_case(index, offers[offer_index])
            print(f"[OK] Сценарий {position + 1}/{len(CASES)}")
        self.journal.data["complete"] = True
        self.journal.save()


def main():
    parser = argparse.ArgumentParser(description="Подготовка отдельного демонстрационного стенда")
    parser.add_argument("--state", default="/app/demo-state/showcase.json")
    args = parser.parse_args()
    database = None
    try:
        settings = get_settings()
        if settings.app_env != "development" or not settings.seed_demo:
            raise ShowcaseError("Нужны APP_ENV=development и SEED_DEMO=true")
        database = Database(settings)
        with database.sessions() as lock:
            lock.execute(select(func.pg_advisory_xact_lock(914202612)))
            journal = Journal(args.state, business_date(lock))
            ids = seed_catalogue(database, date.fromisoformat(journal.data["date"]))
            with (
                httpx.Client(base_url="http://127.0.0.1:8000", timeout=30, trust_env=False) as http,
                httpx.Client(
                    base_url=settings.payment_stub_url, timeout=30, trust_env=False
                ) as checkout,
            ):
                showcase = Showcase(http, checkout, journal, settings.public_app_url)
                showcase.login(settings.demo_password.get_secret_value())
                showcase.run([showcase.get(f"/api/tours/{identity}") for identity in ids])
        return 0
    except ShowcaseError as error:
        print(f"[FAIL] {error}")
        return 1
    except Exception:
        print("[FAIL] Подготовка прервана. Проверьте готовность сервисов и повторите команду.")
        return 1
    finally:
        if database is not None:
            database.close()


if __name__ == "__main__":
    raise SystemExit(main())
