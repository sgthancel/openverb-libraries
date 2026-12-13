# OpenVerb Knowledge Base

`openverb-knowledge-base` provides a read-only Python adapter for a host-supplied collection of text articles. The host selects which articles the caller can access before creating a session. The adapter snapshots that collection in memory.

| Verb | Behavior |
| --- | --- |
| `article.search` | Matches a case-insensitive substring in titles, body text, or tags. Returns summaries in input order with a truncation flag. The default limit is 20. |
| `article.read` | Returns the full article for an exact, case-sensitive ID in the collection. |
| `collection.list_tags` | Lists tags in lexical order and counts the articles carrying each tag. Tag names are case-sensitive. |

```python
from openverb_knowledge_base.memory import KnowledgeBaseSession

session = KnowledgeBaseSession([
    {"id": "handbook", "title": "Handbook", "text": "Read the deployment guide.",
     "tags": ["operations"]},
])
result = session.execute({"verb": "article.search", "params": {"query": "deployment"}})
```

All three verbs execute through the published Python `openverb` core. The package includes `verbs.json`, accessible via `load_manifest()` in `openverb_knowledge_base`.
