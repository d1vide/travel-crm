from collections import Counter
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app.modules.bookings.completion import business_date
from app.modules.clients.models import Client
from app.modules.requests.models import TravelRequest
from app.showcase import CASES, Journal, Showcase, ShowcaseError, seed_catalogue
from tests.conftest import DEMO_PASSWORD
from tests.payment_gateway import gateway as gateway


def test_showcase_real_workflow_resume_and_preserve_edits(client, database, gateway, tmp_path):
    with database.sessions() as session:
        today = business_date(session)
    ids = seed_catalogue(database, today)
    assert seed_catalogue(database, today + timedelta(days=1)) == ids
    state = tmp_path / "showcase.json"
    with httpx.Client(base_url=gateway.url, timeout=10, trust_env=False) as checkout:
        showcase = Showcase(client, checkout, Journal(state, today), "http://testserver")
        showcase.login(DEMO_PASSWORD)
        offers = [showcase.get(f"/api/tours/{identity}") for identity in ids]

        # Lose responses after client and payment commits: resuming must not create
        # duplicate customers or reserve the payment amount twice.
        accepted = showcase.accepted
        lost = set()

        def lose_response(response, label):
            if label in {"case-00:client", "case-16:payment:1"} and label not in lost:
                lost.add(label)
                raise ShowcaseError("Simulated interrupted response")
            return accepted(response, label)

        showcase.accepted = lose_response
        with pytest.raises(ShowcaseError, match="interrupted"):
            showcase.run(offers)
        with pytest.raises(ShowcaseError, match="interrupted"):
            showcase.run(offers)
        showcase = Showcase(client, checkout, Journal(state, today), "http://testserver")
        showcase.login(DEMO_PASSWORD)
        showcase.run(offers)
        requests = showcase.get("/api/requests?page_size=100")
        assert requests["total"] == len(CASES) == 24
        assert {row["status"] for row in showcase.get("/api/requests")["items"]} == {
            "new",
            "in_progress",
            "offer_prepared",
            "booked",
            "completed",
            "cancelled",
        }
        assert Counter(row["status"] for row in requests["items"]) == {
            "new": 4,
            "in_progress": 4,
            "offer_prepared": 7,
            "booked": 4,
            "completed": 2,
            "cancelled": 3,
        }
        header = {
            "Authorization": "Bearer "
            + client.post(
                "/api/auth/login", json={"email": "head@example.com", "password": DEMO_PASSWORD}
            ).json()["access_token"]
        }
        report = client.get(
            "/api/reports/summary",
            headers=header,
            params={"date_from": str(today), "date_to": str(today)},
        ).json()
        assert report["requests_created"] == 24
        assert report["bookings_confirmed"] == 8
        assert report["payments_succeeded_amount"] == "498400.00"
        assert report["refunds_succeeded_amount"] == "87700.00"
        # A completed journal is a no-op, even after the presenter edits data.
        with database.sessions.begin() as session:
            customer = session.scalar(select(Client).order_by(Client.client_number))
            customer.note = "Изменено во время показа"
            identity = customer.id
        showcase = Showcase(client, checkout, Journal(state, today), "http://testserver")
        showcase.run(offers)
        with database.sessions() as session:
            assert session.scalar(select(func.count()).select_from(Client)) == 24
            assert session.scalar(select(func.count()).select_from(TravelRequest)) == 24
            assert session.get(Client, identity).note == "Изменено во время показа"
