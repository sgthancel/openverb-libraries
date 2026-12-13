"""Read-only OpenVerb actions over articles selected by the host."""

from collections import Counter

from openverb import create_executor, load_library

from . import load_manifest


class KnowledgeBaseSession:
    """Search a snapshot of the articles supplied by the host."""

    def __init__(self, articles):
        self._articles = {}
        for article in articles:
            article_id, title, text = (article[key] for key in ("id", "title", "text"))
            if not all(isinstance(value, str) for value in (article_id, title, text)):
                raise ValueError("article id, title, and text must be strings")
            if not article_id.strip() or not title.strip() or article_id in self._articles:
                raise ValueError("articles need a unique nonempty ID and a nonempty title")
            tags = article.get("tags", ())
            if not isinstance(tags, (list, tuple)) or not all(
                isinstance(tag, str) and tag.strip() for tag in tags
            ):
                raise ValueError("tags must be a list or tuple of nonempty strings")
            self._articles[article_id] = {
                "id": article_id, "title": title, "text": text, "tags": tuple(dict.fromkeys(tags)),
            }

        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "article.search": self._search,
            "article.read": self._read,
            "collection.list_tags": self._list_tags,
        }.items():
            self._executor.register(name, self._wrap(name, handler))

    @staticmethod
    def _wrap(name, handler):
        def run(params):
            return {"verb": name, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _search(self, query, limit=20):
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be nonempty text")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be a whole number from 1 to 100")
        term = query.strip().casefold()
        results = []
        for article in self._articles.values():
            fields = (article["title"], article["text"], *article["tags"])
            if any(term in field.casefold() for field in fields):
                if len(results) == limit:
                    return {"articles": results, "truncated": True}
                results.append({
                    "id": article["id"], "title": article["title"], "tags": list(article["tags"]),
                })
        return {"articles": results, "truncated": False}

    def _read(self, id):
        if not isinstance(id, str) or id not in self._articles:
            raise ValueError("article ID was not found in this collection")
        article = self._articles[id]
        return {"article": {**article, "tags": list(article["tags"])}}

    def _list_tags(self):
        counts = Counter(tag for article in self._articles.values() for tag in article["tags"])
        return {"tags": [{"name": name, "count": counts[name]} for name in sorted(counts)]}
