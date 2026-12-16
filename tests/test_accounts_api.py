"""API and persistence tests against an isolated in-memory SQLite database."""

import os
import unittest

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from server.database.models import Base, MatchResult, UserAccount
from server.database.results import persist_completed_race
from server.database.session import get_session
from server.main import app
from server.security.passwords import verify_password


class AccountAPITest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.old_database_url = os.environ.pop("DATABASE_URL", None)
        self.old_jwt_secret = os.environ.get("JWT_SECRET_KEY")
        os.environ["JWT_SECRET_KEY"] = "test-only-secret-key-with-at-least-32-chars"
        self.engine = create_async_engine(
            "sqlite+aiosqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.session_factory = async_sessionmaker(bind=self.engine, expire_on_commit=False)

        async def override_session():
            async with self.session_factory() as session:
                yield session

        app.dependency_overrides[get_session] = override_session
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        app.dependency_overrides.pop(get_session, None)
        await self.engine.dispose()
        if self.old_database_url is not None:
            os.environ["DATABASE_URL"] = self.old_database_url
        else:
            os.environ.pop("DATABASE_URL", None)
        if self.old_jwt_secret is not None:
            os.environ["JWT_SECRET_KEY"] = self.old_jwt_secret
        else:
            os.environ.pop("JWT_SECRET_KEY", None)

    async def _register(self, login: str) -> dict:
        response = await self.client.post(
            "/api/auth/register",
            json={"login": login, "password": "correct-horse-42"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertNotIn("password_hash", response.json())
        return response.json()

    async def _login(self, login: str) -> str:
        response = await self.client.post(
            "/api/auth/login",
            json={"login": login, "password": "correct-horse-42"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["token_type"], "bearer")
        return response.json()["access_token"]

    async def test_registration_login_and_token_protected_account(self) -> None:
        created = await self._register("Driver.One")
        self.assertEqual(created["login"], "driver.one")
        async with self.session_factory() as session:
            account = await session.get(UserAccount, created["id"])
            self.assertNotEqual(account.password_hash, "correct-horse-42")
            self.assertTrue(verify_password("correct-horse-42", account.password_hash))

        duplicate = await self.client.post(
            "/api/auth/register",
            json={"login": "DRIVER.ONE", "password": "another-password"},
        )
        self.assertEqual(duplicate.status_code, 409)
        bad_login = await self.client.post(
            "/api/auth/login",
            json={"login": "driver.one", "password": "incorrect-password"},
        )
        self.assertEqual(bad_login.status_code, 401)
        self.assertEqual((await self.client.get("/api/account/me")).status_code, 401)

        token = await self._login("driver.one")
        response = await self.client.get(
            "/api/account/me",
            headers={"Authorization": f"Bearer {token}", "X-User-ID": "99999"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], created["id"])

    async def test_stats_history_and_completed_result_persistence(self) -> None:
        first = await self._register("driver.first")
        second = await self._register("driver.second")
        first_token = await self._login("driver.first")
        second_token = await self._login("driver.second")
        async with self.session_factory() as session:
            completed = {
                "match_id": "test-match-0001",
                "phase": "FINISHED",
                "reason": "completed",
                "duration_seconds": 123.5,
            }
            self.assertTrue(await persist_completed_race(
                result=completed,
                player_one_id=first["id"],
                player_two_id=second["id"],
                winner_id=first["id"],
                session=session,
            ))
            self.assertFalse(await persist_completed_race(
                result=completed,
                player_one_id=first["id"],
                player_two_id=second["id"],
                winner_id=first["id"],
                session=session,
            ))
            # Disconnect results and other incomplete races are deliberately omitted.
            self.assertFalse(await persist_completed_race(
                result={
                    "match_id": "unfinished",
                    "phase": "FINISHED",
                    "reason": "opponent_disconnected",
                    "duration_seconds": 12.0,
                },
                player_one_id=first["id"],
                player_two_id=second["id"],
                winner_id=first["id"],
                session=session,
            ))
            count = await session.scalar(select(func.count(MatchResult.id)))
            self.assertEqual(count, 1)

        first_stats = await self.client.get(
            "/api/account/stats", headers={"Authorization": f"Bearer {first_token}"}
        )
        self.assertEqual(first_stats.json(), {"matches_played": 1, "wins": 1, "losses": 0})
        second_stats = await self.client.get(
            "/api/account/stats", headers={"Authorization": f"Bearer {second_token}"}
        )
        self.assertEqual(second_stats.json(), {"matches_played": 1, "wins": 0, "losses": 1})
        history = await self.client.get(
            "/api/account/matches?limit=10",
            headers={"Authorization": f"Bearer {first_token}"},
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json()["matches"][0]["id"], "test-match-0001")


if __name__ == "__main__":
    unittest.main()
