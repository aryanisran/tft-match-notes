"""Unit tests for `src.notion_sync`."""

from __future__ import annotations

from typing import Any

from src.notion_sync import NotionSync


class _FakeDatabases:
    def __init__(self, retrieve_payload: dict[str, Any], query_pages: list[dict[str, Any]] | None = None) -> None:
        self.retrieve_payload = retrieve_payload
        self.query_pages = query_pages or []
        self.query_calls: list[dict[str, Any]] = []

    def retrieve(self, **kwargs: Any) -> dict[str, Any]:
        return self.retrieve_payload

    def query(self, **kwargs: Any) -> dict[str, Any]:
        self.query_calls.append(kwargs)
        return {"results": self.query_pages, "has_more": False, "next_cursor": None}


class _FakeDataSources:
    def __init__(self, retrieve_payload: dict[str, Any], pages: list[dict[str, Any]]) -> None:
        self.retrieve_payload = retrieve_payload
        self.pages = pages
        self.query_calls: list[dict[str, Any]] = []

    def retrieve(self, **kwargs: Any) -> dict[str, Any]:
        return self.retrieve_payload

    def query(self, **kwargs: Any) -> dict[str, Any]:
        self.query_calls.append(kwargs)
        cursor = kwargs.get("start_cursor")
        if cursor is None:
            return {
                "results": self.pages[:1],
                "has_more": len(self.pages) > 1,
                "next_cursor": "cursor-2" if len(self.pages) > 1 else None,
            }
        return {
            "results": self.pages[1:],
            "has_more": False,
            "next_cursor": None,
        }


class _FakePages:
    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> dict[str, Any]:
        self.created.append(kwargs)
        return {"id": "page-1", "url": "https://notion.so/page-1"}


class _FakeBlocksChildren:
    def __init__(self) -> None:
        self.appended: list[dict[str, Any]] = []

    def append(self, **kwargs: Any) -> dict[str, Any]:
        self.appended.append(kwargs)
        return {"results": []}


class _FakeBlocks:
    def __init__(self) -> None:
        self.children = _FakeBlocksChildren()


class _FakeClientV3:
    def __init__(self, schema: dict[str, Any], pages: list[dict[str, Any]]) -> None:
        self.databases = _FakeDatabases({"id": "db-1", "data_sources": [{"id": "ds-1"}]})
        self.data_sources = _FakeDataSources({"id": "ds-1", "properties": schema}, pages)
        self.pages = _FakePages()
        self.blocks = _FakeBlocks()


class _FakeClientLegacy:
    def __init__(self, schema: dict[str, Any], pages: list[dict[str, Any]]) -> None:
        self.databases = _FakeDatabases({"id": "db-1", "properties": schema}, query_pages=pages)
        self.pages = _FakePages()
        self.blocks = _FakeBlocks()


def _page_with_match_id(match_id: str) -> dict[str, Any]:
    return {
        "id": f"page-{match_id}",
        "properties": {
            "Match ID": {
                "type": "rich_text",
                "rich_text": [{"plain_text": match_id}],
            }
        },
    }


def test_notion_sync_v3_data_source_pagination_and_create() -> None:
    schema = {
        "Game": {"type": "title"},
        "Match ID": {"type": "rich_text"},
        "Placement": {"type": "number"},
    }
    fake_client = _FakeClientV3(
        schema,
        pages=[_page_with_match_id("SG2_1"), _page_with_match_id("SG2_2")],
    )
    sync = NotionSync("tok", "db-1", client=fake_client, min_request_interval=0.0)

    assert sync.data_source_id == "ds-1"
    assert sync.title_property == "Game"
    assert sync.property_types == {"Game": "title", "Match ID": "rich_text", "Placement": "number"}

    existing = sync.get_existing_match_ids(["SG2_1", "SG2_2", "SG2_3"])
    assert existing == {"SG2_1", "SG2_2"}
    assert len(fake_client.data_sources.query_calls) == 2
    assert fake_client.data_sources.query_calls[0]["data_source_id"] == "ds-1"

    children = [{"object": "block", "type": "paragraph"} for _ in range(105)]
    page = sync.create_match_page({"Game": {"title": []}}, children)
    assert page["id"] == "page-1"
    assert fake_client.pages.created[0]["parent"] == {
        "type": "data_source_id",
        "data_source_id": "ds-1",
    }
    assert len(fake_client.pages.created[0]["children"]) == 100
    assert len(fake_client.blocks.children.appended) == 1
    assert len(fake_client.blocks.children.appended[0]["children"]) == 5


def test_notion_sync_legacy_database_fallback() -> None:
    schema = {
        "Title": {"type": "title"},
        "Match ID": {"type": "rich_text"},
    }
    fake_client = _FakeClientLegacy(schema, pages=[_page_with_match_id("NA1_99")])
    sync = NotionSync("tok", "db-legacy", client=fake_client, min_request_interval=0.0)

    assert sync.data_source_id is None
    assert sync.get_existing_match_ids(["NA1_99"]) == {"NA1_99"}
    assert fake_client.databases.query_calls[0]["database_id"] == "db-legacy"

    sync.create_match_page({"Title": {"title": []}}, [])
    assert fake_client.pages.created[0]["parent"] == {"database_id": "db-legacy"}


def test_get_existing_match_ids_empty_list_does_not_query() -> None:
    schema = {
        "Game": {"type": "title"},
        "Match ID": {"type": "rich_text"},
    }
    fake_client = _FakeClientV3(schema, pages=[_page_with_match_id("SG2_1")])
    sync = NotionSync("tok", "db-1", client=fake_client, min_request_interval=0.0)

    assert sync.get_existing_match_ids([]) == set()
    assert sync.get_existing_match_ids([""]) == set()
    assert len(fake_client.data_sources.query_calls) == 0
