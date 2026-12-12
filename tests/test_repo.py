import subprocess
from pathlib import Path

import pytest

from flotilla.core import repo


@pytest.mark.parametrize("url", [
    "git@github.com:Owner/app.git",
    "ssh://git@github.com/Owner/app.git",
    "https://github.com/Owner/app",
    "https://user@GitHub.com/Owner/app.git/",
    "ssh://git@github.com:22/Owner/app.git",
])
def test_origin_forms_of_one_repository_normalize_alike(url):
    assert repo.normalize_origin(url) == "github.com/Owner/app"


def test_local_path_origin(tmp_path):
    assert repo.normalize_origin(str(tmp_path / "origin.git")) == f"path:{(tmp_path / 'origin.git').resolve()}"


def test_key_is_a_safe_slug_with_a_digest():
    key = repo.repo_key("github.com/Owner/app")
    assert key.startswith("github-com-owner-app-")
    assert len(key.rsplit("-", 1)[1]) == 12


def test_distinct_repositories_get_distinct_keys():
    assert repo.repo_key("github.com/a/app") != repo.repo_key("github.com/b/app")


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


@pytest.fixture()
def checkout(tmp_path):
    main = tmp_path / "app"
    main.mkdir()
    git("init", "-q", "-b", "main", cwd=main)
    git("-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i", cwd=main)
    git("remote", "add", "origin", "git@github.com:Owner/app.git", cwd=main)
    return main


def test_identify_reads_origin_and_root(checkout):
    ident = repo.identify(checkout / ".")
    assert ident.root == checkout.resolve()
    assert ident.origin == "git@github.com:Owner/app.git"
    assert ident.key == repo.repo_key("github.com/Owner/app")


def test_linked_worktree_has_the_main_checkout_key(checkout, tmp_path):
    tree = tmp_path / "app-main-2"
    git("worktree", "add", "-q", "-b", "feat/x", str(tree), cwd=checkout)
    assert repo.identify(tree).key == repo.identify(checkout).key
    assert repo.identify(tree).root == tree.resolve()


def test_repository_without_origin_is_keyed_by_its_common_dir(tmp_path):
    lone = tmp_path / "lone"
    lone.mkdir()
    git("init", "-q", "-b", "main", cwd=lone)
    ident = repo.identify(lone)
    assert ident.origin is None
    assert ident.key == repo.repo_key(f"local:{(lone / '.git').resolve()}")


def test_not_a_repository_is_named(tmp_path):
    with pytest.raises(repo.NotARepository):
        repo.identify(tmp_path)


def test_file_url_origin_is_its_path():
    assert repo.normalize_origin("file:///srv/x.git") == "path:/srv/x.git"


def test_relative_origin_resolves_against_the_given_base(tmp_path):
    base = tmp_path / "repo"
    assert repo.normalize_origin("../up.git", base=base) == f"path:{(tmp_path / 'up.git').resolve()}"


@pytest.mark.parametrize("origin", ["file://{tmp}/origin.git", "../origin.git"])
def test_linked_worktree_key_does_not_depend_on_the_process_directory(checkout, tmp_path, monkeypatch, origin):
    git("remote", "set-url", "origin", origin.format(tmp=tmp_path), cwd=checkout)
    # A different depth from the main checkout: from a sibling, "../origin.git" would resolve to
    # the same place by coincidence and hide the bug.
    tree = tmp_path / "trees" / "app-review-1"
    git("worktree", "add", "-q", "-b", "fleet/review-1", str(tree), cwd=checkout)
    monkeypatch.chdir(checkout)
    from_main = repo.identify(checkout).key
    monkeypatch.chdir(tree)
    assert repo.identify(tree).key == from_main


def test_linked_worktree_without_origin_shares_the_key(tmp_path):
    lone = tmp_path / "lone"
    lone.mkdir()
    git("init", "-q", "-b", "main", cwd=lone)
    git("-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i", cwd=lone)
    tree = tmp_path / "lone-w"
    git("worktree", "add", "-q", "-b", "w", str(tree), cwd=lone)
    assert repo.identify(tree).key == repo.identify(lone).key


@pytest.mark.parametrize("scheme, default", [
    ("ssh", 22), ("git+ssh", 22), ("ssh+git", 22), ("https", 443), ("http", 80), ("git", 9418),
    ("ftp", 21), ("ftps", 990),
])
def test_origin_only_non_default_ports_change_the_key(checkout, scheme, default):
    old = repo.repo_key("host/team/app")
    for port in ("", f":{default}", f":0{default}", ":2222", ":3333"):
        url = f"{scheme.upper()}://user:password@HOST{port}/team/app.git/"
        git("remote", "set-url", "origin", url, cwd=checkout)
        expected = f"host{port}/team/app" if port in (":2222", ":3333") else "host/team/app"
        assert repo.normalize_origin(url) == expected
        ident = repo.identify(checkout)
        assert ident.key == repo.repo_key(expected)
        assert ident.old_key == (old if port in (":2222", ":3333") else None)
    assert repo.repo_key(repo.normalize_origin("git@host:team/app.git")) == old
    assert repo.normalize_origin("git@host:2222/team/app.git") == "host/2222/team/app"


def test_ports_separate_safe_state_paths_even_when_the_slug_is_truncated(tmp_path):
    import re
    from flotilla.core.storage import LocalLogStore
    from flotilla.broker.queue import folder
    store = LocalLogStore(tmp_path / "ledger")
    keys = []
    for port in (2222, 3333):
        origin = f"ssh://git@{'h' * 63}.example:{port}/team/../app.git"
        key = repo.repo_key(repo.normalize_origin(origin))
        assert re.fullmatch(r"[a-z0-9-]+", key)
        assert folder(tmp_path, key).parent == tmp_path / "broker"
        store.append(key, {"port": port})
        keys.append(key)
    assert keys[0] != keys[1]
    assert store.read(keys[0]).records == [{"port": 2222}]
    assert store.read(keys[1]).records == [{"port": 3333}]


def test_port_for_unlisted_scheme_is_always_part_of_the_key():
    assert repo.normalize_origin("custom://host:22/team/app.git") == "host:22/team/app"


def test_port_manual_leaves_state_moves_to_the_person():
    manual = (Path(__file__).resolve().parents[1] / "USER_MANUAL.md").read_text(encoding="utf-8")
    section = " ".join(manual.split("### Remotes with a non-default port")[1].split())
    assert "Only the person decides" in section
    assert "A session must not rename or move these files" in section
    assert "For any other scheme, an explicit port is part of the key" in section
