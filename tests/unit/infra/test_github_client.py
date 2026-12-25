import base64
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from backend.infra.github_client import (
    PLATFORM_TOPIC,
    ContractFile,
    CustomPropertyUndefined,
    GitHubClient,
    MissingRepositoryPermission,
    MissingWorkflowsPermission,
    RepoNameUnavailable,
    RepositoryArchived,
)


def _resp(status: int, json_body: dict | None = None) -> MagicMock:
    r = MagicMock(spec=httpx.Response)
    r.status_code = status
    r.is_success = 200 <= status < 300
    body = json_body if json_body is not None else {}
    r.json.return_value = body
    r.text = json.dumps(body)
    return r


@pytest.fixture
def client():
    return GitHubClient(token="t", repo="acme/contracts")


def _async_client_ctx(mock_client):
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=mock_client)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


def test_contract_path_keeps_the_letters_under_the_accents(client):
    assert (
        client.contract_path("Meu coração", "Exposição de Crédito")
        == "contracts/meu-coracao/exposicao-de-credito.yaml"
    )


async def test_create_product_repo_user_owner_posts_to_user_repos(client):
    mock_http = AsyncMock()
    mock_http.get = AsyncMock(
        return_value=_resp(200, {"type": "User", "login": "acme"})
    )
    mock_http.post = AsyncMock(
        return_value=_resp(
            201, {"html_url": "https://github.com/acme/dp-x", "full_name": "acme/dp-x"}
        )
    )
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        result = await client.create_product_repo("dp-x", "desc")
    assert result == {
        "html_url": "https://github.com/acme/dp-x",
        "full_name": "acme/dp-x",
        "adopted": False,
    }
    mock_http.post.assert_awaited_once()
    posted_url = mock_http.post.await_args.args[0]
    assert posted_url.endswith("/user/repos")


async def test_create_product_repo_org_owner_posts_to_orgs_repos(client):
    mock_http = AsyncMock()
    mock_http.get = AsyncMock(
        return_value=_resp(200, {"type": "Organization", "login": "acme"})
    )
    mock_http.post = AsyncMock(
        return_value=_resp(
            201, {"html_url": "https://github.com/acme/dp-x", "full_name": "acme/dp-x"}
        )
    )
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        await client.create_product_repo("dp-x", "desc")
    posted_url = mock_http.post.await_args.args[0]
    assert posted_url.endswith("/orgs/acme/repos")


async def test_create_product_repo_owner_type_cached(client):
    mock_http = AsyncMock()
    mock_http.get = AsyncMock(
        return_value=_resp(200, {"type": "User", "login": "acme"})
    )
    mock_http.post = AsyncMock(
        return_value=_resp(
            201, {"html_url": "https://github.com/acme/dp-x", "full_name": "acme/dp-x"}
        )
    )
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        await client.create_product_repo("dp-x", "desc")
        await client.create_product_repo("dp-y", "desc")
    # Owner-detection GET should happen only once across both calls.
    assert mock_http.get.await_count == 1


def _existing_repo(**kw) -> dict:
    return {
        "html_url": "https://github.com/acme/dp-x",
        "full_name": "acme/dp-x",
        "archived": kw.get("archived", False),
        "topics": kw.get("topics", [PLATFORM_TOPIC]),
    }


def _name_taken_client(existing: dict) -> AsyncMock:
    mock_http = AsyncMock()
    mock_http.get = AsyncMock(
        side_effect=[
            _resp(200, {"type": "User", "login": "acme"}),
            _resp(200, existing),
        ]
    )
    mock_http.post = AsyncMock(
        return_value=_resp(422, {"errors": [{"message": "name already exists"}]})
    )
    mock_http.put = AsyncMock(return_value=_resp(200, {}))
    return mock_http


async def test_create_product_repo_adopts_existing_platform_repo_on_422(client):
    mock_http = _name_taken_client(_existing_repo())
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        result = await client.create_product_repo("dp-x", "desc")
    assert result == {
        "html_url": "https://github.com/acme/dp-x",
        "full_name": "acme/dp-x",
        "adopted": True,
    }


async def test_create_product_repo_refuses_to_adopt_archived_repo(client):
    mock_http = _name_taken_client(_existing_repo(archived=True))
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        with pytest.raises(RepoNameUnavailable):
            await client.create_product_repo("dp-x", "desc")


async def test_create_product_repo_refuses_to_adopt_foreign_repo(client):
    mock_http = _name_taken_client(_existing_repo(topics=["unrelated"]))
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        with pytest.raises(RepoNameUnavailable):
            await client.create_product_repo("dp-x", "desc")


async def test_create_product_repo_tags_new_repo_with_platform_topic(client):
    mock_http = AsyncMock()
    mock_http.get = AsyncMock(
        return_value=_resp(200, {"type": "User", "login": "acme"})
    )
    mock_http.post = AsyncMock(
        return_value=_resp(
            201, {"html_url": "https://github.com/acme/dp-x", "full_name": "acme/dp-x"}
        )
    )
    mock_http.put = AsyncMock(return_value=_resp(200, {"names": [PLATFORM_TOPIC]}))
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        await client.create_product_repo("dp-x", "desc")
    mock_http.put.assert_awaited_once()
    assert mock_http.put.await_args.args[0].endswith("/repos/acme/dp-x/topics")
    assert mock_http.put.await_args.kwargs["json"] == {"names": [PLATFORM_TOPIC]}


async def test_create_product_repo_survives_topic_tagging_failure(client):
    mock_http = AsyncMock()
    mock_http.get = AsyncMock(
        return_value=_resp(200, {"type": "User", "login": "acme"})
    )
    mock_http.post = AsyncMock(
        return_value=_resp(
            201, {"html_url": "https://github.com/acme/dp-x", "full_name": "acme/dp-x"}
        )
    )
    mock_http.put = AsyncMock(return_value=_resp(403, {"message": "no admin rights"}))
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        result = await client.create_product_repo("dp-x", "desc")
    assert result["full_name"] == "acme/dp-x"


async def test_create_product_repo_raises_on_other_failure(client):
    mock_http = AsyncMock()
    mock_http.get = AsyncMock(
        return_value=_resp(200, {"type": "User", "login": "acme"})
    )
    mock_http.post = AsyncMock(return_value=_resp(500, {"message": "boom"}))
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        with pytest.raises(RuntimeError):
            await client.create_product_repo("dp-x", "desc")


async def test_archive_repo_patches_archived_true(client):
    mock_http = AsyncMock()
    mock_http.patch = AsyncMock(return_value=_resp(200, {"archived": True}))
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        await client.archive_repo("acme/dp-x")
    mock_http.patch.assert_awaited_once()
    url = mock_http.patch.await_args.args[0]
    assert url.endswith("/repos/acme/dp-x")
    body = mock_http.patch.await_args.kwargs["json"]
    assert body == {"archived": True}


async def test_archive_repo_raises_on_failure(client):
    mock_http = AsyncMock()
    mock_http.patch = AsyncMock(return_value=_resp(500, {"message": "boom"}))
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        with pytest.raises(RuntimeError):
            await client.archive_repo("acme/dp-x")


@pytest.fixture
def http():
    mock_http = AsyncMock()
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(mock_http),
    ):
        yield mock_http


def _tree(*items: tuple[str, str]) -> MagicMock:
    return _resp(
        200,
        {
            "tree": [
                {
                    "path": p,
                    "type": "blob",
                    "sha": s,
                    "url": f"https://api.test/blobs/{s}",
                }
                for p, s in items
            ]
        },
    )


def _blob(text: str) -> MagicMock:
    return _resp(200, {"content": base64.b64encode(text.encode()).decode()})


async def test_read_contract_files_returns_path_content_and_sha(client, http):
    http.get.side_effect = [
        _tree(("contracts/a/x.yaml", "sha-x"), ("README.md", "sha-r")),
        _blob("id: 1\n"),
    ]
    assert await client.read_contract_files() == [
        ContractFile("contracts/a/x.yaml", "id: 1\n", "sha-x")
    ]


async def test_read_contract_files_raises_on_tree_failure(client, http):
    http.get.return_value = _resp(401, {"message": "Bad credentials"})
    with pytest.raises(RuntimeError, match="401"):
        await client.read_contract_files()


async def test_read_contract_files_raises_on_blob_failure(client, http):
    http.get.side_effect = [
        _tree(("contracts/a/x.yaml", "s")),
        _resp(403, {"message": "rate limit"}),
    ]
    with pytest.raises(RuntimeError, match="403"):
        await client.read_contract_files()


async def test_list_all_yaml_contents_raises_on_failure(client, http):
    # A dead token or a renamed repository must not look like an empty sync.
    http.get.return_value = _resp(401, {"message": "Bad credentials"})
    with pytest.raises(RuntimeError, match="401"):
        await client.list_all_yaml_contents()


async def test_list_all_yaml_contents_returns_path_and_content(client, http):
    assert client.repo == "acme/contracts"
    http.get.side_effect = [_tree(("contracts/a/x.yaml", "s")), _blob("id: 1\n")]
    assert await client.list_all_yaml_contents() == [("contracts/a/x.yaml", "id: 1\n")]


async def test_read_contract_files_refuses_a_truncated_tree(client, http):
    tree = _tree(("contracts/a/x.yaml", "s"))
    tree.json.return_value = {**tree.json.return_value, "truncated": True}
    http.get.return_value = tree
    with pytest.raises(RuntimeError, match="truncated"):
        await client.read_contract_files()


async def test_read_contract_files_names_a_file_that_is_not_utf8(client, http):
    latin1 = _resp(
        200, {"content": base64.b64encode("ação".encode("latin-1")).decode()}
    )
    http.get.side_effect = [_tree(("contracts/a/x.yaml", "s")), latin1]
    with pytest.raises(
        RuntimeError, match="contracts/a/x.yaml is not a readable UTF-8"
    ):
        await client.read_contract_files()


async def test_read_contract_files_refuses_an_item_without_sha(client, http):
    http.get.return_value = _resp(
        200, {"tree": [{"path": "contracts/a/x.yaml", "type": "blob", "url": "u"}]}
    )
    with pytest.raises(RuntimeError, match="without a sha"):
        await client.read_contract_files()


async def test_read_contract_files_keeps_the_tree_order(client, http):
    http.get.side_effect = [
        _tree(("contracts/a/x.yaml", "sx"), ("contracts/b/y.yaml", "sy")),
        _blob("x\n"),
        _blob("y\n"),
    ]
    assert [f.path for f in await client.read_contract_files()] == [
        "contracts/a/x.yaml",
        "contracts/b/y.yaml",
    ]


async def test_push_with_expected_sha_sends_it_without_a_lookup(client, http):
    http.put.return_value = _resp(200, {})
    await client.push("contracts/a/x.yaml", "body", "msg", expected_sha="abc")
    http.get.assert_not_awaited()
    assert http.put.await_args.kwargs["json"]["sha"] == "abc"


async def test_push_with_empty_expected_sha_does_not_look_it_up(client, http):
    # An empty sha must not fall back to last-writer-wins.
    http.put.return_value = _resp(200, {})
    await client.push("contracts/a/x.yaml", "body", "msg", expected_sha="")
    http.get.assert_not_awaited()


async def test_push_without_expected_sha_looks_the_sha_up(client, http):
    http.get.return_value = _resp(200, {"sha": "current"})
    http.put.return_value = _resp(200, {})
    await client.push("contracts/a/x.yaml", "body", "msg")
    assert http.put.await_args.kwargs["json"]["sha"] == "current"


# --- Authentication wiring -------------------------------------------------


@pytest.mark.parametrize("kwargs", [{}, {"token": "t", "auth": object()}])
def test_client_needs_exactly_one_credential(kwargs):
    with pytest.raises(ValueError, match="exactly one"):
        GitHubClient(repo="acme/contracts", **kwargs)


async def test_archive_follows_a_transferred_repo_with_credentials():
    """A repo_url stored before the repo moved to another owner still works:
    GitHub answers 307 and the client follows it, credentials included."""
    from backend.infra.github_auth import BearerTokenAuth

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (request.method, request.url.path, request.headers.get("Authorization"))
        )
        if request.url.path == "/repos/old-owner/dp-x":
            return httpx.Response(
                307, headers={"Location": "https://api.github.com/repos/new-org/dp-x"}
            )
        return httpx.Response(200, json={"archived": True})

    real_async_client = httpx.AsyncClient
    with patch(
        "backend.infra.github_client.httpx.AsyncClient",
        side_effect=lambda **kw: real_async_client(
            transport=httpx.MockTransport(handler), **kw
        ),
    ):
        client = GitHubClient(repo="new-org/contracts", auth=BearerTokenAuth("ghs_x"))
        await client.archive_repo("old-owner/dp-x")

    assert seen == [
        ("PATCH", "/repos/old-owner/dp-x", "Bearer ghs_x"),
        ("PATCH", "/repos/new-org/dp-x", "Bearer ghs_x"),
    ]


# --- Scaffold support: tarball, tree, whole-tree commits ---------------------


def _routes(table: dict[tuple[str, str], MagicMock]) -> AsyncMock:
    """An httpx client whose get/post/patch answer by (method, URL suffix)."""
    http = AsyncMock()

    def answer(method):
        async def call(url, **kwargs):
            for (m, suffix), response in table.items():
                if m == method and url.split("?")[0].endswith(suffix):
                    return response
            raise AssertionError(f"unexpected {method} {url}")

        return call

    for method in ("get", "post", "patch"):
        setattr(http, method, AsyncMock(side_effect=answer(method)))
    return http


def _with(http):
    return patch(
        "backend.infra.github_client.httpx.AsyncClient",
        return_value=_async_client_ctx(http),
    )


async def test_create_product_repo_initialises_the_repository(client):
    http = _routes(
        {
            ("get", "/users/acme"): _resp(200, {"type": "Organization"}),
            ("post", "/orgs/acme/repos"): _resp(
                201,
                {"html_url": "https://github.com/acme/dp-x", "full_name": "acme/dp-x"},
            ),
        }
    )
    http.put = AsyncMock(return_value=_resp(200))
    with _with(http):
        await client.create_product_repo("dp-x", "desc")
    assert http.post.await_args.kwargs["json"]["auto_init"] is True


async def test_download_tarball_gets_the_ref(client):
    archive = _resp(200)
    archive.content = b"tar bytes"
    http = _routes({("get", "/repos/acme/scaffolds/tarball/v2.0.0"): archive})
    with _with(http):
        assert await client.download_tarball("acme/scaffolds", "v2.0.0") == b"tar bytes"


async def test_download_tarball_raises_on_a_missing_ref(client):
    http = _routes({("get", "/tarball/v9"): _resp(404, {"message": "Not Found"})})
    with _with(http), pytest.raises(RuntimeError, match="404"):
        await client.download_tarball("acme/scaffolds", "v9")


async def test_tree_paths_lists_the_blobs_of_head(client):
    tree = {
        "truncated": False,
        "tree": [
            {"path": "README.md", "type": "blob"},
            {"path": "pipeline", "type": "tree"},
            {"path": "pipeline/.gitkeep", "type": "blob"},
        ],
    }
    http = _routes({("get", "/repos/acme/dp-x/git/trees/HEAD"): _resp(200, tree)})
    with _with(http):
        assert await client.tree_paths("acme/dp-x") == [
            "README.md",
            "pipeline/.gitkeep",
        ]


async def test_tree_paths_refuses_a_truncated_tree(client):
    http = _routes(
        {("get", "/git/trees/HEAD"): _resp(200, {"truncated": True, "tree": []})}
    )
    with _with(http), pytest.raises(RuntimeError, match="truncated"):
        await client.tree_paths("acme/dp-x")


def _commit_routes(new_tree="TREE1", overrides=None):
    table = {
        ("get", "/repos/acme/dp-x"): _resp(200, {"default_branch": "main"}),
        ("get", "/repos/acme/dp-x/git/ref/heads/main"): _resp(
            200, {"object": {"sha": "HEAD"}}
        ),
        ("get", "/repos/acme/dp-x/git/commits/HEAD"): _resp(
            200, {"tree": {"sha": "TREE0"}}
        ),
        ("post", "/repos/acme/dp-x/git/blobs"): _resp(201, {"sha": "BLOB"}),
        ("post", "/repos/acme/dp-x/git/trees"): _resp(201, {"sha": new_tree}),
        ("post", "/repos/acme/dp-x/git/commits"): _resp(201, {"sha": "COMMIT"}),
        ("patch", "/repos/acme/dp-x/git/refs/heads/main"): _resp(200, {}),
    }
    table.update(overrides or {})
    return _routes(table)


def _posted(http, suffix):
    return [
        c.kwargs["json"]
        for c in http.post.await_args_list
        if c.args[0].endswith(suffix)
    ]


async def test_commit_files_replaces_the_whole_tree(client):
    http = _commit_routes()
    files = {"README.md": b"hi", ".github/workflows/ci.yml": b"on: push"}
    with _with(http):
        sha = await client.commit_files(
            "acme/dp-x", files, "chore: scaffold", replace=True
        )
    assert sha == "COMMIT"
    blobs = _posted(http, "/git/blobs")
    assert {base64.b64decode(b["content"]) for b in blobs} == {b"hi", b"on: push"}
    assert all(b["encoding"] == "base64" for b in blobs)
    (tree,) = _posted(http, "/git/trees")
    assert "base_tree" not in tree
    assert sorted((e["path"], e["mode"], e["type"]) for e in tree["tree"]) == [
        (".github/workflows/ci.yml", "100644", "blob"),
        ("README.md", "100644", "blob"),
    ]
    (commit,) = _posted(http, "/git/commits")
    assert commit == {
        "message": "chore: scaffold",
        "tree": "TREE1",
        "parents": ["HEAD"],
    }
    assert http.patch.await_args.kwargs["json"] == {"sha": "COMMIT"}


async def test_commit_files_keeps_the_other_files_when_not_replacing(client):
    http = _commit_routes()
    with _with(http):
        await client.commit_files(
            "acme/dp-x", {"odps.yaml": b"x"}, "chore: refresh", replace=False
        )
    (tree,) = _posted(http, "/git/trees")
    assert tree["base_tree"] == "TREE0"


async def test_commit_files_commits_nothing_when_the_tree_is_unchanged(client):
    http = _commit_routes(new_tree="TREE0")
    with _with(http):
        sha = await client.commit_files(
            "acme/dp-x", {"odps.yaml": b"x"}, "m", replace=False
        )
    assert sha is None
    assert _posted(http, "/git/commits") == []
    http.patch.assert_not_awaited()


@pytest.mark.parametrize("status", [403, 422])
async def test_a_workflow_refusal_names_the_missing_permission(client, status):
    refused = _resp(
        status,
        {
            "message": "refusing to allow a GitHub App to create or update workflow"
            " `.github/workflows/ci.yml` without `workflows` permission"
        },
    )
    http = _commit_routes(
        overrides={("patch", "/repos/acme/dp-x/git/refs/heads/main"): refused}
    )
    with _with(http), pytest.raises(MissingWorkflowsPermission):
        await client.commit_files("acme/dp-x", {"a": b"b"}, "m", replace=True)


async def test_an_archived_repository_is_named(client):
    archived = _resp(403, {"message": "Repository was archived so is read-only."})
    http = _commit_routes(overrides={("post", "/repos/acme/dp-x/git/blobs"): archived})
    with _with(http), pytest.raises(RepositoryArchived, match="acme/dp-x"):
        await client.commit_files("acme/dp-x", {"a": b"b"}, "m", replace=True)


# --- Workflow dispatch (the domain identity workflow) ------------------------


def _transport_client(handler):
    from backend.infra.github_auth import BearerTokenAuth

    real_async_client = httpx.AsyncClient
    return (
        patch(
            "backend.infra.github_client.httpx.AsyncClient",
            side_effect=lambda **kw: real_async_client(
                transport=httpx.MockTransport(handler), **kw
            ),
        ),
        GitHubClient(repo="acme/contracts", auth=BearerTokenAuth("ghs_x")),
    )


async def test_dispatch_workflow_posts_ref():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(204)

    patched, client = _transport_client(handler)
    with patched:
        await client.dispatch_workflow(
            "acme/data-mesh-plt", "domain-identities.yml", ref="main"
        )
    assert seen == [
        (
            "POST",
            "/repos/acme/data-mesh-plt/actions/workflows/domain-identities.yml/dispatches",
            {"ref": "main"},
        )
    ]


async def test_dispatch_workflow_raises_on_failure():
    patched, client = _transport_client(
        lambda request: httpx.Response(403, json={"message": "Resource not accessible"})
    )
    with patched, pytest.raises(httpx.HTTPStatusError):
        await client.dispatch_workflow("acme/data-mesh-plt", "domain-identities.yml")


# --- The domain in the repository's OIDC token -------------------------------


def _recording(status: int, seen: list, body: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(status, json=body or {})

    return handler


async def test_set_custom_property_patches_the_values_as_the_organization():
    # The property is editable by organization actors only: the repository
    # endpoint refuses an App that holds only the repository permission.
    seen = []
    patched, client = _transport_client(_recording(204, seen))
    with patched:
        await client.set_custom_property("acme/dp-x", "dmplt_domain", "d1")
    assert seen == [
        (
            "PATCH",
            "/orgs/acme/properties/values",
            {
                "repository_names": ["dp-x"],
                "properties": [{"property_name": "dmplt_domain", "value": "d1"}],
            },
        )
    ]


async def test_opt_in_oidc_template_turns_the_default_off():
    seen = []
    patched, client = _transport_client(_recording(201, seen))
    with patched:
        await client.opt_in_oidc_template("acme/dp-x")
    assert seen == [
        (
            "PUT",
            "/repos/acme/dp-x/actions/oidc/customization/sub",
            {"use_default": False},
        )
    ]


_ORG_PERMISSION = (
    "The GitHub App needs the organization permission Custom properties (write) in acme"
)


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (403, "Resource not accessible by integration"),
        # What GitHub answers an actor without the organization permission.
        (422, "Actor doesn't have permissions to edit properties [dmplt_domain]"),
    ],
)
async def test_set_custom_property_refused_names_the_organization_permission(
    status, message
):
    patched, client = _transport_client(_recording(status, [], {"message": message}))
    with patched, pytest.raises(MissingRepositoryPermission) as raised:
        await client.set_custom_property("acme/dp-x", "dmplt_domain", "d1")
    assert str(raised.value) == _ORG_PERMISSION


async def test_opt_in_403_names_the_permission():
    patched, client = _transport_client(
        _recording(403, [], {"message": "Resource not accessible by integration"})
    )
    with patched, pytest.raises(MissingRepositoryPermission, match="Actions"):
        await client.opt_in_oidc_template("acme/dp-x")


async def test_set_custom_property_undefined_says_what_to_apply():
    # What GitHub answers when the organization never defined the property.
    patched, client = _transport_client(
        _recording(422, [], {"message": "Unexpected property 'dmplt_domain'"})
    )
    with patched, pytest.raises(CustomPropertyUndefined) as raised:
        await client.set_custom_property("acme/dp-x", "dmplt_domain", "d1")
    assert str(raised.value) == (
        "The GitHub organization acme has no custom property dmplt_domain: "
        "a platform admin must apply the Terraform stack github_org, then try again"
    )


async def test_set_custom_property_other_422_keeps_github_answer():
    patched, client = _transport_client(
        _recording(422, [], {"message": "Invalid value for property 'dmplt_domain'"})
    )
    with patched, pytest.raises(RuntimeError, match="Invalid value") as raised:
        await client.set_custom_property("acme/dp-x", "dmplt_domain", "d1")
    assert not isinstance(raised.value, CustomPropertyUndefined)


async def test_set_custom_property_other_failure_raises():
    patched, client = _transport_client(_recording(500, [], {"message": "boom"}))
    with patched, pytest.raises(RuntimeError, match="500"):
        await client.set_custom_property("acme/dp-x", "dmplt_domain", "d1")
