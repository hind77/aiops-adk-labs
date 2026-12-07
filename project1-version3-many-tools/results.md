# v3 retrieval benchmark (264 gold questions, top_k=5)

## 12 tools

| strategy | tool@1 | hit@1 | hit@3 |
|---|---|---|---|
| naive | 86% | 68% | 88% |
| name_filter | 88% | 69% | 88% |
| oracle | 100% | 79% | 94% |
| find_tool | 100% | 79% | 94% |
| full | 100% | 86% | 97% |

## 50 tools

| strategy | tool@1 | hit@1 | hit@3 |
|---|---|---|---|
| naive | 84% | 66% | 82% |
| name_filter | 86% | 68% | 83% |
| oracle | 100% | 79% | 94% |
| find_tool | 100% | 79% | 94% |
| full | 100% | 86% | 97% |

## 100 tools

| strategy | tool@1 | hit@1 | hit@3 |
|---|---|---|---|
| naive | 82% | 66% | 81% |
| name_filter | 86% | 68% | 83% |
| oracle | 100% | 79% | 94% |
| find_tool | 100% | 79% | 94% |
| full | 100% | 86% | 97% |

## 300 tools

| strategy | tool@1 | hit@1 | hit@3 |
|---|---|---|---|
| naive | 76% | 61% | 77% |
| name_filter | 86% | 68% | 82% |
| oracle | 100% | 79% | 94% |
| find_tool | 100% | 79% | 94% |
| full | 100% | 86% | 97% |

## 1000 tools

| strategy | tool@1 | hit@1 | hit@3 |
|---|---|---|---|
| naive | 71% | 58% | 71% |
| name_filter | 86% | 67% | 81% |
| oracle | 100% | 79% | 94% |
| find_tool | 100% | 79% | 94% |
| full | 100% | 86% | 97% |

## hit@3 per question type (1000 tools)

| strategy | alias (24) | code (48) | hint (48) | named (96) | version (48) |
|---|---|---|---|---|---|
| naive | 0% | 52% | 71% | 88% | 92% |
| name_filter | 0% | 81% | 75% | 98% | 96% |
| oracle | 88% | 81% | 100% | 98% | 96% |
| find_tool | 88% | 81% | 100% | 98% | 96% |
| full | 96% | 98% | 98% | 96% | 100% |
