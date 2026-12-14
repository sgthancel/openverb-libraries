# OpenVerb QTI

`openverb-qti` exports plain-text, single-answer multiple-choice quizzes through the Python OpenVerb executor. It writes a QTI 1.2 ZIP with an IMS content manifest and assessment XML. The host selects a new ZIP destination in an existing directory.

```python
from openverb_qti.export import QuizExportSession

session = QuizExportSession("quiz.zip")
result = session.execute({
    "verb": "quiz.export_qti",
    "params": {
        "title": "Geometry",
        "questions": [
            {"prompt": "How many sides does a triangle have?",
             "choices": ["Three", "Four"], "correct_index": 0},
        ],
    },
})
```

Each quiz contains 1 to 200 questions with 2 to 12 choices each. Answer indices are zero-based. The correct answer earns one point. Existing files are preserved. Linux and macOS export requires hard-link support in the destination directory.

The pilot covers generated package structure and scoring markup. See the [1EdTech QTI 1.2 guide](https://www.imsglobal.org/question/qtiv1p2/imsqti_asi_bestv1p2.html) and your LMS import instructions for format support.
