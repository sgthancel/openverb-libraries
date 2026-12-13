"""Check the installed manifest and execute every declared action."""

from openverb_knowledge_base import load_manifest
from openverb_knowledge_base.memory import KnowledgeBaseSession


def main():
    source = [
        {"id": "handbook", "title": "Handbook", "text": "Read the deployment guide.",
         "tags": ["operations", "operations"]},
        {"id": "rollback", "title": "Deployment rollback", "text": "Restore the prior release.",
         "tags": ["operations"]},
    ]
    session = KnowledgeBaseSession(source)
    source[0]["tags"].append("outside")
    contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
    covered = set()

    def run(name, **params):
        return session.execute({"verb": name, "params": params})

    def success(name, **params):
        result = run(name, **params)
        assert result["status"] == "success" and result["verb"] == name, result
        assert set(result["data"]) == contract[name]
        covered.add(name)
        return result["data"]

    summary = {"id": "handbook", "title": "Handbook", "tags": ["operations"]}
    assert success("article.search", query=" DEPLOYMENT ", limit=1) == {
        "articles": [summary], "truncated": True,
    }
    assert len(success("article.search", query="operations")["articles"]) == 2
    assert success("article.search", query="missing") == {"articles": [], "truncated": False}
    article = success("article.read", id="handbook")["article"]
    assert article == {**summary, "text": "Read the deployment guide."}
    article["tags"].clear()
    assert success("article.read", id="handbook")["article"]["tags"] == ["operations"]
    assert success("collection.list_tags") == {"tags": [{"name": "operations", "count": 2}]}
    assert run("article.read", id="outside")["status"] == "error"
    assert run("article.search", query=" ")["status"] == "error"
    assert run("article.search", query="handbook", limit=1.5)["status"] == "error"
    assert run("article.delete")["status"] == "error"
    assert covered == set(contract)
    print("Verified article search, scoped reads, tag counts, and manifest coverage.")


if __name__ == "__main__":
    main()
