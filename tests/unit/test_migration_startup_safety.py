import os
import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_docker_default_and_compose_web_startup_are_migration_free():
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    compose = (PROJECT_ROOT / "compose.yaml").read_text(encoding="utf-8")
    web_service = compose.split("  web:", maxsplit=1)[1].split("  redis:", maxsplit=1)[0]
    migration_service = compose.split("  migrate:", maxsplit=1)[1].split(
        "\n\nvolumes:", maxsplit=1
    )[0]

    assert 'CMD ["uvicorn", "app.main:app"' in dockerfile
    assert "alembic" not in dockerfile.lower()
    assert 'command: ["uvicorn", "app.main:app"' in web_service
    assert "alembic" not in web_service.lower()
    assert 'profiles: ["migrations"]' in migration_service
    assert 'command: ["alembic", "upgrade", "head"]' in migration_service
    assert "MIGRATION_DATABASE_URL:" in migration_service
    assert "\n      DATABASE_URL:" not in migration_service


def test_alembic_requires_migration_url_and_never_uses_runtime_url():
    environment = os.environ.copy()
    environment.pop("MIGRATION_DATABASE_URL", None)
    environment["DATABASE_URL"] = "sqlite://"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "current"],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "MIGRATION_DATABASE_URL is required for Alembic" in output
    assert "the application DATABASE_URL is not used" in output


def test_compose_isolates_publication_volume_and_requires_authenticated_redis():
    compose = (PROJECT_ROOT / "compose.yaml").read_text(encoding="utf-8")
    dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")
    web_service = compose.split("  web:", maxsplit=1)[1].split(
        "  redis:", maxsplit=1
    )[0]
    redis_service = compose.split("  redis:", maxsplit=1)[1].split(
        "  migrate:", maxsplit=1
    )[0]

    assert compose.startswith("name: ecotrack-publish\n")
    assert "name: ecotrack_publish_postgres_data" in compose
    assert "evsproject_postgres_data" not in compose
    assert "external: false" in compose
    assert "@db:5432/ecotrack_publish_demo" in compose
    assert "@redis:6379/0" in compose
    assert '"127.0.0.1:8011:8000"' in compose
    assert "SESSION_COOKIE_NAME: ecotrack_publish_session" in web_service
    assert "CSRF_COOKIE_NAME: ecotrack_publish_csrf" in web_service
    assert "ENVIRONMENT: development" in web_service
    assert "DATABASE_URL: postgresql+psycopg://ecotrack_runtime:" in web_service
    assert "@db:5432/ecotrack_publish_demo" in web_service
    assert "REDIS_URL: redis://ecotrack_app:" in web_service
    assert "@redis:6379/0" in web_service
    assert "condition: service_healthy" in web_service
    assert "REDISCLI_AUTH: ${REDIS_ACL_PASSWORD:?" in redis_service
    assert "redis-cli" in redis_service and "ping" in redis_service
    assert "ports:" not in redis_service
    assert "volumes:" not in redis_service
    assert '"--appendonly", "no"' in redis_service

    assert "!.env.example" not in dockerignore
    assert ".env.*" in dockerignore
    assert "**/.env*" in dockerignore
    assert "*.acl" in dockerignore
    assert "*.secret" in dockerignore
    assert "*.secrets" in dockerignore
    assert "*.pem" in dockerignore
    assert "*.key" in dockerignore
    assert "*.p12" in dockerignore
    assert "*.tfvars" in dockerignore
