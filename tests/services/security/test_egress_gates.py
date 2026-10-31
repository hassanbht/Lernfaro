"""Every gated integration refuses an unapproved provider before sending data.

No test here performs network I/O: the next step after each gate (client
construction, adapter call, upload, subprocess) is replaced by a function that
fails the test if it is reached.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from deeptutor.services.security.egress import APPROVED_PROVIDERS_ENV, ExternalProviderDenied


class Reached(AssertionError):
    """The code went past a gate that should have refused."""


def _explode(*_args, **_kwargs):
    raise Reached("a denied provider was used")


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv(APPROVED_PROVIDERS_ENV, raising=False)


def _llm_config(name: str = "openai", url: str = "https://api.openai.com/v1") -> SimpleNamespace:
    return SimpleNamespace(provider_name=name, binding=name, effective_url=url, base_url=None)


# --- LLM -------------------------------------------------------------------


def test_llm_provider_is_refused_before_it_is_built(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.llm import provider_factory

    monkeypatch.setattr(provider_factory, "_build_runtime_provider", _explode)
    with pytest.raises(ExternalProviderDenied, match="llm:openai"):
        provider_factory.get_runtime_provider(_llm_config())
    with pytest.raises(ExternalProviderDenied):
        provider_factory.build_isolated_provider(_llm_config())


def test_llm_provider_is_built_only_once_approved(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.llm import provider_factory

    built: list[object] = []
    monkeypatch.setattr(
        provider_factory, "_build_runtime_provider", lambda config, **_: built.append(config) or "p"
    )
    monkeypatch.setenv(APPROVED_PROVIDERS_ENV, "llm:openai")
    assert provider_factory.build_isolated_provider(_llm_config()) == "p"
    assert len(built) == 1


def test_local_llm_on_loopback_needs_no_approval(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.llm import provider_factory

    monkeypatch.setattr(provider_factory, "_build_runtime_provider", lambda config, **_: "local")
    assert (
        provider_factory.build_isolated_provider(_llm_config("ollama", "http://127.0.0.1:11434/v1"))
        == "local"
    )
    with pytest.raises(ExternalProviderDenied):
        provider_factory.build_isolated_provider(_llm_config("ollama", "http://ollama:11434/v1"))


def test_agentic_client_is_refused_before_construction(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.runtime.agentic import client as agentic

    monkeypatch.setattr(agentic, "_build_openai_client", _explode)
    config = SimpleNamespace(binding="anthropic", base_url="https://api.anthropic.com", model="m")
    with pytest.raises(ExternalProviderDenied, match="llm:anthropic"):
        agentic.build_openai_client(config)


# --- Embeddings ------------------------------------------------------------


def _embedding_client():
    from deeptutor.services.embedding.client import EmbeddingClient

    client = object.__new__(EmbeddingClient)
    client.config = SimpleNamespace(
        provider_name="jina",
        binding="jina",
        effective_url="https://api.jina.ai/v1/embeddings",
        base_url=None,
    )
    client.adapter = SimpleNamespace(embed=_explode, embed_contents=_explode)
    return client


def test_embeddings_are_refused_before_the_adapter_runs(production: None) -> None:
    client = _embedding_client()
    with pytest.raises(ExternalProviderDenied, match="embedding:jina"):
        asyncio.run(client.embed(["private chunk text"]))
    with pytest.raises(ExternalProviderDenied):
        asyncio.run(client.embed_contents([{"image": "data:image/png;base64,AAAA"}]))


# --- Web search --------------------------------------------------------------


@pytest.fixture
def search_module(monkeypatch: pytest.MonkeyPatch):
    import deeptutor.services.search as search

    monkeypatch.setattr(search, "_get_web_search_config", lambda: {"enabled": True})
    monkeypatch.setattr(search, "search_provider_credentials", lambda name: ("", ""))
    monkeypatch.setattr(search, "get_provider", _explode)
    return search


def test_denied_search_provider_sends_no_query(production: None, search_module) -> None:
    from deeptutor.services.config import ResolvedSearchConfig

    search_module.resolve_search_runtime_config = lambda: ResolvedSearchConfig(
        provider="duckduckgo", requested_provider="duckduckgo"
    )
    result = search_module.web_search("my private question")
    assert result["error_code"] == "search_provider_not_approved"
    assert result["search_results"] == []


def test_frontend_cannot_choose_an_unapproved_provider(
    production: None, search_module, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.config import ResolvedSearchConfig

    monkeypatch.setenv(APPROVED_PROVIDERS_ENV, "search:tavily")
    search_module.resolve_search_runtime_config = lambda: ResolvedSearchConfig(
        provider="tavily", requested_provider="tavily", api_key="k"
    )
    # A request-level provider override is still subject to the policy.
    result = search_module.web_search("q", provider="duckduckgo")
    assert result["error_code"] == "search_provider_not_approved"


def test_missing_key_never_falls_back_to_unapproved_duckduckgo(
    production: None, search_module, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.config import ResolvedSearchConfig

    monkeypatch.setenv(APPROVED_PROVIDERS_ENV, "search:tavily")
    search_module.resolve_search_runtime_config = lambda: ResolvedSearchConfig(
        provider="tavily", requested_provider="tavily", api_key=""
    )
    monkeypatch.setattr(
        search_module,
        "search_missing_credential",
        lambda name, key, url: "api_key" if name == "tavily" else None,
    )
    monkeypatch.setattr(
        search_module, "search_provider_spec", lambda name: SimpleNamespace(soft_fallback=True)
    )
    with pytest.raises(ValueError, match="fallback is not an approved provider"):
        search_module.web_search("q")


def test_provider_failure_falls_back_only_to_approved_providers(
    production: None, search_module, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.config import ResolvedSearchConfig

    monkeypatch.setenv(APPROVED_PROVIDERS_ENV, "search:tavily search:serper")
    search_module.resolve_search_runtime_config = lambda: ResolvedSearchConfig(
        provider="tavily", requested_provider="tavily", api_key="k"
    )
    monkeypatch.setattr(
        search_module,
        "search_fallback_candidates",
        lambda name: ["brave", "serper", "duckduckgo"],
    )
    attempted: list[str] = []

    def _fail(name, query, kwargs):
        attempted.append(name)
        raise RuntimeError("provider down")

    monkeypatch.setattr(search_module, "_run_provider", _fail)
    with pytest.raises(Exception, match="web search failed"):
        search_module.web_search("q")
    assert attempted == ["tavily", "serper"]


def test_run_provider_refuses_ddgs_before_construction(production: None, search_module) -> None:
    with pytest.raises(ExternalProviderDenied, match="search:duckduckgo"):
        search_module._run_provider("duckduckgo", "q", {})


# --- Image captioning --------------------------------------------------------


def test_reading_captions_read_no_image_for_a_denied_provider(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.reading import captions

    store = SimpleNamespace(
        media_items=lambda material_id: [{"name": "figure-1.png"}],
        media_path=_explode,
    )
    client = SimpleNamespace(
        supports_multimodal_images=lambda: True, config=_llm_config(), complete=_explode
    )
    monkeypatch.setattr(captions, "get_image_description_client", lambda: client)
    assert asyncio.run(captions.caption_material_media("m1", store=store)) == 0


def test_kb_image_indexing_sends_no_image_for_a_denied_provider(
    production: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from deeptutor.services.rag.pipelines.llamaindex import document_loader

    embedding = _embedding_client()
    embedding.supports_multimodal_contents = lambda: True
    llm = SimpleNamespace(
        supports_multimodal_images=lambda: True, config=_llm_config(), complete=_explode
    )
    monkeypatch.setattr(document_loader, "get_embedding_client", lambda: embedding)
    monkeypatch.setattr(document_loader, "get_image_description_client", lambda: llm)
    loader = object.__new__(document_loader.LlamaIndexDocumentLoader)
    loader.logger = SimpleNamespace(warning=lambda *a, **k: None)
    image = tmp_path / "secret-diagram.png"
    image.write_bytes(b"\x89PNG")
    source = document_loader._ImageSource(path=image, origin=image)
    assert asyncio.run(loader._load_image_nodes([source])) == []


def test_unidentifiable_vision_clients_fail_closed_in_production(production: None) -> None:
    from deeptutor.services.security.egress import vision_egress_refusal

    assert vision_egress_refusal(SimpleNamespace(complete=_explode))
    llm = SimpleNamespace(config=_llm_config("ollama", "http://127.0.0.1:11434/v1"))
    assert vision_egress_refusal(llm) == ""
    assert vision_egress_refusal(llm, SimpleNamespace(embed=_explode))


def test_vision_precheck_is_inert_outside_production(monkeypatch: pytest.MonkeyPatch) -> None:
    from deeptutor.services.security.egress import vision_egress_refusal

    monkeypatch.delenv("ENVIRONMENT", raising=False)
    assert vision_egress_refusal(SimpleNamespace(), SimpleNamespace()) == ""


# --- Cloud document processing and remote RAG -------------------------------


def test_mineru_cloud_uploads_nothing(production: None) -> None:
    from deeptutor.services.parsing.engines.mineru.cloud import MinerUError, parse_cloud

    config = SimpleNamespace(api_keys=["token"], api_base_url="https://mineru.net")
    with pytest.raises(MinerUError, match="parse:mineru_cloud"):
        parse_cloud(Path("does-not-matter.pdf"), Path("."), config)


def test_pageindex_cloud_client_is_not_created(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.rag.pipelines.pageindex import client

    monkeypatch.setattr(client, "_sdk_types", _explode)
    with pytest.raises(ExternalProviderDenied, match="rag:pageindex_cloud"):
        client._cloud_sdk_client("key")


@pytest.mark.parametrize(
    ("module", "factory"),
    [
        (
            "deeptutor.services.rag.pipelines.weknora.client",
            lambda m: m.WeKnoraClient(SimpleNamespace(base_url="https://weknora.example.com")),
        ),
        (
            "deeptutor.services.rag.pipelines.lightrag_server.client",
            lambda m: m.LightRagServerClient(SimpleNamespace(base_url="https://rag.example.com")),
        ),
        (
            "deeptutor.services.rag.pipelines.kiwix.client",
            lambda m: m.KiwixClient("https://kiwix.example.com", "wikipedia"),
        ),
        (
            "deeptutor.services.rag.pipelines.ima.transport",
            lambda m: m.ImaTransport(SimpleNamespace()),
        ),
    ],
)
def test_remote_rag_clients_refuse_remote_hosts(production: None, module: str, factory) -> None:
    import importlib

    with pytest.raises(ExternalProviderDenied):
        factory(importlib.import_module(module))


def test_self_hosted_rag_on_loopback_stays_available(production: None) -> None:
    from deeptutor.services.rag.pipelines.kiwix.client import KiwixClient
    from deeptutor.services.rag.pipelines.weknora.client import WeKnoraClient

    WeKnoraClient(SimpleNamespace(base_url="http://127.0.0.1:8080"))
    KiwixClient("http://localhost:8888", "wikipedia")


@pytest.mark.parametrize(
    ("module", "config"),
    [
        (
            "deeptutor.services.parsing.engines.docling.remote",
            SimpleNamespace(api_base_url="https://docling.example.com"),
        ),
        (
            "deeptutor.services.parsing.engines.tika.remote",
            SimpleNamespace(server_url="https://tika.example.com"),
        ),
    ],
)
def test_remote_parsers_refuse_to_send_files(
    production: None, module: str, config, tmp_path: Path
) -> None:
    import importlib

    from deeptutor.services.parsing.types import ParserError

    parser = importlib.import_module(module)
    source = tmp_path / "private.pdf"
    source.write_bytes(b"%PDF-1.4")
    with pytest.raises(ParserError, match="not approved"):
        parser.parse_remote(source, tmp_path, config)


# --- Voice, generation, chat apps --------------------------------------------


def test_tts_refuses_before_synthesis(production: None) -> None:
    from deeptutor.services.voice.base import synthesize_with_timeout

    adapter = SimpleNamespace(synthesize=_explode)
    config = SimpleNamespace(
        provider_name="openai", base_url="https://api.openai.com/v1", request_timeout=5
    )
    with pytest.raises(ExternalProviderDenied, match="tts:openai"):
        asyncio.run(synthesize_with_timeout(adapter, "read this aloud", config))


def test_stt_sends_no_audio(production: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from deeptutor.services.config import provider_runtime
    import deeptutor.services.voice as voice

    config = SimpleNamespace(
        provider_name="openai", base_url="https://api.openai.com/v1", adapter="x", language=None
    )
    monkeypatch.setattr(provider_runtime, "resolve_stt_runtime_config", lambda catalog=None: config)
    monkeypatch.setattr(voice, "get_stt_adapter", _explode)
    with pytest.raises(ExternalProviderDenied, match="stt:openai"):
        asyncio.run(voice.transcribe_audio(b"audio"))
    with pytest.raises(ExternalProviderDenied):
        asyncio.run(voice.transcribe_audio_cues(b"audio"))


def test_image_and_video_generation_send_no_prompt(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.config import provider_runtime
    import deeptutor.services.imagegen as imagegen
    import deeptutor.services.videogen as videogen

    config = SimpleNamespace(provider_name="openai", base_url="https://api.openai.com/v1")
    monkeypatch.setattr(
        provider_runtime, "resolve_imagegen_runtime_config", lambda catalog=None: config
    )
    monkeypatch.setattr(
        provider_runtime, "resolve_videogen_runtime_config", lambda catalog=None: config
    )
    monkeypatch.setattr(imagegen, "get_imagegen_adapter", _explode)
    monkeypatch.setattr(videogen, "get_videogen_adapter", _explode)
    with pytest.raises(ExternalProviderDenied, match="imagegen:openai"):
        asyncio.run(imagegen.generate_image("a private prompt"))
    with pytest.raises(ExternalProviderDenied, match="videogen:openai"):
        asyncio.run(videogen.generate_video("a private prompt"))


def test_chat_app_channels_are_not_constructed(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.partners.channels import registry
    from deeptutor.partners.channels.manager import ChannelManager

    monkeypatch.setattr(registry, "discover_all_with_errors", lambda: ({"telegram": _explode}, {}))
    manager = ChannelManager(SimpleNamespace(model_extra={"telegram": {"enabled": True}}), bus=None)
    assert manager.channels == {}
    assert manager._configured_status["telegram"]["setup"]["status"] == "unavailable"


def test_partner_voice_notes_are_not_sent_to_groq(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.partners.channels.base import BaseChannel
    import deeptutor.partners.transcription as transcription

    monkeypatch.setattr(transcription, "GroqTranscriptionProvider", _explode)
    channel = SimpleNamespace(transcription_api_key="gsk_test", name="telegram")
    assert asyncio.run(BaseChannel.transcribe_audio(channel, "note.ogg")) == ""


# --- MCP, research, fetch, hubs, storage -------------------------------------


def test_mcp_remote_and_stdio_servers_are_refused(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.mcp.manager import SHARED_OWNER, MCPConnectionManager

    monkeypatch.setattr(MCPConnectionManager, "_materialize", staticmethod(lambda cfg, owner: cfg))
    stdio = SimpleNamespace(resolved_type=lambda: "stdio", command="cat", args=[], env={}, cwd=None)
    remote = SimpleNamespace(resolved_type=lambda: "streamableHttp", url="https://mcp.example.com")
    with pytest.raises(ValueError, match="unavailable in production"):
        asyncio.run(
            MCPConnectionManager._open_transport(None, stdio, owner=SHARED_OWNER, server_name="fs")
        )
    with pytest.raises(ExternalProviderDenied, match="mcp:docs"):
        asyncio.run(
            MCPConnectionManager._open_transport(
                None, remote, owner=SHARED_OWNER, server_name="docs"
            )
        )


def test_research_tools_send_no_query(production: None) -> None:
    from deeptutor.services.research.primitives import ResearchClient, ResearchError
    from deeptutor.tools.github_query import run_github_query
    from deeptutor.tools.paper_search_tool import ArxivSearchTool
    from deeptutor.tools.tex_downloader import TexDownloader
    from deeptutor.tools.zotero_search import ZoteroSearchClient

    research = ResearchClient(client_factory=_explode)
    with pytest.raises(ResearchError, match="research:arxiv"):
        asyncio.run(research.fetch("https://export.arxiv.org/api/query", limit=10))
    with pytest.raises(ExternalProviderDenied):
        asyncio.run(ArxivSearchTool().search_papers("private topic"))
    outcome = asyncio.run(
        run_github_query(query_type="repo", target="o/r", command_runner=_explode)
    )
    assert outcome.ok is False and "research:github" in outcome.error
    with pytest.raises(ExternalProviderDenied):
        asyncio.run(ZoteroSearchClient().search(query="q", user_id="123"))
    assert (
        TexDownloader.download_arxiv_source(
            SimpleNamespace(_extract_arxiv_id=lambda url: "2101.00001"), "https://arxiv.org/abs/x"
        ).success
        is False
    )


def test_url_fetching_paths_fetch_nothing(production: None) -> None:
    from deeptutor.services.web_source import crawler
    from deeptutor.services.web_source.snapshot_assets import fetch_snapshot_image
    from deeptutor.tools.vision.image_utils import ImageError, fetch_image_from_url
    from deeptutor.tools.web_fetch import fetch_url_as_markdown

    outcome = asyncio.run(
        fetch_url_as_markdown("https://example.com/private", client_factory=_explode)
    )
    assert outcome.ok is False and "web:fetch" in outcome.error
    assert (
        asyncio.run(fetch_snapshot_image("https://example.com/a.png", client_factory=_explode))
        is None
    )
    with pytest.raises(ExternalProviderDenied):
        asyncio.run(
            crawler._fetch_page("https://example.com", client=SimpleNamespace(get=_explode))
        )
    with pytest.raises(ImageError, match="web:fetch"):
        asyncio.run(fetch_image_from_url("https://example.com/a.png"))


def test_reading_url_import_fails_visibly(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.reading.catalog_models import SourceKind
    from deeptutor.reading.ingestion import ReadingIngestionService

    updates: list[dict] = []
    record = SimpleNamespace(
        source_url="https://www.youtube.com/watch?v=abcdefghijk", source_kind=SourceKind.YOUTUBE
    )
    catalog = SimpleNamespace(
        get_material=lambda material_id: record,
        update_material_status=lambda material_id, status, **kw: updates.append(
            {"status": status, **kw}
        ),
    )
    service = object.__new__(ReadingIngestionService)
    service.catalog = catalog
    service._process_youtube = _explode
    asyncio.run(ReadingIngestionService.process_url.__wrapped__(service, "m1"))
    assert "media:youtube" in updates[-1]["error_detail"]


def test_skill_hub_and_github_sources_send_nothing(production: None) -> None:
    from deeptutor.services.github_source.client import GitHubClient
    from deeptutor.services.skill.hub import ClawHubProvider, CommandProvider, HubError

    hub = ClawHubProvider(client=SimpleNamespace(get=_explode, post=_explode))
    with pytest.raises(HubError, match="hub:skills"):
        hub.search("private query")
    with pytest.raises(HubError, match="unavailable in production"):
        CommandProvider("local", fetch_cmd="echo {slug}").fetch("x")
    with pytest.raises(ExternalProviderDenied, match="research:github"):
        asyncio.run(
            GitHubClient(client_factory=_explode)._request_json("GET", "https://api.github.com/x")
        )


def test_remote_pocketbase_is_not_contacted(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services import pocketbase_client

    monkeypatch.setattr(
        pocketbase_client,
        "_pocketbase_settings",
        lambda: {"url": "https://pb.example.com", "admin_email": "a", "admin_password": "b"},
    )
    with pytest.raises(ExternalProviderDenied, match="storage:pocketbase"):
        pocketbase_client.get_pb_client()


def test_search_moderation_sends_no_snippet(
    production: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from deeptutor.services.search import source_filter

    monkeypatch.setattr(source_filter.urllib.request, "urlopen", _explode)
    with pytest.raises(ExternalProviderDenied):
        source_filter._request_openai_moderation(["snippet"], api_key="k")
    with pytest.raises(ExternalProviderDenied):
        source_filter._request_web_risk("https://example.com", api_key="k")


def test_video_sources_are_refused(production: None) -> None:
    from deeptutor.video_learning import service

    with pytest.raises(ExternalProviderDenied, match="media:youtube"):
        service._require_video_provider("youtube", {})
    with pytest.raises(ExternalProviderDenied, match="media:invidious"):
        service._require_video_provider(
            "invidious", {"invidious": {"api_base_url": "https://yewtu.be"}}
        )


# --- Development behaviour is unchanged ----------------------------------------


def test_development_mode_does_not_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    from deeptutor.services.llm import provider_factory

    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setattr(provider_factory, "_build_runtime_provider", lambda config, **_: "dev")
    assert provider_factory.build_isolated_provider(_llm_config()) == "dev"
