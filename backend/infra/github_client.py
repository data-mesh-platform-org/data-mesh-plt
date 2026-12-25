import asyncio
import base64
import logging
from collections.abc import Mapping
from typing import Any, NamedTuple

import httpx

from backend.domain.naming import slugify
from backend.infra.github_auth import API_HEADERS, BearerTokenAuth

logger = logging.getLogger(__name__)

_API = "https://api.github.com"

PLATFORM_TOPIC = "data-mesh-platform"
_BLOB_CONCURRENCY = 8


class RepoNameUnavailable(RuntimeError):
    """Repo name is taken by a repo the platform must not adopt."""


class MissingWorkflowsPermission(RuntimeError):
    """GitHub refused to write .github/workflows: the App lacks that permission."""


class MissingRepositoryPermission(RuntimeError):
    """GitHub refused a repository setting the App has no permission for."""


class CustomPropertyUndefined(RuntimeError):
    """The organization does not define the custom property being set."""


class RepositoryArchived(RuntimeError):
    """The repository is archived, so GitHub refuses every write."""


class ContractFile(NamedTuple):
    path: str
    content: str
    sha: str


class GitHubClient:
    def __init__(
        self,
        *,
        repo: str,
        token: str | None = None,
        auth: httpx.Auth | None = None,
    ):
        """Pass either ``token`` (a static bearer token) or ``auth`` (e.g. a
        ``GitHubAppAuth`` shared across requests so its token cache survives)."""
        if (token is None) == (auth is None):
            raise ValueError("GitHubClient needs exactly one of token or auth")
        self._repo = repo
        self._owner = repo.split("/", 1)[0]
        self._owner_type: str | None = None
        self._auth = auth if auth is not None else BearerTokenAuth(token or "")
        self._headers = dict(API_HEADERS)

    def _http(self, timeout: float) -> httpx.AsyncClient:
        # follow_redirects: GitHub answers 301/307 for a renamed or transferred
        # repository, so URLs stored before a transfer keep working. httpx drops
        # the Authorization header on a redirect to another origin.
        return httpx.AsyncClient(
            timeout=timeout, auth=self._auth, follow_redirects=True
        )

    @property
    def repo(self) -> str:
        return self._repo

    def contract_path(self, domain: str, title: str) -> str:
        return f"contracts/{slugify(domain)}/{slugify(title)}.yaml"

    async def _get_sha(self, client: httpx.AsyncClient, path: str) -> str | None:
        r = await client.get(
            f"{_API}/repos/{self._repo}/contents/{path}",
            headers=self._headers,
        )
        if r.status_code == 200:
            return r.json().get("sha")
        return None

    @staticmethod
    def _raise_for_status(r: httpx.Response) -> None:
        if not r.is_success:
            raise RuntimeError(f"GitHub API {r.status_code}: {r.text}")

    async def push(
        self,
        path: str,
        content: str,
        message: str,
        expected_sha: str | None = None,
    ) -> None:
        async with self._http(10.0) as client:
            # `is not None`: an empty expected_sha must not fall back to the
            # lookup, which would turn the compare-and-swap into last-writer-wins.
            sha = (
                expected_sha
                if expected_sha is not None
                else await self._get_sha(client, path)
            )
            payload: dict = {
                "message": message,
                "content": base64.b64encode(content.encode()).decode(),
            }
            if sha:
                payload["sha"] = sha
            r = await client.put(
                f"{_API}/repos/{self._repo}/contents/{path}",
                headers=self._headers,
                json=payload,
            )
            self._raise_for_status(r)

    async def delete(self, path: str, message: str) -> None:
        async with self._http(10.0) as client:
            sha = await self._get_sha(client, path)
            if sha is None:
                return
            r = await client.request(
                "DELETE",
                f"{_API}/repos/{self._repo}/contents/{path}",
                headers=self._headers,
                json={"message": message, "sha": sha},
            )
            self._raise_for_status(r)

    async def _fetch_blob(
        self,
        client: httpx.AsyncClient,
        item: dict[str, Any],
        limit: asyncio.Semaphore,
    ) -> ContractFile:
        path, sha = item["path"], item.get("sha")
        if not sha:
            raise RuntimeError(f"GitHub listed {path} without a sha")
        async with limit:
            r = await client.get(item["url"], headers=self._headers)
        self._raise_for_status(r)
        try:
            raw = r.json().get("content", "")
            content = base64.b64decode(raw.replace("\n", "")).decode("utf-8")
        except ValueError as exc:  # bad JSON, bad base64, not UTF-8
            raise RuntimeError(f"{path} is not a readable UTF-8 file: {exc}") from None
        return ContractFile(path, content, sha)

    async def read_contract_files(self) -> list[ContractFile]:
        """Every contract file with its sha. A failed or partial read raises."""
        async with self._http(15.0) as client:
            r = await client.get(
                f"{_API}/repos/{self._repo}/git/trees/HEAD?recursive=1",
                headers=self._headers,
            )
            self._raise_for_status(r)
            body = r.json()
            if body.get("truncated"):
                raise RuntimeError(
                    "GitHub truncated the repository tree; a partial listing"
                    " would be taken for the whole repository"
                )
            items = [
                item
                for item in body.get("tree", [])
                if item.get("type") == "blob"
                and item["path"].startswith("contracts/")
                and item["path"].endswith(".yaml")
            ]
            # Concurrent, bounded to stay clear of GitHub's secondary rate limits.
            limit = asyncio.Semaphore(_BLOB_CONCURRENCY)
            return list(
                await asyncio.gather(
                    *(self._fetch_blob(client, item, limit) for item in items)
                )
            )

    async def list_all_yaml_contents(self) -> list[tuple[str, str]]:
        """(path, content) of every contract file.

        Raises when the read fails, so sync reports a dead token or a renamed
        repository instead of syncing nothing.
        """
        return [(f.path, f.content) for f in await self.read_contract_files()]

    async def _get_owner_type(self, client: httpx.AsyncClient) -> str:
        if self._owner_type is not None:
            return self._owner_type
        r = await client.get(
            f"{_API}/users/{self._owner}",
            headers=self._headers,
        )
        self._raise_for_status(r)
        self._owner_type = r.json().get("type", "User")
        return self._owner_type

    async def create_product_repo(self, name: str, description: str) -> dict:
        """Create the repository, or return the platform's own one of that name.
        `adopted` tells them apart: an existing one may be in use, and only the
        caller knows by whom."""
        async with self._http(15.0) as client:
            owner_type = await self._get_owner_type(client)
            url = (
                f"{_API}/orgs/{self._owner}/repos"
                if owner_type == "Organization"
                else f"{_API}/user/repos"
            )
            payload = {
                "name": name,
                "description": description,
                "private": True,
                # The Git Data API refuses an empty repository; the scaffold
                # commit replaces this initial README.
                "auto_init": True,
            }
            r = await client.post(url, headers=self._headers, json=payload)
            if r.status_code == 422 and "already exists" in r.text:
                existing = await client.get(
                    f"{_API}/repos/{self._owner}/{name}",
                    headers=self._headers,
                )
                self._raise_for_status(existing)
                data = existing.json()
                if data.get("archived") or PLATFORM_TOPIC not in (
                    data.get("topics") or []
                ):
                    raise RepoNameUnavailable(
                        f"{self._owner}/{name} already exists and is not an "
                        "active platform-managed repository"
                    )
                return {
                    "html_url": data["html_url"],
                    "full_name": data["full_name"],
                    "adopted": True,
                }
            self._raise_for_status(r)
            data = r.json()
            await self._tag_platform_repo(client, data["full_name"])
            return {
                "html_url": data["html_url"],
                "full_name": data["full_name"],
                "adopted": False,
            }

    async def _tag_platform_repo(
        self, client: httpx.AsyncClient, repo_full_name: str
    ) -> None:
        """Mark the repo as platform-managed. Never fatal: an untagged repo is
        merely refused for adoption later, which is the safe outcome."""
        r = await client.put(
            f"{_API}/repos/{repo_full_name}/topics",
            headers=self._headers,
            json={"names": [PLATFORM_TOPIC]},
        )
        if not r.is_success:
            logger.warning(
                "Failed to tag %s with topic %s: GitHub API %s",
                repo_full_name,
                PLATFORM_TOPIC,
                r.status_code,
            )

    def _raise_for_write(self, r: httpx.Response, repo_full_name: str) -> None:
        """A write refused because the App may not touch workflow files, or the
        repository is archived, gets its own error; others raise as usual."""
        if r.is_success:
            return
        text = r.text.lower()
        if r.status_code in (403, 404, 422) and "workflow" in text:
            raise MissingWorkflowsPermission(
                "The GitHub App needs the Workflows permission to write"
                f" .github/workflows in {repo_full_name}"
            )
        if r.status_code == 403 and "archived" in text:
            raise RepositoryArchived(f"{repo_full_name} is archived (read-only)")
        self._raise_for_status(r)

    async def download_tarball(self, repo_full_name: str, ref: str) -> bytes:
        """The repository at `ref` as a gzipped tarball (GitHub redirects to a
        pre-signed codeload URL, which httpx follows without our credentials)."""
        async with self._http(60.0) as client:
            r = await client.get(
                f"{_API}/repos/{repo_full_name}/tarball/{ref}", headers=self._headers
            )
            self._raise_for_status(r)
            return r.content

    async def tree_paths(self, repo_full_name: str) -> list[str]:
        """Every file path at the default branch's HEAD."""
        async with self._http(15.0) as client:
            r = await client.get(
                f"{_API}/repos/{repo_full_name}/git/trees/HEAD",
                params={"recursive": "1"},
                headers=self._headers,
            )
            self._raise_for_status(r)
            data = r.json()
            if data.get("truncated"):
                raise RuntimeError(f"The tree of {repo_full_name} is truncated")
            return [i["path"] for i in data.get("tree", []) if i.get("type") == "blob"]

    async def commit_files(
        self,
        repo_full_name: str,
        files: Mapping[str, bytes],
        message: str,
        *,
        replace: bool,
    ) -> str | None:
        """Commit `files` on the default branch in one commit, through the Git
        Data API. `replace` makes them the whole tree (other files go);
        otherwise they are written over the current tree. Returns the new
        commit's SHA, or None when the tree would not change."""
        base = f"{_API}/repos/{repo_full_name}"
        async with self._http(30.0) as client:

            async def call(method: str, url: str, **kwargs: Any) -> dict:
                r = await getattr(client, method)(url, headers=self._headers, **kwargs)
                self._raise_for_write(r, repo_full_name)
                return r.json()

            branch = (await call("get", base)).get("default_branch") or "main"
            head = (await call("get", f"{base}/git/ref/heads/{branch}"))["object"][
                "sha"
            ]
            head_tree = (await call("get", f"{base}/git/commits/{head}"))["tree"]["sha"]

            limit = asyncio.Semaphore(_BLOB_CONCURRENCY)

            async def blob(content: bytes) -> str:
                async with limit:
                    body = {
                        "content": base64.b64encode(content).decode(),
                        "encoding": "base64",
                    }
                    return (await call("post", f"{base}/git/blobs", json=body))["sha"]

            paths = list(files)
            shas = await asyncio.gather(*(blob(files[p]) for p in paths))
            tree_body: dict[str, Any] = {
                "tree": [
                    {"path": p, "mode": "100644", "type": "blob", "sha": s}
                    for p, s in zip(paths, shas, strict=True)
                ]
            }
            if not replace:
                tree_body["base_tree"] = head_tree
            tree = (await call("post", f"{base}/git/trees", json=tree_body))["sha"]
            if tree == head_tree:
                return None
            commit = await call(
                "post",
                f"{base}/git/commits",
                json={"message": message, "tree": tree, "parents": [head]},
            )
            await call(
                "patch", f"{base}/git/refs/heads/{branch}", json={"sha": commit["sha"]}
            )
            return commit["sha"]

    async def dispatch_workflow(
        self, repo_full_name: str, workflow_file: str, ref: str = "main"
    ) -> None:
        """Start a workflow_dispatch run; raises httpx.HTTPStatusError on refusal."""
        async with self._http(10.0) as client:
            r = await client.post(
                f"{_API}/repos/{repo_full_name}/actions/workflows/{workflow_file}"
                "/dispatches",
                headers=self._headers,
                json={"ref": ref},
            )
            r.raise_for_status()

    async def _write_setting(
        self, method: str, url: str, body: dict, permission: str, repo: str
    ) -> httpx.Response:
        async with self._http(10.0) as client:
            r = await client.request(method, url, headers=self._headers, json=body)
        if r.status_code == 403:
            raise MissingRepositoryPermission(
                f"The GitHub App needs the {permission} permission (write) on {repo}"
            )
        return r

    async def set_custom_property(
        self, repo_full_name: str, name: str, value: str
    ) -> None:
        """Set one custom property value on the repository, as an organization
        actor: the platform's properties are editable by organization actors
        only, so the repository endpoint refuses the repository permission."""
        owner, repo = repo_full_name.split("/", 1)
        async with self._http(10.0) as client:
            r = await client.patch(
                f"{_API}/orgs/{owner}/properties/values",
                headers=self._headers,
                json={
                    "repository_names": [repo],
                    "properties": [{"property_name": name, "value": value}],
                },
            )
        # GitHub answers 422, not 403, to an actor that lacks the right to edit
        # a property's values.
        if r.status_code == 403 or (
            r.status_code == 422 and "doesn't have permissions" in r.text
        ):
            raise MissingRepositoryPermission(
                "The GitHub App needs the organization permission "
                f"Custom properties (write) in {owner}"
            )
        # The organization defines its properties (Terraform stack github_org);
        # GitHub rejects a value for one it never defined.
        if r.status_code == 422 and "Unexpected property" in r.text:
            raise CustomPropertyUndefined(
                f"The GitHub organization {owner} has no custom property {name}: "
                "a platform admin must apply the Terraform stack github_org, "
                "then try again"
            )
        self._raise_for_status(r)

    async def opt_in_oidc_template(self, repo_full_name: str) -> None:
        """Make the repository's Actions OIDC tokens follow the organization's
        subject template instead of GitHub's default subject."""
        r = await self._write_setting(
            "PUT",
            f"{_API}/repos/{repo_full_name}/actions/oidc/customization/sub",
            {"use_default": False},
            "Actions",
            repo_full_name,
        )
        self._raise_for_status(r)

    async def archive_repo(self, repo_full_name: str) -> None:
        async with self._http(10.0) as client:
            r = await client.patch(
                f"{_API}/repos/{repo_full_name}",
                headers=self._headers,
                json={"archived": True},
            )
            self._raise_for_status(r)
