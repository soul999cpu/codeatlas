from backend.app.models.source_file import SourceFile
from backend.app.services.code_index import CodeIndex, code_chunks, search_tokens
from backend.app.services.github_repository import RepositorySnapshot


def make_file(path, content):
    return SourceFile(
        path=path, language="Python", content=content,
        size_bytes=len(content.encode("utf-8")), line_count=len(content.splitlines()),
    )


def test_chunks_keep_one_based_line_ranges_and_overlap():
    file = make_file("src/code.py", "\n".join(f"line {line}" for line in range(1, 28)))

    first, second = code_chunks(file)

    assert (first.start_line, first.end_line) == (1, 16)
    assert (second.start_line, second.end_line) == (13, 27)
    assert first.content.splitlines()[-4:] == second.content.splitlines()[:4]


def test_identifier_search_keeps_original_and_split_tokens():
    assert search_tokens("getHTTPResponse update_user update_user") == [
        "gethttpresponse", "get", "http", "response", "update_user", "update", "user",
    ]


class TestEmbedder:
    __test__ = False

    def passages(self, texts):
        return (self.query(text) for text in texts)

    def query(self, text):
        # Fixed vectors isolate database retrieval from model downloads and model accuracy.
        return [0.0, 1.0] + [0.0] * 382 if "theme" in text else [1.0, 0.0] + [0.0] * 382


def test_hybrid_search_and_permalinks(postgres_store, repository_id):
    index = CodeIndex(postgres_store, TestEmbedder())
    commit = "1" * 40
    files = [
        make_file("src/Auth #1.py", "def verify_token():\n    return True\n"),
        make_file("src/theme.py", "theme = 'dark'\n"),
    ]

    assert index.index(RepositorySnapshot(repository_id, commit, files)).chunk_count == 2

    hybrid = index.search(repository_id, "where does verify_token run", "hybrid", 1)
    hit = hybrid.results[0]
    assert hit.matched_by == ["keyword", "semantic"]
    assert hit.source_url == (
        f"https://github.com/{repository_id}/blob/{commit}/src/Auth%20%231.py#L1-L2"
    )
    assert index.search(repository_id, "verify_token", "keyword", 5).results[0].matched_by == ["keyword"]
    assert index.search(repository_id, "theme", "semantic", 1).results[0].path == "src/theme.py"
    assert index.search(repository_id, "gibberish", "keyword", 5).results == []
    assert index.search("codeatlas-test/absent", "verify_token", "keyword", 5) is None

    index.index(RepositorySnapshot(repository_id, "2" * 40, [files[1]]))
    assert index.search(repository_id, "verify_token", "keyword", 5).results == []


def test_symbol_declarations_rank_ahead_of_imports(postgres_store, repository_id):
    index = CodeIndex(postgres_store, TestEmbedder())
    index.index(RepositorySnapshot(repository_id, "3" * 40, [
        make_file("a_calls.py", "from z_module import scan_repository\nscan_repository()\n"),
        make_file("b_test.py", "def test_scan_repository():\n    return scan_repository()\n"),
        make_file("z_module.py", "def scan_repository():\n    return []\n"),
    ]))

    for mode in ("keyword", "hybrid"):
        hits = index.search(repository_id, "scan_repository", mode, 2).results
        assert hits[0].path == "z_module.py"
        assert len(hits) == 2
