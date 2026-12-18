import importlib

from fastapi import FastAPI

from app.core.queue import broker as core_broker
from app.core.services.mail.providers.aiosmtplib.tasks import send_email_task


class TestBootstrapWiring:
    def test_bootstrap_tasks_registers_core_and_module_tasks(self) -> None:
        module = importlib.import_module('app.bootstrap.tasks')
        assert hasattr(module, 'tasks')

        mail_task = core_broker.find_task('mail.send')
        cleanup_task = core_broker.find_task('files.cleanup_expired_files')
        assert mail_task is send_email_task
        assert cleanup_task is not None
        assert cleanup_task.labels['schedule'] == [{'cron': '0 3 * * *'}]

    def test_bootstrap_models_registers_domain_tables(self) -> None:
        from app.bootstrap.models import BaseModel

        assert {'account_users', 'account_tokens', 'files_storage_files', 'jobs_tasks'}.issubset(
            BaseModel.metadata.tables.keys()
        )

    def test_bootstrap_routers_and_listeners_import_cleanly(self) -> None:
        importlib.import_module('app.bootstrap.listeners')
        from app.bootstrap.routers import router_v1

        probe_app = FastAPI()
        probe_app.include_router(router_v1)
        paths = probe_app.openapi()['paths'].keys()

        assert any(path.startswith('/account/') for path in paths)
        assert any(path.startswith('/jobs/') for path in paths)
        assert any(path.startswith('/storage/') for path in paths)
