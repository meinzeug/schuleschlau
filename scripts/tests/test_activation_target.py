"""Filesystem-only checks for the activation preflight; no system services."""

from pathlib import Path

import pytest

from deploy.stage_release import activation_target, prepare, publish, release_lock, release_operation

RELEASE = "20261207T000000Z-abc1234"


def write_required_contents(root: Path) -> None:
    for folder in ("web", "backend"):
        path = root / folder
        path.mkdir()
        path.chmod(0o755)
    for name, content in (("web/index.html", "<p>fixture</p>"), ("backend/requirements.lock", "# fixture")):
        path = root / name
        path.write_text(content)
        path.chmod(0o644)


def fixture_tree(base: Path) -> Path:
    root = base / "releases" / RELEASE
    root.mkdir(parents=True)
    root.parent.chmod(0o755)
    root.chmod(0o755)
    write_required_contents(root)
    return root


def test_preflight_observes_only_a_published_candidate_under_the_actual_lease(tmp_path):
    releases = tmp_path / "releases"
    releases.mkdir()
    releases.chmod(0o755)
    token = prepare(tmp_path, RELEASE)
    try:
        write_required_contents(tmp_path / "staging" / RELEASE)
        with pytest.raises(FileNotFoundError):
            activation_target(tmp_path, RELEASE)
        publish(tmp_path, RELEASE, token=token)
        expected = activation_target(tmp_path, RELEASE)
        with release_operation(tmp_path, "activate", RELEASE, token=token, stage="activating"):
            assert activation_target(tmp_path, RELEASE) == expected
        assert not (tmp_path / "current").exists()
    finally:
        release_lock(tmp_path, token)

def test_published_release_target_has_stable_identity_for_activate_and_rollback(tmp_path):
    root = fixture_tree(tmp_path)
    before = activation_target(tmp_path, RELEASE)
    (root.parent / "20261207T000001Z-abc1234").mkdir()
    assert activation_target(tmp_path, RELEASE) == before
    replacement = root / "web/index.new"
    replacement.write_bytes((root / "web/index.html").read_bytes())
    replacement.chmod(0o644)
    replacement.replace(root / "web/index.html")
    assert activation_target(tmp_path, RELEASE) != before


@pytest.mark.parametrize("kind", ["unpublished", "alias", "web-alias", "broken-index", "unsafe-mode", "empty", "hardlink", "wrong-id"])
def test_activation_refuses_incomplete_or_untrusted_release_before_touching_it(tmp_path, kind):
    root = fixture_tree(tmp_path)
    if kind == "unpublished":
        root.rename(tmp_path / "other-release")
    elif kind == "alias":
        target = tmp_path / "other-release"
        root.rename(target)
        root.symlink_to(target, target_is_directory=True)
    elif kind == "web-alias":
        target = tmp_path / "other-web"
        (root / "web").rename(target)
        (root / "web").symlink_to(target, target_is_directory=True)
    elif kind == "broken-index":
        file = root / "web/index.html"
        file.rename(root / "web/index.real")
        file.symlink_to("index.real")
    elif kind == "unsafe-mode":
        root.chmod(0o775)
    elif kind == "empty":
        (root / "backend/requirements.lock").write_text("")
    elif kind == "hardlink":
        (tmp_path / "second-copy").hardlink_to(root / "web/index.html")
    with pytest.raises((OSError, ValueError)):
        activation_target(tmp_path, "legacy-name" if kind == "wrong-id" else RELEASE)
