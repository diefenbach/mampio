"""The Dockerfile and the CI/CD and deploy workflows."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CI_CD = ROOT / ".github" / "workflows" / "ci-cd.yml"
DEPLOY = ROOT / ".github" / "workflows" / "deploy.yml"
DOCKERFILE = ROOT / "Dockerfile"
PRODUCTION_SETTINGS = ROOT / "src" / "project" / "settings" / "production.py"


def _dockerfile_cmd() -> list[str]:
    """Return the exec-form CMD of the Dockerfile as a list."""
    match = re.search(r"^CMD (\[.*\])$", DOCKERFILE.read_text(), re.MULTILINE)
    assert match, "Dockerfile needs an exec-form CMD"
    return json.loads(match.group(1))


def test_image_uses_a_single_build_stage():
    dockerfile = DOCKERFILE.read_text()
    assert dockerfile.count("FROM ") == 1
    assert "ENTRYPOINT" not in dockerfile
    assert "mkdir -p /app/src/staticfiles /app/src/media" in dockerfile
    assert "USER app" in dockerfile


def test_image_defaults_to_production_settings():
    """manage.py falls back to the development settings (DEBUG on); the image must not rely on that."""
    assert re.search(
        r"^ENV\b[^\n]*(?:\\\n[^\n]*)*\bDJANGO_SETTINGS_MODULE=project\.settings\.production\b",
        DOCKERFILE.read_text(),
        re.MULTILINE,
    )


def test_image_default_command_is_gunicorn_not_runserver():
    cmd = _dockerfile_cmd()

    assert cmd[0] == "gunicorn"
    assert "project.wsgi:application" in cmd
    assert cmd[cmd.index("--bind") + 1] == "0.0.0.0:8000"
    assert "runserver" not in cmd


def test_ci_cd_deploys_only_when_runtime_paths_change():
    workflow = CI_CD.read_text()

    assert re.search(r"uses: dorny/paths-filter@v\d+", workflow)
    assert "needs.changes.outputs.deploy == 'true'" in workflow
    assert "- 'src/**'" in workflow


def test_images_are_tagged_with_commit_date_and_short_sha():
    workflow = CI_CD.read_text()

    assert "--date=format-local:%Y%m%d" in workflow
    assert "git rev-parse --short=7 HEAD" in workflow
    assert "ghcr.io/diefenbach/mampio" in workflow


def test_every_build_is_probed_under_production_settings():
    workflow = CI_CD.read_text()

    assert "DJANGO_SETTINGS_MODULE=project.settings.production" in workflow
    assert "python manage.py check" in workflow
    assert "python manage.py migrate --noinput" in workflow
    assert "import project.wsgi" in workflow
    assert "python manage.py collectstatic --noinput" in workflow


def test_probe_sets_every_required_production_variable():
    required = re.findall(r'required\("([A-Z_]+)"\)', PRODUCTION_SETTINGS.read_text())
    workflow = CI_CD.read_text()

    assert required
    for name in required:
        assert f"-e {name}=" in workflow, name


def test_only_main_pushes_images_and_keeps_the_last_ten():
    workflow = CI_CD.read_text()

    assert re.search(r"uses: actions/delete-package-versions@v\d+", workflow)
    assert "min-versions-to-keep: 10" in workflow
    assert "uses: ./.github/workflows/deploy.yml" in workflow


def test_cleaning_up_old_images_never_blocks_the_deploy():
    workflow = CI_CD.read_text()
    step = workflow[workflow.index("- name: Delete old images"):workflow.index("uses: actions/delete-package-versions")]

    assert "continue-on-error: true" in step


def test_deploy_runs_the_restricted_server_script_with_a_tag():
    workflow = DEPLOY.read_text()

    assert "workflow_call:" in workflow
    assert "workflow_dispatch:" in workflow
    assert "StrictHostKeyChecking=yes" in workflow
    assert "BatchMode=yes" in workflow
    assert 'iqpp@100.106.163.123 deploy mampio "$TAG"' in workflow
    assert "scp " not in workflow


def test_deploy_reaches_the_server_only_through_the_tailnet():
    workflow = DEPLOY.read_text()

    # Pinned to a full commit, not a tag that can be moved; Dependabot updates the pin.
    assert re.search(r"uses: tailscale/github-action@[0-9a-f]{40} # v\d", workflow)
    assert "tags: tag:ci" in workflow
    assert "-p 65237" in workflow
    assert "@46.101.162.117" not in workflow


def test_the_old_self_copied_deploy_script_is_gone():
    assert not (ROOT / ".github" / "scripts" / "deploy.sh").exists()


def test_ci_type_checks_the_application_code():
    workflow = CI_CD.read_text()

    assert "- run: uv run pyright" in workflow


def test_ci_lints_all_python_code_including_docstrings():
    workflow = CI_CD.read_text()

    assert "- run: uv run ruff check src e2e" in workflow
