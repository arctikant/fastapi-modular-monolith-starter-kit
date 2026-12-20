import ast
import importlib
import tomllib
from pathlib import Path

from fastapi import FastAPI

from app.core.queue import broker as core_broker
from app.core.services.mail.providers.aiosmtplib.tasks import send_email_task

SINGULAR_LAYER_TO_PLURAL = {
    'route': 'routes',
    'listener': 'listeners',
    'task': 'tasks',
    'service': 'services',
    'repository': 'repositories',
    'model': 'models',
}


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

    def test_modules_namespace_matches_import_linter_wildcard_invariants(self) -> None:
        modules_dir = Path(__file__).resolve().parents[3] / 'app' / 'modules'
        init_path = modules_dir / '__init__.py'

        assert init_path.is_file(), 'app/modules/__init__.py must exist'
        init_tree = ast.parse(init_path.read_text(encoding='utf-8'), filename=str(init_path))
        assert init_tree.body == [], (
            'app/modules/__init__.py must remain empty (comments only) so module internals '
            'cannot be re-exported around the import-linter facade contract.'
        )

        for entry in sorted(modules_dir.iterdir()):
            if entry.name in {'__init__.py', '__pycache__'}:
                continue
            assert entry.is_dir() and (entry / '__init__.py').is_file(), (
                f'Unexpected non-package entry app/modules/{entry.name}: keep app/modules/ strictly '
                'for module packages (move shared utilities to app/core/).'
            )

            for child in sorted(entry.iterdir()):
                if child.name == '__pycache__':
                    continue
                if child.is_file() and child.suffix == '.py':
                    stem = child.stem
                elif child.is_dir():
                    stem = child.name
                else:
                    continue

                if stem in SINGULAR_LAYER_TO_PLURAL:
                    plural = SINGULAR_LAYER_TO_PLURAL[stem]
                    raise AssertionError(
                        f'Module app/modules/{entry.name} defines singular layer {child.name!r}; '
                        f'use canonical plural name {plural!r} so import-linter wildcard layers apply.'
                    )

    def test_every_module_has_import_linter_protected_facade_contract(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        modules_dir = repo_root / 'app' / 'modules'
        pyproject_data = tomllib.loads((repo_root / 'pyproject.toml').read_text(encoding='utf-8'))
        contracts: list[dict[str, object]] = pyproject_data['tool']['importlinter']['contracts']

        module_names = sorted(
            entry.name
            for entry in modules_dir.iterdir()
            if entry.is_dir() and entry.name != '__pycache__' and (entry / '__init__.py').is_file()
        )
        assert module_names, 'Expected at least one module package under app/modules/'

        allowed_bootstrap = {'app.bootstrap.models', 'app.bootstrap.listeners', 'app.bootstrap.tasks'}

        for mod in module_names:
            protected_pattern = f'app.modules.{mod}.*'
            own_module = f'app.modules.{mod}'
            max_allowed = {own_module} | allowed_bootstrap

            matching = [
                contract
                for contract in contracts
                if contract.get('type') == 'protected'
                and isinstance(protected_modules := contract.get('protected_modules'), list)
                and protected_pattern in protected_modules
            ]
            assert matching, (
                f'Module app/modules/{mod} is missing a type = "protected" facade contract in '
                f'pyproject.toml with protected_modules containing {protected_pattern!r}.'
            )

            valid = [
                contract
                for contract in matching
                if contract.get('as_packages', True) is True
                and isinstance(allowed_importers := contract.get('allowed_importers'), list)
                and own_module in allowed_importers
                and set(allowed_importers) <= max_allowed
            ]
            assert valid, (
                f'Protected facade contract for app/modules/{mod} must use as_packages = true, '
                f'include {own_module!r}, and only allow importers from {sorted(max_allowed)}.'
            )
