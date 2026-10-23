from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from threading import Event, Lock

from fastapi import Depends
from fastapi.testclient import TestClient

from herb_price_pipeline.api import dependencies
from herb_price_pipeline.api.app import create_app


class _Session:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _Engine:
    def __init__(self) -> None:
        self.disposed = False

    def dispose(self) -> None:
        self.disposed = True


class _InjectedSessionFactory:
    def __init__(self, engine: _Engine) -> None:
        self.engine = engine
        self.sessions: list[_Session] = []

    def __call__(self) -> _Session:
        session = _Session()
        self.sessions.append(session)
        return session


def _use_session_dependency(app: object) -> None:
    request = SimpleNamespace(app=app)
    dependency = dependencies.get_db_session(request)  # type: ignore[arg-type]
    next(dependency)
    dependency.close()


def test_lazy_session_factory_is_initialized_once_for_concurrent_requests(
    monkeypatch,
) -> None:
    application = create_app()
    first_creation_started = Event()
    second_creation_started = Event()
    release_creation = Event()
    creation_lock = Lock()
    engine_creation_count = 0

    def create_engine(_settings: object) -> object:
        nonlocal engine_creation_count
        with creation_lock:
            engine_creation_count += 1
            creation_number = engine_creation_count
        if creation_number == 1:
            first_creation_started.set()
            release_creation.wait(timeout=2)
        else:
            second_creation_started.set()
        return object()

    monkeypatch.setattr(
        dependencies.DatabaseSettings,
        "from_env",
        staticmethod(lambda: object()),
    )
    monkeypatch.setattr(dependencies, "create_database_engine", create_engine)
    monkeypatch.setattr(
        dependencies,
        "create_session_factory",
        lambda _engine: _Session,
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(_use_session_dependency, application)
        assert first_creation_started.wait(timeout=1)
        second = executor.submit(_use_session_dependency, application)
        second_creation_started.wait(timeout=0.2)
        release_creation.set()
        first.result(timeout=2)
        second.result(timeout=2)

    assert engine_creation_count == 1


def test_application_owned_engine_is_disposed_on_shutdown(monkeypatch) -> None:
    engine = _Engine()
    monkeypatch.setattr(
        dependencies.DatabaseSettings,
        "from_env",
        staticmethod(lambda: object()),
    )
    monkeypatch.setattr(
        dependencies,
        "create_database_engine",
        lambda _settings: engine,
    )
    monkeypatch.setattr(
        dependencies,
        "create_session_factory",
        lambda _engine: _Session,
    )
    application = create_app()

    @application.get("/uses-database")
    def uses_database(_session=Depends(dependencies.get_db_session)) -> dict[str, bool]:
        return {"ok": True}

    with TestClient(application) as client:
        assert client.get("/uses-database").status_code == 200
        assert engine.disposed is False

    assert engine.disposed is True


def test_injected_session_factory_is_used_and_session_closes_after_success() -> None:
    engine = _Engine()
    session_factory = _InjectedSessionFactory(engine)
    application = create_app(session_factory)
    assert not hasattr(application.state, "application_owned_engine")

    @application.get("/uses-injected-database")
    def uses_database(
        session=Depends(dependencies.get_db_session),
    ) -> dict[str, bool]:
        return {"injected": session is session_factory.sessions[-1]}

    with TestClient(application) as client:
        response = client.get("/uses-injected-database")

    assert response.status_code == 200
    assert response.json() == {"injected": True}
    assert len(session_factory.sessions) == 1
    assert session_factory.sessions[0].closed is True
    assert engine.disposed is False


def test_injected_session_closes_when_request_handler_fails() -> None:
    session_factory = _InjectedSessionFactory(_Engine())
    application = create_app(session_factory)

    @application.get("/failing-database-request")
    def failing_request(_session=Depends(dependencies.get_db_session)) -> None:
        raise RuntimeError("request failed")

    with TestClient(application, raise_server_exceptions=False) as client:
        response = client.get("/failing-database-request")

    assert response.status_code == 500
    assert len(session_factory.sessions) == 1
    assert session_factory.sessions[0].closed is True
